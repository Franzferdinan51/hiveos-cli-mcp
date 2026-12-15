"""Regression tests for v0.3.6 fixes."""
import os
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

import hiveos_cli.config as config_mod  # noqa: E402
from hiveos_cli.config import load_config  # noqa: E402
from hiveos_cli.errors import ConfigError  # noqa: E402


def _write_config(directory, mode=0o644):
    path = os.path.join(directory, "config.toml")
    with open(path, "w", encoding="utf-8") as fh:
        fh.write('api_token = "tok-test"\n')
    os.chmod(path, mode)
    return path


class WindowsPermissionTests(unittest.TestCase):
    def test_posix_still_rejects_world_readable_token_file(self):
        with tempfile.TemporaryDirectory() as d:
            path = _write_config(d, 0o644)
            with self.assertRaises(ConfigError):
                load_config(path=path, env={})

    def test_windows_loads_token_without_posix_mode_check(self):
        with tempfile.TemporaryDirectory() as d:
            path = _write_config(d, 0o644)
            with mock.patch("hiveos_cli.config.os.name", "nt"):
                cfg = load_config(path=path, env={})
            self.assertEqual(cfg.api_token, "tok-test")
            self.assertEqual(cfg.token_source, "file")


if __name__ == "__main__":
    unittest.main()
