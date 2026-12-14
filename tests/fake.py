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
    ("GET", "/farms/10/workers/100"): (200, {"data": {"id": 100, "name": "rig-1", "password": "should-be-dropped",
        "stats": {"online": True}, "miners_summary": {"miner": "srbminer", "versions": {"miner": "3.9.6"},
        "hashrates": [{"algo": "pearlhash", "hash": 1000}]},
        "gpu_info": [{"bus_id": "01:00.0", "model": "RTX 3080"}],
        "gpu_stats": [{"bus_id": "01:00.0", "temp": 65, "fan": 70, "power": 220}]}}),
    ("GET", "/farms/10/workers/messages"): (200, {"data": [{"id": 9, "type": "info"}]}),
    ("GET", "/farms/10/wallets"): (200, {"data": [{"id": 7, "name": "wal-a", "coin": "NEB"}]}),
    ("GET", "/farms/10/wallets/7"): (200, {"data": {"id": 7, "name": "wal-a"}}),
    ("GET", "/farms/10/oc"): (200, {"data": [{"id": 8, "name": "oc-a"}]}),
    ("GET", "/farms/10/oc/8"): (200, {"data": {"id": 8, "name": "oc-a"}}),
    ("GET", "/farms/10/tags"): (200, {"data": [{"id": 3, "name": "tag-a"}]}),
    ("GET", "/farms/10/schedules"): (200, {"data": [{"id": 4, "name": "sched-a"}]}),
    ("GET", "/farms/10/schedules/4"): (200, {"data": {"id": 4, "name": "sched-a"}}),
    ("GET", "/farms/10/fs/55"): (200, {"data": {"id": 55, "name": "sheet-a", "workers_count": 1,
        "items": [{"coin": "NEB", "miner": "custom", "miner_alt": None,
                   "miner_config": {"install_url": "https://example.invalid/srbminer_custom-3.9.6.tar.gz"}}]}}),
    ("POST", "/farms/10/workers/100/command"): (201, {"data": {"id": 7}}),
    ("POST", "/farms/10/wallets"): (201, {"data": {"id": 7}}),
    ("PATCH", "/farms/10/wallets/7"): (200, {"data": {"id": 7}}),
    ("DELETE", "/farms/10/wallets/7"): (200, {}),
    ("POST", "/farms/10/oc"): (201, {"data": {"id": 8}}),
    ("PATCH", "/farms/10/oc/8"): (200, {"data": {"id": 8}}),
    ("DELETE", "/farms/10/oc/8"): (200, {}),
    ("POST", "/farms/10/tags"): (201, {"data": {"id": 3}}),
    ("PATCH", "/farms/10/tags/3"): (200, {"data": {"id": 3}}),
    ("DELETE", "/farms/10/tags/3"): (200, {}),
    ("POST", "/farms/10/schedules"): (201, {"data": {"id": 4}}),
    ("PATCH", "/farms/10/schedules/4"): (200, {"data": {"id": 4}}),
    ("DELETE", "/farms/10/schedules/4"): (200, {}),
    ("POST", "/farms/10/fs"): (201, {"data": {"id": 56}}),
    ("DELETE", "/farms/10/fs/55"): (200, {}),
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
