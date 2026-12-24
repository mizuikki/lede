"""Integration regression against OpenWrt's real Kconfig expansion.

Set OPENWRT_KCONFIG_ROOT to an initialized OpenWrt checkout with locked feeds
installed to include this test in unittest discovery.
"""

from __future__ import annotations

import os
from pathlib import Path
import subprocess
import unittest


ROOT = Path(__file__).resolve().parents[2]
BUILD_ROOT = Path(os.environ["OPENWRT_KCONFIG_ROOT"]).resolve() if os.environ.get(
    "OPENWRT_KCONFIG_ROOT") else None


@unittest.skipUnless(BUILD_ROOT, "set OPENWRT_KCONFIG_ROOT for real Kconfig integration")
class ProfileKconfigTests(unittest.TestCase):
    def test_profile_preserves_docker_storage_and_passwall_backends(self):
        build_root = BUILD_ROOT
        profile_path = build_root / "profiles/x86_64-passwall-docker.diffconfig"
        profile_path.write_text((ROOT / "profiles/x86_64-passwall-docker.diffconfig").read_text())
        (build_root / ".config").write_text(profile_path.read_text())
        for command in (["make", "prepare-tmpinfo"], ["make", "defconfig"]):
            result = subprocess.run(command, cwd=build_root, text=True, capture_output=True)
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

        values = {}
        for line in (build_root / ".config").read_text(errors="replace").splitlines():
            if line.startswith("# ") and line.endswith(" is not set"):
                values[line[2:-11]] = "n"
            elif line.startswith("CONFIG_") and "=" in line:
                name, value = line.split("=", 1)
                values[name] = value

        self.assertEqual(values.get("CONFIG_TARGET_ROOTFS_EXT4FS"), "y")
        self.assertEqual(values.get("CONFIG_TARGET_ROOTFS_SQUASHFS"), "n")
        self.assertEqual(values.get("CONFIG_TARGET_ROOTFS_PARTSIZE"), "4096")
        self.assertEqual(values.get("CONFIG_USE_APK"), "n")
        self.assertEqual(values.get("CONFIG_PACKAGE_opkg"), "y")
        self.assertNotIn(values.get("CONFIG_PACKAGE_apk-openssl"), ("y", "m"))
        self.assertNotIn(values.get("CONFIG_PACKAGE_apk-mbedtls"), ("y", "m"))
        self.assertEqual(values.get("CONFIG_DEFAULT_luci-app-ssr-plus"), "y")
        self.assertNotIn(values.get("CONFIG_PACKAGE_luci-app-ssr-plus"), ("y", "m"))
        self.assertNotIn(values.get("CONFIG_PACKAGE_luci-i18n-ssr-plus-zh-cn"), ("y", "m"))
        for package in (
            "zerotier", "luci-app-zerotier", "luci-i18n-zerotier-zh-cn",
            "luci-i18n-zerotier-ru", "luci-i18n-zerotier-zh-tw",
        ):
            self.assertNotIn(values.get(f"CONFIG_PACKAGE_{package}"), ("y", "m"), package)
        for package in (
            "kmod-tun", "procd-ujail", "ip-full", "libstdcpp", "libminiupnpc", "libnatpmp", "libatomic",
        ):
            self.assertEqual(values.get(f"CONFIG_PACKAGE_{package}"), "y", package)
        for package in (
            "luci-app-passwall", "luci-i18n-passwall-zh-cn", "shadowsocksr-libev-ssr-local",
            "docker-fw4-bridge", "dri-render-permissions", "sing-box", "xray-core",
            "easytier-noweb", "easytier-manager",
            "luci-app-easytier-manager", "luci-i18n-easytier-manager-zh-cn", "et-route-a",
        ):
            self.assertEqual(values.get(f"CONFIG_PACKAGE_{package}"), "y", package)
        for package in (
            "easytier", "luci-app-easytier", "luci-i18n-easytier-zh-cn",
            "easytier-next", "luci-app-easytier-next",
            "luci-i18n-easytier-next-zh-cn", "luci-i18n-easytier-next-zh-tw",
        ):
            self.assertNotIn(values.get(f"CONFIG_PACKAGE_{package}"), ("y", "m"), package)


if __name__ == "__main__":
    unittest.main()
