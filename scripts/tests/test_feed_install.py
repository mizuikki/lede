"""Regression checks for local EasyTier package selection and build behavior."""

from __future__ import annotations

import importlib.util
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
        (self.root / "feeds.conf.default").write_text(
            "\n".join((
                "src-git passwall_packages https://example.invalid/passwall-packages.git;main",
                "src-git passwall_luci https://example.invalid/passwall-luci.git;main",
                "src-git packages https://example.invalid/packages.git;main",
            )) + "\n"
        )

    def test_full_install_visits_feed_order_without_easyier_feed_exception(self):
        with mock.patch.object(installer.subprocess, "run") as run:
            commands = installer.install_feeds(self.root)
        self.assertEqual(commands, [call.args[0] for call in run.call_args_list])
        self.assertEqual(commands, [
            ["./scripts/feeds", "install", "-a", "-p", "passwall_packages"],
            ["./scripts/feeds", "install", "-a", "-p", "passwall_luci"],
            ["./scripts/feeds", "install", "-a", "-p", "packages"],
        ])
        self.assertTrue(all(call.kwargs["check"] for call in run.call_args_list))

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

    @unittest.skipUnless(shutil.which("gcc"), "gcc unavailable")
    def test_policy_checker_accepts_template_and_rejects_typed_acl_errors(self):
        temporary = tempfile.TemporaryDirectory(prefix="lede-easytier-policy-")
        self.addCleanup(temporary.cleanup)
        root = Path(temporary.name)
        config_root = root / "etc/easytier-manager"
        for directory in ("active", "drafts", "last_good"):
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
        (config_root / "drafts/net_a.toml").write_text(template)
        checked = subprocess.run([str(helper), "--check", "net_a"], capture_output=True, text=True)
        self.assertEqual(checked.returncode, 0, checked.stdout + checked.stderr)
        self.assertIn('"dev_name":"et_network"', checked.stdout)
        inspected = subprocess.run([str(helper), "--inspect-draft", "net_a"], capture_output=True, text=True)
        self.assertEqual(inspected.returncode, 0, inspected.stdout + inspected.stderr)
        self.assertIn('"listener_ports":[11020]', inspected.stdout)
        invalid = template.replace("default_action = 2", 'default_action = "deny"', 1)
        (config_root / "drafts/net_a.toml").write_text(invalid)
        rejected = subprocess.run([str(helper), "--check", "net_a"], capture_output=True, text=True)
        self.assertNotEqual(rejected.returncode, 0)
        self.assertNotIn("network_secret", rejected.stdout + rejected.stderr)

        # The Web editor has an explicit remove-secret choice; EasyTier accepts
        # an omitted secret, and the manager policy must preserve that choice.
        (config_root / "drafts/net_a.toml").write_text(
            "\n".join(line for line in template.splitlines() if not line.startswith("network_secret =")) + "\n"
        )
        cleared = subprocess.run([str(helper), "--check", "net_a"], capture_output=True, text=True)
        self.assertEqual(cleared.returncode, 0, cleared.stdout + cleared.stderr)
        self.assertNotIn("network_secret", cleared.stdout)

        invalid_prefix = template.replace("10.250.0.1/24", "10.250.0.1/0")
        (config_root / "drafts/net_a.toml").write_text(invalid_prefix)
        rejected_prefix = subprocess.run([str(helper), "--check", "net_a"], capture_output=True, text=True)
        self.assertNotEqual(rejected_prefix.returncode, 0)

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
        self.assertIn("rpc_port: 0", backend)
        self.assertIn("expected_revision: 0", backend)
        self.assertIn("enable: false", backend)
        self.assertIn("candidate.listener_ports", backend)
        self.assertIn("let previous_good = active != null ? active : target_enabled ? source : null", backend)
        recovery = (ROOT / "package/easytier-manager/files/usr/libexec/easytier-manager-recover").read_text()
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


if __name__ == "__main__":
    unittest.main()
