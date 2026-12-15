#!/usr/bin/env python3
"""`hive-mcp` — stdio MCP server (newline-delimited JSON-RPC 2.0, 2024-11-05).

Phase 2: every DESIGN §4 tool is implemented against the shared client.
Reads open; writes default dry_run=true; destructive writes also need
confirm=true. Tool errors are isError results, never a crash.
"""
import json
import sys

from .client import HiveClient
from .config import load_config
from .errors import HiveError

PROTOCOL = "2024-11-05"
VERSION = "0.3.5"
_S = {"type": "string"}
_J = {"type": "string", "description": "JSON-encoded object payload"}

# name, description, {arg: description}, kind, payload_arg(optional)
_TOOLS = [
    ("hive_account", "Current Hive account (token owner).", {}, "read", None),
    ("hive_farms", "List farms with money/billing state.", {}, "read", None),
    ("hive_farm", "One farm.", {"farm_id": "farm id"}, "read", None),
    ("hive_farm_stats", "Aggregate stats for a farm.", {"farm_id": "farm id"}, "read", None),
    ("hive_workers", "Workers in a farm.", {"farm_id": "farm id"}, "read", None),
    ("hive_worker", "One worker in full.", {"farm_id": "farm id", "worker_id": "worker id"}, "read", None),
    ("hive_worker_stats", "Shaped stats for one worker (hashrates raw H/s, GPUs merged by bus_id).", {"farm_id": "farm id", "worker_id": "worker id"}, "read", None),
    ("hive_worker_messages", "Worker messages for a farm (exec results land here).", {"farm_id": "farm id", "worker_id": "optional worker filter"}, "read", None),
    ("hive_flight_sheets", "Flight sheets visible from a farm.", {"farm_id": "farm id"}, "read", None),
    ("hive_flight_sheet", "One flight sheet.", {"farm_id": "farm id", "fs_id": "flight sheet id"}, "read", None),
    ("hive_wallets", "Wallets in a farm.", {"farm_id": "farm id"}, "read", None),
    ("hive_wallet", "One wallet.", {"farm_id": "farm id", "wallet_id": "wallet id"}, "read", None),
    ("hive_oc_profiles", "Overclock profiles in a farm.", {"farm_id": "farm id"}, "read", None),
    ("hive_oc_profile", "One OC profile.", {"farm_id": "farm id", "oc_id": "oc profile id"}, "read", None),
    ("hive_tags", "Tags in a farm.", {"farm_id": "farm id"}, "read", None),
    ("hive_schedules", "Schedules in a farm.", {"farm_id": "farm id"}, "read", None),
    ("hive_schedule", "One schedule.", {"farm_id": "farm id", "schedule_id": "schedule id"}, "read", None),
    ("hive_summary", "Fleet summary composed from farms+workers (shaped).", {"farm_id": "optional farm filter"}, "read", None),
    ("hive_worker_exec", "Run a shell command on an online worker via Hive exec.", {"farm_id": "farm id", "worker_id": "worker id", "cmd": "shell command"}, "write", None),
    ("hive_worker_command", "Send a worker command (reboot/shutdown/miner/upgrade/...). shutdown needs confirm.", {"farm_id": "farm id", "worker_id": "worker id", "command": "command name"}, "write", None),
    ("hive_fs_update", "PATCH a flight sheet's items (account-level route). Destructive.", {"fs_id": "flight sheet id", "items_json": "items as a JSON string"}, "write", None),
    ("hive_fs_apply", "Apply a flight sheet to a worker.", {"farm_id": "farm id", "worker_id": "worker id", "fs_id": "flight sheet id"}, "write", None),
    ("hive_fs_create", "Create a flight sheet (spec write).", {"farm_id": "farm id"}, "write", "payload_json"),
    ("hive_fs_delete", "Delete a flight sheet (spec write). Destructive.", {"farm_id": "farm id", "fs_id": "flight sheet id"}, "write", None),
    ("hive_wallet_create", "Create a wallet (spec write).", {"farm_id": "farm id"}, "write", "payload_json"),
    ("hive_wallet_update", "Update a wallet (spec write).", {"farm_id": "farm id", "wallet_id": "wallet id"}, "write", "payload_json"),
    ("hive_wallet_delete", "Delete a wallet (spec write). Destructive.", {"farm_id": "farm id", "wallet_id": "wallet id"}, "write", None),
    ("hive_oc_create", "Create an OC profile (spec write).", {"farm_id": "farm id"}, "write", "payload_json"),
    ("hive_oc_update", "Update an OC profile (spec write).", {"farm_id": "farm id", "oc_id": "oc profile id"}, "write", "payload_json"),
    ("hive_oc_delete", "Delete an OC profile (spec write). Destructive.", {"farm_id": "farm id", "oc_id": "oc profile id"}, "write", None),
    ("hive_oc_apply", "Apply an OC profile to a worker.", {"farm_id": "farm id", "worker_id": "worker id", "oc_id": "oc profile id"}, "write", None),
    ("hive_tag_create", "Create a tag (spec write).", {"farm_id": "farm id"}, "write", "payload_json"),
    ("hive_tag_update", "Update a tag (spec write).", {"farm_id": "farm id", "tag_id": "tag id"}, "write", "payload_json"),
    ("hive_tag_delete", "Delete a tag (spec write). Destructive.", {"farm_id": "farm id", "tag_id": "tag id"}, "write", None),
    ("hive_schedule_create", "Create a schedule (spec write).", {"farm_id": "farm id"}, "write", "payload_json"),
    ("hive_schedule_update", "Update a schedule (spec write).", {"farm_id": "farm id", "schedule_id": "schedule id"}, "write", "payload_json"),
    ("hive_schedule_delete", "Delete a schedule (spec write). Destructive.", {"farm_id": "farm id", "schedule_id": "schedule id"}, "write", None),
    ("hive_ssh_key_status", "SSH key inventory/status per rig (fingerprint + TCP reachability).", {"rig": "rig name (optional)"}, "read", None),
    ("hive_ssh_exec", "SSH exec on a rig (direct, jump host, or Hive exec fallback).", {"rig": "rig name", "cmd": "shell command"}, "write", None),
    ("hive_ssh_add_key", "Add an SSH key to a rig's authorized_keys via Hive exec. Destructive.", {"rig": "rig name", "key_name": "key name"}, "write", None),
]
DESTRUCTIVE = {"hive_fs_update", "hive_fs_delete", "hive_wallet_delete", "hive_oc_delete",
               "hive_tag_delete", "hive_schedule_delete", "hive_ssh_add_key"}

# Required keys per tool (explicit, not guessed from description text).
_REQUIRED = {
    "hive_farm": ["farm_id"],
    "hive_farm_stats": ["farm_id"],
    "hive_workers": ["farm_id"],
    "hive_worker": ["farm_id", "worker_id"],
    "hive_worker_stats": ["farm_id", "worker_id"],
    "hive_worker_messages": ["farm_id"],
    "hive_flight_sheets": ["farm_id"],
    "hive_flight_sheet": ["farm_id", "fs_id"],
    "hive_wallets": ["farm_id"],
    "hive_wallet": ["farm_id", "wallet_id"],
    "hive_oc_profiles": ["farm_id"],
    "hive_oc_profile": ["farm_id", "oc_id"],
    "hive_tags": ["farm_id"],
    "hive_schedules": ["farm_id"],
    "hive_schedule": ["farm_id", "schedule_id"],
    "hive_worker_exec": ["farm_id", "worker_id", "cmd"],
    "hive_worker_command": ["farm_id", "worker_id", "command"],
    "hive_fs_update": ["fs_id", "items_json"],
    "hive_fs_apply": ["farm_id", "worker_id", "fs_id"],
    "hive_fs_create": ["farm_id"],
    "hive_fs_delete": ["farm_id", "fs_id"],
    "hive_wallet_create": ["farm_id"],
    "hive_wallet_update": ["farm_id", "wallet_id"],
    "hive_wallet_delete": ["farm_id", "wallet_id"],
    "hive_oc_create": ["farm_id"],
    "hive_oc_update": ["farm_id", "oc_id"],
    "hive_oc_delete": ["farm_id", "oc_id"],
    "hive_oc_apply": ["farm_id", "worker_id", "oc_id"],
    "hive_tag_create": ["farm_id"],
    "hive_tag_update": ["farm_id", "tag_id"],
    "hive_tag_delete": ["farm_id", "tag_id"],
    "hive_schedule_create": ["farm_id"],
    "hive_schedule_update": ["farm_id", "schedule_id"],
    "hive_schedule_delete": ["farm_id", "schedule_id"],
    "hive_ssh_exec": ["rig", "cmd"],
    "hive_ssh_add_key": ["rig", "key_name"],
}
_REQUIRE_PAYLOAD = {"hive_fs_create", "hive_wallet_create", "hive_wallet_update",
                    "hive_oc_create", "hive_oc_update", "hive_tag_create",
                    "hive_tag_update", "hive_schedule_create", "hive_schedule_update"}


def tool_defs():
    out = []
    for name, desc, args, kind, payload_arg in _TOOLS:
        props = {a: dict(_S, description=d) for a, d in args.items()}
        if payload_arg:
            props[payload_arg] = dict(_J)
        if name == "hive_worker_command":
            props["data_json"] = dict(_J)
        if kind == "write":
            props["dry_run"] = {"type": "boolean", "description": "default true; false sends the request"}
            props["confirm"] = {"type": "boolean", "description": "required true for destructive ops"}
        required = list(_REQUIRED.get(name, ()))
        if payload_arg and name in _REQUIRE_PAYLOAD:
            required.append(payload_arg)
        out.append({"name": name, "description": desc,
                    "inputSchema": {"type": "object", "properties": props, "required": required}})
    return out


def _client():
    return HiveClient(load_config())


def _payload(args):
    raw = args.get("payload_json")
    return json.loads(raw) if raw else {}


def call_tool(name, args, client=None):
    args = args or {}
    client = client or _client()
    if "dry_run" in args:
        if type(args["dry_run"]) is not bool:
            raise HiveError("dry_run must be a boolean")
        dry = args["dry_run"]
    else:
        dry = True
    confirm = args.get("confirm") is True
    if name in DESTRUCTIVE and not dry and confirm is not True:
        raise HiveError("%s is destructive: needs confirm=true (or dry_run)" % name)
    f, w = args.get("farm_id"), args.get("worker_id")
    table = {
        "hive_account": lambda: client.account(),
        "hive_farms": lambda: client.farms(),
        "hive_farm": lambda: client.farm(f),
        "hive_farm_stats": lambda: client.farm_stats(f),
        "hive_workers": lambda: client.workers(f),
        "hive_worker": lambda: client.worker(f, w),
        "hive_worker_stats": lambda: client.worker_stats(f, w),
        "hive_worker_messages": lambda: client.worker_messages(f, args.get("worker_id") or None),
        "hive_flight_sheets": lambda: client.flight_sheets(f),
        "hive_flight_sheet": lambda: client.flight_sheet(f, args["fs_id"]),
        "hive_wallets": lambda: client.wallets(f),
        "hive_wallet": lambda: client.wallet(f, args["wallet_id"]),
        "hive_oc_profiles": lambda: client.oc_profiles(f),
        "hive_oc_profile": lambda: client.oc_profile(f, args["oc_id"]),
        "hive_tags": lambda: client.tags(f),
        "hive_schedules": lambda: client.schedules(f),
        "hive_schedule": lambda: client.schedule(f, args["schedule_id"]),
        "hive_summary": lambda: client.summary(farm_id=args.get("farm_id") or None),
        "hive_worker_exec": lambda: client.worker_exec(f, w, args.get("cmd", ""), dry_run=dry),
        "hive_worker_command": lambda: _worker_command(client, args, dry),
        "hive_fs_update": lambda: client.fs_update(args["fs_id"], json.loads(args.get("items_json", "[]")), dry_run=dry),
        "hive_fs_apply": lambda: client.fs_apply(f, w, args["fs_id"], dry_run=dry),
        "hive_fs_create": lambda: client.fs_create(f, _payload(args), dry_run=dry, confirm=confirm),
        "hive_fs_delete": lambda: client.fs_delete(f, args["fs_id"], dry_run=dry, confirm=confirm),
        "hive_wallet_create": lambda: client.wallet_create(f, _payload(args), dry_run=dry, confirm=confirm),
        "hive_wallet_update": lambda: client.wallet_update(f, args["wallet_id"], _payload(args), dry_run=dry, confirm=confirm),
        "hive_wallet_delete": lambda: client.wallet_delete(f, args["wallet_id"], dry_run=dry, confirm=confirm),
        "hive_oc_create": lambda: client.oc_create(f, _payload(args), dry_run=dry, confirm=confirm),
        "hive_oc_update": lambda: client.oc_update(f, args["oc_id"], _payload(args), dry_run=dry, confirm=confirm),
        "hive_oc_delete": lambda: client.oc_delete(f, args["oc_id"], dry_run=dry, confirm=confirm),
        "hive_oc_apply": lambda: client.oc_apply(f, w, args["oc_id"], dry_run=dry),
        "hive_tag_create": lambda: client.tag_create(f, _payload(args), dry_run=dry, confirm=confirm),
        "hive_tag_update": lambda: client.tag_update(f, args["tag_id"], _payload(args), dry_run=dry, confirm=confirm),
        "hive_tag_delete": lambda: client.tag_delete(f, args["tag_id"], dry_run=dry, confirm=confirm),
        "hive_schedule_create": lambda: client.schedule_create(f, _payload(args), dry_run=dry, confirm=confirm),
        "hive_schedule_update": lambda: client.schedule_update(f, args["schedule_id"], _payload(args), dry_run=dry, confirm=confirm),
        "hive_schedule_delete": lambda: client.schedule_delete(f, args["schedule_id"], dry_run=dry, confirm=confirm),
    }
    if name in ("hive_ssh_key_status", "hive_ssh_exec", "hive_ssh_add_key"):
        from . import ssh_layer
        rigs = ssh_layer.load_rigs()
        if name == "hive_ssh_key_status":
            return ssh_layer.key_status(client.config, rigs, rig_name=args.get("rig") or None)
        if name == "hive_ssh_exec":
            return ssh_layer.ssh_exec(client.config, rigs, args["rig"], args.get("cmd", ""),
                                      dry_run=dry, client=client)
        return ssh_layer.add_key(client.config, rigs, args["rig"], args["key_name"], client,
                                  dry_run=dry, confirm=confirm)
    if name not in table:
        raise HiveError("unknown tool %s" % name)
    return table[name]()


def _worker_command(client, args, dry):
    if args.get("command") == "shutdown" and not dry and args.get("confirm") is not True:
        raise HiveError("shutdown needs confirm=true (or dry_run)")
    data = None
    if args.get("data_json"):
        try:
            data = json.loads(args["data_json"])
        except (ValueError, TypeError):
            raise HiveError("data_json must be a JSON object")
        if not isinstance(data, dict):
            raise HiveError("data_json must be a JSON object")
    return client.worker_command(args["farm_id"], args["worker_id"], args.get("command", ""), data, dry_run=dry)


def _result_text(text, is_error=False):
    return {"content": [{"type": "text", "text": text}], "isError": is_error}


def _error_resp(mid, code, message):
    return {"jsonrpc": "2.0", "id": mid, "error": {"code": code, "message": message}}


def handle(msg, client=None):
    if not isinstance(msg, dict):
        return _error_resp(None, -32600, "invalid request")
    method, mid = msg.get("method", ""), msg.get("id")
    params = msg.get("params") if isinstance(msg.get("params"), dict) else {}
    if isinstance(method, str) and method.startswith("notifications/"):
        return None
    if method == "initialize":
        requested = params.get("protocolVersion")
        version = requested if requested in (PROTOCOL,) else PROTOCOL
        return {"jsonrpc": "2.0", "id": mid, "result": {
            "protocolVersion": version,
            "capabilities": {"tools": {}}, "serverInfo": {"name": "hiveos", "version": VERSION}}}
    if method == "ping":
        return {"jsonrpc": "2.0", "id": mid, "result": {}}
    if method == "tools/list":
        return {"jsonrpc": "2.0", "id": mid, "result": {"tools": tool_defs()}}
    if method == "tools/call":
        try:
            data = call_tool(params.get("name", ""), params.get("arguments") or {}, client=client)
            return {"jsonrpc": "2.0", "id": mid, "result": _result_text(json.dumps(data))}
        except Exception as exc:
            return {"jsonrpc": "2.0", "id": mid, "result": _result_text(str(exc), True)}
    if mid is None:
        return None
    return _error_resp(mid, -32601, "method not found: %s" % method)


def handle_line(line, client=None):
    line = (line or "").strip()
    if not line:
        return None
    try:
        msg = json.loads(line)
    except ValueError as exc:
        return _error_resp(None, -32700, "parse error: %s" % exc)
    try:
        return handle(msg, client=client)
    except Exception as exc:
        return _error_resp(msg.get("id") if isinstance(msg, dict) else None, -32603, str(exc))


def main():
    client = _client()
    for line in sys.stdin:
        resp = handle_line(line, client=client)
        if resp is not None:
            sys.stdout.write(json.dumps(resp) + "\n"); sys.stdout.flush()
    return 0


if __name__ == "__main__":
    sys.exit(main())
