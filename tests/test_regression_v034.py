"""Regression tests for v0.3.4 fixes."""
import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))
sys.path.insert(0, os.path.dirname(__file__))

from fake import FakeTransport, make_client  # noqa: E402
from hiveos_cli import ssh_layer  # noqa: E402
from hiveos_cli.errors import HiveError  # noqa: E402
from hiveos_cli.shaping import shape_farm, shape_fs_item, shape_worker  # noqa: E402


class ClientStatusTests(unittest.TestCase):
    def test_accepts_204_no_content(self):
        tr = FakeTransport(routes={("PATCH", "/fs/55"): (204, "")})
        c = make_client(transport=tr)
        self.assertEqual(c.fs_update(55, []), {})

    def test_worker_stats_handles_null_data(self):
        tr = FakeTransport(routes={("GET", "/farms/10/workers/100"): (200, {"data": None})})
        c = make_client(transport=tr)
        out = c.worker_stats(10, 100)
        self.assertIsNone(out["data"]["id"])

    def test_error_status_still_rejected(self):
        tr = FakeTransport(routes={("GET", "/account"): (500, "boom")})
        c = make_client(transport=tr)
        with self.assertRaises(HiveError):
            c.account()


class ShapingGuardTests(unittest.TestCase):
    def test_shape_worker_tolerates_bad_types(self):
        out = shape_worker({"stats": ["x"], "miners_summary": "bad"})
        self.assertEqual(out["hashrates_raw_hs"], [])
        self.assertFalse(out["online"])
        self.assertEqual(shape_worker(None)["gpus"], [])

    def test_shape_farm_and_item_tolerate_bad_types(self):
        self.assertIsNone(shape_farm({"money": "nope"})["balance"])
        self.assertIsNone(shape_fs_item({"miner_config": ["bad"]})["miner_ver"])


class KeyFileTests(unittest.TestCase):
    def test_derive_key_file_expands_user(self):
        rigs = ssh_layer.Rigs([{"name": "r", "key_file": "~/.ssh/id_ed25519"}], {})
        self.assertEqual(ssh_layer._derive_key_file(rigs, rigs[0]),
                         os.path.expanduser("~/.ssh/id_ed25519"))


if __name__ == "__main__":
    unittest.main()
