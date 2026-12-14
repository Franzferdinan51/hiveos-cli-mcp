"""Hive OS API v2 client.

- Browser-like User-Agent on every request (Cloudflare 403s the default
  Python UA even with a valid token — proven 2026-12-13).
- Redirects refused on authenticated requests.
- Curated errors only; response bodies are truncated and never contain the
  token (the token only ever travels in the Authorization header).
- Transport is injectable so tests run against a fake with no network.
- Mutations honour dry_run (returns the would-be request, sends nothing)
  and audit-log executed mutations without secrets.
"""
import json
import os
import time
import urllib.error
import urllib.request

from .errors import AuthError, CloudflareBlock, HiveError, TransportError

USER_AGENT = ("Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
              "(KHTML, like Gecko) Chrome/126.0 Safari/537.36")
AUDIT_PATH = os.path.expanduser("~/.local/state/hiveos-cli/audit.log")


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args):
        raise TransportError("redirect refused; verify the endpoint")


class UrllibTransport:
    """Real transport: request(method, url, headers, body_bytes) -> (status, text)."""

    def __call__(self, method, url, headers, body):
        req = urllib.request.Request(url, data=body, method=method, headers=headers)
        opener = urllib.request.build_opener(_NoRedirect(), urllib.request.ProxyHandler({}))
        try:
            with opener.open(req, timeout=30) as resp:
                return resp.status, resp.read().decode("utf-8", errors="replace")
        except urllib.error.HTTPError as exc:
            return exc.code, exc.read().decode("utf-8", errors="replace")
        except urllib.error.URLError as exc:
            raise TransportError(str(exc.reason))


class HiveClient:
    def __init__(self, config, transport=None, audit_path=AUDIT_PATH):
        self.config = config
        self.transport = transport or UrllibTransport()
        self.audit_path = audit_path

    # -- core -------------------------------------------------------------
    def request(self, method, path, payload=None, dry_run=False):
        url = self.config.base_url + path
        if dry_run and method != "GET":
            return {"dry_run": True, "method": method, "path": path, "payload": payload}
        headers = {"Accept": "application/json", "User-Agent": USER_AGENT}
        if self.config.api_token:
            headers["Authorization"] = "Bearer " + self.config.api_token
        if self.config.security_code:
            headers["X-Security-Code"] = self.config.security_code
        body = None
        if payload is not None:
            body = json.dumps(payload).encode("utf-8")
            headers["Content-Type"] = "application/json"
        status, text = self.transport(method, url, headers, body)
        data = self._handle(status, text, method, path)
        if method != "GET":
            self._audit(method, path, status)
        return data

    def _handle(self, status, text, method, path):
        if status in (200, 201):
            if not text.strip():
                return {}  # e.g. PATCH /fs/{id} returns an empty body on success
            try:
                return json.loads(text)
            except ValueError:
                raise HiveError("non-JSON response from %s %s" % (method, path), status=status)
        snippet = (text or "")[:300]
        if status == 401:
            raise AuthError("token rejected by Hive API", status=status)
        if status == 403 and "<html" in snippet.lower():
            raise CloudflareBlock("Cloudflare blocked the request; check the User-Agent before the token",
                                  status=status)
        if status == 403:
            raise AuthError("forbidden (403): %s" % snippet, status=status)
        raise HiveError("HTTP %d on %s %s: %s" % (status, method, path, snippet), status=status)

    def _audit(self, method, path, status):
        try:
            os.makedirs(os.path.dirname(self.audit_path), mode=0o700, exist_ok=True)
            with open(self.audit_path, "a", encoding="utf-8") as fh:
                fh.write(json.dumps({"ts": int(time.time()), "method": method,
                                     "path": path, "status": status}) + "\n")
        except OSError:
            pass  # audit failure must never break the operation

    # -- reads ------------------------------------------------------------
    def account(self):
        return self.request("GET", "/account")

    def farms(self):
        return self.request("GET", "/farms")

    def farm(self, farm_id):
        return self.request("GET", "/farms/%s" % farm_id)

    def farm_stats(self, farm_id):
        return self.request("GET", "/farms/%s/stats" % farm_id)

    def workers(self, farm_id):
        return self.request("GET", "/farms/%s/workers" % farm_id)

    def worker(self, farm_id, worker_id):
        return self.request("GET", "/farms/%s/workers/%s" % (farm_id, worker_id))

    def worker_messages(self, farm_id):
        return self.request("GET", "/farms/%s/workers/messages" % farm_id)

    def flight_sheets(self, farm_id):
        return self.request("GET", "/farms/%s/fs" % farm_id)

    def flight_sheet(self, farm_id, fs_id):
        return self.request("GET", "/farms/%s/fs/%s" % (farm_id, fs_id))

    def summary(self):
        """Agent-shaped fleet summary composed from farms + workers + stats."""
        farms = self.farms().get("data", [])
        out = {"farms": [], "totals": {"farms": len(farms), "workers": 0, "online": 0}}
        for farm in farms:
            workers = self.workers(farm["id"]).get("data", [])
            online = sum(1 for w in workers if (w.get("stats") or {}).get("online"))
            out["farms"].append({"id": farm["id"], "name": farm.get("name"),
                                 "workers": len(workers), "online": online})
            out["totals"]["workers"] += len(workers)
            out["totals"]["online"] += online
        return out

    # -- writes (dry_run threaded through every one) ----------------------
    def worker_command(self, farm_id, worker_id, command, data=None, dry_run=False):
        payload = {"command": command}
        if data is not None:
            payload["data"] = data
        return self.request("POST", "/farms/%s/workers/%s/command" % (farm_id, worker_id),
                            payload, dry_run=dry_run)

    def worker_exec(self, farm_id, worker_id, cmd, dry_run=False):
        return self.worker_command(farm_id, worker_id, "exec", {"cmd": cmd}, dry_run=dry_run)

    def fs_update(self, fs_id, items, dry_run=False):
        # Account-level PATCH /fs/{id} is the verified route (farm-scoped PATCH 404s).
        return self.request("PATCH", "/fs/%s" % fs_id, {"items": items}, dry_run=dry_run)
