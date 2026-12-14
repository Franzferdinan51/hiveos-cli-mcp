"""Regression test: UrllibTransport must honour environment proxies.

The transport originally passed an explicit empty ProxyHandler, which
disabled proxy use entirely and broke the client in environments that can
only reach the API through a proxy (found at install verification,
2026-12-14: SSL WRONG_VERSION_NUMBER on a direct attempt from a
proxy-only host). Redirect refusal must stay.
"""
import os
import sys
import unittest
import urllib.request

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

from hiveos_cli.client import UrllibTransport, _NoRedirect


class _FakeResponse:
    status = 200

    def read(self):
        return b"{}"

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


class _FakeOpener:
    def __init__(self):
        self.opened = []

    def open(self, req, timeout=None):
        self.opened.append((req, timeout))
        return _FakeResponse()


class TransportProxyTest(unittest.TestCase):
    def test_no_empty_proxy_handler_and_redirects_refused(self):
        captured = {}
        fake_opener = _FakeOpener()
        real_build = urllib.request.build_opener

        def capture_build(*handlers):
            captured["handlers"] = handlers
            return fake_opener

        urllib.request.build_opener = capture_build
        try:
            status, _ = UrllibTransport()("GET", "https://api2.hiveos.farm/api/v2/farms",
                                          {"Accept": "application/json"}, None)
        finally:
            urllib.request.build_opener = real_build
        self.assertEqual(status, 200)
        handlers = captured["handlers"]
        self.assertTrue(any(isinstance(h, _NoRedirect) for h in handlers),
                        "redirect refusal handler missing")
        for h in handlers:
            if isinstance(h, urllib.request.ProxyHandler):
                self.assertTrue(h.proxies,
                                "empty ProxyHandler disables proxies — regression")


if __name__ == "__main__":
    unittest.main()
