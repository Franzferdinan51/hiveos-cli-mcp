"""`hive` CLI — argparse skeleton over HiveClient. JSON out by default.

Mutating commands accept --dry-run and, where destructive, require
--confirm (enforced in _guard_write). Full tree: DESIGN.md §3.
"""
import argparse
import json
import sys

from .client import HiveClient
from .config import load_config
from .errors import HiveError


def build_parser():
    p = argparse.ArgumentParser(prog="hive", description="Hive OS CLI (API v2)")
    p.add_argument("--config", default=None)
    p.add_argument("--dry-run", action="store_true", help="print the request, send nothing (writes)")
    p.add_argument("--confirm", action="store_true", help="required for destructive writes")
    sub = p.add_subparsers(dest="group")

    sub.add_parser("doctor")
    acct = sub.add_parser("account"); acct.add_argument("action", choices=["show"])
    farms = sub.add_parser("farms"); farms.add_argument("action", choices=["list", "get", "stats"])
    farms.add_argument("farm", nargs="?")
    wk = sub.add_parser("workers")
    wk.add_argument("action", choices=["list", "get", "messages", "exec", "reboot", "shutdown", "miner-restart"])
    wk.add_argument("farm"); wk.add_argument("worker", nargs="?"); wk.add_argument("cmd", nargs="?")
    fs = sub.add_parser("fs"); fs.add_argument("action", choices=["list", "get", "update"])
    fs.add_argument("farm"); fs.add_argument("fs_id", nargs="?"); fs.add_argument("--file", dest="file")
    sub.add_parser("summary")
    return p


def _guard_write(args, destructive=False):
    if destructive and not args.confirm and not args.dry_run:
        raise HiveError("destructive operation needs --confirm (or --dry-run to preview)")


def dispatch(client, args):
    g = args.group
    if g == "doctor":
        return {"config": client.config.describe(),
                "token_check": "skipped (use `hive account show` for a live read)"}
    if g == "account":
        return client.account()
    if g == "farms":
        if args.action == "list":
            return client.farms()
        if args.action == "stats":
            return client.farm_stats(args.farm)
        return client.farm(args.farm)
    if g == "workers":
        if args.action == "list":
            return client.workers(args.farm)
        if args.action == "get":
            return client.worker(args.farm, args.worker)
        if args.action == "messages":
            return client.worker_messages(args.farm)
        if args.action == "exec":
            return client.worker_exec(args.farm, args.worker, args.cmd or "", dry_run=args.dry_run)
        if args.action in ("reboot", "shutdown"):
            _guard_write(args, destructive=(args.action == "shutdown"))
            cmd = "reboot" if args.action == "reboot" else "shutdown"
            return client.worker_command(args.farm, args.worker, cmd, dry_run=args.dry_run)
        if args.action == "miner-restart":
            return client.worker_command(args.farm, args.worker, "miner",
                                         {"action": "restart"}, dry_run=args.dry_run)
    if g == "fs":
        if args.action == "list":
            return client.flight_sheets(args.farm)
        if args.action == "get":
            return client.flight_sheet(args.farm, args.fs_id)
        if args.action == "update":
            _guard_write(args, destructive=True)
            with open(args.file, encoding="utf-8") as fh:
                items = json.load(fh)
            return client.fs_update(args.fs_id, items, dry_run=args.dry_run)
    if g == "summary":
        return client.summary()
    raise HiveError("usage: hive <doctor|account|farms|workers|fs|summary> ...")


def main(argv=None):
    args = build_parser().parse_args(argv)
    if not args.group:
        build_parser().print_help()
        return 2
    try:
        client = HiveClient(load_config(args.config))
        out = dispatch(client, args)
    except HiveError as exc:
        print(str(exc), file=sys.stderr)
        return exc.exit_code
    print(json.dumps(out, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
