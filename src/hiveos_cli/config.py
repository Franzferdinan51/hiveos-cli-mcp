"""Config + token loading.

Token sources, first match wins: HIVE_API_TOKEN env, then the config file.
On POSIX the config file must be 0o600 or stricter if it holds a token
(Windows has no POSIX mode bits, so the check is skipped there; keep the
file under your user profile). The token is never printed or logged;
`describe()` reports presence + source only.
"""
import os
import stat

from .errors import ConfigError

DEFAULT_CONFIG = os.path.expanduser("~/.config/hiveos-cli/config.toml")


def _strip_comment(line):
    out, quote = [], None
    for ch in line:
        if quote:
            if ch == quote:
                quote = None
        elif ch in ("\"", "'"):
            quote = ch
        elif ch == "#":
            break
        out.append(ch)
    return "".join(out).rstrip()


def _parse_minimal_toml(text):
    """Parse the flat `key = "value"` subset this tool uses (stdlib-first)."""
    out = {}
    for line in text.splitlines():
        line = _strip_comment(line).strip()
        if not line or line.startswith("["):
            continue
        if "=" not in line:
            continue
        key, _, value = line.partition("=")
        value = value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
            value = value[1:-1]
        out[key.strip()] = value
    return out


class Config:
    def __init__(self, api_token="", token_source="none", base_url="https://api2.hiveos.farm/api/v2",
                 security_code="", allow_unverified_writes=False, raw=None):
        self.api_token = api_token
        self.token_source = token_source
        self.base_url = base_url.rstrip("/")
        self.security_code = security_code
        self.allow_unverified_writes = allow_unverified_writes
        self.raw = raw or {}

    def describe(self):
        return {"token": "present" if self.api_token else "missing",
                "token_source": self.token_source, "base_url": self.base_url}


def load_config(path=None, env=None):
    env = os.environ if env is None else env
    path = os.path.expanduser(path or env.get("HIVE_CONFIG") or DEFAULT_CONFIG)
    raw = {}
    if os.path.exists(path):
        with open(path, "r", encoding="utf-8") as fh:
            raw = _parse_minimal_toml(fh.read())
        if raw.get("api_token") and os.name != "nt":
            mode = stat.S_IMODE(os.stat(path).st_mode)
            if mode & 0o077:
                raise ConfigError(
                    "config file %s holds a token but has permissions %04o; chmod 600 it" % (path, mode))
    token, source = "", "none"
    if env.get("HIVE_API_TOKEN"):
        token, source = env["HIVE_API_TOKEN"].strip(), "env"
    elif raw.get("api_token"):
        token, source = raw["api_token"].strip(), "file"
    return Config(api_token=token, token_source=source,
                  base_url=raw.get("base_url", "https://api2.hiveos.farm/api/v2"),
                  security_code=env.get("HIVE_SECURITY_CODE", "").strip(),
                  allow_unverified_writes=str(raw.get("allow_unverified_writes", "")).lower() == "true",
                  raw=raw)
