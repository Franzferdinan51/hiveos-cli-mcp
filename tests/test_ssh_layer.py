import json, os, sys, tempfile, types, unittest
from unittest import mock
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))
sys.path.insert(0, os.path.dirname(__file__))
from fake import ROUTES, FakeTransport, make_client
from hiveos_cli import ssh_layer
from hiveos_cli.config import Config
from hiveos_cli.errors import ConfigError, HiveError, TransportError

# Throwaway fixture key (private half discarded by the task author).
FIXTURE_LINE = ("ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIG76hLdWX1Syt0uE3PtA6txsNniM0HgATGJICgekDMJJ "
                "hiveos-cli-fixture")
FIXTURE_FP = "SHA256:ExVm/uI0Cq4B+kWgIVggIaXkr9ug/2PZPoWQYPfPj/8"
NOOP = lambda s: None


def rigs_text(pub_path):
    return (
        "# fixture inventory\n"
        "[keys]\n"
        'operator-mac = "%s"\n'
        'literal-key = "%s"\n'
        "\n"
        "[[rigs]]\n"
        'name = "rig-alpha"\n'
        'farm_id = "10"\n'
        'worker_id = "100"\n'
        'lan_host = "192.0.2.10"\n'
        'ssh_user = "user"\n'
        "ssh_port = 22\n"
        'subnet_group = "site-a"\n'
        'jump_via = ""\n'
        'keys = ["operator-mac"]\n'
        "\n"
        "[[rigs]]\n"
        'name = "rig-beta"\n'
        'farm_id = "10"\n'
        'worker_id = "100"\n'
        'lan_host = "198.51.100.20"\n'
        'ssh_user = "user"\n'
        'subnet_group = "site-b"\n'
        'jump_via = "rig-alpha"\n'
        'keys = ["operator-mac", "literal-key"]\n'
    ) % (pub_path, FIXTURE_LINE)


class SshLayerCase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.pub = os.path.join(self.tmp.name, "id_ed25519.pub")
        with open(self.pub, "w", encoding="utf-8") as fh:
            fh.write(FIXTURE_LINE + "\n")
        self.rigs_path = os.path.join(self.tmp.name, "rigs.toml")
        with open(self.rigs_path, "w", encoding="utf-8") as fh:
            fh.write(rigs_text(self.pub))
        os.chmod(self.rigs_path, 0o600)
        self.cfg = Config(api_token="fixture-token", token_source="env")

    def load(self):
        return ssh_layer.load_rigs(self.rigs_path)


class FingerprintTests(unittest.TestCase):
    def test_fixture_vector(self):
        self.assertEqual(ssh_layer.fingerprint_of(FIXTURE_LINE), FIXTURE_FP)

    def test_rejects_single_quote(self):
        bad = FIXTURE_LINE.split()[0] + " " + FIXTURE_LINE.split()[1] + " o'ps"
        with self.assertRaises(ConfigError):
            ssh_layer.fingerprint_of(bad)

    def test_rejects_bad_base64_chars(self):
        with self.assertRaises(ConfigError):
            ssh_layer.fingerprint_of("ssh-ed25519 AAAA*bad*chars comment")
        with self.assertRaises(ConfigError):
            ssh_layer.fingerprint_of("not-a-key at all")


class LoadRigsTests(SshLayerCase):
    def test_tomllib_and_fallback_agree(self):
        with open(self.rigs_path, encoding="utf-8") as fh:
            text = fh.read()
        via_load = self.load()
        via_fallback = ssh_layer._parse_rigs_toml_fallback(text)
        self.assertEqual([r["name"] for r in via_load], ["rig-alpha", "rig-beta"])
        self.assertEqual(via_fallback["keys"], {"operator-mac": self.pub,
                                                "literal-key": FIXTURE_LINE})
        self.assertEqual(via_fallback["rigs"][0]["ssh_port"], 22)
        self.assertEqual(via_fallback["rigs"][1]["keys"], ["operator-mac", "literal-key"])
        # Structures agree field-for-field on the normalized rigs.
        self.assertEqual(via_load[1]["jump_via"], via_fallback["rigs"][1]["jump_via"])
        self.assertEqual(via_load.keys, via_fallback["keys"])
        self.assertEqual(ssh_layer.load_key_table(self.rigs_path)["literal-key"], FIXTURE_LINE)

    def test_shipped_example_parses(self):
        example = os.path.join(os.path.dirname(__file__), "..", "examples", "rigs.example.toml")
        with open(example, encoding="utf-8") as fh:
            text = fh.read()
        parsed = ssh_layer._parse_rigs_toml_fallback(text)
        self.assertEqual([r["name"] for r in parsed["rigs"]], ["rig-alpha", "rig-beta"])
        self.assertIn("operator-mac", parsed["keys"])
        import tomllib
        self.assertEqual(tomllib.loads(text)["rigs"], parsed["rigs"])

    def test_refuses_loose_permissions(self):
        os.chmod(self.rigs_path, 0o644)
        with self.assertRaises(ConfigError):
            self.load()

    def test_missing_file_is_config_error(self):
        with self.assertRaises(ConfigError):
            ssh_layer.load_rigs(os.path.join(self.tmp.name, "nope.toml"))

    def test_get_rig_unknown_lists_known_and_resolve_missing_file(self):
        rigs = self.load()
        self.assertEqual(ssh_layer.get_rig(rigs, "rig-alpha")["lan_host"], "192.0.2.10")
        with self.assertRaises(ConfigError) as cm:
            ssh_layer.get_rig(rigs, "rig-nope")
        self.assertIn("rig-alpha", str(cm.exception))
        # Literal key resolves inline; a key pointing at a missing file does not raise.
        lit = ssh_layer.resolve_key(rigs, "literal-key")
        self.assertEqual(lit["fingerprint"], FIXTURE_FP)
        rigs.keys["gone"] = os.path.join(self.tmp.name, "missing.pub")
        gone = ssh_layer.resolve_key(rigs, "gone")
        self.assertIsNone(gone["public_line"])
        self.assertIsNone(gone["fingerprint"])


class KeyStatusTests(SshLayerCase):
    def test_status_direct_and_jump(self):
        rigs = self.load()
        out = ssh_layer.key_status(self.cfg, rigs, connector=lambda h, p, t: True)
        by_name = {e["rig"]: e for e in out}
        alpha = by_name["rig-alpha"]
        self.assertTrue(alpha["reachable"])
        self.assertEqual(alpha["transport_hint"], "direct")
        self.assertIsNone(alpha["jump_via"])
        self.assertEqual(alpha["keys"][0]["fingerprint"], FIXTURE_FP)
        self.assertTrue(alpha["keys"][0]["present_locally"])
        beta = by_name["rig-beta"]
        self.assertEqual(beta["transport_hint"], "jump via rig-alpha")
        self.assertEqual(beta["jump_via"], "rig-alpha")
        self.assertEqual(beta["keys"][1]["fingerprint"], FIXTURE_FP)  # literal key
        one = ssh_layer.key_status(self.cfg, rigs, rig_name="rig-beta",
                                   connector=lambda h, p, t: False)
        self.assertEqual(len(one), 1)
        self.assertFalse(one[0]["reachable"])
        skipped = ssh_layer.key_status(self.cfg, rigs, tcp_check=False)
        self.assertIsNone(skipped[0]["reachable"])


class FakeSshCase(SshLayerCase):
    def make_fake_ssh(self):
        bindir = os.path.join(self.tmp.name, "bin")
        os.makedirs(bindir)
        log = os.path.join(self.tmp.name, "fake-ssh.log")
        script = os.path.join(bindir, "ssh")
        with open(script, "w", encoding="utf-8") as fh:
            fh.write('#!/bin/sh\nprintf "%s\\n" "$@" >> "$FAKE_SSH_LOG"\necho fake-ok\n')
        os.chmod(script, 0o755)
        env = {"PATH": bindir + os.pathsep + os.environ.get("PATH", ""),
               "FAKE_SSH_LOG": log}
        return log, env

    def log_lines(self, log):
        with open(log, encoding="utf-8") as fh:
            return [ln.rstrip("\n") for ln in fh]


class SshExecTests(FakeSshCase):
    def test_real_runner_through_fake_binary_direct(self):
        log, env = self.make_fake_ssh()
        rigs = self.load()
        with mock.patch.dict(os.environ, env):
            out = ssh_layer.ssh_exec(self.cfg, rigs, "rig-alpha", "echo hello world")
        self.assertEqual(out["transport"], "ssh")
        self.assertEqual(out["exit_code"], 0)
        self.assertIn("fake-ok", out["stdout"])
        lines = self.log_lines(log)
        self.assertIn("IdentitiesOnly=yes", lines)
        self.assertIn("-i", lines)
        self.assertEqual(lines[lines.index("-i") + 1],
                         os.path.join(self.tmp.name, "id_ed25519"))  # .pub stripped
        self.assertEqual(lines[-1], "echo hello world")  # ONE trailing argument
        self.assertEqual(lines[-4:-1], ["-p", "22", "user@192.0.2.10"])

    def test_real_runner_through_fake_binary_jump(self):
        log, env = self.make_fake_ssh()
        rigs = self.load()
        with mock.patch.dict(os.environ, env):
            out = ssh_layer.ssh_exec(self.cfg, rigs, "rig-beta", "uptime")
        self.assertEqual(out["transport"], "ssh-jump")
        lines = self.log_lines(log)
        self.assertIn("-J", lines)
        self.assertEqual(lines[lines.index("-J") + 1], "user@192.0.2.10")
        self.assertEqual(lines[-1], "uptime")

    def test_dry_run_never_invokes_binary(self):
        log, env = self.make_fake_ssh()
        rigs = self.load()
        with mock.patch.dict(os.environ, env):
            out = ssh_layer.ssh_exec(self.cfg, rigs, "rig-alpha", "uptime", dry_run=True)
        self.assertTrue(out["dry_run"])
        self.assertEqual(out["transport"], "ssh")
        self.assertEqual(out["argv"][-1], "uptime")
        self.assertFalse(os.path.exists(log))

    def test_fallback_to_hive_exec_with_client(self):
        rigs = self.load()
        t = FakeTransport(); client = make_client(t)
        failing = lambda argv: types.SimpleNamespace(returncode=255, stdout="", stderr="denied")
        out = ssh_layer.ssh_exec(self.cfg, rigs, "rig-alpha", "uptime",
                                 runner=failing, client=client)
        self.assertEqual(out["transport"], "hive-exec")
        self.assertEqual(out["fallback_from"], "ssh")
        self.assertEqual(out["result"]["data"]["id"], 7)
        self.assertEqual(t.calls[0]["body"], {"command": "exec", "data": {"cmd": "uptime"}})

    def test_no_client_failure_is_transport_error(self):
        rigs = self.load()
        failing = lambda argv: types.SimpleNamespace(
            returncode=255, stdout="", stderr="y" * 500)
        with self.assertRaises(TransportError) as cm:
            ssh_layer.ssh_exec(self.cfg, rigs, "rig-alpha", "uptime", runner=failing)
        self.assertEqual(str(cm.exception).count("y"), 300)  # stderr truncated to 300

    def test_empty_command_and_unknown_rig(self):
        rigs = self.load()
        with self.assertRaises(HiveError):
            ssh_layer.ssh_exec(self.cfg, rigs, "rig-alpha", "  ")
        with self.assertRaises(ConfigError):
            ssh_layer.ssh_exec(self.cfg, rigs, "rig-nope", "uptime")


class AddRemoveKeyTests(SshLayerCase):
    def verified_client(self, verify_payload):
        routes = dict(ROUTES)
        routes[("GET", "/farms/10/workers/messages")] = (200, {"data": [
            {"command_id": 7, "id": 7, "type": "info", "text": verify_payload}]})
        t = FakeTransport(routes)
        return t, make_client(t)

    def test_add_key_dry_run_sends_nothing(self):
        rigs = self.load()
        t = FakeTransport(); client = make_client(t)
        out = ssh_layer.add_key(self.cfg, rigs, "rig-alpha", "literal-key", client, dry_run=True)
        self.assertTrue(out["dry_run"])
        self.assertIn(FIXTURE_LINE, out["cmd"])
        self.assertEqual(out["fingerprint"], FIXTURE_FP)
        self.assertEqual(t.calls, [])

    def test_add_key_without_confirm_refused(self):
        rigs = self.load()
        t = FakeTransport(); client = make_client(t)
        with self.assertRaises(HiveError) as cm:
            ssh_layer.add_key(self.cfg, rigs, "rig-alpha", "literal-key", client)
        self.assertIn("needs confirm", str(cm.exception))
        self.assertEqual(t.calls, [])

    def test_add_key_confirmed_and_verified(self):
        rigs = self.load()
        t, client = self.verified_client("256 %s comment (ED25519)" % FIXTURE_FP)
        out = ssh_layer.add_key(self.cfg, rigs, "rig-alpha", "literal-key", client,
                                confirm=True, sleeper=NOOP)
        self.assertTrue(out["added"])
        self.assertTrue(out["verified"])
        self.assertEqual(out["fingerprint"], FIXTURE_FP)
        self.assertEqual(len(t.calls), 4)  # add exec, poll, verify exec, poll
        first_cmd = t.calls[0]["body"]["data"]["cmd"]
        self.assertIn("authorized_keys", first_cmd)
        self.assertIn(FIXTURE_LINE, first_cmd)

    def test_remove_key_dry_run_sends_nothing(self):
        rigs = self.load()
        t = FakeTransport(); client = make_client(t)
        out = ssh_layer.remove_key(self.cfg, rigs, "rig-alpha", "literal-key", client, dry_run=True)
        self.assertTrue(out["dry_run"])
        blob = FIXTURE_LINE.split()[1]
        self.assertIn("grep -vF '%s'" % blob, out["cmd"])
        self.assertEqual(t.calls, [])

    def test_remove_key_confirmed_and_verified(self):
        rigs = self.load()
        t, client = self.verified_client("256 SHA256:AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA fixed")
        out = ssh_layer.remove_key(self.cfg, rigs, "rig-alpha", "literal-key", client,
                                   confirm=True, sleeper=NOOP)
        self.assertTrue(out["removed"])
        self.assertTrue(out["verified"])
        self.assertEqual(out["fingerprint"], FIXTURE_FP)


if __name__ == "__main__":
    unittest.main()
