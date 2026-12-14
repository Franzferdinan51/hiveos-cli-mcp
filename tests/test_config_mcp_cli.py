import json, os, sys, tempfile, unittest
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))
sys.path.insert(0, os.path.dirname(__file__))
from fake import make_client
from hiveos_cli import cli, mcp_server
from hiveos_cli.config import load_config
from hiveos_cli.errors import ConfigError


class ConfigTests(unittest.TestCase):
    def test_env_token_wins_and_describe_hides_it(self):
        cfg = load_config(path="/nonexistent.toml", env={"HIVE_API_TOKEN": "secret-x"})
        self.assertEqual(cfg.token_source, "env")
        self.assertNotIn("secret-x", json.dumps(cfg.describe()))

    def test_loose_config_with_token_refused(self):
        with tempfile.NamedTemporaryFile("w", suffix=".toml", delete=False) as fh:
            fh.write('api_token = "secret-y"\n'); path = fh.name
        os.chmod(path, 0o644)
        with self.assertRaises(ConfigError):
            load_config(path=path, env={})

    def test_tight_config_token_ok(self):
        with tempfile.NamedTemporaryFile("w", suffix=".toml", delete=False) as fh:
            fh.write('api_token = "secret-z"\n'); path = fh.name
        os.chmod(path, 0o600)
        cfg = load_config(path=path, env={})
        self.assertEqual(cfg.token_source, "file")


class McpTests(unittest.TestCase):
    def setUp(self):
        self.client = make_client()

    def rpc(self, obj):
        return mcp_server.handle_line(json.dumps(obj), client=self.client)

    def test_initialize_and_tools_list(self):
        r = self.rpc({"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}})
        self.assertEqual(r["result"]["serverInfo"]["name"], "hiveos")
        r = self.rpc({"jsonrpc": "2.0", "id": 2, "method": "tools/list"})
        names = [t["name"] for t in r["result"]["tools"]]
        self.assertIn("hive_farms", names); self.assertIn("hive_worker_exec", names)

    def test_read_tool(self):
        r = self.rpc({"jsonrpc": "2.0", "id": 3, "method": "tools/call",
                      "params": {"name": "hive_farms", "arguments": {}}})
        self.assertFalse(r["result"]["isError"])
        self.assertIn("farm-a", r["result"]["content"][0]["text"])

    def test_write_tool_defaults_dry_run(self):
        r = self.rpc({"jsonrpc": "2.0", "id": 4, "method": "tools/call",
                      "params": {"name": "hive_worker_exec",
                                 "arguments": {"farm_id": "10", "worker_id": "100", "cmd": "uptime"}}})
        self.assertIn("dry_run", r["result"]["content"][0]["text"])

    def test_ssh_tool_without_rigs_is_curated_error_not_crash(self):
        # Phase 3: hive_ssh_key_status is implemented; with no rigs.toml on
        # disk it must fail as a curated config_error, never a traceback.
        import tempfile
        from unittest import mock
        with tempfile.TemporaryDirectory() as td:
            missing = os.path.join(td, "rigs.toml")
            with mock.patch.dict(os.environ, {"HIVE_RIGS": missing}):
                r = self.rpc({"jsonrpc": "2.0", "id": 5, "method": "tools/call",
                              "params": {"name": "hive_ssh_key_status", "arguments": {}}})
        self.assertTrue(r["result"]["isError"])
        self.assertIn("config_error", r["result"]["content"][0]["text"])

    def test_parse_error(self):
        r = mcp_server.handle_line("{oops", client=self.client)
        self.assertEqual(r["error"]["code"], -32700)


class CliTests(unittest.TestCase):
    def test_parser_groups(self):
        args = cli.build_parser().parse_args(["workers", "list", "10"])
        self.assertEqual((args.group, args.action, args.farm), ("workers", "list", "10"))

    def test_dispatch_farms(self):
        args = cli.build_parser().parse_args(["farms", "list"])
        out = cli.dispatch(make_client(), args)
        self.assertEqual(len(out["data"]), 2)


if __name__ == "__main__":
    unittest.main()
