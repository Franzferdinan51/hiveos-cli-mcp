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
import urllib.parse
import urllib.request

from .errors import AuthError, CloudflareBlock, HiveError, TransportError
from .shaping import _clean

USER_AGENT = ("Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
              "(KHTML, like Gecko) Chrome/126.0 Safari/537.36")
AUDIT_PATH = os.path.expanduser("~/.local/state/hiveos-cli/audit.log")


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args):
        raise TransportError("redirect refused; verify the endpoint")


class UrllibTransport:
    """Real transport: request(method, url, headers, body_bytes) -> (status, text).

    Environment proxies are honoured (urllib default): some environments can
    only reach the API through a proxy (including credential-swap proxies),
    so an explicit empty ProxyHandler would break them. Redirects are still
    refused via _NoRedirect."""

    def __call__(self, method, url, headers, body):
        req = urllib.request.Request(url, data=body, method=method, headers=headers)
        opener = urllib.request.build_opener(_NoRedirect())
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
    def _redact(self, text):
        if not text:
            return text
        out = str(text)
        for value in (getattr(self.config, "api_token", ""), getattr(self.config, "security_code", "")):
            if not value:
                continue
            for form in {value, urllib.parse.quote(value, safe=""), urllib.parse.quote_plus(value, safe="")}:
                if form:
                    out = out.replace(form, "[redacted]")
        return out

    def request(self, method, path, payload=None, dry_run=False, spec_write=False, confirm=False):
        url = self.config.base_url + path
        if dry_run and method != "GET":
            return {"dry_run": True, "method": method, "path": path, "payload": payload}
        if spec_write and method != "GET":
            if not getattr(self.config, 'allow_unverified_writes', False):
                raise HiveError('spec (unverified) write refused: allow_unverified_writes is not true in config (set allow_unverified_writes=true after phase-2 live-read verification), or use dry_run', status=0)
            if confirm is not True:
                raise HiveError('spec (unverified) write refused: confirm is not true (pass confirm=True / --confirm / confirm=true), or use dry_run', status=0)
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
        data = _clean(data)
        if method != "GET":
            self._audit(method, path, status)
        return data

    def _handle(self, status, text, method, path):
        if 200 <= status < 300:
            if not text.strip():
                return {}  # e.g. PATCH /fs/{id} returns an empty body on success
            try:
                return json.loads(text)
            except ValueError:
                raise HiveError("non-JSON response from %s %s" % (method, path), status=status)
        snippet = self._redact((text or "")[:300])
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

    def worker_messages(self, farm_id, worker_id=None):
        data = self.request("GET", "/farms/%s/workers/messages" % farm_id)
        if worker_id is None:
            return data
        def _matches(msg):
            return isinstance(msg, dict) and "worker_id" in msg and str(msg.get("worker_id")) == str(worker_id)
        if isinstance(data, dict) and isinstance(data.get("data"), list):
            out = dict(data)
            out["data"] = [m for m in data["data"] if _matches(m)]
            return out
        if isinstance(data, list):
            return [m for m in data if _matches(m)]
        return data

    def flight_sheets(self, farm_id):
        return self.request("GET", "/farms/%s/fs" % farm_id)

    def flight_sheet(self, farm_id, fs_id):
        return self.request("GET", "/farms/%s/fs/%s" % (farm_id, fs_id))

    def summary(self, farm_id=None):
        """Agent-shaped fleet summary: shaped workers + fleet totals."""
        from .shaping import shape_farm, shape_worker
        farms = self.farms().get("data", [])
        if farm_id is not None:
            farms = [f for f in farms if isinstance(f, dict) and str(f.get("id")) == str(farm_id)]
        out = {"farms": [], "totals": {"farms": len(farms), "workers": 0, "online": 0,
                                       "total_hashrate_raw_hs": 0}}
        for farm in farms:
            workers = [shape_worker(w) for w in self.workers(farm["id"]).get("data", [])]
            online = sum(1 for w in workers if w["online"])
            hr = sum(w["total_hashrate_raw_hs"] or 0 for w in workers)
            entry = shape_farm(farm)
            entry.update({"workers_detail": workers, "workers": len(workers), "online": online})
            out["farms"].append(entry)
            out["totals"]["workers"] += len(workers)
            out["totals"]["online"] += online
            out["totals"]["total_hashrate_raw_hs"] += hr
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


    # -- phase 2: full family coverage (spec writes guarded, see DESIGN §2) --
    def worker_stats(self, farm_id, worker_id):
        w = self.worker(farm_id, worker_id)
        from .shaping import shape_worker
        data = w.get("data") if isinstance(w, dict) else None
        if not isinstance(data, dict):
            data = w if isinstance(w, dict) and "data" not in w else {}
        return {"data": shape_worker(data)}

    def fs_apply(self, farm_id, worker_id, fs_id, dry_run=False):
        # Apply = worker command carrying the flight sheet id (spec route).
        return self.worker_command(farm_id, worker_id, "fs", {"fs_id": fs_id}, dry_run=dry_run)

    def fs_create(self, farm_id, payload, dry_run=False, confirm=False):
        return self.request("POST", "/farms/%s/fs" % farm_id, payload, dry_run=dry_run, spec_write=True, confirm=confirm)

    def fs_delete(self, farm_id, fs_id, dry_run=False, confirm=False):
        return self.request("DELETE", "/farms/%s/fs/%s" % (farm_id, fs_id), dry_run=dry_run, spec_write=True, confirm=confirm)

    # wallets
    def wallets(self, farm_id): return self.request("GET", "/farms/%s/wallets" % farm_id)
    def wallet(self, farm_id, wid): return self.request("GET", "/farms/%s/wallets/%s" % (farm_id, wid))
    def wallet_create(self, farm_id, payload, dry_run=False, confirm=False): return self.request("POST", "/farms/%s/wallets" % farm_id, payload, dry_run=dry_run, spec_write=True, confirm=confirm)
    def wallet_update(self, farm_id, wid, payload, dry_run=False, confirm=False): return self.request("PATCH", "/farms/%s/wallets/%s" % (farm_id, wid), payload, dry_run=dry_run, spec_write=True, confirm=confirm)
    def wallet_delete(self, farm_id, wid, dry_run=False, confirm=False): return self.request("DELETE", "/farms/%s/wallets/%s" % (farm_id, wid), dry_run=dry_run, spec_write=True, confirm=confirm)

    # overclock profiles
    def oc_profiles(self, farm_id): return self.request("GET", "/farms/%s/oc" % farm_id)
    def oc_profile(self, farm_id, oid): return self.request("GET", "/farms/%s/oc/%s" % (farm_id, oid))
    def oc_create(self, farm_id, payload, dry_run=False, confirm=False): return self.request("POST", "/farms/%s/oc" % farm_id, payload, dry_run=dry_run, spec_write=True, confirm=confirm)
    def oc_update(self, farm_id, oid, payload, dry_run=False, confirm=False): return self.request("PATCH", "/farms/%s/oc/%s" % (farm_id, oid), payload, dry_run=dry_run, spec_write=True, confirm=confirm)
    def oc_delete(self, farm_id, oid, dry_run=False, confirm=False): return self.request("DELETE", "/farms/%s/oc/%s" % (farm_id, oid), dry_run=dry_run, spec_write=True, confirm=confirm)
    def oc_apply(self, farm_id, worker_id, oid, dry_run=False): return self.worker_command(farm_id, worker_id, "oc", {"oc_id": oid}, dry_run=dry_run)

    # tags
    def tags(self, farm_id): return self.request("GET", "/farms/%s/tags" % farm_id)
    def tag_create(self, farm_id, payload, dry_run=False, confirm=False): return self.request("POST", "/farms/%s/tags" % farm_id, payload, dry_run=dry_run, spec_write=True, confirm=confirm)
    def tag_update(self, farm_id, tid, payload, dry_run=False, confirm=False): return self.request("PATCH", "/farms/%s/tags/%s" % (farm_id, tid), payload, dry_run=dry_run, spec_write=True, confirm=confirm)
    def tag_delete(self, farm_id, tid, dry_run=False, confirm=False): return self.request("DELETE", "/farms/%s/tags/%s" % (farm_id, tid), dry_run=dry_run, spec_write=True, confirm=confirm)

    # schedules
    def schedules(self, farm_id): return self.request("GET", "/farms/%s/schedules" % farm_id)
    def schedule(self, farm_id, sid): return self.request("GET", "/farms/%s/schedules/%s" % (farm_id, sid))
    def schedule_create(self, farm_id, payload, dry_run=False, confirm=False): return self.request("POST", "/farms/%s/schedules" % farm_id, payload, dry_run=dry_run, spec_write=True, confirm=confirm)
    def schedule_update(self, farm_id, sid, payload, dry_run=False, confirm=False): return self.request("PATCH", "/farms/%s/schedules/%s" % (farm_id, sid), payload, dry_run=dry_run, spec_write=True, confirm=confirm)
    def schedule_delete(self, farm_id, sid, dry_run=False, confirm=False): return self.request("DELETE", "/farms/%s/schedules/%s" % (farm_id, sid), dry_run=dry_run, spec_write=True, confirm=confirm)

    # convenience worker commands
    def worker_miner(self, farm_id, worker_id, action, dry_run=False):
        if action not in ("start", "stop", "restart"): raise HiveError("miner action must be start|stop|restart")
        return self.worker_command(farm_id, worker_id, "miner", {"action": action}, dry_run=dry_run)
    def worker_upgrade(self, farm_id, worker_id, dry_run=False):
        return self.worker_command(farm_id, worker_id, "upgrade", dry_run=dry_run)
