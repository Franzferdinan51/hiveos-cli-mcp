import json, os, sys, unittest
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))
sys.path.insert(0, os.path.dirname(__file__))
from fake import FakeTransport, make_client
from hiveos_cli import cli, mcp_server
from hiveos_cli.config import Config
from hiveos_cli.errors import HiveError
from hiveos_cli.shaping import shape_flight_sheet, shape_worker


def unlocked_client(t=None):
    from hiveos_cli.client import HiveClient
    cfg = Config(api_token="fixture-token", token_source="env", allow_unverified_writes=True)
    return HiveClient(cfg, transport=t or FakeTransport(), audit_path="/tmp/hiveos-cli-test-audit.log")


class FamilyReads(unittest.TestCase):
    def setUp(self): self.c = make_client()
    def test_all_read_families(self):
        self.assertEqual(self.c.wallets(10)["data"][0]["name"], "wal-a")
        self.assertEqual(self.c.wallet(10, 7)["data"]["id"], 7)
        self.assertEqual(self.c.oc_profiles(10)["data"][0]["name"], "oc-a")
        self.assertEqual(self.c.oc_profile(10, 8)["data"]["id"], 8)
        self.assertEqual(self.c.tags(10)["data"][0]["name"], "tag-a")
        self.assertEqual(self.c.schedules(10)["data"][0]["name"], "sched-a")
        self.assertEqual(self.c.schedule(10, 4)["data"]["id"], 4)
        self.assertEqual(self.c.worker_messages(10)["data"][0]["type"], "info")
        self.assertEqual(self.c.worker(10, 100)["data"]["name"], "rig-1")

    def test_shaping_worker_merges_gpu_and_drops_secret(self):
        w = make_client().worker(10, 100)["data"]
        s = shape_worker(w)
        self.assertEqual(s["gpus"][0]["model"], "RTX 3080")
        self.assertEqual(s["max_temp"], 65)
        self.assertEqual(s["total_power_w"], 220)
        self.assertEqual(s["total_hashrate_raw_hs"], 1000)
        self.assertEqual(s["miner_version"], "3.9.6")
        self.assertNotIn("should-be-dropped", json.dumps(s))

    def test_shaping_fs_surfaces_install_url_pin(self):
        fs = make_client().flight_sheet(10, 55)["data"]
        item = shape_flight_sheet(fs)["items"][0]
        self.assertIn("3.9.6", item["install_url"])

    def test_worker_stats_shaped(self):
        out = make_client().worker_stats(10, 100)
        self.assertTrue(out["data"]["online"])


class SpecWriteGuard(unittest.TestCase):
    def test_spec_write_refused_when_locked(self):
        t = FakeTransport(); c = make_client(t)  # allow_unverified_writes=False
        with self.assertRaises(HiveError):
            c.wallet_create(10, {"name": "x"})
        self.assertEqual(t.calls, [])

    def test_spec_write_dry_run_always_ok(self):
        t = FakeTransport(); c = make_client(t)
        out = c.wallet_create(10, {"name": "x"}, dry_run=True)
        self.assertTrue(out["dry_run"]); self.assertEqual(t.calls, [])

    def test_spec_crud_when_unlocked(self):
        c = unlocked_client()
        self.assertEqual(c.wallet_create(10, {}, confirm=True)["data"]["id"], 7)
        self.assertEqual(c.wallet_update(10, 7, {}, confirm=True)["data"]["id"], 7)
        self.assertEqual(c.wallet_delete(10, 7, confirm=True), {})
        self.assertEqual(c.oc_create(10, {}, confirm=True)["data"]["id"], 8)
        self.assertEqual(c.oc_update(10, 8, {}, confirm=True)["data"]["id"], 8)
        self.assertEqual(c.oc_delete(10, 8, confirm=True), {})
        self.assertEqual(c.tag_create(10, {}, confirm=True)["data"]["id"], 3)
        self.assertEqual(c.tag_update(10, 3, {}, confirm=True)["data"]["id"], 3)
        self.assertEqual(c.tag_delete(10, 3, confirm=True), {})
        self.assertEqual(c.schedule_create(10, {}, confirm=True)["data"]["id"], 4)
        self.assertEqual(c.schedule_update(10, 4, {}, confirm=True)["data"]["id"], 4)
        self.assertEqual(c.schedule_delete(10, 4, confirm=True), {})
        self.assertEqual(c.fs_create(10, {}, confirm=True)["data"]["id"], 56)
        self.assertEqual(c.fs_delete(10, 55, confirm=True), {})

    def test_miner_actions_and_upgrade(self):
        t = FakeTransport(); c = make_client(t)
        c.worker_miner(10, 100, "restart"); c.worker_upgrade(10, 100)
        self.assertEqual(t.calls[0]["body"], {"command": "miner", "data": {"action": "restart"}})
        self.assertEqual(t.calls[1]["body"], {"command": "upgrade"})
        with self.assertRaises(HiveError):
            c.worker_miner(10, 100, "bogus")


class CliPhase2(unittest.TestCase):
    def run_cli(self, argv, client=None):
        args = cli.build_parser().parse_args(argv)
        return cli.dispatch(client or make_client(), args)

    def test_help_every_subcommand(self):
        parser = cli.build_parser()
        for group in ("account", "farms", "workers", "fs", "wallets", "oc", "tags", "schedules", "summary", "doctor"):
            with self.assertRaises(SystemExit) as cm:
                parser.parse_args([group, "--help"])
            self.assertEqual(cm.exception.code, 0)

    def test_cli_crud_dispatch(self):
        self.assertEqual(self.run_cli(["wallets", "list", "10"])["data"][0]["name"], "wal-a")
        self.assertEqual(self.run_cli(["oc", "list", "10"])["data"][0]["name"], "oc-a")
        self.assertEqual(self.run_cli(["tags", "list", "10"])["data"][0]["name"], "tag-a")
        self.assertEqual(self.run_cli(["schedules", "get", "10", "4"])["data"]["id"], 4)
        out = self.run_cli(["--dry-run", "workers", "miner-restart", "10", "100"])
        self.assertTrue(out["dry_run"])
        out = self.run_cli(["--dry-run", "fs", "apply", "10", "55", "100"])
        self.assertTrue(out["dry_run"])

    def test_cli_delete_needs_confirm(self):
        with self.assertRaises(HiveError):
            self.run_cli(["wallets", "delete", "10", "7"], client=unlocked_client())


class McpPhase2(unittest.TestCase):
    def setUp(self): self.client = unlocked_client()
    def rpc(self, obj): return mcp_server.handle_line(json.dumps(obj), client=self.client)
    def call(self, name, arguments):
        return self.rpc({"jsonrpc": "2.0", "id": 1, "method": "tools/call",
                         "params": {"name": name, "arguments": arguments}})

    def test_tools_list_full_surface(self):
        r = self.rpc({"jsonrpc": "2.0", "id": 2, "method": "tools/list"})
        names = [t["name"] for t in r["result"]["tools"]]
        for expected in ("hive_wallets", "hive_oc_profiles", "hive_tags", "hive_schedules",
                         "hive_wallet_create", "hive_schedule_delete", "hive_fs_apply", "hive_worker_stats"):
            self.assertIn(expected, names)

    def test_mcp_read_tools(self):
        for name, args in (("hive_wallets", {"farm_id": "10"}), ("hive_oc_profiles", {"farm_id": "10"}),
                           ("hive_tags", {"farm_id": "10"}), ("hive_schedules", {"farm_id": "10"}),
                           ("hive_worker_stats", {"farm_id": "10", "worker_id": "100"})):
            r = self.call(name, args)
            self.assertFalse(r["result"]["isError"], name)

    def test_mcp_write_defaults_dry_run_and_destructive_confirm(self):
        r = self.call("hive_wallet_create", {"farm_id": "10", "payload_json": "{}"})
        self.assertIn("dry_run", r["result"]["content"][0]["text"])
        r = self.call("hive_wallet_delete", {"farm_id": "10", "wallet_id": "7", "dry_run": False})
        self.assertTrue(r["result"]["isError"])  # confirm missing
        r = self.call("hive_wallet_delete", {"farm_id": "10", "wallet_id": "7", "dry_run": False, "confirm": True})
        self.assertFalse(r["result"]["isError"])


if __name__ == "__main__":
    unittest.main()
