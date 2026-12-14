"""Behavioral checks for the maintained EasyTier status implementation."""
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[2]
APP = ROOT / 'feeds/easytier_official/luci-app-easytier'

@unittest.skipUnless(APP.exists(), 'official feed not installed')
class EasyTierPrivacyTests(unittest.TestCase):
    @unittest.skipUnless(shutil.which('node'), 'node unavailable')
    def test_semantic_display_transform(self):
        result = subprocess.run(['node', str(ROOT / 'scripts/tests/easytier_privacy_cases.js'), str(APP)], capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        for case in range(1, 16):
            self.assertIn(f'PASS P{case}\n', result.stdout)
        for part in ('node', 'peer', 'route', 'connector', 'stun', 'peer_center', 'vpn_portal', 'proxy', 'acl', 'mapped_listener', 'stats', 'cmdline'):
            self.assertIn(f'PASS captured {part}', result.stdout)

    def test_server_credentials_and_normal_network_name(self):
        lua = ROOT / 'staging_dir/hostpkg/bin/lua5.1'
        if not lua.exists():
            self.skipTest('build host Lua unavailable')
        source = (APP / 'luasrc/controller/easytier.lua').read_text()
        sanitize = source[source.index('local function sanitize_cli_output'):source.index('-- 计算运行时长')]
        checks = r'''
local raw = 'traffic_rx{network_name="测试 network with spaces"} 12'
assert(sanitize_cli_output('stats', raw) == raw)
local cases = {
 'network_secret = "synthetic-credential"',
 'PASSWORD: Some("synthetic-credential")',
 'password: Some(\n    "synthetic-credential",\n)',
 'network_secret = \n"synthetic-credential"',
 '"private_key": "synthetic-credential"',
 'Private Key: synthetic-credential',
 'authorization: Bearer synthetic-credential',
 'url: udp://user:synthetic-credential@host.example:11010/path?token=synthetic-credential',
 'network_secret = "escaped\\\"synthetic-credential',
 '-----BEGIN PRIVATE KEY-----\nsynthetic-credential\n-----END PRIVATE KEY-----',
 '| hostname | password |\n| test-node | synthetic-credential |'
}
for _, raw in ipairs(cases) do
 local clean = sanitize_cli_output('peer', raw)
 assert(not clean:find('synthetic-credential', 1, true), clean)
end
print('PASS credentials, escaped strings, URL, PEM, table, Unicode network name')
'''
        with tempfile.NamedTemporaryFile(mode='w', suffix='.lua') as f:
            f.write(sanitize + checks); f.flush()
            result = subprocess.run([str(lua), f.name], capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stderr)
