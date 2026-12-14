import json, os, sys, unittest, urllib.parse
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))
sys.path.insert(0, os.path.dirname(__file__))
from fake import ROUTES, FakeTransport, make_client
from hiveos_cli import cli, mcp_server, ssh_layer
from hiveos_cli.client import HiveClient
from hiveos_cli.config import Config
from hiveos_cli.errors import ConfigError, HiveError
from hiveos_cli.shaping import SENSITIVE_KEYS


def unlocked_client(t=None):
    cfg = Config(api_token="fixture-token", token_source="env", allow_unverified_writes=True)
    return HiveClient(cfg, transport=t or FakeTransport(), audit_path="/tmp/hiveos-cli-test-audit.log")


def assert_no_sensitive(test, obj):
    if isinstance(obj, dict):
        for k, v in obj.items():
            test.assertNotIn(str(k).lower(), SENSITIVE_KEYS)
            assert_no_sensitive(test, v)
    elif isinstance(obj, list):
        for v in obj:
            assert_no_sensitive(test, v)


def messages_routes():
    routes = dict(ROUTES)
    routes[("GET", "/farms/10/workers/messages")] = (200, {"data": [
        {"id": 1, "worker_id": 100, "type": "info", "password": "should-be-dropped"},
        {"id": 2, "worker_id": 200, "type": "info", "password": "should-be-dropped"},
    ]})
    return routes


class RedactionTests(unittest.TestCase):
    def test_500_body_token_and_code_redacted(self):
        token = "fixture-token"
        code = "fixture-code-9"
        body = "err %s %s %s %s" % (token, urllib.parse.quote(token, safe=""), code, urllib.parse.quote(code, safe=""))
        t = FakeTransport({("GET", "/farms"): (500, body)})
        cfg = Config(api_token=token, token_source="env", security_code=code)
        c = HiveClient(cfg, transport=t, audit_path="/tmp/hiveos-cli-test-audit.log")
        with self.assertRaises(HiveError) as cm:
            c.farms()
        self.assertNotIn(token, str(cm.exception))
        self.assertNotIn(code, str(cm.exception))
        self.assertNotIn(urllib.parse.quote(token, safe=""), str(cm.exception))

    def test_403_body_token_redacted(self):
        t = FakeTransport({("GET", "/farms"): (403, "denied fixture-token")})
        c = make_client(t)
        with self.assertRaises(HiveError) as cm:
            c.farms()
        self.assertNotIn("fixture-token", str(cm.exception))


class CentralCleaningTests(unittest.TestCase):
    def test_worker_workers_messages_clean(self):
        routes = messages_routes()
        # Also put a sensitive key in the workers list payload.
        routes = dict(routes)
        routes[("GET", "/farms/10/workers")] = (200, {"data": [
            {"id": 100, "name": "rig-1", "password": "should-be-dropped",
             "nested": {"api_token": "should-be-dropped"}}]})
        c = make_client(FakeTransport(routes))
        assert_no_sensitive(self, c.worker(10, 100))
        assert_no_sensitive(self, c.workers(10))
        assert_no_sensitive(self, c.worker_messages(10))
        self.assertNotIn("should-be-dropped", json.dumps(c.worker(10, 100)))

    def test_mcp_hive_worker_text_clean(self):
        c = make_client(FakeTransport(messages_routes()))
        r = mcp_server.handle_line(json.dumps({"jsonrpc": "2.0", "id": 1, "method": "tools/call",
            "params": {"name": "hive_worker", "arguments": {"farm_id": "10", "worker_id": "100"}}}), client=c)
        self.assertFalse(r["result"]["isError"])
        self.assertNotIn("should-be-dropped", r["result"]["content"][0]["text"])
        self.assertNotIn("password", r["result"]["content"][0]["text"])


class McpGateTests(unittest.TestCase):
    def setUp(self):
        self.t = FakeTransport()
        self.client = unlocked_client(self.t)

    def test_wallet_delete_confirm_string_false_refused(self):
        with self.assertRaises(HiveError):
            mcp_server.call_tool("hive_wallet_delete",
                {"farm_id": "10", "wallet_id": "7", "dry_run": False, "confirm": "false"}, client=self.client)
        self.assertEqual(self.t.calls, [])

    def test_worker_exec_dry_run_null_refused(self):
        with self.assertRaises(HiveError) as cm:
            mcp_server.call_tool("hive_worker_exec",
                {"farm_id": "10", "worker_id": "100", "cmd": "uptime", "dry_run": None}, client=self.client)
        self.assertIn("dry_run must be a boolean", str(cm.exception))
        self.assertEqual(self.t.calls, [])

    def test_worker_exec_dry_run_zero_refused(self):
        with self.assertRaises(HiveError):
            mcp_server.call_tool("hive_worker_exec",
                {"farm_id": "10", "worker_id": "100", "cmd": "uptime", "dry_run": 0}, client=self.client)
        self.assertEqual(self.t.calls, [])

    def test_shutdown_confirm_string_refused(self):
        with self.assertRaises(HiveError):
            mcp_server.call_tool("hive_worker_command",
                {"farm_id": "10", "worker_id": "100", "command": "shutdown", "dry_run": False, "confirm": "false"},
                client=self.client)
        self.assertEqual(self.t.calls, [])


class SpecConfirmTests(unittest.TestCase):
    def test_unlocked_without_confirm_refused(self):
        t = FakeTransport(); c = unlocked_client(t)
        with self.assertRaises(HiveError) as cm:
            c.wallet_create(10, {"name": "x"})
        self.assertIn("confirm", str(cm.exception))
        self.assertEqual(t.calls, [])

    def test_unlocked_with_confirm_executes(self):
        t = FakeTransport(); c = unlocked_client(t)
        out = c.wallet_create(10, {"name": "x"}, confirm=True)
        self.assertEqual(out["data"]["id"], 7)
        self.assertEqual(len(t.calls), 1)

    def test_flag_off_with_confirm_refused(self):
        t = FakeTransport(); c = make_client(t)
        with self.assertRaises(HiveError) as cm:
            c.wallet_create(10, {"name": "x"}, confirm=True)
        self.assertIn("allow_unverified_writes", str(cm.exception))
        self.assertEqual(t.calls, [])


class SshOperandTests(unittest.TestCase):
    def rigs(self, **over):
        rig = {"name": "r1", "lan_host": "192.0.2.10", "ssh_user": "user", "ssh_port": 22, "jump_via": ""}
        rig.update(over)
        return [rig]

    def test_bad_user_rejected(self):
        cfg = Config(api_token="fixture-token")
        with self.assertRaises(ConfigError):
            ssh_layer.ssh_exec(cfg, self.rigs(ssh_user="-oProxyCommand=touch /tmp/pwn"), "r1", "uptime", dry_run=True)

    def test_bad_host_rejected(self):
        cfg = Config(api_token="fixture-token")
        with self.assertRaises(ConfigError):
            ssh_layer.ssh_exec(cfg, self.rigs(lan_host="-oProxyCommand=x"), "r1", "uptime", dry_run=True)

    def test_bad_port_rejected(self):
        cfg = Config(api_token="fixture-token")
        with self.assertRaises(ConfigError):
            ssh_layer.ssh_exec(cfg, self.rigs(ssh_port=70000), "r1", "uptime", dry_run=True)

    def test_normal_jump_still_builds_argv(self):
        cfg = Config(api_token="fixture-token")
        rigs = [
            {"name": "jump1", "lan_host": "192.0.2.10", "ssh_user": "user", "ssh_port": 22, "jump_via": ""},
            {"name": "r1", "lan_host": "192.0.2.20", "ssh_user": "user", "ssh_port": 22, "jump_via": "jump1"},
        ]
        out = ssh_layer.ssh_exec(cfg, rigs, "r1", "uptime", dry_run=True)
        self.assertIn("-J", out["argv"])
        self.assertEqual(out["argv"][out["argv"].index("-J") + 1], "user@192.0.2.10")


class MessagesFilterTests(unittest.TestCase):
    def test_client_filter_string_compared(self):
        c = make_client(FakeTransport(messages_routes()))
        out = c.worker_messages(10, worker_id="100")
        self.assertEqual([m["id"] for m in out["data"]], [1])
        out2 = c.worker_messages(10)
        self.assertEqual([m["id"] for m in out2["data"]], [1, 2])

    def test_cli_and_mcp_filter(self):
        c = make_client(FakeTransport(messages_routes()))
        args = cli.build_parser().parse_args(["workers", "messages", "10", "--worker", "200"])
        out = cli.dispatch(c, args)
        self.assertEqual([m["id"] for m in out["data"]], [2])
        r = mcp_server.handle_line(json.dumps({"jsonrpc": "2.0", "id": 1, "method": "tools/call",
            "params": {"name": "hive_worker_messages", "arguments": {"farm_id": "10", "worker_id": "100"}}}), client=c)
        self.assertFalse(r["result"]["isError"])
        data = json.loads(r["result"]["content"][0]["text"])
        self.assertEqual([m["id"] for m in data["data"]], [1])


class SummaryFarmTests(unittest.TestCase):
    def test_summary_farm_10_only(self):
        c = make_client()
        s = c.summary(farm_id=10)
        self.assertEqual(s["totals"]["farms"], 1)
        self.assertEqual([f["id"] for f in s["farms"]], [10])
        # CLI and MCP wiring.
        args = cli.build_parser().parse_args(["summary", "--farm", "10"])
        out = cli.dispatch(make_client(), args)
        self.assertEqual(out["totals"]["farms"], 1)
        r = mcp_server.handle({"jsonrpc": "2.0", "id": 1, "method": "tools/call",
            "params": {"name": "hive_summary", "arguments": {"farm_id": "10"}}}, client=make_client())
        self.assertFalse(r["result"]["isError"])
        self.assertEqual(json.loads(r["result"]["content"][0]["text"])["totals"]["farms"], 1)


class WorkerCommandDataJsonTests(unittest.TestCase):
    def test_schema_and_payload(self):
        defs = {t["name"]: t for t in mcp_server.tool_defs()}
        self.assertIn("data_json", defs["hive_worker_command"]["inputSchema"]["properties"])
        t = FakeTransport(); c = make_client(t)
        out = mcp_server.call_tool("hive_worker_command",
            {"farm_id": "10", "worker_id": "100", "command": "miner", "dry_run": False,
             "data_json": '{"action":"restart"}'}, client=c)
        self.assertEqual(t.calls[0]["body"], {"command": "miner", "data": {"action": "restart"}})

    def test_data_json_must_be_object(self):
        t = FakeTransport(); c = make_client(t)
        with self.assertRaises(HiveError):
            mcp_server.call_tool("hive_worker_command",
                {"farm_id": "10", "worker_id": "100", "command": "miner", "dry_run": False,
                 "data_json": '[1,2]'}, client=c)
        self.assertEqual(t.calls, [])


if __name__ == "__main__":
    unittest.main()
