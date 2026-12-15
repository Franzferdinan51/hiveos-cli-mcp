"""Regression tests for v0.3.3 fixes."""
import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))
sys.path.insert(0, os.path.dirname(__file__))

from fake import make_client  # noqa: E402
from hiveos_cli import cli, mcp_server, ssh_layer  # noqa: E402
from hiveos_cli.config import _parse_minimal_toml  # noqa: E402
from hiveos_cli.errors import HiveError  # noqa: E402

FIXTURE_LINE = ("ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIG76hLdWX1Syt0uE3PtA6txsNniM0HgATGJICgekDMJJ "
                "hiveos-cli-fixture")


class ToolSchemaTests(unittest.TestCase):
    def test_required_fields_are_explicit(self):
        defs = {t["name"]: t for t in mcp_server.tool_defs()}
        self.assertEqual(set(defs["hive_ssh_add_key"]["inputSchema"]["required"]),
                         {"rig", "key_name"})
        self.assertEqual(set(defs["hive_ssh_exec"]["inputSchema"]["required"]),
                         {"rig", "cmd"})
        self.assertIn("items_json", defs["hive_fs_update"]["inputSchema"]["required"])
        self.assertIn("payload_json", defs["hive_fs_create"]["inputSchema"]["required"])
        self.assertNotIn("worker_id", defs["hive_worker_messages"]["inputSchema"]["required"])


class SshDryRunTests(unittest.TestCase):
    def test_hive_exec_fallback_honours_dry_run(self):
        calls = []

        class Recorder:
            def worker_exec(self, *a, **k):
                calls.append((a, k))
                return {"should": "not run"}

        rigs = ssh_layer.Rigs([{"name": "rig-a", "farm_id": 10, "worker_id": 100,
                                "lan_host": "", "keys": []}], {})
        out = ssh_layer.ssh_exec({"api_token": ""}, rigs, "rig-a", "uptime",
                                 dry_run=True, client=Recorder())
        self.assertTrue(out["dry_run"])
        self.assertEqual(out["transport"], "hive-exec")
        self.assertEqual(calls, [])

    def test_remove_key_snippet_survives_missing_key(self):
        rigs = ssh_layer.Rigs([{"name": "rig-a", "farm_id": 10, "worker_id": 100,
                                "lan_host": "", "keys": ["k"]}], {"k": FIXTURE_LINE})
        out = ssh_layer.remove_key({}, rigs, "rig-a", "k", None, dry_run=True)
        self.assertIn("|| true", out["cmd"])


class ConfigAndCliTests(unittest.TestCase):
    def test_toml_inline_comments(self):
        parsed = _parse_minimal_toml(
            'api_token = "abc#def" # comment\nbase_url = "https://x" # trailing\n')
        self.assertEqual(parsed["api_token"], "abc#def")
        self.assertEqual(parsed["base_url"], "https://x")

    def test_ssh_without_action_is_usage_error_before_rigs_load(self):
        args = cli.build_parser().parse_args(["ssh"])
        with self.assertRaises(HiveError) as ctx:
            cli.dispatch(make_client(), args)
        self.assertIn("usage: hive ssh", str(ctx.exception))


if __name__ == "__main__":
    unittest.main()
