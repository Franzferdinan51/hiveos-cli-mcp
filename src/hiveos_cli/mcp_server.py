#!/usr/bin/env python3
"""`hive-mcp` — stdio MCP server (newline-delimited JSON-RPC 2.0).

Mirrors the hiveswitch-mcp.py pattern: stdlib only, protocol 2024-11-05,
tool errors are isError results, never a crash. Read tools are open; write
tools default dry_run=true and destructive ones also need confirm=true.
Full tool catalogue: DESIGN.md §4 (unbuilt writes return a curated
not_implemented_phase error but are discoverable in tools/list).
"""
import json
import sys

from .client import HiveClient
from .config import load_config
from .errors import HiveError, NotImplementedPhase

PROTOCOL = "2024-11-05"
VERSION = "0.1.0"

_S = {"type": "string"}
_TOOLS = [
    ("hive_account", "Current Hive account (token owner).", {}, "read"),
    ("hive_farms", "List farms with money/billing state.", {}, "read"),
    ("hive_farm", "One farm.", {"farm_id": "farm id"}, "read"),
    ("hive_farm_stats", "Aggregate stats for a farm.", {"farm_id": "farm id"}, "read"),
    ("hive_workers", "Workers in a farm.", {"farm_id": "farm id"}, "read"),
    ("hive_worker", "One worker in full.", {"farm_id": "farm id", "worker_id": "worker id"}, "read"),
    ("hive_worker_messages", "Worker messages for a farm (exec results land here).", {"farm_id": "farm id"}, "read"),
    ("hive_flight_sheets", "Flight sheets visible from a farm.", {"farm_id": "farm id"}, "read"),
    ("hive_flight_sheet", "One flight sheet.", {"farm_id": "farm id", "fs_id": "flight sheet id"}, "read"),
    ("hive_summary", "Fleet summary composed from farms+workers.", {}, "read"),
    ("hive_worker_exec", "Run a shell command on an online worker via Hive exec. dry_run defaults true.",
     {"farm_id": "farm id", "worker_id": "worker id", "cmd": "shell command"}, "write"),
    ("hive_worker_command", "Send a worker command (reboot/shutdown/miner/...). dry_run defaults true; shutdown needs confirm.",
     {"farm_id": "farm id", "worker_id": "worker id", "command": "command name"}, "write"),
    ("hive_fs_update", "PATCH a flight sheet's items (account-level route). Destructive: dry_run defaults true, confirm required.",
     {"fs_id": "flight sheet id", "items_json": "items as a JSON string"}, "write"),
    ("hive_ssh_key_status", "SSH key inventory/status per rig (phase 3).", {}, "planned"),
]


def tool_defs():
    out = []
    for name, desc, args, _kind in _TOOLS:
        props = {a: dict(_S, description=d) for a, d in args.items()}
        if _kind == "write":
            props["dry_run"] = {"type": "boolean", "description": "default true; false sends the request"}
            props["confirm"] = {"type": "boolean", "description": "required true for destructive ops"}
        required = [a for a, d in args.items() if "id" in d or "command" in d or "shell" in d]
        out.append({"name": name, "description": desc,
                    "inputSchema": {"type": "object", "properties": props, "required": required}})
    return out


def _client():
    return HiveClient(load_config())


def call_tool(name, args, client=None):
    args = args or {}
    client = client or _client()
    dry = args.get("dry_run", True)
    if name == "hive_account":
        return client.account()
    if name == "hive_farms":
        return client.farms()
    if name == "hive_farm":
        return client.farm(args["farm_id"])
    if name == "hive_farm_stats":
        return client.farm_stats(args["farm_id"])
    if name == "hive_workers":
        return client.workers(args["farm_id"])
    if name == "hive_worker":
        return client.worker(args["farm_id"], args["worker_id"])
    if name == "hive_worker_messages":
        return client.worker_messages(args["farm_id"])
    if name == "hive_flight_sheets":
        return client.flight_sheets(args["farm_id"])
    if name == "hive_flight_sheet":
        return client.flight_sheet(args["farm_id"], args["fs_id"])
    if name == "hive_summary":
        return client.summary()
    if name == "hive_worker_exec":
        return client.worker_exec(args["farm_id"], args["worker_id"], args.get("cmd", ""), dry_run=dry)
    if name == "hive_worker_command":
        if args.get("command") == "shutdown" and not dry and not args.get("confirm"):
            raise HiveError("shutdown needs confirm=true (or dry_run)")
        return client.worker_command(args["farm_id"], args["worker_id"], args.get("command", ""), dry_run=dry)
    if name == "hive_fs_update":
        if not dry and not args.get("confirm"):
            raise HiveError("fs update needs confirm=true (or dry_run)")
        return client.fs_update(args["fs_id"], json.loads(args.get("items_json", "[]")), dry_run=dry)
    if name == "hive_ssh_key_status":
        raise NotImplementedPhase("ssh layer is designed (DESIGN.md §6) and built in phase 3")
    raise HiveError("unknown tool %s" % name)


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
        return {"jsonrpc": "2.0", "id": mid, "result": {
            "protocolVersion": params.get("protocolVersion") or PROTOCOL,
            "capabilities": {"tools": {}}, "serverInfo": {"name": "hiveos", "version": VERSION}}}
    if method == "ping":
        return {"jsonrpc": "2.0", "id": mid, "result": {}}
    if method == "tools/list":
        return {"jsonrpc": "2.0", "id": mid, "result": {"tools": tool_defs()}}
    if method == "tools/call":
        try:
            data = call_tool(params.get("name", ""), params.get("arguments") or {}, client=client)
            return {"jsonrpc": "2.0", "id": mid, "result": _result_text(json.dumps(data))}
        except Exception as exc:  # tool error, never a crash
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
            sys.stdout.write(json.dumps(resp) + "\n")
            sys.stdout.flush()
    return 0


if __name__ == "__main__":
    sys.exit(main())
