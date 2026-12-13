"""Local KVM harness. Unix control socket and all packets stay inside the lab."""
import argparse
import json
import os
from pathlib import Path
import shlex
import shutil
import socket
import subprocess
import sys
import time
import uuid

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[3]


def run(argv, **kwargs):
    return subprocess.run(argv, check=True, **kwargs)


def request(work, payload):
    with socket.socket(socket.AF_UNIX) as s:
        s.settimeout(240)
        s.connect(str(work / 'control.sock'))
        s.sendall(json.dumps(payload).encode() + b'\n')
        data = b''
        while not data.endswith(b'\n'):
            chunk = s.recv(65536)
            if not chunk:
                raise RuntimeError('controller closed connection')
            data += chunk
        result = json.loads(data)
        if 'error' in result:
            raise RuntimeError(result['error'])
        return result


def doctor():
    assert os.getuid() != 0, 'run driver as ordinary user'
    for name in ('qemu-system-x86_64', 'qemu-img', 'ip', 'nsenter', 'unshare', 'setpriv', 'sudo'):
        assert shutil.which(name), name
    import pexpect  # noqa: F401
    run(['sudo', '-n', 'true'])
    assert os.access('/dev/kvm', os.R_OK | os.W_OK)
    for p in ('/usr/share/OVMF/OVMF_CODE_4M.fd', '/usr/share/OVMF/OVMF_VARS_4M.fd'):
        assert Path(p).is_file(), p
    assert shutil.disk_usage(ROOT).free > 12 * 1024**3
    print('KVM, tools, noninteractive sudo, OVMF and disk space available')


class Controller:
    def __init__(self, work):
        import pexpect
        self.work = work
        self.peers = {}
        self.processes = []
        self.background = {}
        for line in (work / 'peers').read_text().splitlines():
            role, pid, inode = line.split()
            self.peers[role] = (int(pid), inode)
        assert not subprocess.check_output(['ip', 'route', 'show', 'default'])
        assert {name for _, name in socket.if_nameindex()} == {'lo', 'taplan', 'tapwan', 'swlan', 'swwan',
                                                             'vadmin', 'vordinary', 'vserver', 'vupstream', 'voutside', 'swtun', 'taptun', 'voverlay'}
        settings=json.loads((work/'settings.json').read_text()) if (work/'settings.json').exists() else {'cpus':4,'memory':4096}
        assert settings['cpus'] in (2,4) and settings['memory'] in (2048,4096)
        args = ['-machine', 'q35,accel=kvm', '-cpu', 'host', '-smp', str(settings['cpus']), '-m', str(settings['memory']),
                '-display', 'none', '-serial', 'stdio', '-monitor', 'none', '-no-reboot',
                '-drive', 'if=pflash,format=raw,readonly=on,file=/usr/share/OVMF/OVMF_CODE_4M.fd',
                '-drive', f'if=pflash,format=raw,file={work}/vars.fd',
                '-drive', f'if=none,id=disk,format=qcow2,file={work}/run.qcow2',
                '-device', 'virtio-blk-pci,drive=disk,bootindex=1,addr=0x5']
        for addr, (side, mac) in enumerate((('lan', '02:00:00:00:01:01'), ('wan', '02:00:00:00:02:01'), ('tun', '02:00:00:00:03:01')), start=2):
            if settings.get('secondary'):
                mac={'lan':'02:00:00:00:11:01','wan':'02:00:00:00:12:01','tun':'02:00:00:00:13:01'}[side]
            args += ['-netdev', f'tap,id={side},ifname=tap{side},script=no,downscript=no',
                     '-device', f'virtio-net-pci,netdev={side},mac={mac},addr=0x{addr}']
        probe_code = """import socket,time,json
endpoints=[('198.51.100.2',18090),('198.51.100.2',18091),('192.0.2.1',5001),('2001:db8:2::2',18090)]
while True:
 for host,port in endpoints:
  t=time.monotonic()
  try:
   with socket.create_connection((host,port),timeout=.03): accepted=True
  except OSError: accepted=False
  print(json.dumps({'time':t,'host':host,'port':port,'accepted':accepted}),flush=True)
 time.sleep(.05)
"""
        self.peer('outside', ['python3','-u','-c',probe_code], True)
        self.q = pexpect.spawn('/usr/bin/qemu-system-x86_64', args, encoding='utf-8',
                               codec_errors='replace', timeout=120, maxread=65536)
        self.log = (work / 'logs/serial.log').open('a')
        self.q.logfile = self.log
        try:
            if self.q.expect(['Please press Enter', r'root@[^#]+#']) == 0:
                self.q.sendline('')
                self.q.expect(r'root@[^#]+#')
            self.guest(':')
            ready = self.guest('(for n in $(seq 1 90); do ip -4 addr show br-lan | grep -q inet && exit 0; sleep 1; done; exit 1)')
            if ready['rc']:
                raise RuntimeError('guest LAN readiness failed')
        except Exception:
            self.close()
            raise

    def guest(self, command, timeout=120):
        if len(shlex.quote(command).encode()) > 350:
            name = 'command_' + uuid.uuid4().hex + '.sh'
            source = self.work / 'transfer' / name
            source.write_text(command + '\n')
            try:
                return self.guest(f'wget -q -O /tmp/{name} http://192.0.2.91:18080/{name} && test $(wc -c </tmp/{name}) -eq {len((command + chr(10)).encode())} && sh /tmp/{name}', timeout)
            finally:
                source.unlink(missing_ok=True)
        marker = 'DFW' + uuid.uuid4().hex
        self.q.sendline('sh -c ' + shlex.quote(command) + '; rc=$?; printf "\\n' + marker + ':%s\\n" "$rc"')
        self.q.expect(marker + r':([0-9]+)\r*\n', timeout=timeout)
        output, rc = self.q.before, int(self.q.match.group(1))
        return {'output': output, 'rc': rc}

    def peer(self, role, argv, background=False, privilege=None, ready=None):
        pid, inode = self.peers[role]
        assert subprocess.check_output(['sudo', '-n', 'readlink', f'/proc/{pid}/ns/net'], text=True).strip() == inode, 'peer namespace changed'
        caps = []
        if privilege == 'bind':
            assert argv[:3] == ['python3', str(HERE / 'fixtures/services.py'), 'dns']
            caps = ['--inh-caps=+net_bind_service', '--ambient-caps=+net_bind_service']
        elif privilege == 'tun':
            runtime = ROOT / 'build_dir/target-x86_64_musl/root-x86'
            assert argv[0] == str(runtime / 'lib/ld-musl-x86_64.so.1')
            assert str(runtime / 'usr/bin/easytier-core') in argv
            caps = ['--inh-caps=+net_admin', '--ambient-caps=+net_admin']
        else:
            assert privilege is None
        cmd = ['sudo', '-n', 'nsenter', '-t', str(pid), '-n', 'setpriv',
               f'--reuid={os.getuid()}', f'--regid={os.getgid()}', '--init-groups'] + caps + ['--no-new-privs', 'env', '-i', 'PATH=/usr/sbin:/usr/bin:/sbin:/bin'] + argv
        if background:
            key = (role, tuple(argv), privilege)
            if key in self.background and self.background[key].poll() is None:
                return {'pid': self.background[key].pid, 'reused': True}
            if ready:
                host, port, udp = ready['host'], int(ready['port']), ready.get('udp', False)
                preflight = 'import socket; s=socket.socket(socket.AF_INET6 if ":" in '+repr(host)+' else socket.AF_INET,'+('socket.SOCK_DGRAM' if udp else 'socket.SOCK_STREAM')+'); s.setsockopt(socket.SOL_SOCKET,socket.SO_REUSEADDR,1); s.bind(('+repr(host)+','+str(port)+')); s.close()'
                check = subprocess.run(cmd[:-len(argv)]+['python3','-c',preflight],capture_output=True,text=True,timeout=10)
                if check.returncode:
                    kind='port conflict' if 'Address already in use' in check.stderr else 'bind preflight failed'
                    raise RuntimeError('service '+kind+' before launch: '+check.stdout+check.stderr)
            log = (self.work / f'logs/{role}-service.log').open('a')
            p = subprocess.Popen(cmd, stdout=log, stderr=log)
            self.processes.append((p, log))
            self.background[key] = p
            return {'pid': p.pid, 'reused': False}
        p = subprocess.run(cmd, capture_output=True, text=True, timeout=30)
        return {'rc': p.returncode, 'output': p.stdout + p.stderr}

    def dispatch(self, message):
        action = message['action']
        if action == 'guest':
            return self.guest(message['command'], message.get('timeout', 120))
        if action == 'peer':
            return self.peer(message['role'], message['argv'], message.get('background', False), message.get('privilege'), message.get('ready'))
        if action == 'service-status':
            for p, log in self.processes:
                if p.pid == message['pid']:
                    rc = p.poll()
                    return {'running': rc is None, 'rc': rc, 'log': Path(log.name).read_text()[-2000:] if rc is not None else ''}
            raise RuntimeError('service handle does not belong to this live controller')
        if action == 'service-stop':
            for p, _ in self.processes:
                if p.pid == message['pid']:
                    if p.poll() is None:
                        p.terminate()
                        try:
                            p.wait(timeout=5)
                        except subprocess.TimeoutExpired:
                            p.kill()
                            p.wait(timeout=5)
                    return {'stopped': True}
            raise RuntimeError('service handle does not belong to this live controller')
        if action == 'transfer':
            # Host file data are served from an isolated LAN client, never the host LAN.
            source = Path(message['source']).resolve()
            target = message['target']
            assert source.is_file() and source.is_relative_to(ROOT)
            transfer = self.work / 'transfer'
            if source != transfer / source.name:
                shutil.copyfile(source, transfer / source.name)
            return self.guest(f'wget -q -O {shlex.quote(target)} http://192.0.2.91:18080/{shlex.quote(source.name)} && test $(wc -c <{shlex.quote(target)}) -eq {source.stat().st_size}')
        if action == 'down':
            self.guest('sync')
            self.q.sendline('poweroff')
            import pexpect
            self.q.expect(pexpect.EOF, timeout=60)
            return {'stopped': True}
        if action == 'ping':
            return {'ready': True,'pid':os.getpid(),'namespace':os.readlink('/proc/self/ns/net')}
        raise ValueError('unknown action')

    def close(self):
        self.q.close(force=True)
        for p, log in self.processes:
            p.terminate()
            try:
                p.wait(timeout=5)
            except subprocess.TimeoutExpired:
                p.kill()
            log.close()
        self.log.close()


def serve(work):
    controller = Controller(work)
    try:
        ready=work/'transfer/.ready.txt'
        ready.write_text('DFW_TRANSFER_READY')
        controller.peer('admin', ['python3', '-m', 'http.server', '18080', '--bind', '192.0.2.91',
                                  '--directory', str(work / 'transfer')], True, ready={'host':'192.0.2.91','port':18080})
        deadline=time.monotonic()+10
        while True:
            r=controller.peer('admin',['python3','-c','import urllib.request; print(urllib.request.urlopen("http://192.0.2.91:18080/.ready.txt",timeout=.5).read().decode())'])
            if not r['rc'] and 'DFW_TRANSFER_READY' in r['output']: break
            if time.monotonic()>deadline: raise RuntimeError('transfer server readiness failed: '+r['output'])
            time.sleep(.05)
        with socket.socket(socket.AF_UNIX) as s:
            path = work / 'control.sock'
            path.unlink(missing_ok=True)
            s.bind(str(path))
            os.chmod(path, 0o600)
            s.listen(4)
            while True:
                with s.accept()[0] as c:
                    data = b''
                    while not data.endswith(b'\n'):
                        chunk = c.recv(65536)
                        if not chunk: break
                        data += chunk
                        if len(data) > 1048576:
                            raise ValueError('request too large')
                    if not data.endswith(b'\n'): continue
                    message = json.loads(data)
                    try:
                        result = controller.dispatch(message)
                    except Exception as e:
                        result = {'error': str(e)}
                    try:
                        c.sendall(json.dumps(result).encode() + b'\n')
                    except BrokenPipeError:
                        pass
                if message['action'] == 'down':
                    break
    finally:
        controller.close()
        (work / 'control.sock').unlink(missing_ok=True)


def up(work, image, secondary=False, cpus=None, memory=None):
    doctor()
    work.mkdir(mode=0o700, parents=True, exist_ok=True)
    os.chmod(work, 0o700)
    if (work / 'control.sock').exists():
        print(request(work, {'action': 'ping'}))
        return
    settings=json.loads((work/'settings.json').read_text()) if (work/'settings.json').exists() else {'cpus':4,'memory':4096,'secondary':False}
    if secondary: settings['secondary']=True
    if cpus is not None: settings['cpus']=cpus
    if memory is not None: settings['memory']=memory
    assert settings['cpus'] in (2,4) and settings['memory'] in (2048,4096)
    (work/'settings.json').write_text(json.dumps(settings))
    if settings['secondary']: (work/'secondary').touch()
    for name in ('logs', 'transfer', 'results', 'images'):
        (work / name).mkdir(exist_ok=True)
    if not (work / 'run.qcow2').exists():
        shutil.copyfile(image, work / 'disk.gz')
        fw = ROOT / 'staging_dir/host/bin/fwtool'
        for option in ('-s', '-i'):
            p = subprocess.run([str(fw), '-q', option, '/dev/null', str(work / 'disk.gz')], capture_output=True)
            if p.returncode == 0:
                run([str(fw), '-t', option, '/dev/null', str(work / 'disk.gz')])
        with (work / 'base.raw').open('wb') as out:
            run(['gzip', '-dc', str(work / 'disk.gz')], stdout=out)
        (work / 'base.raw').chmod(0o400)
        run(['qemu-img', 'create', '-q', '-f', 'qcow2', '-F', 'raw', '-b', str(work / 'base.raw'), str(work / 'run.qcow2')])
        shutil.copyfile('/usr/share/OVMF/OVMF_VARS_4M.fd', work / 'vars.fd')
        (work / 'disk.gz').unlink()
    pid_file = work / 'launcher.pid'
    if pid_file.exists():
        process = Path('/proc') / pid_file.read_text().strip() / 'cmdline'
        deadline = time.monotonic() + 20
        while True:
            try:
                command = process.read_bytes()
            except FileNotFoundError:
                command = b''
            if str(work).encode() not in command or b'unshare' not in command:
                break
            if (work / 'control.sock').exists():
                print(request(work, {'action': 'ping'}))
                return
            if time.monotonic() > deadline:
                raise RuntimeError('existing lab launcher is still live; observe it before retrying')
            time.sleep(.1)
    log = (work / 'logs/controller.log').open('a')
    proc = subprocess.Popen(['sudo', '-n', 'unshare', '--net', 'sh', str(HERE / 'network.sh'), str(work),
                             str(os.getuid()), str(os.getgid()), str(HERE / 'driver.py')],
                            stdout=log, stderr=log, start_new_session=True)
    (work / 'launcher.pid').write_text(str(proc.pid))
    deadline = time.monotonic() + 180
    while time.monotonic() < deadline:
        if proc.poll() is not None:
            raise RuntimeError((work / 'logs/controller.log').read_text()[-5000:])
        if (work / 'control.sock').exists():
            print(request(work, {'action': 'ping'}))
            return
        time.sleep(.2)
    raise TimeoutError('controller startup timed out; inspect controller log before retrying')


def main():
    p = argparse.ArgumentParser()
    p.add_argument('action', choices=['doctor', 'up', 'serve', 'down', 'console', 'guest', 'peer', 'transfer', 'test', 'connect'])
    p.add_argument('--workdir', type=Path)
    p.add_argument('--image', type=Path, default=ROOT / 'bin/targets/x86/64/openwrt-x86-64-generic-ext4-combined-efi.img.gz')
    p.add_argument('--secondary',action='store_true')
    p.add_argument('--cpus',type=int,choices=(2,4))
    p.add_argument('--memory',type=int,choices=(2048,4096))
    p.add_argument('--debug', action='store_true')
    p.add_argument('--suite', default='all')
    p.add_argument('--role', default='admin')
    p.add_argument('--target')
    p.add_argument('--companion',type=Path)
    p.add_argument('command', nargs='*')
    a = p.parse_args()
    if a.action == 'doctor':
        doctor()
        return
    assert a.workdir, '--workdir required'
    work = a.workdir.resolve()
    assert work.is_relative_to(ROOT / 'tmp'), 'lab directory must be inside repository tmp'
    if a.action == 'up':
        up(work, a.image.resolve(),a.secondary,a.cpus,a.memory)
    elif a.action == 'serve':
        serve(work)
    elif a.action == 'down':
        if (work / 'control.sock').exists():
            print(request(work, {'action': 'down'}))
            deadline = time.monotonic() + 20
            while (work / 'control.sock').exists():
                if time.monotonic() > deadline:
                    raise TimeoutError('controller cleanup not finished')
                time.sleep(.1)
    elif a.action in ('guest', 'console'):
        if a.action == 'console':
            while True:
                try:
                    print(request(work, {'action': 'guest', 'command': input('guest> ')})['output'])
                except EOFError:
                    break
        else:
            result = request(work, {'action': 'guest', 'command': ' '.join(a.command)})
            print(result['output'])
            sys.exit(result['rc'])
    elif a.action == 'peer':
        result = request(work, {'action': 'peer', 'role': a.role, 'argv': a.command})
        print(result['output'])
        sys.exit(result['rc'])
    elif a.action == 'transfer':
        result = request(work, {'action': 'transfer', 'source': a.command[0], 'target': a.target})
        print(result['output'])
        sys.exit(result['rc'])
    elif a.action == 'connect':
        from connect import connect
        assert a.companion and a.companion.resolve().is_relative_to(ROOT/'tmp')
        connect(work,a.companion.resolve())
    elif a.action == 'test':
        if a.suite == 'ipv6':
            from ipv6 import test
            test(work)
        elif a.suite=='offload':
            from offload import test
            print(test(work))
        elif a.suite=='migration':
            from migration import test
            test(work)
        elif a.suite in ('config-matrix','coverage','ownership','state','readiness','uci-isolation','migration-owner','migration-conflicts','migration-named','migration-wan'):
            from importlib import import_module
            import_module(a.suite.replace('-','_')).test(work)
        elif a.suite == 'limits':
            from limits import test
            test(work)
        elif a.suite == 'application-setup':
            from application_setup import test
            assert a.companion
            test(work,a.companion.resolve())
        elif a.suite == 'luci':
            from luci import test
            test(work)
        elif a.suite == 'density':
            from density import test
            test(work)
        elif a.suite == 'all':
            from importlib import import_module
            import_module('all').test(work)
        elif a.suite == 'lifecycle':
            from lifecycle import test
            test(work)
        elif a.suite == 'advanced':
            from advanced import test
            test(work)
        elif a.suite == 'applications':
            from applications import test
            assert a.companion
            test(work,a.companion.resolve())
        elif a.suite == 'passwall':
            from passwall import test
            test(work)
        elif a.suite == 'events':
            from events import test
            test(work)
        elif a.suite == 'site-rules':
            from site_rules import test
            test(work)
        elif a.suite == 'upnp':
            from upnp import test
            test(work)
        elif a.suite == 'udp-fullcone':
            from udp_fullcone import test
            test(work)
        elif a.suite == 'transport':
            from transport import test
            test(work)
        elif a.suite == 'static-gate-failure':
            from coldboot import static_failure
            static_failure(work)
        elif a.suite == 'coldboot':
            from coldboot import test
            test(work)
        elif a.suite == 'bootstrap':
            from bootstrap import test
            test(work)
        elif a.suite == 'performance':
            from performance import test
            test(work)
        elif a.suite in ('faults','ttl'):
            from faults import test
            test(work,ttl=a.suite=='ttl')
        elif a.suite == 'publishing':
            from publishing import test
            test(work)
        elif a.suite == 'management':
            from management import test
            test(work)
        else:
            from suites import test
            test(work, a.suite)


if __name__ == '__main__':
    main()
