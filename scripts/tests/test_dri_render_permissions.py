"""Unit tests for package/dri-render-permissions."""

from __future__ import annotations

import os
from pathlib import Path
import stat
import subprocess
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[2]
PKG_DIR = ROOT / "package/dri-render-permissions"
MAKEFILE = PKG_DIR / "Makefile"
LIB_SCRIPT = PKG_DIR / "files/lib/dri-render-permissions.sh"
INIT_SCRIPT = PKG_DIR / "files/etc/init.d/dri-render-permissions"
HOTPLUG_SCRIPT = PKG_DIR / "files/etc/hotplug.d/drm/50-dri-render-permissions"


def _write_executable(path: Path, content: str) -> None:
    path.write_text(content, encoding="utf-8")
    path.chmod(path.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)


class DriRenderPermissionsTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory(prefix="dri-render-test-")
        self.addCleanup(self.temporary.cleanup)
        self.tmp = Path(self.temporary.name)
        self.bin_dir = self.tmp / "bin"
        self.bin_dir.mkdir()
        self.log_file = self.tmp / "calls.log"
        self.group_file = self.tmp / "group"
        self.lock_file = self.tmp / "group.lock"
        self.dev_root = self.tmp / "dev"
        self.dri_dir = self.dev_root / "dri"
        self.dri_dir.mkdir(parents=True)

        # Stub chgrp, chmod, logger, lock, and char-device check helper.
        for tool in ("chgrp", "chmod", "logger", "lock"):
            _write_executable(
                self.bin_dir / tool,
                f'#!/bin/sh\nprintf "%s %s\\n" "{tool}" "$*" >> "{self.log_file}"\nexit 0\n',
            )
        self.is_char = self.bin_dir / "is-char"
        _write_executable(
            self.is_char,
            '#!/bin/sh\n[ -f "$1" ]\n',
        )

    def _base_env(self) -> dict[str, str]:
        env = os.environ.copy()
        env["PATH"] = f"{self.bin_dir}:{env['PATH']}"
        env["DRI_RENDER_GROUP_FILE"] = str(self.group_file)
        env["DRI_RENDER_LOCK_FILE"] = str(self.lock_file)
        env["DRI_RENDER_DEV_DIR"] = str(self.dri_dir)
        env["DRI_RENDER_DEV_ROOT"] = str(self.dev_root)
        env["DRI_RENDER_LIB"] = str(LIB_SCRIPT)
        env["DRI_RENDER_IS_CHAR_DEVICE"] = str(self.is_char)
        return env

    def _calls(self) -> list[str]:
        if not self.log_file.exists():
            return []
        return self.log_file.read_text(encoding="utf-8").splitlines()

    def test_makefile_contract(self):
        text = MAKEFILE.read_text(encoding="utf-8")
        self.assertIn("PKG_NAME:=dri-render-permissions", text)
        self.assertIn("PKG_VERSION:=0.1.0", text)
        self.assertIn("PKG_RELEASE:=1", text)
        self.assertIn("PKG_LICENSE:=GPL-2.0-only", text)
        self.assertIn("DEPENDS:=+procd", text)
        self.assertIn("PKGARCH:=all", text)
        self.assertIn("USERID:=:render=109", text)
        self.assertIn("$(INSTALL_BIN) ./files/etc/init.d/dri-render-permissions $(1)/etc/init.d/dri-render-permissions", text)
        self.assertIn("$(INSTALL_DATA) ./files/etc/hotplug.d/drm/50-dri-render-permissions $(1)/etc/hotplug.d/drm/50-dri-render-permissions", text)
        self.assertIn("$(INSTALL_DATA) ./files/lib/dri-render-permissions.sh $(1)/lib/dri-render-permissions.sh", text)
        self.assertNotIn("postinst", text)
        self.assertNotIn("10001", text)

        for path in (LIB_SCRIPT, INIT_SCRIPT, HOTPLUG_SCRIPT):
            self.assertNotIn("10001", path.read_text(encoding="utf-8"), str(path))

    def test_shell_syntax(self):
        for script in (LIB_SCRIPT, INIT_SCRIPT, HOTPLUG_SCRIPT):
            result = subprocess.run(["sh", "-n", str(script)], text=True, capture_output=True)
            self.assertEqual(result.returncode, 0, f"{script}: {result.stderr}")

    def test_init_script_start_order_and_render_only_behavior(self):
        init_text = INIT_SCRIPT.read_text(encoding="utf-8")
        self.assertIn("START=98", init_text)
        self.assertIn("#!/bin/sh /etc/rc.common", init_text)

        self.group_file.write_text("root:x:0:\nrender:x:109:\n", encoding="utf-8")
        (self.dri_dir / "renderD128").touch()
        (self.dri_dir / "renderD129").touch()
        (self.dri_dir / "card0").touch()
        (self.dri_dir / "renderX").touch()

        for func in ("boot", "start"):
            self.log_file.unlink(missing_ok=True)
            runner = (
                f'. "{LIB_SCRIPT}"\n'
                f'eval "$(sed \'/^#!/d; /^\\. /d\' "{INIT_SCRIPT}")"\n'
                f'{func}\n'
            )
            result = subprocess.run(["sh", "-c", runner], env=self._base_env(), text=True, capture_output=True)
            self.assertEqual(result.returncode, 0, result.stderr)
            calls = self._calls()
            self.assertIn(f"chgrp render {self.dri_dir}/renderD128", calls)
            self.assertIn(f"chmod 0660 {self.dri_dir}/renderD128", calls)
            self.assertIn(f"chgrp render {self.dri_dir}/renderD129", calls)
            self.assertIn(f"chmod 0660 {self.dri_dir}/renderD129", calls)
            self.assertFalse(any("card0" in line for line in calls), calls)
            self.assertFalse(any("renderX" in line for line in calls), calls)

    def test_offline_rc_common_enable_without_host_lib(self):
        rc_common = ROOT / "package/base-files/files/etc/rc.common"
        functions_sh = ROOT / "package/base-files/files/lib/functions.sh"
        instroot = self.tmp / "rootfs"
        init_dir = instroot / "etc/init.d"
        init_dir.mkdir(parents=True)
        (instroot / "etc/rc.d").mkdir(parents=True)
        lib_dir = instroot / "lib"
        (lib_dir / "functions").mkdir(parents=True)
        (lib_dir / "functions.sh").write_text(functions_sh.read_text(encoding="utf-8"), encoding="utf-8")
        service_sh = ROOT / "package/base-files/files/lib/functions/service.sh"
        (lib_dir / "functions/service.sh").write_text(service_sh.read_text(encoding="utf-8"), encoding="utf-8")
        init_copy = init_dir / "dri-render-permissions"
        init_copy.write_text(INIT_SCRIPT.read_text(encoding="utf-8"), encoding="utf-8")
        init_copy.chmod(0o755)

        # Intentionally point DRI_RENDER_LIB to a non-existent file (simulating host build).
        env = os.environ.copy()
        env["IPKG_INSTROOT"] = str(instroot)
        env["DRI_RENDER_LIB"] = str(self.tmp / "does-not-exist.sh")

        result = subprocess.run(
            ["sh", str(rc_common), str(init_copy), "enable"],
            env=env,
            text=True,
            capture_output=True,
        )
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        symlink = instroot / "etc/rc.d/S98dri-render-permissions"
        self.assertTrue(symlink.is_symlink(), f"Expected symlink {symlink}")
        self.assertEqual(os.readlink(symlink), "../init.d/dri-render-permissions")

    def test_hotplug_script_filters_action_and_devname(self):
        self.group_file.write_text("root:x:0:\nrender:x:109:\n", encoding="utf-8")
        (self.dri_dir / "renderD128").touch()
        (self.dri_dir / "card0").touch()

        # ACTION=add on dri/renderD128 should apply permissions.
        env = self._base_env()
        env["ACTION"] = "add"
        env["DEVNAME"] = "dri/renderD128"
        result = subprocess.run(["sh", str(HOTPLUG_SCRIPT)], env=env, text=True, capture_output=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        calls = self._calls()
        self.assertIn(f"chgrp render {self.dri_dir}/renderD128", calls)
        self.assertIn(f"chmod 0660 {self.dri_dir}/renderD128", calls)

        # ACTION=remove should be ignored.
        self.log_file.unlink()
        env["ACTION"] = "remove"
        env["DEVNAME"] = "dri/renderD128"
        result = subprocess.run(["sh", str(HOTPLUG_SCRIPT)], env=env, text=True, capture_output=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self._calls(), [])

        # dri/card0 should be ignored.
        env["ACTION"] = "add"
        env["DEVNAME"] = "dri/card0"
        result = subprocess.run(["sh", str(HOTPLUG_SCRIPT)], env=env, text=True, capture_output=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self._calls(), [])

    def test_group_creation_when_missing_and_gid_free(self):
        self.group_file.write_text("root:x:0:\ninput:x:41:\n", encoding="utf-8")
        node = self.dri_dir / "renderD128"
        node.touch()

        result = subprocess.run(
            ["sh", "-c", f'. "{LIB_SCRIPT}" && apply_render_node_permissions "{node}"'],
            env=self._base_env(),
            text=True,
            capture_output=True,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        lines = self.group_file.read_text(encoding="utf-8").splitlines()
        self.assertIn("render:x:109:", lines)
        calls = self._calls()
        self.assertIn(f"lock {self.lock_file}", calls)
        self.assertIn(f"lock -u {self.lock_file}", calls)
        self.assertIn(f"chgrp render {node}", calls)
        self.assertIn(f"chmod 0660 {node}", calls)

    def test_group_missing_and_gid_occupied_fails_safely(self):
        original = "root:x:0:\nother:x:109:\n"
        self.group_file.write_text(original, encoding="utf-8")
        node = self.dri_dir / "renderD128"
        node.touch()

        result = subprocess.run(
            ["sh", "-c", f'. "{LIB_SCRIPT}" && apply_render_node_permissions "{node}"'],
            env=self._base_env(),
            text=True,
            capture_output=True,
        )
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(self.group_file.read_text(encoding="utf-8"), original)
        calls = self._calls()
        self.assertTrue(any(line.startswith("logger ") and "109" in line and "other" in line for line in calls), calls)
        self.assertFalse(any(line.startswith("chgrp ") for line in calls), calls)
        self.assertFalse(any(line.startswith("chmod ") for line in calls), calls)
        self.assertIn(f"lock -u {self.lock_file}", calls)

    def test_group_exists_with_different_gid_warns_and_keeps_existing(self):
        original = "root:x:0:\nrender:x:992:\n"
        self.group_file.write_text(original, encoding="utf-8")
        node = self.dri_dir / "renderD128"
        node.touch()

        result = subprocess.run(
            ["sh", "-c", f'. "{LIB_SCRIPT}" && apply_render_node_permissions "{node}"'],
            env=self._base_env(),
            text=True,
            capture_output=True,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.group_file.read_text(encoding="utf-8"), original)
        calls = self._calls()
        self.assertTrue(any(line.startswith("logger ") and "992" in line and "109" in line for line in calls), calls)
        self.assertIn(f"chgrp render {node}", calls)
        self.assertIn(f"chmod 0660 {node}", calls)

    def test_non_char_device_rejected_without_test_hook(self):
        self.group_file.write_text("root:x:0:\nrender:x:109:\n", encoding="utf-8")
        regular = self.dri_dir / "renderD128"
        regular.touch()
        env = self._base_env()
        env.pop("DRI_RENDER_IS_CHAR_DEVICE", None)

        result = subprocess.run(
            ["sh", "-c", f'. "{LIB_SCRIPT}" && apply_render_node_permissions "{regular}"'],
            env=env,
            text=True,
            capture_output=True,
        )
        self.assertNotEqual(result.returncode, 0)
        self.assertFalse(any(line.startswith("chgrp ") for line in self._calls()))


if __name__ == "__main__":
    unittest.main()
