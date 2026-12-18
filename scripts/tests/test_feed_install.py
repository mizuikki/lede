"""Tests for ordered feed installation and the EasyTier provider exception."""

from __future__ import annotations

import hashlib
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
patcher = load_module("stage_easytier_patch", "scripts/stage-easytier-patch.py")
contract_module = load_module("verify_fork_contract", "scripts/verify-fork-contract.py")
transaction = load_module("sync_feeds_transaction", "scripts/sync-feeds-transaction.py")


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
                "src-git easytier_official https://github.com/EasyTier/luci-app-easytier.git;main",
            )) + "\n"
        )

    def test_full_install_visits_each_feed_in_config_order_and_limits_official_feed(self):
        with mock.patch.object(installer.subprocess, "run") as run:
            commands = installer.install_feeds(self.root)

        self.assertEqual(commands, [call.args[0] for call in run.call_args_list])
        self.assertEqual(commands, [
            ["./scripts/feeds", "install", "-a", "-p", "passwall_packages"],
            ["./scripts/feeds", "install", "-a", "-p", "passwall_luci"],
            ["./scripts/feeds", "install", "-a", "-p", "packages"],
            ["./scripts/feeds", "install", "-p", "easytier_official", "luci-app-easytier", "easytier-noweb"],
        ])
        self.assertTrue(all(call.kwargs["check"] for call in run.call_args_list))

    def test_selective_install_uses_config_order_not_argument_order(self):
        with mock.patch.object(installer.subprocess, "run") as run:
            commands = installer.install_feeds(
                self.root, ["packages", "easytier_official", "passwall_luci", "packages"],
            )
        self.assertEqual([command[-1] for command in commands[:2]], ["passwall_luci", "packages"])
        self.assertEqual(commands[-1], [
            "./scripts/feeds", "install", "-p", "easytier_official", "luci-app-easytier", "easytier-noweb",
        ])
        self.assertEqual(len(run.call_args_list), 3)

    def test_unknown_selective_feed_is_rejected_before_install(self):
        with mock.patch.object(installer.subprocess, "run") as run:
            with self.assertRaisesRegex(installer.feed_lock.LockError, "unknown configured feed"):
                installer.install_feeds(self.root, ["not-a-feed"])
        run.assert_not_called()

    def test_passwall_entrypoint_uses_the_shared_installer(self):
        source = (ROOT / "scripts/update-passwall.sh").read_text()
        self.assertIn("python3 scripts/install-feeds.py passwall_packages passwall_luci", source)
        self.assertNotIn("./scripts/feeds install -a", source)


class EasyTierPatchTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory(prefix="lede-easytier-patch-")
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)
        self.feed = self.root / "feeds/easytier_official"
        self.feed.mkdir(parents=True)
        self.patch_path = self.root / "patches/easytier_official/100-fail-closed.patch"
        self.patch_path.parent.mkdir(parents=True)
        self._git("init", "--quiet", "--initial-branch=main")
        (self.feed / "easytier-noweb").mkdir()
        (self.feed / "easytier-noweb/Makefile").write_text("prepare: wget; unzip; rm\n")
        (self.feed / "luci-app-easytier").mkdir()
        (self.feed / "luci-app-easytier/root/etc/init.d").mkdir(parents=True)
        (self.feed / "luci-app-easytier/root/etc/init.d/easytier").write_text("check_bin() { download; }\n")
        (self.feed / "luci-app-easytier/obsolete.htm").write_text("<div>obsolete</div>\n")
        self._git("add", ".")
        self._git("-c", "user.name=Feed Test", "-c", "user.email=test@example.invalid", "commit", "--quiet", "-m", "fixture")
        (self.feed / "easytier-noweb/Makefile").write_text("prepare: wget && unzip && rm\n")
        (self.feed / "luci-app-easytier/root/etc/init.d/easytier").write_text("CORE_BIN=\"/usr/bin/easytier-core\"\n")
        (self.feed / "luci-app-easytier/obsolete.htm").unlink()
        addition = self.feed / "luci-app-easytier/privacy.htm"
        addition.write_text("<script>/* fixture */</script>\n")
        self._git("add", "--intent-to-add", "--", "luci-app-easytier/privacy.htm")
        self.patch_path.write_bytes(self._git_bytes("diff", "--binary", "HEAD"))
        self._git("update-index", "--force-remove", "luci-app-easytier/privacy.htm")
        addition.unlink()
        self._git("checkout", "--", ".")
        self.lock = {
            "overlays": {
                "easytier_official_patch": {
                    "feed": "easytier_official",
                    "path": self.patch_path.relative_to(self.root).as_posix(),
                    "sha256": hashlib.sha256(self.patch_path.read_bytes()).hexdigest(),
                },
            },
        }

    def _git(self, *args):
        env = os.environ | {
            "GIT_CONFIG_GLOBAL": os.devnull,
            "GIT_CONFIG_NOSYSTEM": "1",
            "GIT_AUTHOR_NAME": "Feed Test",
            "GIT_AUTHOR_EMAIL": "test@example.invalid",
            "GIT_COMMITTER_NAME": "Feed Test",
            "GIT_COMMITTER_EMAIL": "test@example.invalid",
        }
        subprocess.run(["git", "-C", str(self.feed), *args], env=env, check=True,
                       stdout=subprocess.PIPE, stderr=subprocess.PIPE)

    def _git_bytes(self, *args):
        return subprocess.check_output(["git", "-C", str(self.feed), *args])

    def test_patch_is_applied_and_staging_is_idempotent(self):
        patcher.stage_patch(self.root, self.lock)
        self.assertTrue(installer.feed_lock.easytier_patch_matches(self.feed, self.patch_path))
        patcher.stage_patch(self.root, self.lock)

    def test_new_patch_file_is_matched_without_staging_contents(self):
        patcher.stage_patch(self.root, self.lock)
        self.assertEqual((self.feed / "luci-app-easytier/privacy.htm").read_text(),
                         "<script>/* fixture */</script>\n")
        self.assertFalse((self.feed / "luci-app-easytier/obsolete.htm").exists())
        self.assertTrue(installer.feed_lock.easytier_patch_matches(self.feed, self.patch_path))
        self._git("diff", "--cached", "--exit-code")
        patcher.stage_patch(self.root, self.lock)

    def test_unrecognized_feed_modification_is_preserved_and_rejected(self):
        makefile = self.feed / "easytier-noweb/Makefile"
        makefile.write_text("user modification\n")
        with self.assertRaisesRegex(patcher.feed_lock.LockError, "outside the maintained patch"):
            patcher.stage_patch(self.root, self.lock)
        self.assertEqual(makefile.read_text(), "user modification\n")

    def test_transaction_accepts_only_the_locked_official_feed_patch(self):
        self._git("update-ref", "refs/remotes/origin/main", "HEAD")
        with mock.patch.object(transaction.lock_api, "load_lock", return_value=self.lock):
            transaction.check_existing(self.root)

    def test_repository_easytier_patch_matches_lock_and_invariants(self):
        lock = installer.feed_lock.load_lock(ROOT / ".github/feed-lock.json")
        spec = installer.feed_lock.easytier_patch_spec(lock)
        self.assertIsNotNone(spec)
        patch_path = ROOT / spec["path"]
        self.assertEqual(hashlib.sha256(patch_path.read_bytes()).hexdigest(), spec["sha256"])

        staged_feed = ROOT / "feeds" / spec["feed"]
        if not (staged_feed / ".git").exists():
            self.skipTest("feeds/easytier_official is not checked out locally")
        self.assertTrue(installer.feed_lock.easytier_patch_matches(staged_feed, patch_path))

        app_root = staged_feed / "luci-app-easytier"
        init_script = app_root / "root/etc/init.d/easytier"
        download_sh = app_root / "root/usr/share/easytier/download.sh"
        controller = app_root / "luasrc/controller/easytier.lua"
        cbi = app_root / "luasrc/model/cbi/easytier.lua"
        status_cbi = app_root / "luasrc/model/cbi/easytier_status.lua"
        cli_view = app_root / "luasrc/view/easytier/easytier_cli.htm"
        status_view = app_root / "luasrc/view/easytier/easytier_status.htm"
        upload_view = app_root / "luasrc/view/easytier/easytier_upload.htm"
        web_view = app_root / "luasrc/view/easytier/easytier_web.htm"
        privacy_view = app_root / "luasrc/view/easytier/privacy.htm"
        default_uci = app_root / "root/etc/config/easytier"
        firewall_helper = app_root / "root/usr/share/easytier/firewall.sh"
        uci_defaults = app_root / "root/etc/uci-defaults/luci-easytier"
        example_uci = ROOT / "package/et-route-a/files/usr/share/et-route-a/easytier.uci.example"

        self.assertFalse(download_sh.exists(), "obsolete download.sh must be removed")
        self.assertFalse(upload_view.exists(), "obsolete easytier_upload.htm must be removed")
        self.assertFalse(firewall_helper.exists(), "obsolete automatic firewall helper must be removed")
        self.assertFalse(uci_defaults.exists(), "package must not invoke global UCI commit through uci-defaults")
        self.assertTrue(init_script.stat().st_mode & 0o111,
                        "init script must be executable when default_postinst starts it")
        self.assertFalse(init_script.stat().st_mode & 0o022,
                         "init script must not be group or world writable")

        res = subprocess.run(["sh", "-n", str(init_script)], capture_output=True, text=True)
        self.assertEqual(res.returncode, 0, res.stderr)

        luac = ROOT / "staging_dir/hostpkg/bin/luac5.1"
        if luac.is_file():
            for lua_file in (controller, cbi, status_cbi):
                res = subprocess.run([str(luac), "-p", str(lua_file)], capture_output=True, text=True)
                self.assertEqual(res.returncode, 0, res.stderr)

        init_text = init_script.read_text()
        self.assertIn('CORE_BIN="/usr/bin/easytier-core"', init_text)
        self.assertIn('WEB_BIN="/usr/bin/easytier-web"', init_text)
        self.assertNotIn("easytierbin", init_text)
        self.assertNotIn("webbin", init_text)
        self.assertNotIn("download.sh", init_text)
        self.assertNotIn("check_bin(", init_text)
        self.assertIn("normalize_rpc_portal()", init_text)
        self.assertIn("normalize_rpc_portal_whitelist()", init_text)
        self.assertIn("ET_RPC_PORTAL=", init_text)
        self.assertIn("ET_RPC_PORTAL_WHITELIST=", init_text)
        self.assertIn("ET_NETWORK_SECRET=", init_text)
        self.assertIn("extra_arg_touches_rpc", init_text)
        self.assertIn("PROC_START_TICKS=", init_text)
        self.assertIn("ET_MANAGED_TOKEN=", init_text)
        self.assertIn("MANAGED_TOKEN=", init_text)
        self.assertIn(r'mv -f \"\$STATE_TMP\" ${CORE_STATE_FILE}', init_text)
        self.assertIn("exec ${core_exec_cmd} >> /tmp/easytier.log 2>&1", init_text)
        self.assertIn("get_procd_core_pid()", init_text)
        self.assertIn("verify_pid_identity()", init_text)
        self.assertIn("terminate_verified_pid()", init_text)
        self.assertIn("stop_verified_tracked_core()", init_text)
        self.assertIn("service_stopped()", init_text)
        self.assertNotIn('[ -z "$expected_ticks" ]', init_text)
        self.assertNotIn("auto_config_interface", init_text)
        self.assertNotIn("auto_config_firewall", init_text)
        self.assertNotIn("interface_netmask", init_text)
        self.assertNotIn("AUTO_IF", init_text)
        self.assertNotIn("AUTO_FW", init_text)
        self.assertNotIn("web_fw_web", init_text)
        self.assertNotIn("web_fw_api", init_text)
        self.assertNotIn("firewall.sh", init_text)
        self.assertNotIn("net.ipv4.ip_forward", init_text)
        self.assertNotIn("uci set", init_text)
        self.assertNotIn("uci -q delete", init_text)
        self.assertNotIn("uci commit", init_text)
        self.assertNotIn("uci changes network", init_text)
        self.assertNotIn("uci changes firewall", init_text)
        self.assertNotIn("/etc/init.d/network", init_text)
        self.assertNotIn("/etc/init.d/firewall", init_text)

        makefile_text = (app_root / "Makefile").read_text()
        self.assertIn("PKG_RELEASE:=8", makefile_text)
        self.assertNotIn("uci commit", makefile_text)

        default_uci_text = default_uci.read_text()
        self.assertNotIn("easytierbin", default_uci_text)
        self.assertNotIn("webbin", default_uci_text)
        for removed_option in (
            "auto_config_interface", "auto_config_firewall", "interface_netmask",
            "et_forward", "web_fw_web", "web_fw_api",
        ):
            self.assertNotIn(removed_option, default_uci_text)
        self.assertNotIn("easytierbin", example_uci.read_text())
        example_text = example_uci.read_text()
        for removed_option in ("auto_config_interface", "auto_config_firewall", "et_forward"):
            self.assertNotIn(removed_option, example_text)

        ctrl_text = controller.read_text()
        self.assertIn('FIRMWARE_CORE_BIN = "/usr/bin/easytier-core"', ctrl_text)
        self.assertIn('FIRMWARE_CLI_BIN = "/usr/bin/easytier-cli"', ctrl_text)
        self.assertIn('FIRMWARE_WEB_BIN = "/usr/bin/easytier-web"', ctrl_text)
        self.assertNotIn('gsub("easytier%-core$", "easytier-cli")', ctrl_text)
        self.assertIn("firmware_managed = true", ctrl_text)
        self.assertNotIn("e.config_file", ctrl_text)
        self.assertIn("inspect_managed_core()", ctrl_text)
        self.assertIn('read_proc_env_var(pid, "ET_MANAGED_TOKEN")', ctrl_text)
        self.assertIn("check_loopback_tcp_listen_owner(", ctrl_text)
        self.assertIn('"/proc/net/tcp"', ctrl_text)
        self.assertIn("same_running_instance(", ctrl_text)
        self.assertIn("evaluate_desired_and_pending(", ctrl_text)
        self.assertIn("acquire_part_lock(", ctrl_text)
        self.assertIn('local argv = { "-p", runtime_rpc }', ctrl_text)
        self.assertIn('"Runtime RPC Portal: "', ctrl_text)
        for removed_option in (
            "auto_config_interface", "auto_config_firewall", "AUTO_IF", "AUTO_FW",
            "web_fw_web", "web_fw_api", "Auto Configure Interface", "Auto Configure Firewall",
        ):
            self.assertNotIn(removed_option, ctrl_text)
        for deprecated in (
            "easytierbin", "webbin", "wrapper_rpc_override", "wrapper_only_mismatch",
            "Migration Notice", "upload_binary", "download_easytier", "download_progress",
            "cancel_download", "get_upload_config", "save_upload_config", "get_disk_space",
            "github_proxys", "fallback_version", "easytier_upload",
        ):
            self.assertNotIn(deprecated, ctrl_text, f"deprecated token {deprecated} remains in controller")

        cbi_text = cbi.read_text()
        self.assertIn('require "luci.controller.easytier"', cbi_text)
        self.assertIn('nixio.open_flags("wronly", "creat", "excl")', cbi_text)
        self.assertIn("nixio.fs.rename(tmp_path, file)", cbi_text)
        self.assertIn('log.default = "error"', cbi_text)
        self.assertNotIn("Legacy configurations", cbi_text)
        for removed_option in (
            "auto_config_interface", "auto_config_firewall", "interface_netmask",
            "et_forward", "Auto Configure Interface", "Auto Configure Firewall",
            "Automatically add and manage firewall rules", "firewall allowance",
        ):
            self.assertNotIn(removed_option, cbi_text)
        self.assertIn("EasyTier manages its Core TUN device and service lifecycle only", cbi_text)

        web_text = web_view.read_text()
        self.assertNotIn("web_fw_web", web_text)
        self.assertNotIn("web_fw_api", web_text)
        self.assertNotIn("WAN access to WEB", web_text)
        self.assertNotIn("WAN access to API", web_text)

        cli_text = cli_view.read_text()
        self.assertNotIn("indexOf('<svg')", cli_text)
        self.assertNotIn("loadContributors();", cli_text)
        self.assertIn("et_conninfo_pending_banner", cli_text)
        self.assertIn("lastConnInstanceId", cli_text)

        status_text = status_view.read_text()
        self.assertIn("et_status_pending_banner", status_text)
        self.assertIn("easytier_programs_card", status_text)
        self.assertIn("Managed by Firmware", status_text)
        self.assertIn("clear_version_cache", status_text)
        self.assertNotIn("compareVersion", status_text)

        privacy_text = privacy_view.read_text()
        self.assertNotIn("auto configure interface", privacy_text)
        self.assertNotIn("auto configure firewall", privacy_text)

        for catalog in (app_root / "po/templates/easytier.pot", app_root / "po/zh_Hans/easytier.po"):
            catalog_text = catalog.read_text()
            for removed_translation in (
                "Auto Configure Interface", "Auto Configure Firewall", "WAN access to WEB",
                "WAN access to API", "Automatically add firewall rules", "firewall allowance",
                "Automatically create and configure the EasyTier network interface",
                "Subnet mask for the EasyTier interface (default: 255.0.0.0)",
            ):
                self.assertNotIn(removed_translation, catalog_text)
            self.assertIn("EasyTier manages its Core TUN device and service lifecycle only", catalog_text)
            self.assertIn("Interface Netmask", catalog_text)

        for scan_root in (app_root / "luasrc", app_root / "root"):
            for path in scan_root.rglob("*"):
                if path.is_file():
                    text = path.read_text(errors="replace")
                    self.assertNotIn("api.github.com", text, f"unexpected GitHub API call in {path}")
                    self.assertNotIn("img.shields.io", text, f"unexpected shields.io embed in {path}")


class EasyTierProviderContractTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory(prefix="lede-easytier-provider-")
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)
        (self.root / ".github").mkdir()
        shutil.copy2(ROOT / ".github/fork-contract.yml", self.root / ".github/fork-contract.yml")
        shutil.copy2(ROOT / "feeds.conf.default", self.root / "feeds.conf.default")
        for provider, package in (
            ("easytier_official", "luci-app-easytier"),
            ("easytier_official", "easytier-noweb"),
            ("packages", "easytier"),
        ):
            target = self.root / "feeds" / provider / package
            target.mkdir(parents=True)
            link = self.root / "package/feeds" / provider / package
            link.parent.mkdir(parents=True, exist_ok=True)
            link.symlink_to(target)

    def test_expected_provider_symlinks_and_feed_order_pass(self):
        checker = contract_module.Contract(self.root, None, "build")
        checker.check_easytier_provider()
        self.assertEqual(checker.checks["easytier_feed_order"]["result"], "success")
        self.assertEqual(checker.checks["installed_easytier_providers"]["result"], "success")

    def test_same_name_easytier_from_the_wrong_feed_fails(self):
        link = self.root / "package/feeds/packages/easytier"
        link.unlink()
        link.symlink_to(self.root / "feeds/easytier_official/easytier")
        checker = contract_module.Contract(self.root, None, "build")
        checker.check_easytier_provider()
        self.assertEqual(checker.checks["installed_easytier_providers"]["result"], "failure")

    def test_official_feed_must_remain_last(self):
        with (self.root / "feeds.conf.default").open("a") as stream:
            stream.write("src-git trailing https://example.invalid/trailing.git;main\n")
        checker = contract_module.Contract(self.root, None, "source")
        checker.check_easytier_provider()
        self.assertEqual(checker.checks["easytier_feed_order"]["result"], "failure")


if __name__ == "__main__":
    unittest.main()
