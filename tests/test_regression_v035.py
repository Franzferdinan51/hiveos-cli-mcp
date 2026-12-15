"""Regression tests for v0.3.5 fixes."""
import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))
sys.path.insert(0, os.path.dirname(__file__))

from hiveos_cli import mcp_server, ssh_layer  # noqa: E402
from hiveos_cli.config import load_config  # noqa: E402
from hiveos_cli.errors import ConfigError  # noqa: E402


class ProtocolTests(unittest.TestCase):
    def test_initialize_does_not_echo_unsupported_version(self):
        resp = mcp_server.handle({"jsonrpc": "2.0", "id": 1, "method": "initialize",
                                  "params": {"protocolVersion": "2099-01-01"}})
        self.assertEqual(resp["result"]["protocolVersion"], mcp_server.PROTOCOL)

    def test_initialize_echoes_supported_version(self):
        resp = mcp_server.handle({"jsonrpc": "2.0", "id": 1, "method": "initialize",
                                  "params": {"protocolVersion": mcp_server.PROTOCOL}})
        self.assertEqual(resp["result"]["protocolVersion"], mcp_server.PROTOCOL)


class ConfigTests(unittest.TestCase):
    def test_env_token_is_trimmed(self):
        cfg = load_config(env={"HIVE_API_TOKEN": "  tok-1 \n", "HIVE_SECURITY_CODE": " 123 "})
        self.assertEqual(cfg.api_token, "tok-1")
        self.assertEqual(cfg.security_code, "123")

    def test_rigs_table_instead_of_blocks_is_config_error(self):
        import tempfile
        with tempfile.TemporaryDirectory() as d:
            p = os.path.join(d, "rigs.toml")
            with open(p, "w") as fh:
                fh.write("[rigs]\nname = 'x'\n")
            os.chmod(p, 0o600)
            with self.assertRaises(ConfigError):
                ssh_layer.load_rigs(p)


if __name__ == "__main__":
    unittest.main()
