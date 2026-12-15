"""SSH layer — rig inventory, public-key status, exec transport (DESIGN.md §6).

Inventory comes from a 0o600 rigs.toml (config-driven; no live IPs in repo):
a `[keys]` table mapping names to public-key file paths or literal public
key lines, plus `[[rigs]]` blocks. Transport preference: direct SSH >
jump-host SSH > Hive API exec fallback. Key status is reported by
public-key fingerprint only; private keys are never read here (a `.pub`
path may be stripped to derive the `-i` private key path for ssh argv).

`load_rigs` returns a `Rigs` list subclass holding `.rigs` and `.keys`, so
it behaves as a plain list of rig dicts while keeping the key table handy.
"""
import base64
import hashlib
import json
import os
import re
import socket
import stat
import subprocess
import time

from .errors import ConfigError, HiveError, TransportError

DEFAULT_RIGS = os.path.expanduser("~/.config/hiveos-cli/rigs.toml")

_KEY_TYPES = ("ssh-ed25519", "ssh-rsa", "ssh-dss",
              "ecdsa-sha2-nistp256", "ecdsa-sha2-nistp384", "ecdsa-sha2-nistp521")
_PUBLIC_LINE_RE = re.compile(
    r"^(ssh-ed25519|ssh-rsa|ssh-dss|ecdsa-sha2-nistp(256|384|521)) [A-Za-z0-9+/=]+( .*)?$")


class Rigs(list):
    """List of rig dicts plus the parsed `[keys]` table (name -> value)."""

    def __init__(self, rigs_list=(), keys=None):
        super().__init__(rigs_list or [])
        self.keys = keys or {}

    @property
    def rigs(self):
        return list(self)


def _strip_comment(line):
    out, in_single, in_double = [], False, False
    for ch in line:
        if ch == "'" and not in_double:
            in_single = not in_single
        elif ch == '"' and not in_single:
            in_double = not in_double
        elif ch == "#" and not in_single and not in_double:
            break
        out.append(ch)
    return "".join(out).rstrip()


def _parse_value(raw):
    raw = raw.strip()
    if raw.startswith("[") and raw.endswith("]"):
        inner = raw[1:-1].strip()
        if not inner:
            return []
        items, buf, in_single, in_double = [], [], False, False
        for ch in inner:
            if ch == "'" and not in_double:
                in_single = not in_single
            elif ch == '"' and not in_single:
                in_double = not in_double
            if ch == "," and not in_single and not in_double:
                items.append("".join(buf)); buf = []
            else:
                buf.append(ch)
        if buf and "".join(buf).strip():
            items.append("".join(buf))
        return [_parse_value(item) for item in items]
    if len(raw) >= 2 and raw[0] == raw[-1] and raw[0] in "\"'":
        if raw[0] == '"':
            try:
                return json.loads(raw)
            except ValueError:
                return raw[1:-1]
        return raw[1:-1]
    if re.fullmatch(r"-?\d+", raw):
        return int(raw)
    if raw in ("true", "false"):
        return raw == "true"
    return raw


def _parse_rigs_toml_fallback(text):
    """Minimal parser for exactly the rigs.toml subset (no tomllib available).

    Handles `[section]`, `[[array]]` blocks, string/int/bool values, arrays
    of strings, and `#` comments. Returns the same shape tomllib produces:
    {"keys": {...}, "rigs": [{...}, ...]}.
    """
    root = {}
    current = root
    for raw_line in text.splitlines():
        line = _strip_comment(raw_line).strip()
        if not line:
            continue
        if line.startswith("[[") and line.endswith("]]"):
            name = line[2:-2].strip()
            block = {}
            root.setdefault(name, []).append(block)
            current = block
        elif line.startswith("[") and line.endswith("]"):
            name = line[1:-1].strip()
            current = root.setdefault(name, {})
        elif "=" in line:
            key, _, value = line.partition("=")
            current[key.strip()] = _parse_value(value)
    return root


def _parse_rigs_toml(text):
    try:
        import tomllib
    except ImportError:
        return _parse_rigs_toml_fallback(text)
    return tomllib.loads(text)


def rigs_path(path=None):
    return os.path.expanduser(path or os.environ.get("HIVE_RIGS") or DEFAULT_RIGS)


def load_rigs(path=None):
    """Load the rig inventory. Missing file or loose permissions -> ConfigError."""
    path = rigs_path(path)
    if not os.path.exists(path):
        raise ConfigError("rigs file %s not found; copy examples/rigs.example.toml, "
                          "chmod 600 it, and fill in placeholders" % path)
    mode = stat.S_IMODE(os.stat(path).st_mode)
    if mode & 0o077:
        raise ConfigError(
            "rigs file %s has permissions %04o; chmod 600 it" % (path, mode))
    with open(path, "r", encoding="utf-8") as fh:
        parsed = _parse_rigs_toml(fh.read())
    rigs_list = []
    rigs_raw = parsed.get("rigs", [])
    if not isinstance(rigs_raw, list):
        raise ConfigError("rigs file has a [rigs] table instead of [[rigs]] blocks")
    for entry in rigs_raw or []:
        if not isinstance(entry, dict):
            continue
        rig = dict(entry)
        rig.setdefault("ssh_user", "user")
        rig.setdefault("ssh_port", 22)
        rig.setdefault("jump_via", "")
        rig.setdefault("lan_host", "")
        rig.setdefault("keys", [])
        rigs_list.append(rig)
    return Rigs(rigs_list, parsed.get("keys", {}) or {})


def load_key_table(path=None):
    """The `[keys]` table (name -> path or literal public key line) only."""
    return dict(load_rigs(path).keys)


def _normalize(rigs):
    if isinstance(rigs, Rigs):
        return list(rigs), dict(rigs.keys)
    if isinstance(rigs, dict):
        return list(rigs.get("rigs", []) or []), dict(rigs.get("keys", {}) or {})
    if isinstance(rigs, (list, tuple)):
        return list(rigs), {}
    return [], {}


def get_rig(rigs, name):
    rig_list, _ = _normalize(rigs)
    for rig in rig_list:
        if rig.get("name") == name:
            return rig
    known = ", ".join(str(r.get("name")) for r in rig_list) or "(none)"
    raise ConfigError("unknown rig %r; known rigs: %s" % (name, known))


def fingerprint_of(public_line):
    """`ssh-keygen -lf` fingerprint: SHA256:<b64 sha256 of blob, no padding>.

    The line is validated first; it may later be embedded in a remote shell
    snippet, so the regex (and the single-quote ban) is the injection guard.
    """
    line = (public_line or "").strip()
    if "'" in line:
        raise ConfigError("public key line contains a single quote; refusing to use it")
    if not _PUBLIC_LINE_RE.match(line):
        raise ConfigError("not a valid public key line: %r" % line[:80])
    blob_b64 = line.split()[1]
    try:
        blob = base64.b64decode(blob_b64, validate=True)
    except ValueError:
        raise ConfigError("public key blob is not valid base64")
    digest = base64.b64encode(hashlib.sha256(blob).digest()).decode("ascii")
    return "SHA256:" + digest.rstrip("=")


def _looks_like_public_line(line):
    return bool(line) and "'" not in line and bool(_PUBLIC_LINE_RE.match(line.strip()))


def _read_first_line(path):
    try:
        with open(path, "r", encoding="utf-8", errors="replace") as fh:
            for line in fh:
                line = line.strip()
                if line:
                    return line
    except OSError:
        return None
    return None


def _read_public_line(path):
    """Public line from a key path; tries path + '.pub' companion if needed."""
    if os.path.exists(path):
        line = _read_first_line(path)
        if _looks_like_public_line(line):
            return line
    if not path.endswith(".pub"):
        companion = path + ".pub"
        if os.path.exists(companion):
            line = _read_first_line(companion)
            if _looks_like_public_line(line):
                return line
    return None


def _resolve_key_detail(rigs, key_name):
    _, keys = _normalize(rigs)
    if key_name not in keys:
        known = ", ".join(sorted(keys)) or "(none)"
        raise ConfigError("unknown key %r; known keys: %s" % (key_name, known))
    raw = str(keys[key_name]).strip()
    first_token = raw.split()[0] if raw.split() else ""
    if first_token in _KEY_TYPES:
        public_line, source_path = raw, None
    else:
        source_path = os.path.expanduser(raw)
        public_line = _read_public_line(source_path)
    fingerprint = fingerprint_of(public_line) if public_line else None
    return {"name": key_name, "public_line": public_line,
            "fingerprint": fingerprint, "source_path": source_path}


def resolve_key(rigs, key_name):
    """{"name", "public_line", "fingerprint"}; missing file -> public_line None."""
    detail = _resolve_key_detail(rigs, key_name)
    return {"name": detail["name"], "public_line": detail["public_line"],
            "fingerprint": detail["fingerprint"]}


def _default_connector(host, port, timeout):
    with socket.create_connection((host, port), timeout):
        return True


def key_status(config, rigs, rig_name=None, tcp_check=True, connector=None):
    rig_list, _ = _normalize(rigs)
    selected = [get_rig(rigs, rig_name)] if rig_name else rig_list
    connect = connector or _default_connector
    out = []
    for rig in selected:
        host = rig.get("lan_host") or ""
        try:
            port = _validate_port(22 if rig.get("ssh_port") is None else rig.get("ssh_port"))
        except ConfigError:
            port = 22
        jump_via = rig.get("jump_via") or None
        key_entries = []
        for key_name in rig.get("keys", []) or []:
            try:
                resolved = resolve_key(rigs, key_name)
                fingerprint, present = resolved["fingerprint"], resolved["public_line"] is not None
            except ConfigError:
                fingerprint, present = None, False
            key_entries.append({"name": key_name, "fingerprint": fingerprint,
                                "present_locally": present})
        if not tcp_check:
            reachable = None
        elif not host:
            reachable = False
        else:
            try:
                reachable = bool(connect(host, port, 3))
            except Exception:
                reachable = False
        if not host:
            hint = "hive-exec fallback"
        elif jump_via:
            hint = "jump via %s" % jump_via
        else:
            hint = "direct"
        out.append({"rig": rig.get("name"), "farm_id": rig.get("farm_id"),
                    "worker_id": rig.get("worker_id"), "host": host, "port": port,
                    "keys": key_entries, "reachable": reachable,
                    "transport_hint": hint, "jump_via": jump_via})
    return out


def _derive_key_file(rigs, rig):
    if rig.get("key_file"):
        return os.path.expanduser(rig["key_file"])
    for key_name in rig.get("keys", []) or []:
        try:
            detail = _resolve_key_detail(rigs, key_name)
        except ConfigError:
            continue
        source = detail.get("source_path")
        if source and source.endswith(".pub"):
            return source[:-len(".pub")]
    return None


_OPERAND_RE = re.compile(r"^[A-Za-z0-9._-]+$")


def _validate_operand(value, field):
    text = str(value or "")
    if not text or text.startswith("-") or not _OPERAND_RE.match(text):
        raise ConfigError("invalid %s: %r" % (field, text))
    return text


def _validate_port(value):
    try:
        port = int(value)
    except (TypeError, ValueError):
        raise ConfigError("invalid ssh_port: %r" % (value,))
    if port < 1 or port > 65535:
        raise ConfigError("invalid ssh_port: %r (must be 1..65535)" % (value,))
    return port


def _default_runner(argv):
    return subprocess.run(argv, capture_output=True, text=True, timeout=60)


def _exec_fallback(client, rig, command, dry_run=False):
    return client.worker_exec(rig.get("farm_id"), rig.get("worker_id"), command, dry_run=dry_run)


def ssh_exec(config, rigs, rig_name, command, dry_run=False, runner=None, client=None):
    if isinstance(command, (list, tuple)):
        command = " ".join(str(part) for part in command)
    if not command or not str(command).strip():
        raise HiveError("ssh exec needs a non-empty command")
    rig = get_rig(rigs, rig_name)
    host = rig.get("lan_host") or ""
    port = _validate_port(22 if rig.get("ssh_port") is None else rig.get("ssh_port"))
    user = rig.get("ssh_user") or "user"
    jump_via = rig.get("jump_via") or None
    if host:
        _validate_operand(user, "ssh_user")
        _validate_operand(host, "lan_host")
    if not host:
        if dry_run:
            return {"dry_run": True, "transport": "hive-exec", "fallback_from": "ssh",
                    "rig": rig_name, "command": command}
        if client is not None and rig.get("farm_id") and rig.get("worker_id"):
            return {"transport": "hive-exec", "fallback_from": "ssh",
                    "result": _exec_fallback(client, rig, command)}
        raise TransportError("rig %s has no lan_host and no Hive exec fallback is available" % rig_name)
    transport = "ssh-jump" if jump_via else "ssh"
    argv = ["ssh", "-o", "BatchMode=yes", "-o", "IdentitiesOnly=yes",
            "-o", "ConnectTimeout=10", "-o", "StrictHostKeyChecking=accept-new"]
    key_file = _derive_key_file(rigs, rig)
    if key_file:
        argv += ["-i", key_file]
    if jump_via:
        jump = get_rig(rigs, jump_via)
        jump_user = _validate_operand(jump.get("ssh_user") or "user", "jump ssh_user")
        jump_host = _validate_operand(jump.get("lan_host") or "", "jump lan_host")
        argv += ["-J", "%s@%s" % (jump_user, jump_host)]
    argv += ["-p", str(port), "%s@%s" % (user, host), command]
    if dry_run:
        return {"dry_run": True, "transport": transport, "argv": argv}
    run = runner or _default_runner
    try:
        proc = run(argv)
    except (OSError, subprocess.TimeoutExpired) as exc:
        if client is not None and rig.get("farm_id") and rig.get("worker_id"):
            return {"transport": "hive-exec", "fallback_from": "ssh",
                    "result": _exec_fallback(client, rig, command)}
        raise TransportError("ssh failed to run on %s: %s" % (rig_name, str(exc)[:300]))
    if proc.returncode == 0:
        return {"transport": transport, "exit_code": proc.returncode,
                "stdout": proc.stdout, "stderr": proc.stderr}
    if client is not None and rig.get("farm_id") and rig.get("worker_id"):
        return {"transport": "hive-exec", "fallback_from": "ssh",
                "result": _exec_fallback(client, rig, command)}
    raise TransportError("ssh on %s exited %s: %s" % (rig_name, proc.returncode,
                                                     (proc.stderr or "")[:300]))


def _command_id(res):
    if isinstance(res, dict):
        data = res.get("data")
        if isinstance(data, dict) and data.get("id") is not None:
            return data["id"]
        if res.get("id") is not None:
            return res["id"]
    return None


def _wait_message(client, farm_id, command_id, attempts, sleeper):
    sleep = sleeper if sleeper is not None else (lambda s: time.sleep(s))
    if command_id is None:
        return None
    for attempt in range(attempts or 0):
        res = client.worker_messages(farm_id)
        data = res.get("data", []) if isinstance(res, dict) else []
        for msg in data or []:
            if not isinstance(msg, dict):
                continue
            for field in ("command_id", "id"):
                value = msg.get(field)
                if value is not None and (value == command_id or str(value) == str(command_id)):
                    return msg
        if attempt < (attempts or 0) - 1:
            sleep(3)
    return None


def _resolve_rig_key(rigs, rig_name, key_name):
    rig = get_rig(rigs, rig_name)
    resolved = resolve_key(rigs, key_name)
    if not resolved["public_line"]:
        raise ConfigError("key %r has no readable public line (present_locally is False)" % key_name)
    fingerprint = fingerprint_of(resolved["public_line"])  # re-validate before embedding
    return rig, resolved, fingerprint


def _require_worker(rig, rig_name):
    if not rig.get("farm_id") or not rig.get("worker_id"):
        raise HiveError("rig %s has no farm_id/worker_id for Hive exec" % rig_name)


def _verify_via_hive(client, rig, fingerprint, sleeper, attempts, expect_present):
    verify_cmd = "ssh-keygen -lf ~/.ssh/authorized_keys"
    res = client.worker_exec(rig.get("farm_id"), rig.get("worker_id"), verify_cmd)
    msg = _wait_message(client, rig.get("farm_id"), _command_id(res), attempts, sleeper)
    if msg is None:
        return False
    contains = fingerprint in json.dumps(msg)
    return contains if expect_present else not contains


def add_key(config, rigs, rig_name, key_name, client, dry_run=False, confirm=False,
            sleeper=None, attempts=10):
    rig, resolved, fingerprint = _resolve_rig_key(rigs, rig_name, key_name)
    line = resolved["public_line"]
    snippet = ("mkdir -p ~/.ssh && chmod 700 ~/.ssh && touch ~/.ssh/authorized_keys && "
               "chmod 600 ~/.ssh/authorized_keys && "
               "(grep -qxF '%s' ~/.ssh/authorized_keys || echo '%s' >> ~/.ssh/authorized_keys)"
               % (line, line))
    if dry_run:
        return {"dry_run": True, "transport": "hive-exec", "rig": rig_name, "key": key_name,
                "fingerprint": fingerprint, "cmd": snippet}
    if not confirm:
        raise HiveError("ssh add-key for %s needs confirm (or dry_run to preview)" % rig_name)
    _require_worker(rig, rig_name)
    res = client.worker_exec(rig.get("farm_id"), rig.get("worker_id"), snippet)
    _wait_message(client, rig.get("farm_id"), _command_id(res), attempts, sleeper)
    verified = _verify_via_hive(client, rig, fingerprint, sleeper, attempts, expect_present=True)
    return {"rig": rig_name, "key": key_name, "fingerprint": fingerprint,
            "added": True, "verified": verified}


def remove_key(config, rigs, rig_name, key_name, client, dry_run=False, confirm=False,
               sleeper=None, attempts=10):
    rig, resolved, fingerprint = _resolve_rig_key(rigs, rig_name, key_name)
    blob = resolved["public_line"].split()[1]
    snippet = ("(grep -vF '%s' ~/.ssh/authorized_keys > ~/.ssh/authorized_keys.tmp || true) && "
               "mv ~/.ssh/authorized_keys.tmp ~/.ssh/authorized_keys && "
               "chmod 600 ~/.ssh/authorized_keys" % blob)
    if dry_run:
        return {"dry_run": True, "transport": "hive-exec", "rig": rig_name, "key": key_name,
                "fingerprint": fingerprint, "cmd": snippet}
    if not confirm:
        raise HiveError("ssh remove-key for %s needs confirm (or dry_run to preview)" % rig_name)
    _require_worker(rig, rig_name)
    res = client.worker_exec(rig.get("farm_id"), rig.get("worker_id"), snippet)
    _wait_message(client, rig.get("farm_id"), _command_id(res), attempts, sleeper)
    verified = _verify_via_hive(client, rig, fingerprint, sleeper, attempts, expect_present=False)
    return {"rig": rig_name, "key": key_name, "fingerprint": fingerprint,
            "removed": True, "verified": verified}
