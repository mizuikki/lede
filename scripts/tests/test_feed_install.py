"""Regression checks for local EasyTier package selection and build behavior."""

from __future__ import annotations

import importlib.util
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest
from unittest import mock


ROOT = Path(__file__).resolve().parents[2]


def load_module(name: str, relative: str):
    spec = importlib.util.spec_from_file_location(name, ROOT / relative)
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(module)
    return module


installer = load_module("install_feeds", "scripts/install-feeds.py")
contract_module = load_module("verify_fork_contract", "scripts/verify-fork-contract.py")


class OrderedFeedInstallTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory(prefix="lede-feed-install-")
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)
        (self.root / ".github").mkdir()
        shutil.copy2(ROOT / ".github/fork-contract.yml", self.root / ".github/fork-contract.yml")
        (self.root / "feeds.conf.default").write_text(
            "\n".join((
                "src-git passwall_packages https://example.invalid/passwall-packages.git;main",
                "src-git passwall_luci https://example.invalid/passwall-luci.git;main",
                "src-git packages https://example.invalid/packages.git;main",
            )) + "\n"
        )

    def test_full_install_visits_feed_order(self):
        with mock.patch.object(installer.subprocess, "run") as run:
            commands = installer.install_feeds(self.root)
        self.assertEqual(commands, [call.args[0] for call in run.call_args_list])
        self.assertEqual(commands, [
            ["./scripts/feeds", "install", "-a", "-p", "passwall_packages"],
            ["./scripts/feeds", "install", "-a", "-p", "passwall_luci"],
            ["./scripts/feeds", "install", "-a", "-p", "packages"],
        ])
        self.assertTrue(all(call.kwargs["check"] for call in run.call_args_list))

    def test_install_removes_only_generated_legacy_easytier_links(self):
        old_target = self.root / "feeds/packages/net/easytier"
        old_target.mkdir(parents=True)
        old_link = self.root / "package/feeds/packages/easytier"
        old_link.parent.mkdir(parents=True)
        old_link.symlink_to(old_target)
        manager_target = self.root / "feeds/luci/applications/luci-i18n-easytier-manager-zh-cn"
        manager_target.mkdir(parents=True)
        manager_link = self.root / "package/feeds/luci/luci-i18n-easytier-manager-zh-cn"
        manager_link.parent.mkdir(parents=True)
        manager_link.symlink_to(manager_target)

        with mock.patch.object(installer.subprocess, "run"):
            installer.install_feeds(self.root)

        self.assertFalse(old_link.is_symlink())
        self.assertTrue(old_target.is_dir())
        self.assertTrue(manager_link.is_symlink())

    def test_selective_install_uses_config_order_not_argument_order(self):
        with mock.patch.object(installer.subprocess, "run") as run:
            commands = installer.install_feeds(self.root, ["packages", "passwall_luci", "packages"])
        self.assertEqual([command[-1] for command in commands], ["passwall_luci", "packages"])
        self.assertEqual(len(run.call_args_list), 2)

    def test_unknown_selective_feed_is_rejected_before_install(self):
        with mock.patch.object(installer.subprocess, "run") as run:
            with self.assertRaisesRegex(installer.feed_lock.LockError, "unknown configured feed"):
                installer.install_feeds(self.root, ["not-a-feed"])
        run.assert_not_called()

    def test_passwall_entrypoint_uses_the_shared_installer(self):
        source = (ROOT / "scripts/update-passwall.sh").read_text()
        self.assertIn("python3 scripts/install-feeds.py passwall_packages passwall_luci", source)
        self.assertNotIn("./scripts/feeds install -a", source)


class LocalEasyTierPackageTests(unittest.TestCase):
    def test_three_local_package_makefiles_and_dependencies_are_present(self):
        expected = {
            "easytier-noweb": "package/easytier-noweb/Makefile",
            "easytier-manager": "package/easytier-manager/Makefile",
            "luci-app-easytier-manager": "package/luci-app-easytier-manager/Makefile",
        }
        for name, relative in expected.items():
            with self.subTest(package=name):
                self.assertTrue((ROOT / relative).is_file())
                self.assertIn(f"PKG_NAME:={name}", (ROOT / relative).read_text())
        core = (ROOT / expected["easytier-noweb"]).read_text()
        self.assertIn("PKG_HASH:=", core)
        self.assertIn("PKG_SOURCE_URL:=https://github.com/EasyTier/EasyTier/releases/download/", core)
        self.assertIn("easytier-core", core)
        self.assertIn("easytier-cli", core)
        manager = (ROOT / expected["easytier-manager"]).read_text()
        self.assertIn("+easytier-noweb", manager)
        self.assertIn("+rpcd-mod-ucode", manager)
        self.assertIn("define Package/easytier-manager/conffiles", manager)
        conffiles = manager[manager.index("define Package/easytier-manager/conffiles"):
                            manager.index("define Package/easytier-manager/postinst")]
        self.assertIn("\n/etc/config/easytier_manager\nendef", conffiles)
        luci = (ROOT / expected["luci-app-easytier-manager"]).read_text()
        self.assertIn("+easytier-manager", luci)
        self.assertIn("+luci-base", luci)

    def test_provider_contract_requires_local_packages_and_rejects_old_feed_links(self):
        temporary = tempfile.TemporaryDirectory(prefix="lede-easytier-local-contract-")
        self.addCleanup(temporary.cleanup)
        root = Path(temporary.name)
        (root / ".github").mkdir(parents=True)
        shutil.copy2(ROOT / ".github/fork-contract.yml", root / ".github/fork-contract.yml")
        shutil.copy2(ROOT / "feeds.conf.default", root / "feeds.conf.default")
        for relative in (
            "package/easytier-noweb/Makefile",
            "package/easytier-manager/Makefile",
            "package/luci-app-easytier-manager/Makefile",
        ):
            destination = root / relative
            destination.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(ROOT / relative, destination)
        checker = contract_module.Contract(root, None, "build")
        checker.check_easytier_packages()
        self.assertEqual(checker.checks["easytier_feed_removed"]["result"], "success")
        self.assertEqual(checker.checks["installed_easytier_local_packages"]["result"], "success")

        stale = root / "package/feeds/old/luci-app-easytier-manager"
        stale.parent.mkdir(parents=True, exist_ok=True)
        stale.symlink_to(root / "package/luci-app-easytier-manager")
        checker = contract_module.Contract(root, None, "build")
        checker.check_easytier_packages()
        self.assertEqual(checker.checks["installed_easytier_local_packages"]["result"], "failure")

        stale.unlink()
        legacy = root / "package/feeds/easytier_official/easytier"
        legacy.parent.mkdir(parents=True, exist_ok=True)
        legacy.symlink_to(root / "package/easytier-noweb")
        checker = contract_module.Contract(root, None, "build")
        checker.check_easytier_packages()
        self.assertIn("forbidden legacy EasyTier feed link remains",
                      checker.checks["installed_easytier_local_packages"]["detail"])

    @unittest.skipUnless(shutil.which("gcc"), "gcc unavailable")
    def test_policy_checker_accepts_template_and_rejects_typed_acl_errors(self):
        temporary = tempfile.TemporaryDirectory(prefix="lede-easytier-policy-")
        self.addCleanup(temporary.cleanup)
        root = Path(temporary.name)
        config_root = root / "etc/easytier-manager"
        for directory in ("active", "last_good"):
            (config_root / directory).mkdir(parents=True)
        helper = root / "tomlcheck"
        config_macro = f'-DCONFIG_ROOT="{config_root}"'
        core_macro = '-DCORE_BIN="/bin/true"'
        result = subprocess.run([
            "gcc", "-O2", "-std=gnu17", "-Wall", "-Wextra", config_macro, core_macro,
            "-o", str(helper), str(ROOT / "package/easytier-manager/src/tomlcheck.c"),
            str(ROOT / "package/easytier-manager/src/tomlc17.c"), "-lm",
        ], capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        template = (ROOT / "package/easytier-manager/files/usr/share/easytier-manager/template.toml").read_text()
        (config_root / "active/net_a.toml").write_text(template)
        candidate = root / "candidate.toml"
        candidate.write_text(template)
        checked = subprocess.run([str(helper), "--check-file", str(candidate)], capture_output=True, text=True)
        self.assertEqual(checked.returncode, 0, checked.stdout + checked.stderr)
        self.assertIn('"dev_name":"et_network"', checked.stdout)
        inspected = subprocess.run([str(helper), "--inspect-active", "net_a"], capture_output=True, text=True)
        self.assertEqual(inspected.returncode, 0, inspected.stdout + inspected.stderr)
        self.assertIn('"listener_ports":[11020]', inspected.stdout)
        invalid = template.replace("default_action = 2", 'default_action = "deny"', 1)
        candidate.write_text(invalid)
        rejected = subprocess.run([str(helper), "--check-file", str(candidate)], capture_output=True, text=True)
        self.assertNotEqual(rejected.returncode, 0)
        self.assertNotIn("network_secret", rejected.stdout + rejected.stderr)

        # The Web editor has an explicit remove-secret choice; EasyTier accepts
        # an omitted secret, and the manager policy must preserve that choice.
        candidate.write_text(
            "\n".join(line for line in template.splitlines() if not line.startswith("network_secret =")) + "\n"
        )
        cleared = subprocess.run([str(helper), "--check-file", str(candidate)], capture_output=True, text=True)
        self.assertEqual(cleared.returncode, 0, cleared.stdout + cleared.stderr)
        self.assertNotIn("network_secret", cleared.stdout)

        invalid_prefix = template.replace("10.250.0.1/24", "10.250.0.1/0")
        candidate.write_text(invalid_prefix)
        rejected_prefix = subprocess.run([str(helper), "--check-file", str(candidate)], capture_output=True, text=True)
        self.assertNotEqual(rejected_prefix.returncode, 0)

        listener_cases = {
            "trailing-slash": ("ws://0.0.0.0:11021/", [11020, 11021]),
            "path": ("wss://0.0.0.0:11022/path", [11020, 11022]),
            "query": ("udp://0.0.0.0:11023?k=v", [11020, 11023]),
            "bare-port": ("11024", [11020, 11024]),
            "wireguard-port": ("wg:11025", [11020, 11025]),
            "websocket-trailing-slash": ("ws://0.0.0.0:11026/", [11020, 11026]),
            "secure-websocket-path": ("wss://0.0.0.0:11027/path", [11020, 11027]),
            "tcp-trailing-slash": ("tcp://0.0.0.0:11028/", [11020, 11028]),
            "udp-query": ("udp://0.0.0.0:11029/?reuse=1", [11020, 11029]),
        }
        for label, (listener, expected_ports) in listener_cases.items():
            with self.subTest(listener=label):
                source = template.replace(
                    'listeners = ["tcp://0.0.0.0:11020", "udp://0.0.0.0:11020"]',
                    f'listeners = ["tcp://0.0.0.0:11020", "{listener}"]',
                )
                candidate.write_text(source)
                result = subprocess.run([str(helper), "--check-file", str(candidate)],
                                        capture_output=True, text=True)
                self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
                self.assertEqual(json.loads(result.stdout)["listener_ports"], expected_ports)

        for invalid in ("10.250.0.1/+24", "10.250.0.1/ 24"):
            with self.subTest(ipv4=invalid):
                source = template.replace("10.250.0.1/24", invalid)
                candidate.write_text(source)
                result = subprocess.run([str(helper), "--check-file", str(candidate)],
                                        capture_output=True, text=True)
                self.assertEqual(result.returncode, 3, result.stdout + result.stderr)

        for fragment in ("tcp://0.0.0.0:+11020", "tcp://0.0.0.0:99999", "://",
                         "tcp://0.0.0.0:", "udp://[::1"):
            with self.subTest(listener=fragment):
                source = template.replace("tcp://0.0.0.0:11020", fragment, 1)
                candidate.write_text(source)
                result = subprocess.run([str(helper), "--check-file", str(candidate)],
                                        capture_output=True, text=True)
                self.assertEqual(result.returncode, 3, result.stdout + result.stderr)

        for priority, protocol, expected_rc in ((0, 0, 0), (65535, 5, 0), (65536, 5, 3), (100, 6, 3)):
            with self.subTest(priority=priority, protocol=protocol):
                source = template + (
                    "\n[[acl.acl_v1.chains.rules]]\nname = \"range-test\"\nenabled = true\n"
                    f"action = 1\npriority = {priority}\nprotocol = {protocol}\n"
                )
                candidate.write_text(source)
                result = subprocess.run([str(helper), "--check-file", str(candidate)],
                                        capture_output=True, text=True)
                self.assertEqual(result.returncode, expected_rc, result.stdout + result.stderr)

        # --diff-files must emit secret-free summaries, escape JSON strings,
        # filter unsafe peer URIs, and report only boolean secret_changed.
        secret_a = "super-secret-value-alpha"
        secret_b = "super-secret-value-beta"
        active_file = root / "active.toml"
        good_file = root / "last_good.toml"
        base_toml = (
            'hostname = "node\\"alpha\\\\1"\n'
            'ipv4 = "10.250.0.1/24"\n'
            'listeners = ["tcp://0.0.0.0:11020", "udp://0.0.0.0:11020"]\n'
            "[network_identity]\n"
            'network_name = "demo"\n'
            f'network_secret = "{secret_a}"\n'
            "[flags]\n"
            'dev_name = "et_alpha"\n'
            "[secure_mode]\n"
            "enabled = true\n"
            "[[peer]]\n"
            'uri = "tcp://198.51.100.10:11010"\n'
            "[[peer]]\n"
            'uri = "tcp://user:pass@198.51.100.11:11010"\n'
            "[[peer]]\n"
            'uri = "tcp://198.51.100.12:11010?token=leak"\n'
            "[[peer]]\n"
            'uri = "tcp://198.51.100.13:11010#frag"\n'
            "[[acl.acl_v1.chains]]\n"
            "enabled = true\nchain_type = 1\ndefault_action = 2\n"
            "[[acl.acl_v1.chains.rules]]\n"
            'name = "r1"\nenabled = true\naction = 1\npriority = 100\nprotocol = 1\n'
        )
        active_file.write_text(base_toml)
        good_file.write_text(base_toml)
        same = subprocess.run([str(helper), "--diff-files", str(active_file), str(good_file)],
                              capture_output=True, text=True)
        self.assertEqual(same.returncode, 0, same.stdout + same.stderr)
        self.assertNotIn(secret_a, same.stdout + same.stderr)
        self.assertNotIn("user:pass", same.stdout + same.stderr)
        self.assertNotIn("token=leak", same.stdout + same.stderr)
        same_json = json.loads(same.stdout)
        self.assertTrue(same_json["ok"])
        self.assertFalse(same_json["raw_changed"])
        self.assertFalse(same_json["secret_changed"])
        self.assertEqual(same_json["active"]["hostname"], 'node"alpha\\1')
        self.assertEqual(same_json["active"]["dev_name"], "et_alpha")
        self.assertEqual(same_json["active"]["ipv4"], "10.250.0.1/24")
        self.assertEqual(same_json["active"]["listener_ports"], [11020])
        self.assertEqual(same_json["active"]["peer_count"], 4)
        self.assertEqual(same_json["active"]["peer_uris"], ["tcp://198.51.100.10:11010"])
        self.assertTrue(same_json["active"]["secure_mode"])
        self.assertEqual(same_json["active"]["acl_chain_count"], 1)
        self.assertEqual(same_json["active"]["acl_rule_count"], 1)

        good_toml = (
            base_toml
            .replace(secret_a, secret_b)
            .replace("enabled = true\n[[peer]]", "enabled = false\n[[peer]]")
            .replace('uri = "tcp://198.51.100.10:11010"', 'uri = "udp://198.51.100.20:11010"')
        )
        good_file.write_text(good_toml)
        changed = subprocess.run([str(helper), "--diff-files", str(active_file), str(good_file)],
                                 capture_output=True, text=True)
        self.assertEqual(changed.returncode, 0, changed.stdout + changed.stderr)
        self.assertNotIn(secret_a, changed.stdout + changed.stderr)
        self.assertNotIn(secret_b, changed.stdout + changed.stderr)
        changed_json = json.loads(changed.stdout)
        self.assertTrue(changed_json["raw_changed"])
        self.assertTrue(changed_json["secret_changed"])
        self.assertFalse(changed_json["last_good"]["secure_mode"])
        self.assertEqual(changed_json["last_good"]["peer_uris"], ["udp://198.51.100.20:11010"])

        missing = subprocess.run([str(helper), "--diff-files", str(active_file), str(root / "missing.toml")],
                                 capture_output=True, text=True)
        self.assertEqual(missing.returncode, 2)
        self.assertEqual(json.loads(missing.stdout)["code"], "config_unavailable")

        bad_file = root / "bad.toml"
        bad_file.write_text(f'[network_identity]\nnetwork_secret = "{secret_b}\n')
        bad_diff = subprocess.run([str(helper), "--diff-files", str(active_file), str(bad_file)],
                                  capture_output=True, text=True)
        self.assertEqual(bad_diff.returncode, 2)
        self.assertNotIn(secret_b, bad_diff.stdout + bad_diff.stderr)
        bad_json = json.loads(bad_diff.stdout)
        self.assertEqual(bad_json["code"], "invalid_toml")
        self.assertEqual(bad_json["details"]["side"], "last_good")

    def test_manager_rpc_and_service_keep_source_out_of_status(self):
        backend = (ROOT / "package/easytier-manager/files/usr/share/rpcd/ucode/luci.easytier-manager").read_text()
        init = (ROOT / "package/easytier-manager/files/etc/init.d/easytier-manager").read_text()
        self.assertIn("list:", backend)
        self.assertIn("get_source:", backend)
        self.assertIn("atomic_write", backend)
        self.assertIn("listener_owned", backend)
        self.assertIn("set_label:", backend)
        self.assertIn("files: names", backend)
        self.assertIn("recover_abandoned_operations", backend)
        self.assertIn("stale_lock_dir", backend)
        self.assertIn("remove_file(lock_dir + '/heartbeat')", backend)
        self.assertIn("expected_generation", backend)
        self.assertIn("expected_revision", backend)
        self.assertNotIn("enable: false", backend)
        self.assertIn("candidate.listener_ports", backend)
        self.assertIn("validate_source", backend)
        self.assertIn("--check-file", backend)
        self.assertIn("fs.open(path, 'wx', 384)", backend)
        self.assertIn("generation", backend)
        self.assertIn("revision", backend)
        self.assertNotIn("save_draft", backend)
        self.assertNotIn("import_legacy", backend)
        self.assertNotIn("draft_revision", backend)
        self.assertNotIn("active_revision", backend)
        recovery = (ROOT / "package/easytier-manager/files/usr/share/easytier-manager/recover.uc").read_text()
        self.assertIn("let files = record.files", recovery)
        self.assertNotIn("for (let name in [ 'active', 'last_good', 'draft' ])", recovery)
        defaults = (ROOT / "package/easytier-manager/files/etc/uci-defaults/80-easytier-manager").read_text()
        self.assertIn("/etc/init.d/easytier-manager enable", defaults)
        self.assertIn("network_secret", (ROOT / "package/easytier-manager/files/usr/share/easytier-manager/template.toml").read_text())
        self.assertNotIn("network_secret", backend[backend.index("list: {\n"):backend.index("get_source: {")])
        self.assertIn("procd_open_instance \"$id\"", init)
        self.assertIn("--rpc-portal-whitelist 127.0.0.1/32", init)
        self.assertNotIn("/etc/init.d/network", init)
        self.assertNotIn("/etc/init.d/firewall", init)
        stun_helper = backend[backend.index("function start_stun_probe"):backend.index("function safe_diagnostic")]
        stun = backend[backend.index("\tstun: {"):]
        self.assertIn("args: {}", stun)
        self.assertIn("start_stun_probe(request)", stun)
        self.assertIn("'/usr/bin/easytier-cli', '-o', 'json', 'stun'", stun_helper)
        self.assertNotIn("identity.rpc_port", stun_helper)
        self.assertNotIn("identity.rpc_port", stun)
        self.assertIn(
            "mkdir -p /etc/easytier-manager/active \\\n"
            "\t/etc/easytier-manager/last_good /etc/easytier-manager/pending \\\n"
            "\t/etc/easytier-manager/devices",
            defaults,
        )
        self.assertIn(
            "chmod 0700 /etc/easytier-manager /etc/easytier-manager/active \\\n"
            "\t/etc/easytier-manager/last_good \\\n"
            "\t/etc/easytier-manager/pending /etc/easytier-manager/devices",
            defaults,
        )
        self.assertNotIn("drafts", defaults)
        self.assertNotIn("rm ", defaults)
        self.assertNotIn("rmdir", defaults)
        makefile = (ROOT / "package/easytier-manager/Makefile").read_text()
        self.assertNotIn("easytier-manager/drafts", makefile)
        self.assertIn("+easytier-noweb", makefile)
        self.assertIn("+ucode-mod-fs", makefile)
        self.assertIn("+ucode-mod-uci", makefile)
        self.assertIn("+ucode-mod-uloop", makefile)
        self.assertIn("generation", recovery)
        self.assertIn("revision", recovery)
        self.assertNotIn("'draft'", recovery)

    def test_transaction_cleanup_disables_replay_before_removing_backups(self):
        backend = (ROOT / "package/easytier-manager/files/usr/share/rpcd/ucode/luci.easytier-manager").read_text()
        cleanup = backend[backend.index("function remove_pending"):backend.index("function mark_transaction_committed")]
        self.assertLess(cleanup.index("remove_file(transaction)"), cleanup.index("for (let path in fs.glob(directory + '/*'))"))
        self.assertIn("!sync_filesystem()", cleanup)

        recovery = (ROOT / "package/easytier-manager/files/usr/share/easytier-manager/recover.uc").read_text()
        cleanup = recovery[recovery.index("function remove_transaction"):recovery.index("function replace_from_backup")]
        self.assertLess(cleanup.index("fs.unlink(transaction)"), cleanup.index("for (let item in fs.glob(directory + '/*'))"))
        self.assertIn("!sync_filesystem()", cleanup)

        recovery_call = backend[backend.index("function recover_abandoned_operations"):backend.index("function clear_stale_lock")]
        self.assertIn("!exists(entry + '/transaction.json')", recovery_call)
        self.assertIn("/committed", recovery_call)
        self.assertIn("!length(fs.glob(pending_dir + '/*'))", recovery_call)

    def test_lock_created_without_heartbeat_uses_directory_age_for_takeover(self):
        backend = (ROOT / "package/easytier-manager/files/usr/share/rpcd/ucode/luci.easytier-manager").read_text()
        lock = backend[backend.index("function begin_locked"):backend.index("function finalize_transaction")]
        self.assertIn("heartbeat ? heartbeat.mtime : metadata ? metadata.mtime : null", lock)
        self.assertIn("lock_age < 300", lock)


if __name__ == "__main__":
    unittest.main()
