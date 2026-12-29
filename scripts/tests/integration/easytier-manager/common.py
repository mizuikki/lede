#!/usr/bin/env python3
"""Shared helpers for isolated dual-VM acceptance suites."""

from __future__ import annotations

import base64
import json
import os
from pathlib import Path
import shlex
import shutil
import subprocess
import time
import termios
import uuid

import pexpect

REPO = Path(__file__).resolve().parents[4]
WORK = Path(os.environ.get("EASYTIER_ACCEPT_WORK", REPO / "tmp/easytier-web-manager-acceptance")).resolve()
CANDIDATE_IMG_GZ = REPO / "bin/targets/x86/64/openwrt-x86-64-generic-ext4-combined-efi.img.gz"
NODE_BIN = os.environ.get("LAB_NODE_BIN") or shutil.which("node") or "/usr/bin/node"
PW_CLI = os.environ.get("LAB_PW_CLI") or shutil.which("playwright-cli")


def load_peer(name: str) -> tuple[int, str]:
    pid_s, inode = (WORK / f"{name}.peer").read_text().strip().split()
    return int(pid_s), inode


def run_in_peer(name: str, argv: list[str], timeout: int = 60, env_extra: dict | None = None,
                cwd: Path | None = None) -> subprocess.CompletedProcess:
    pid, inode = load_peer(name)
    cur = subprocess.check_output(["sudo", "-n", "readlink", f"/proc/{pid}/ns/net"], text=True).strip()
    assert cur == inode, f"peer {name} netns changed"
    bdir = WORK / "browser"
    bdir.mkdir(mode=0o700, exist_ok=True)
    (bdir / "config").mkdir(mode=0o700, exist_ok=True)
    (bdir / "cache").mkdir(mode=0o700, exist_ok=True)
    env_args = [
        f"HOME={bdir}",
        f"XDG_CONFIG_HOME={bdir}/config",
        f"XDG_CACHE_HOME={bdir}/cache",
        f"PATH={os.path.dirname(NODE_BIN)}:/usr/local/bin:/usr/bin:/bin",
    ]
    if env_extra:
        for k, v in env_extra.items():
            env_args.append(f"{k}={v}")
    cmd = [
        "sudo", "-n", "nsenter", "-t", str(pid), "-n",
        "setpriv", f"--reuid={os.getuid()}", f"--regid={os.getgid()}", "--init-groups", "--no-new-privs",
        "env", "-i", *env_args, *argv,
    ]
    return subprocess.run(cmd, cwd=cwd or WORK, capture_output=True, text=True, timeout=timeout)


def run_in_peer_root(name: str, argv: list[str], timeout: int = 60) -> subprocess.CompletedProcess:
    """Run one synthetic packet probe as root inside its disposable test netns."""
    pid, inode = load_peer(name)
    cur = subprocess.check_output(["sudo", "-n", "readlink", f"/proc/{pid}/ns/net"], text=True).strip()
    assert cur == inode, f"peer {name} netns changed"
    return subprocess.run(["sudo", "-n", "nsenter", "-t", str(pid), "-n", *argv],
                          capture_output=True, text=True, timeout=timeout)


def start_peer_bg(name: str, argv: list[str], log_path: Path) -> subprocess.Popen:
    pid, inode = load_peer(name)
    cur = subprocess.check_output(["sudo", "-n", "readlink", f"/proc/{pid}/ns/net"], text=True).strip()
    assert cur == inode, f"peer {name} netns changed"
    cmd = [
        "sudo", "-n", "nsenter", "-t", str(pid), "-n",
        "setpriv", f"--reuid={os.getuid()}", f"--regid={os.getgid()}", "--init-groups", "--no-new-privs",
        *argv,
    ]
    log_path.parent.mkdir(parents=True, exist_ok=True)
    log_f = log_path.open("w")
    proc = subprocess.Popen(cmd, stdout=log_f, stderr=subprocess.STDOUT)
    proc._log_f = log_f
    proc._log_path = log_path
    return proc


def stop_peer_bg(proc: subprocess.Popen | None) -> None:
    if not proc:
        return
    try:
        proc.terminate()
        try:
            proc.wait(timeout=5)
        except Exception:
            proc.kill()
            proc.wait(timeout=5)
    finally:
        log_f = getattr(proc, "_log_f", None)
        if log_f:
            try:
                log_f.close()
            except Exception:
                pass
            proc._log_f = None


def wait_peer_http_ready(name: str, proc: subprocess.Popen, url: str, expected_size: int | None = None,
                         timeout: float = 10.0, interval: float = 0.1) -> dict:
    """Wait until an ephemeral HTTP server inside a peer netns serves url."""
    deadline = time.monotonic() + timeout
    log_path = getattr(proc, "_log_path", None)
    probe_code = (
        "import json, sys, urllib.request\n"
        "req = urllib.request.Request(sys.argv[1], method='HEAD')\n"
        "with urllib.request.urlopen(req, timeout=2) as resp:\n"
        "    print(json.dumps({'status': resp.status, 'content_length': resp.headers.get('Content-Length')}))\n"
    )
    last_error = ""
    while time.monotonic() < deadline:
        rc = proc.poll()
        if rc is not None:
            log_tail = ""
            if log_path and Path(log_path).is_file():
                log_tail = Path(log_path).read_text(errors="replace")[-1000:]
            raise RuntimeError(f"peer {name} HTTP server exited early (rc={rc}) for {url}: {log_tail}")
        res = run_in_peer(name, ["python3", "-c", probe_code, url], timeout=5)
        if res.returncode == 0:
            try:
                info = json.loads(res.stdout.strip())
            except Exception:
                info = {"status": 0, "raw": res.stdout.strip()}
            status = info.get("status")
            content_length = info.get("content_length")
            if status == 200:
                if expected_size is not None:
                    if str(content_length) != str(expected_size):
                        raise RuntimeError(
                            f"peer {name} HTTP server Content-Length mismatch for {url}: "
                            f"got {content_length!r}, expected {expected_size}"
                        )
                return info
            last_error = f"unexpected HTTP status: {info!r}"
        else:
            last_error = (res.stderr or res.stdout).strip()
        time.sleep(interval)
    log_tail = ""
    if log_path and Path(log_path).is_file():
        log_tail = Path(log_path).read_text(errors="replace")[-1000:]
    raise RuntimeError(
        f"Timed out waiting for peer {name} HTTP server {url} after {timeout:.1f}s; "
        f"last_error={last_error!r}; log={log_tail!r}"
    )


def prepare_raw_image(gz_path: Path, raw_path: Path):
    if raw_path.exists() and raw_path.stat().st_size > 100 * 1024 * 1024:
        return
    raw_path.parent.mkdir(parents=True, exist_ok=True)
    res = subprocess.run(f"gzip -dc {shlex.quote(str(gz_path))} > {shlex.quote(str(raw_path))}", shell=True)
    if res.returncode not in (0, 2) or not raw_path.exists() or raw_path.stat().st_size < 100 * 1024 * 1024:
        raw_path.unlink(missing_ok=True)
        raise RuntimeError(f"gzip decompression failed ({res.returncode}) for {gz_path}")


def create_overlay_disk(base_raw: Path, qcow2_path: Path):
    if qcow2_path.exists():
        qcow2_path.unlink()
    subprocess.run(
        ["qemu-img", "create", "-f", "qcow2", "-F", "raw", "-b", str(base_raw), str(qcow2_path)],
        check=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
    )


def create_standalone_disk(base_raw: Path, qcow2_path: Path):
    """Create a standalone qcow2 (required for sysupgrade which rewrites partitions)."""
    if qcow2_path.exists():
        qcow2_path.unlink()
    subprocess.run(
        ["qemu-img", "convert", "-f", "raw", "-O", "qcow2", str(base_raw), str(qcow2_path)],
        check=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
    )


def copy_ovmf_vars(vars_path: Path):
    shutil.copy2("/usr/share/OVMF/OVMF_VARS_4M.fd", vars_path)


class GuestVM:
    def __init__(self, name: str, disk: Path, vars_fd: Path, tap_lan: str, tap_wan: str,
                 mac_prefix: str, mem_mb: int = 1536, smp: int = 2, allow_reboot: bool = False):
        self.name = name
        self.disk = disk
        self.vars_fd = vars_fd
        self.tap_lan = tap_lan
        self.tap_wan = tap_wan
        self.mac_prefix = mac_prefix
        self.mem_mb = mem_mb
        self.smp = smp
        self.allow_reboot = allow_reboot
        self.q = None
        (WORK / "logs").mkdir(parents=True, exist_ok=True)
        self.log = (WORK / f"logs/{name}.serial.log").open("a")

    def start(self, wait_lan: bool = True):
        args = [
            "-machine", "q35,accel=kvm",
            "-cpu", "host",
            "-smp", str(self.smp),
            "-m", str(self.mem_mb),
            "-display", "none",
            "-serial", "stdio",
            "-monitor", "none",
            "-drive", "if=pflash,format=raw,readonly=on,file=/usr/share/OVMF/OVMF_CODE_4M.fd",
            "-drive", f"if=pflash,format=raw,file={self.vars_fd}",
            "-drive", f"if=none,id=disk,format=qcow2,file={self.disk}",
            "-device", "virtio-blk-pci,drive=disk,bootindex=1,addr=0x5",
            "-netdev", f"tap,id=lan,ifname={self.tap_lan},script=no,downscript=no",
            "-device", f"virtio-net-pci,netdev=lan,mac={self.mac_prefix}:01,addr=0x2",
            "-netdev", f"tap,id=wan,ifname={self.tap_wan},script=no,downscript=no",
            "-device", f"virtio-net-pci,netdev=wan,mac={self.mac_prefix}:02,addr=0x3",
        ]
        if not self.allow_reboot:
            args.insert(10, "-no-reboot")
        self.q = pexpect.spawn(
            "/usr/bin/qemu-system-x86_64",
            args,
            encoding="utf-8",
            codec_errors="replace",
            timeout=150,
            maxread=65536,
        )
        self.q.logfile = self.log
        self.wait_boot(wait_lan=wait_lan)

    def wait_boot(self, wait_lan: bool = True, timeout: int = 180):
        deadline = time.monotonic() + timeout
        idx = self.q.expect(["Please press Enter", r"root@[^#]+#"], timeout=timeout)
        if idx == 0:
            # The console activation prompt is printed before the shell tty is
            # fully ready on some boots; retry until the shell prompt appears.
            prompt_deadline = min(deadline, time.monotonic() + 75)
            while True:
                self.q.sendline("")
                try:
                    self.q.expect(r"root@[^#]+#", timeout=2)
                    break
                except pexpect.TIMEOUT:
                    if time.monotonic() >= prompt_deadline:
                        raise RuntimeError(f"{self.name} shell prompt did not appear after console activation")
        else:
            self.q.expect(r"root@[^#]+#", timeout=max(15, min(60, int(deadline - time.monotonic()))))
        # Late kernel/service messages can interleave serial output right after
        # the first shell prompt. Wait for a quiet window before issuing probes.
        quiet_since = time.monotonic()
        while time.monotonic() - quiet_since < 2.5:
            if time.monotonic() > deadline:
                raise RuntimeError(f"{self.name} boot console did not settle")
            try:
                data = self.q.read_nonblocking(size=65536, timeout=0.2)
                if data:
                    quiet_since = time.monotonic()
            except pexpect.TIMEOUT:
                continue
            except pexpect.EOF as error:
                raise RuntimeError(f"{self.name} console closed while booting") from error
        self.q.sendline("")
        self.q.expect(r"root@[^#]+#", timeout=30)
        self.cmd(":")
        if wait_lan:
            res = self.cmd(
                "for n in $(seq 1 90); do ip -4 addr show br-lan 2>/dev/null | grep -q 'inet ' && exit 0; sleep 1; done; exit 1",
                timeout=100,
            )
            if res["rc"] != 0:
                raise RuntimeError(f"{self.name} LAN readiness failed: {res['output']}")

    def reboot(self, wait_lan: bool = True, timeout: int = 300):
        self.cmd("sync", timeout=30)
        self.q.expect(r"root@[^#]+#", timeout=15)
        self.q.sendline("reboot")
        self.q.expect("reboot: Restarting system", timeout=120)
        self.wait_boot(wait_lan=wait_lan, timeout=timeout)

    def cmd(self, command: str, timeout: int = 90) -> dict:
        if len(command.encode()) > 240 or "\n" in command:
            b64 = base64.b64encode(command.encode()).decode()
            tmp = f"/tmp/cmd_{uuid.uuid4().hex}.sh"
            self._write_b64(tmp, b64)
            try:
                return self.cmd(f"sh {tmp}", timeout=timeout)
            finally:
                self.cmd(f"rm -f {tmp}", timeout=30)
        marker = "ETACC" + uuid.uuid4().hex
        self.q.sendline(
            "sh -c " + shlex.quote(command)
            + f' 2>&1 | sed "s/^/__O__ /"; rc=$?; printf "\\n{marker}:%s\\n" "$rc"'
        )
        # Note: busybox ash pipe exit code is right-hand side; avoid pipe masking rc!
        # Let's actually use a temp file or direct exec without pipe.
        raise AssertionError("unreachable")

    def _run_direct(self, command: str, timeout: int = 90) -> dict:
        if len(command.encode()) > 220 or "\n" in command:
            b64 = base64.b64encode(command.encode()).decode()
            tmp = f"/tmp/cmd_{uuid.uuid4().hex}.sh"
            self._write_b64(tmp, b64)
            try:
                return self._run_direct(f"sh {tmp}", timeout=timeout)
            finally:
                self._run_direct(f"rm -f {tmp}", timeout=30)
        tag = uuid.uuid4().hex
        b_mark = f"ETB{tag}"
        e_mark = f"ETE{tag}"
        self.q.sendline(
            f'printf "\\n{b_mark}\\n"; sh -c ' + shlex.quote(command)
            + f'; rc=$?; printf "\\n{e_mark}:%s\\n" "$rc"'
        )
        self.q.expect(e_mark + r":([0-9]+)\r*\n", timeout=timeout)
        raw = self.q.before
        # Keep ONLY output after the LAST occurrence of b_mark on its own line (ignoring command echo)
        idx = raw.rfind(b_mark)
        if idx != -1:
            after = raw[idx + len(b_mark):]
            after = after.lstrip("\r\n")
        else:
            after = raw
        lines = [ln.rstrip("\r") for ln in after.splitlines()]
        return {"rc": int(self.q.match.group(1)), "output": "\n".join(lines).strip()}

    def _write_b64(self, remote_path: str, b64: str):
        self.q.sendline(f"cat <<'EOF_B64' | base64 -d > {shlex.quote(remote_path)}")
        encoded_lines = [b64[i:i + 100] for i in range(0, len(b64), 100)]
        for i in range(0, len(encoded_lines), 20):
            self.q.send("\n".join(encoded_lines[i:i + 20]) + "\n")
        self.q.sendline("EOF_B64")
        self.q.expect(r"root@[^#]+#", timeout=60)

    def put_file(self, remote_path: str, content: str, mode: str = "0644"):
        self.cmd(f"mkdir -p $(dirname {shlex.quote(remote_path)})")
        b64 = base64.b64encode(content.encode()).decode()
        self._write_b64(remote_path, b64)
        res = self.cmd(f"chmod {mode} {shlex.quote(remote_path)} && test -f {shlex.quote(remote_path)}")
        if res["rc"] != 0:
            raise RuntimeError(f"put_file {remote_path} failed: {res['output']}")

    def _send_serial_intr(self) -> None:
        """Send Ctrl-C bytes through the pty without signalling the QEMU host process."""
        attrs = termios.tcgetattr(self.q.child_fd)
        raw = list(attrs)
        raw[3] = attrs[3] & ~termios.ISIG
        termios.tcsetattr(self.q.child_fd, termios.TCSANOW, raw)
        try:
            self.q.sendintr()
        finally:
            termios.tcsetattr(self.q.child_fd, termios.TCSANOW, attrs)

    def recover_console(self, timeout: int = 12) -> bool:
        """Interrupt a timed-out probe and verify the guest shell is responsive.

        A serial timeout can leave the old foreground command and queued input
        behind. Send Ctrl-C bytes until the shell prompt returns, then verify a
        marker round trip before allowing another probe. Never treats a timeout
        as a successful business result.
        """
        if self.q is None:
            return False
        deadline = time.monotonic() + max(1, int(timeout))
        try:
            self._send_serial_intr()
            while time.monotonic() < deadline:
                try:
                    self.q.expect(r"root@[^#]+#", timeout=1)
                    break
                except pexpect.TIMEOUT:
                    self._send_serial_intr()
                    continue
            else:
                return False
            remaining = max(1.0, min(5.0, deadline - time.monotonic()))
            result = self._run_direct(":", timeout=max(1, int(remaining)))
            return result.get("rc") == 0
        except Exception:
            return False

    def poweroff(self):
        if self.q is None:
            return
        try:
            self.cmd("sync", timeout=20)
            self.q.sendline("poweroff")
            self.q.expect(pexpect.EOF, timeout=45)
        except Exception:
            pass
        finally:
            try:
                self.q.close(force=True)
            except Exception:
                pass
            self.q = None

    def close(self):
        self.poweroff()
        try:
            self.log.close()
        except Exception:
            pass


# Alias clean cmd implementation
GuestVM.cmd = GuestVM._run_direct


class AdminBrowser:
    def __init__(self, session_name: str = "etacc"):
        self.session = session_name
        self.bdir = WORK / "browser"
        self.bdir.mkdir(mode=0o700, exist_ok=True)
        if not PW_CLI:
            raise RuntimeError("playwright-cli not found in PATH")
        self.pw_real = str(Path(PW_CLI).resolve())

    def call(self, *args: str, timeout: int = 90) -> str:
        res = run_in_peer("admin", [NODE_BIN, self.pw_real, f"-s={self.session}", *args], timeout=timeout, cwd=self.bdir)
        if res.returncode != 0:
            raise RuntimeError(f"playwright-cli {args} failed ({res.returncode}): {res.stdout}\n{res.stderr}")
        return res.stdout

    def open(self, url: str):
        return self.call("open", url, "--browser=chrome", f"--profile={self.bdir}/{self.session}-profile")

    def code(self, js: str, name: str = "op.js", timeout: int = 90) -> str:
        f = self.bdir / name
        f.write_text(js)
        return self.call("run-code", f"--filename={name}", timeout=timeout)

    def close(self):
        try:
            run_in_peer("admin", [NODE_BIN, self.pw_real, f"-s={self.session}", "close"], timeout=20, cwd=self.bdir)
        except Exception:
            pass


def wait_for(fn, timeout: float = 30.0, interval: float = 0.5, desc: str = "condition"):
    deadline = time.monotonic() + timeout
    last = None
    while time.monotonic() < deadline:
        last = fn()
        if last:
            return last
        time.sleep(interval)
    raise RuntimeError(f"Timed out waiting for {desc}; last={last!r}")


def build_toml(instance_name: str, ipv4: str, net_name: str, net_secret: str,
               peer_host: str | None = None, dev_name: str | None = "easytier0",
               no_tun: bool = False, allow_src: str | None = None,
               allow_dst: str | None = None, allow_port: str | None = None,
               socket_mark: int | None = 255, extra_comments: list[str] | None = None,
               listen_port: int = 11010) -> str:
    lines = [
        f'instance_name = "{instance_name}"',
        f'hostname = "{instance_name}"',
        f'ipv4 = "{ipv4}"',
        "dhcp = false",
        f'listeners = ["tcp://0.0.0.0:{listen_port}", "udp://0.0.0.0:{listen_port}"]',
        "exit_nodes = []",
        "proxy_network = []",
        "port_forward = []",
        "",
        "[network_identity]",
        f'network_name = "{net_name}"',
        f'network_secret = "{net_secret}"',
        "",
    ]
    if peer_host:
        lines += [
            "[[peer]]",
            f'uri = "tcp://{peer_host}:11010"',
            "",
            "[[peer]]",
            f'uri = "udp://{peer_host}:11010"',
            "",
        ]
    lines += [
        "[secure_mode]",
        "enabled = true",
        "",
        "[flags]",
        "private_mode = true",
        "enable_ipv6 = false",
        "enable_encryption = true",
    ]
    if extra_comments:
        lines.extend(extra_comments)
    if dev_name is not None:
        lines.append(f'dev_name = "{dev_name}"')
    if socket_mark is not None:
        lines.append(f"socket_mark = {socket_mark}")
    lines += [
        "proxy_forward_by_system = true",
        "enable_exit_node = false",
        f"no_tun = {'true' if no_tun else 'false'}",
        "use_smoltcp = false",
        "accept_dns = false",
        "disable_upnp = true",
        "enable_kcp_proxy = false",
        "enable_quic_proxy = false",
        "disable_kcp_input = true",
        "disable_quic_input = true",
    ]
    if allow_src and allow_dst and allow_port:
        lines += [
            "",
            "[[acl.acl_v1.chains]]",
            'name = "inbound"',
            "chain_type = 1",
            "enabled = true",
            "default_action = 2",
            "",
            "[[acl.acl_v1.chains.rules]]",
            'name = "allow-http"',
            "priority = 1000",
            "enabled = true",
            "protocol = 1",
            f'source_ips = ["{allow_src}"]',
            f'destination_ips = ["{allow_dst}"]',
            f'ports = ["{allow_port}"]',
            "action = 1",
            "stateful = true",
            "",
            "[[acl.acl_v1.chains]]",
            'name = "outbound"',
            "chain_type = 2",
            "enabled = true",
            "default_action = 1",
            "",
            "[[acl.acl_v1.chains]]",
            'name = "forward"',
            "chain_type = 3",
            "enabled = true",
            "default_action = 2",
        ]
    return "\n".join(lines) + "\n"


def configure_vm_network(vm: GuestVM, hostname: str, lan_ip: str, wan_ip: str, wan_peer_ip: str | None = None,
                         root_pass: str | None = None):
    script = f"""set -eu
uci set system.@system[0].hostname='{hostname}'
uci commit system
/etc/init.d/system reload >/dev/null 2>&1 || true
uci set network.lan.ipaddr='{lan_ip}'
uci set network.lan.netmask='255.255.255.0'
uci set network.wan.proto='static'
uci set network.wan.ipaddr='{wan_ip}'
uci set network.wan.netmask='255.255.255.0'
"""
    if wan_peer_ip:
        script += f"uci set network.wan.gateway='{wan_peer_ip}'\n"
    if root_pass:
        script += f"printf '%s\\n%s\\n' {shlex.quote(root_pass)} {shlex.quote(root_pass)} | passwd root >/dev/null 2>&1\n"
    script += """uci commit network
/etc/init.d/network reload
for n in $(seq 1 30); do
    ip -4 addr show dev eth1 2>/dev/null | grep -q 'inet ' && break
    sleep 1
done
uci -q delete firewall.lab_wan_et || true
uci set firewall.lab_wan_et=rule
uci set firewall.lab_wan_et.name='lab_wan_et'
uci set firewall.lab_wan_et.src='wan'
uci set firewall.lab_wan_et.proto='tcp udp'
uci set firewall.lab_wan_et.dest_port='11010'
uci set firewall.lab_wan_et.target='ACCEPT'
uci commit firewall
/etc/init.d/firewall reload >/dev/null 2>&1 || /etc/init.d/firewall restart >/dev/null 2>&1
"""
    res = vm.cmd(script, timeout=90)
    if res["rc"] != 0:
        raise RuntimeError(f"configure_vm_network failed on {hostname}: {res['output']}")
