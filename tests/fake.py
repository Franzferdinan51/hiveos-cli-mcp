"""Fake Hive API transport for tests: no network, no token."""
import json

ROUTES = {
    ("GET", "/account"): (200, {"data": {"id": 1, "login": "fixture-user"}}),
    ("GET", "/farms"): (200, {"data": [{"id": 10, "name": "farm-a", "money": {"balance": 1.0}},
                                        {"id": 20, "name": "farm-b", "money": {"balance": 2.0}}]}),
    ("GET", "/farms/10/workers"): (200, {"data": [{"id": 100, "name": "rig-1", "stats": {"online": True}}]}),
    ("GET", "/farms/20/workers"): (200, {"data": []}),
    ("GET", "/farms/10/stats"): (200, {"data": {"total_hashrates": []}}),
    ("GET", "/farms/10/fs"): (200, {"data": [{"id": 55, "name": "sheet-a"}]}),
}


class FakeTransport:
    def __init__(self, routes=None, default=(404, '{"message":"not found"}')):
        self.routes = routes if routes is not None else dict(ROUTES)
        self.default = default
        self.calls = []

    def __call__(self, method, url, headers, body):
        path = url.split("/api/v2", 1)[-1]
        self.calls.append({"method": method, "path": path, "headers": dict(headers),
                           "body": json.loads(body) if body else None})
        status, payload = self.routes.get((method, path), self.default)
        return status, payload if isinstance(payload, str) else json.dumps(payload)


def make_client(transport=None, token="fixture-token"):
    import os, sys
    sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))
    from hiveos_cli.client import HiveClient
    from hiveos_cli.config import Config
    cfg = Config(api_token=token, token_source="env")
    return HiveClient(cfg, transport=transport or FakeTransport(),
                      audit_path="/tmp/hiveos-cli-test-audit.log")
