#!/usr/bin/env python3
"""Synthetic r8 to current manager upgrade and rollback in an isolated guest."""

from __future__ import annotations

import json
import os
from pathlib import Path
import secrets
import sys
import time

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import common
import accept

REPO = HERE.parents[3]
WORK = Path(os.environ["EASYTIER_ACCEPT_WORK"]).resolve()
common.WORK = WORK
accept.WORK = WORK
R8_IMAGE = REPO / "tmp/easytier-web-manager-baseline/openwrt-x86-64-generic-ext4-combined-efi.r8.img.gz"
CANDIDATE_IMAGE = REPO / "bin/targets/x86/64/openwrt-x86-64-generic-ext4-combined-efi.img.gz"
common.CANDIDATE_IMG_GZ = CANDIDATE_IMAGE


def record(name: str, passed: bool, detail=None):
    result = "PASS" if passed else "FAIL"
    print(f"[{result}] {name}" + (f" {json.dumps(detail, ensure_ascii=False)}" if detail is not None else ""), flush=True)
    if not passed:
        raise RuntimeError("migration acceptance failed: " + name)


def guest(vm: common.GuestVM, command: str, timeout: int = 90) -> str:
    result = vm.cmd(command, timeout=timeout)
    if result["rc"] != 0:
        raise RuntimeError(f"guest command failed ({result['rc']}): {result['output'][:500]}")
    return result["output"]


def reboot_from_image(vm: common.GuestVM, image_path: str, timeout: int = 360, flags: str = ""):
    guest(vm, "true")
    vm.q.expect(r"root@[^#]+#", timeout=15)
    vm.q.sendline("sysupgrade " + (flags + " " if flags else "") + image_path)
    vm.wait_boot(wait_lan=True, timeout=timeout)


def stop_server(process):
    if not process:
        return
    process.terminate()
    try:
        process.wait(timeout=5)
    except Exception:
        process.kill()
        process.wait(timeout=5)


def main():
    os.umask(0o077)
    if os.getuid() == 0 or not os.environ.get("EASYTIER_ACCEPT_WORK"):
        raise RuntimeError("run through run-isolated.sh in its private lab namespace")
    if not R8_IMAGE.is_file() or not CANDIDATE_IMAGE.is_file():
        raise RuntimeError("saved r8 and candidate EFI images are required")

    password = "Synthetic-R8-" + secrets.token_urlsafe(12)
    legacy_secret = "synthetic-r8-secret-" + secrets.token_hex(12)
    legacy_source = common.build_toml(
        "synthetic-r8", "10.149.0.1/24", "synthetic-r8-network", legacy_secret,
        dev_name="et_r8synthetic", listen_port=11050,
    )
    raw = WORK / "disks/r8.raw"
    disk = WORK / "disks/r8-router.qcow2"
    vars_fd = WORK / "disks/r8-router-vars.fd"
    common.prepare_raw_image(R8_IMAGE, raw)
    common.create_overlay_disk(raw, disk)
    common.copy_ovmf_vars(vars_fd)
    router = common.GuestVM("r8_migration_router", disk, vars_fd, "tap1lan", "tap1wan", "52:54:00:73:21", allow_reboot=True)
    browser = None
    candidate_server = None
    r8_server = None
    backup_server = None
    backup_copy = WORK / "r8-synthetic-backup.tar.gz"
    try:
        router.start()
        common.configure_vm_network(router, "r8-migration", "192.168.5.1", "198.51.100.10", root_pass=password)
        old_packages = guest(router, "opkg list-installed | grep -E '^(easytier-noweb|luci-app-easytier) -' | sort")
        record("booted the saved r8 firmware with the old UI package", "luci-app-easytier -" in old_packages, old_packages)

        router.put_file("/etc/easytier/config.toml", legacy_source, "0600")
        guest(router, "/etc/init.d/easytier stop >/dev/null 2>&1 || true; /etc/init.d/easytier disable >/dev/null 2>&1 || true")
        backup = guest(router, "sysupgrade -b /tmp/easytier-r8-synthetic-backup.tar.gz && tar -tzf /tmp/easytier-r8-synthetic-backup.tar.gz | grep '^etc/easytier/config[.]toml$'")
        record("r8 sysupgrade backup contains the synthetic legacy TOML", "etc/easytier/config.toml" in backup, backup)
        receiver = f"""from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
target = Path({json.dumps(str(backup_copy))})
class Handler(BaseHTTPRequestHandler):
 def do_POST(self):
  size = int(self.headers.get('Content-Length', '0'))
  if self.path != '/backup' or size < 1 or size > 10000000:
   self.send_error(400); return
  body = self.rfile.read(size)
  if len(body) != size:
   self.send_error(400); return
  target.write_bytes(body)
  self.send_response(201); self.end_headers()
 def do_GET(self):
  if self.path != '/backup' or not target.is_file():
   self.send_error(404); return
  body = target.read_bytes()
  self.send_response(200); self.send_header('Content-Length', str(len(body))); self.end_headers(); self.wfile.write(body)
 def log_message(self, fmt, *args): pass
HTTPServer(('192.168.5.91', 8082), Handler).serve_forever()
"""
        backup_server = common.start_peer_bg("admin", ["python3", "-u", "-c", receiver], WORK / "logs/backup-transfer.log")
        guest(router, "wget -q --post-file=/tmp/easytier-r8-synthetic-backup.tar.gz -O /dev/null http://192.168.5.91:8082/backup", timeout=60)
        record("synthetic rollback backup is stored outside the flash disk", backup_copy.is_file() and backup_copy.stat().st_size > 0,
               {"stored":backup_copy.is_file(), "size":backup_copy.stat().st_size if backup_copy.is_file() else 0})

        candidate_server = common.start_peer_bg("admin", [
            "python3", "-m", "http.server", "8080", "--bind", "192.168.5.91", "--directory", str(CANDIDATE_IMAGE.parent)
        ], WORK / "logs/candidate-http.log")
        guest(router, "wget -q -O /tmp/easytier-candidate.img.gz http://192.168.5.91:8080/" + CANDIDATE_IMAGE.name, timeout=120)
        reboot_from_image(router, "/tmp/easytier-candidate.img.gz")
        installed = guest(router, "opkg list-installed | grep -E '^(easytier-manager|easytier-noweb|luci-app-easytier-manager|luci-app-easytier) -' | sort")
        record("r8 to candidate sysupgrade installs the manager packages and removes the old UI",
               "easytier-manager -" in installed and "luci-app-easytier-manager -" in installed and "luci-app-easytier -" not in installed,
               installed)
        preserved = guest(router, "test -s /etc/easytier/config.toml && grep -q 'synthetic-r8-network' /etc/easytier/config.toml && ls -ln /etc/easytier/config.toml | awk '{print $1 \":\" $3 \":\" $4}'")
        record("legacy configuration survives the real image sysupgrade without being printed", preserved.strip() == "-rw-------:0:0", preserved.strip())

        browser = common.AdminBrowser("easytier-r8-migration-" + secrets.token_hex(4))
        browser.open("http://192.168.5.1/cgi-bin/luci/")
        guest(router, "uci set luci.main.lang='en' && uci commit luci")
        login = accept.browser_login(browser, password)
        record("real browser reaches the new LuCI manager after r8 upgrade", "admin/vpn/easytier-manager" in login["url"] and not login["errors"], login)
        created = accept.browser_create(browser, {
            "id": "net_r8", "label": "Synthetic r8", "name": "synthetic-r8",
            "secret": "synthetic-empty-draft", "address": "10.150.0.1/24", "device": "et_net_r8",
            "rpc_port": 15910, "listen_port": 11060, "peer": "",
        })
        record("browser creates the target draft for legacy takeover", not created["failed"], created["status"])
        imported = accept.json_result(browser.code("""async page => {
  await page.evaluate(() => { window.confirm = () => true; });
  await page.locator('#etm-picker').selectOption('net_r8');
  await page.locator('#etm-status').evaluate(el => { el.textContent = 'pending'; });
  await page.locator('#etm-import').click();
  await page.waitForFunction(() => (document.querySelector('#etm-status')?.innerText || '') !== 'pending', null, {timeout:20000});
  const source = await page.locator('#etm-source').inputValue();
  return JSON.stringify({network:source.includes('synthetic-r8-network'), secret:source.includes('synthetic-r8-secret-'),
    secretInStatus:(await page.locator('#etm-status').innerText()).includes('synthetic-r8-secret-')});
}""", "r8-import.js", timeout=30))
        record("browser imports the synthetic r8 config into its editor without exposing the secret in status",
               imported.get("network") is True and imported.get("secret") is True and imported.get("secretInStatus") is False, imported)
        applied = accept.browser_apply(browser, True)
        active_mode = guest(router, "ls -ln /etc/easytier-manager/active/net_r8.toml | awk '{print $1 \":\" $3 \":\" $4}' && grep -q 'synthetic-r8-network' /etc/easytier-manager/active/net_r8.toml")
        record("browser takeover applies the imported config with root-only active permissions",
               applied["completed"] and not applied["failed"] and "-rw-------:0:0" in active_mode,
               {"completed":applied["completed"], "status":applied["status"], "mode":active_mode.strip()})

        r8_server = common.start_peer_bg("admin", [
            "python3", "-m", "http.server", "8081", "--bind", "192.168.5.91", "--directory", str(R8_IMAGE.parent)
        ], WORK / "logs/r8-http.log")
        r8_server_ready = False
        for _ in range(50):
            probe = common.run_in_peer("admin", [
                "python3", "-c",
                "import socket; s=socket.create_connection(('192.168.5.91', 8081), timeout=1); "
                "s.sendall(b'HEAD / HTTP/1.0\\r\\nHost: test\\r\\n\\r\\n'); "
                "assert s.recv(64).startswith(b'HTTP/1.0 200'); s.close()",
            ], timeout=3)
            if probe.returncode == 0:
                r8_server_ready = True
                break
            if r8_server.poll() is not None:
                break
            time.sleep(0.1)
        if not r8_server_ready:
            raise RuntimeError("the isolated r8 image server did not start: " +
                               (WORK / "logs/r8-http.log").read_text(errors="replace"))
        guest(router, "wget -q -O /tmp/easytier-r8.img.gz http://192.168.5.91:8081/" + R8_IMAGE.name, timeout=120)
        reboot_from_image(router, "/tmp/easytier-r8.img.gz", flags="-F")
        rolled_back = guest(router, "opkg list-installed | grep -E '^(easytier-noweb|luci-app-easytier|luci-app-easytier-manager) -' | sort")
        record("candidate firmware can be force-flashed back to r8 in the isolated VM",
               "luci-app-easytier -" in rolled_back and "luci-app-easytier-manager -" not in rolled_back,
               rolled_back)
        guest(router, "wget -q -O /tmp/easytier-r8-synthetic-backup.tar.gz http://192.168.5.91:8082/backup", timeout=60)
        guest(router, "sysupgrade -r /tmp/easytier-r8-synthetic-backup.tar.gz")
        restored = guest(router, "test -s /etc/easytier/config.toml && grep -q 'synthetic-r8-network' /etc/easytier/config.toml && ls -ln /etc/easytier/config.toml | awk '{print $1 \":\" $3 \":\" $4}'")
        record("r8 rollback restores only the saved synthetic legacy config", restored.strip() == "-rw-------:0:0", restored.strip())
    finally:
        if browser:
            browser.close()
        stop_server(candidate_server)
        stop_server(r8_server)
        stop_server(backup_server)
        router.close()
        backup_copy.unlink(missing_ok=True)


if __name__ == "__main__":
    try:
        main()
    except Exception as error:
        print(f"[FAIL] {error}", flush=True)
        raise
