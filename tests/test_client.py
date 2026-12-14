import os, sys, unittest
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))
sys.path.insert(0, os.path.dirname(__file__))
from fake import FakeTransport, make_client
from hiveos_cli.client import USER_AGENT
from hiveos_cli.errors import AuthError, CloudflareBlock, HiveError


class ClientTests(unittest.TestCase):
    def test_farms_read_and_headers(self):
        t = FakeTransport(); c = make_client(t)
        out = c.farms()
        self.assertEqual([f["name"] for f in out["data"]], ["farm-a", "farm-b"])
        call = t.calls[0]
        self.assertEqual(call["headers"]["User-Agent"], USER_AGENT)
        self.assertTrue(call["headers"]["Authorization"].startswith("Bearer "))

    def test_summary_composes(self):
        c = make_client()
        s = c.summary()
        self.assertEqual(s["totals"], {"farms": 2, "workers": 1, "online": 1, "total_hashrate_raw_hs": 0})

    def test_dry_run_sends_nothing(self):
        t = FakeTransport(); c = make_client(t)
        out = c.worker_exec(10, 100, "uptime", dry_run=True)
        self.assertTrue(out["dry_run"])
        self.assertEqual(t.calls, [])

    def test_exec_payload_shape(self):
        t = FakeTransport({("POST", "/farms/10/workers/100/command"): (201, {"data": {"id": 7}})})
        c = make_client(t)
        c.worker_exec(10, 100, "uptime")
        self.assertEqual(t.calls[0]["body"], {"command": "exec", "data": {"cmd": "uptime"}})

    def test_empty_body_patch_ok(self):
        t = FakeTransport({("PATCH", "/fs/55"): (200, "")})
        c = make_client(t)
        self.assertEqual(c.fs_update(55, []), {})

    def test_401_curated(self):
        t = FakeTransport({}, default=(401, "nope")); c = make_client(t)
        with self.assertRaises(AuthError):
            c.farms()

    def test_403_html_is_cloudflare(self):
        t = FakeTransport({}, default=(403, "<html>blocked</html>")); c = make_client(t)
        with self.assertRaises(CloudflareBlock):
            c.farms()

    def test_404_curated(self):
        c = make_client()
        with self.assertRaises(HiveError):
            c.farm_stats(999)


if __name__ == "__main__":
    unittest.main()
