"""Privacy and authenticated source-access regressions for the new LuCI manager."""

from pathlib import Path
import shutil
import subprocess
import unittest


ROOT = Path(__file__).resolve().parents[2]
APP = ROOT / "package/luci-app-easytier-manager/htdocs/luci-static/resources/view/easytier-manager/overview.js"
BACKEND = ROOT / "package/easytier-manager/files/usr/share/rpcd/ucode/luci.easytier-manager"
ACL = ROOT / "package/easytier-manager/files/usr/share/rpcd/acl.d/luci-app-easytier-manager.json"


class EasyTierPrivacyTests(unittest.TestCase):
    @unittest.skipUnless(shutil.which("node"), "node unavailable")
    def test_semantic_display_transform(self):
        result = subprocess.run(
            ["node", str(ROOT / "scripts/tests/easytier_privacy_cases.js"), str(APP)],
            capture_output=True, text=True,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        for case in range(1, 16):
            self.assertIn(f"PASS P{case}\n", result.stdout)

    def test_source_read_is_write_acl_only_and_not_part_of_status(self):
        backend = BACKEND.read_text()
        acl = ACL.read_text()
        listing = backend[backend.index("\tlist: {"):backend.index("\tget_source: {")]
        diagnosis = backend[backend.index("\tdiagnose: {"):backend.index("\timport_legacy: {")]
        self.assertIn('"get_source"', acl)
        self.assertIn('"write"', acl)
        self.assertNotIn('"get_source"', acl[acl.index('"read"'):acl.index('"write"')])
        self.assertNotIn("source:", listing)
        self.assertNotIn("network_secret", listing)
        self.assertNotIn("network_secret", diagnosis)
        self.assertIn("listener_owned", diagnosis)
        self.assertIn("connector list", diagnosis)
        self.assertIn("mapped-listener list", diagnosis)
        self.assertIn("acl stats", diagnosis)
        self.assertIn("public_vpn_portal", backend)
        self.assertNotIn("node.config", diagnosis)
        self.assertIn("timeout 5 /usr/bin/easytier-cli -o json stun", backend)
        self.assertIn("stun: call('stun')", APP.read_text())
        self.assertNotIn("console.log", APP.read_text())
        self.assertNotIn("localStorage", APP.read_text())

    def test_creation_separates_loopback_rpc_and_easyier_listener_ports(self):
        app = APP.read_text()
        backend = BACKEND.read_text()
        self.assertIn("_('EasyTier listener port')", app)
        self.assertIn("id: 'etm-create-listen-port'", app)
        self.assertIn("'tcp://0.0.0.0:' + values.listenPort", app)
        self.assertIn("let suggestion = 15901", app)
        self.assertIn("listener_ports", (ROOT / "package/easytier-manager/src/tomlcheck.c").read_text())
        self.assertIn("candidate.listener_ports", backend)


if __name__ == "__main__":
    unittest.main()
