"""Bounded service readiness with a real protocol response and owned process handle."""
import time
from driver import request, HERE


def start(work, role, argv, host, port, probe, marker, *, udp=False, privilege=None, timeout=10):
    launched = request(work, {'action': 'peer', 'role': role, 'argv': argv,
                             'background': True, 'privilege': privilege,
                             'ready': {'host': host, 'port': port, 'udp': udp}})
    try:
        deadline = time.monotonic() + timeout
        last = None
        while True:
            status = request(work, {'action': 'service-status', 'pid': launched['pid']})
            if not status['running']:
                raise AssertionError(f'service exited before readiness (rc={status["rc"]}): {status["log"]}')
            last = request(work, {'action': 'peer', 'role': role, 'argv': ['python3', '-c', probe]})
            if last['rc'] == 0:
                if marker not in last['output']:
                    raise AssertionError('service response identity mismatch: '+last['output'])
                status = request(work, {'action': 'service-status', 'pid': launched['pid']})
                if not status['running']:
                    raise AssertionError('service exited during readiness: '+status['log'])
                return {'pid': launched['pid'], 'reused': launched['reused'], 'response': last['output']}
            if time.monotonic() >= deadline:
                raise AssertionError('service startup deadline exceeded: '+last['output'])
            time.sleep(.05)
    except Exception:
        if not launched['reused']:
            request(work, {'action':'service-stop','pid':launched['pid']})
        raise


def http_probe(host, port, tls=False):
    url = ('https' if tls else 'http')+'://'+('['+host+']' if ':' in host else host)+':'+str(port)+'/'
    return 'import urllib.request,ssl; print(urllib.request.urlopen('+repr(url)+',timeout=.5'+(',context=ssl._create_unverified_context()' if tls else '')+').read().decode())'


def http_control(work, role, host, port, directory='public', marker='DFW_PUBLIC_CONTROL'):
    folder = work/'transfer'/directory
    folder.mkdir(exist_ok=True)
    (folder/'index.html').write_text(marker+'\n')
    return start(work, role, ['python3', '-m', 'http.server', str(port), '--bind', host,
                             '--directory', str(folder)], host, port, http_probe(host, port), marker)


def protocol(work, mode, port, *, cert=None, key=None):
    argv = ['python3', str(HERE/'fixtures/services.py'), mode, '--port', str(port)]
    if mode == 'tls':
        argv += ['--cert', str(cert), '--key', str(key)]
    if mode in ('http', 'tls'):
        probe = http_probe('1.1.1.1', port, mode == 'tls')
        marker = 'DFW_PROTOCOL'
    elif mode == 'stream':
        probe = 'import socket; s=socket.create_connection(("1.1.1.1",'+str(port)+'),timeout=.5); print(s.recv(1024).decode()); s.close()'
        marker = '1.1.1.1'
    elif mode == 'udp':
        probe = 'import socket; s=socket.socket(socket.AF_INET,socket.SOCK_DGRAM); s.settimeout(.5); s.sendto(b"DFW_READY",("1.1.1.1",'+str(port)+')); print(s.recv(4096).decode())'
        marker = 'DFW_PROTOCOL'
    else:
        probe = 'import socket,struct; s=socket.socket(socket.AF_INET,socket.SOCK_DGRAM); s.settimeout(.5); q=b"\\x12\\x34"+struct.pack("!HHHHH",0x100,1,0,0,0)+b"\\x03dfw\\x04test\\x00"+struct.pack("!HH",1,1); s.sendto(q,("1.1.1.1",'+str(port)+')); r=s.recv(4096); assert r[:2]==q[:2] and r[-4:]==socket.inet_aton("1.1.1.1"); print("DFW_DNS_READY")'
        marker = 'DFW_DNS_READY'
    return start(work, 'upstream', argv, '1.1.1.1', port, probe, marker,
                 udp=mode in ('dns', 'udp'), privilege='bind' if mode == 'dns' else None)


def container_control(work, name):
    r = request(work, {'action': 'guest', 'command': 'docker inspect --format "{{.State.Running}}" '+name+' | grep -qx true && docker exec '+name+' sh -c "command -v wget >/dev/null && command -v nc >/dev/null"'})
    if r['rc']:
        raise AssertionError('negative control container/tool unavailable: '+r['output'])
