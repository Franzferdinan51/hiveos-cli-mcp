"""`hive` CLI — full phase-2 tree over HiveClient (DESIGN.md §3).

JSON out by default. Mutations accept --dry-run; destructive ones also
require --confirm. Payloads come from --file (JSON) or --data JSON string.
`hive oc apply FARM OC_ID --worker WORKER` applies a profile via command.
"""
import argparse
import json
import sys

from .client import HiveClient
from .config import load_config
from .errors import HiveError


def _crud(sub, name, actions, extra_id=None):
    sp = sub.add_parser(name)
    sp.add_argument("action", choices=actions)
    sp.add_argument("farm")
    if extra_id:
        sp.add_argument(extra_id, nargs="?")
    sp.add_argument("--file", dest="file")
    sp.add_argument("--data", dest="data")
    sp.add_argument("--worker", dest="worker")
    return sp


def build_parser():
    p = argparse.ArgumentParser(prog="hive", description="Hive OS CLI (API v2)")
    p.add_argument("--config", default=None)
    p.add_argument("--dry-run", action="store_true", help="print the request, send nothing (writes)")
    p.add_argument("--confirm", action="store_true", help="required for destructive writes")
    sub = p.add_subparsers(dest="group")
    sub.add_parser("doctor")
    acct = sub.add_parser("account"); acct.add_argument("action", choices=["show"])
    farms = sub.add_parser("farms"); farms.add_argument("action", choices=["list", "get", "stats"]); farms.add_argument("farm", nargs="?")
    wk = sub.add_parser("workers")
    wk.add_argument("action", choices=["list", "get", "stats", "messages", "command", "exec", "reboot", "shutdown",
                                       "miner-start", "miner-stop", "miner-restart", "upgrade"])
    wk.add_argument("farm"); wk.add_argument("worker", nargs="?"); wk.add_argument("cmd", nargs="?")
    wk.add_argument("--data", dest="data")
    fs = sub.add_parser("fs"); fs.add_argument("action", choices=["list", "get", "create", "update", "delete", "apply"])
    fs.add_argument("farm", nargs="?"); fs.add_argument("fs_id", nargs="?"); fs.add_argument("worker", nargs="?")
    fs.add_argument("--file", dest="file"); fs.add_argument("--data", dest="data")
    _crud(sub, "wallets", ["list", "get", "create", "update", "delete"], "wallet_id")
    _crud(sub, "oc", ["list", "get", "create", "update", "delete", "apply"], "oc_id")
    _crud(sub, "tags", ["list", "create", "update", "delete"], "tag_id")
    _crud(sub, "schedules", ["list", "get", "create", "update", "delete"], "schedule_id")
    summ = sub.add_parser("summary"); summ.add_argument("--farm", dest="farm", nargs="?")
    return p


def _payload(args):
    if getattr(args, "file", None):
        with open(args.file, encoding="utf-8") as fh:
            return json.load(fh)
    if getattr(args, "data", None):
        return json.loads(args.data)
    return {}


def _guard(args, destructive=False):
    if destructive and not args.confirm and not args.dry_run:
        raise HiveError("destructive operation needs --confirm (or --dry-run to preview)")


def dispatch(client, args):
    g, a, dry = args.group, getattr(args, "action", None), args.dry_run
    if g == "doctor":
        return {"config": client.config.describe(), "token_check": "skipped (use `hive account show` for a live read)"}
    if g == "account":
        return client.account()
    if g == "farms":
        return {"list": client.farms, "stats": lambda: client.farm_stats(args.farm),
                "get": lambda: client.farm(args.farm)}[a]()
    if g == "workers":
        if a == "list": return client.workers(args.farm)
        if a == "get": return client.worker(args.farm, args.worker)
        if a == "stats": return client.worker_stats(args.farm, args.worker)
        if a == "messages": return client.worker_messages(args.farm)
        if a == "exec": return client.worker_exec(args.farm, args.worker, args.cmd or "", dry_run=dry)
        if a == "command":
            _guard(args, destructive=(args.cmd == "shutdown"))
            data = json.loads(args.data) if args.data else None
            return client.worker_command(args.farm, args.worker, args.cmd or "", data, dry_run=dry)
        if a in ("reboot", "shutdown"):
            _guard(args, destructive=(a == "shutdown"))
            return client.worker_command(args.farm, args.worker, a, dry_run=dry)
        if a.startswith("miner-"):
            return client.worker_miner(args.farm, args.worker, a.split("-", 1)[1], dry_run=dry)
        if a == "upgrade": return client.worker_upgrade(args.farm, args.worker, dry_run=dry)
    if g == "fs":
        if a == "list": return client.flight_sheets(args.farm)
        if a == "get": return client.flight_sheet(args.farm, args.fs_id)
        if a == "create": return client.fs_create(args.farm, _payload(args), dry_run=dry)
        if a == "update":
            _guard(args, destructive=True)
            items = _payload(args)
            return client.fs_update(args.fs_id or args.farm, items.get("items", items) if isinstance(items, dict) else items, dry_run=dry)
        if a == "delete":
            _guard(args, destructive=True); return client.fs_delete(args.farm, args.fs_id, dry_run=dry)
        if a == "apply": return client.fs_apply(args.farm, args.worker, args.fs_id, dry_run=dry)
    if g in ("wallets", "oc", "tags", "schedules"):
        return _dispatch_crud(client, args)
    if g == "summary":
        return client.summary()
    raise HiveError("usage: hive <doctor|account|farms|workers|fs|wallets|oc|tags|schedules|summary> ...")


def _dispatch_crud(client, args):
    g, a, dry, farm = args.group, args.action, args.dry_run, args.farm
    ident = getattr(args, {"wallets": "wallet_id", "oc": "oc_id", "tags": "tag_id", "schedules": "schedule_id"}[g], None)
    if g == "oc" and a == "apply":
        if not args.worker:
            raise HiveError("oc apply needs --worker WORKER_ID")
        return client.oc_apply(farm, args.worker, ident, dry_run=dry)
    table = {
        "wallets": {"list": lambda: client.wallets(farm), "get": lambda: client.wallet(farm, ident),
                    "create": lambda: client.wallet_create(farm, _payload(args), dry_run=dry),
                    "update": lambda: client.wallet_update(farm, ident, _payload(args), dry_run=dry),
                    "delete": lambda: client.wallet_delete(farm, ident, dry_run=dry)},
        "oc": {"list": lambda: client.oc_profiles(farm), "get": lambda: client.oc_profile(farm, ident),
               "create": lambda: client.oc_create(farm, _payload(args), dry_run=dry),
               "update": lambda: client.oc_update(farm, ident, _payload(args), dry_run=dry),
               "delete": lambda: client.oc_delete(farm, ident, dry_run=dry)},
        "tags": {"list": lambda: client.tags(farm),
                 "create": lambda: client.tag_create(farm, _payload(args), dry_run=dry),
                 "update": lambda: client.tag_update(farm, ident, _payload(args), dry_run=dry),
                 "delete": lambda: client.tag_delete(farm, ident, dry_run=dry)},
        "schedules": {"list": lambda: client.schedules(farm), "get": lambda: client.schedule(farm, ident),
                      "create": lambda: client.schedule_create(farm, _payload(args), dry_run=dry),
                      "update": lambda: client.schedule_update(farm, ident, _payload(args), dry_run=dry),
                      "delete": lambda: client.schedule_delete(farm, ident, dry_run=dry)},
    }
    if a == "delete":
        _guard(args, destructive=True)
    if a not in table[g]:
        raise HiveError("unsupported action %s for %s" % (a, g))
    return table[g][a]()


def main(argv=None):
    args = build_parser().parse_args(argv)
    if not args.group:
        build_parser().print_help(); return 2
    try:
        out = dispatch(HiveClient(load_config(args.config)), args)
    except HiveError as exc:
        print(str(exc), file=sys.stderr); return exc.exit_code
    print(json.dumps(out, indent=2)); return 0


if __name__ == "__main__":
    sys.exit(main())
