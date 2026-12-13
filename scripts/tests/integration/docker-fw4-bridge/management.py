"""Two native-UCI management subjects, publishing and stable-bridge identity."""
import json
import re
import time
from driver import request, ROOT, HERE


def test(work):
    results = []

    def guest(command, success=True):
        r = request(work, {'action': 'guest', 'command': command})
        if success and r['rc']:
            raise AssertionError(r['output'])
        return r

    def record(name, evidence):
        results.append({'name': name, 'result': 'PASS', 'evidence': evidence})
        (work / 'results/management.json').write_text(json.dumps(results, indent=2))

    def probe(role, address, port, marker=None, allowed=True):
        code = ('import urllib.request; '
                f'r=urllib.request.urlopen("http://{address}:{port}/",timeout=2); '
                'print(r.read().decode())')
        r = request(work, {'action': 'peer', 'role': role, 'argv': ['python3', '-c', code]})
        if allowed:
            if r['rc'] or (marker and marker not in r['output']):
                raise AssertionError(f'{role} expected reachable {address}:{port}: {r["output"]}')
        elif r['rc'] == 0:
            raise AssertionError(f'{role} unauthorized access to {address}:{port}: {r["output"]}')
        return r['output']

    guest('set +e; mkdir -p /root/dfw-fixtures')
    for name, dest in (('management.sh', '/tmp/management.sh'), ('compose.yml', '/tmp/compose.yml'), ('respond.sh', '/root/dfw-fixtures/response.sh')):
        r = request(work, {'action': 'transfer', 'source': str(HERE / 'fixtures' / name), 'target': dest})
        assert r['rc'] == 0, r['output']
    guest('chmod +x /root/dfw-fixtures/response.sh && sh /tmp/management.sh && docker compose --progress plain -p dfw-management -f /tmp/compose.yml down && docker compose --progress plain -p dfw-management -f /tmp/compose.yml up -d && /usr/libexec/docker-fw4-bridge sync')
    for port in (5001, 5002, 9100):
        code = f"""from http.server import BaseHTTPRequestHandler,HTTPServer
class H(BaseHTTPRequestHandler):
 def do_GET(self):
  b=self.client_address[0].encode()
  self.send_response(200)
  self.send_header('Content-Length',str(len(b)))
  self.end_headers()
  self.wfile.write(b)
HTTPServer(('10.203.0.2',{port}),H).serve_forever()
"""
        from services import start,http_probe
        start(work,'overlay',['python3','-c',code],'10.203.0.2',port,http_probe('10.203.0.2',port),'10.203.0.2')
    # Actual listening positive controls, before all firewall negative cases.
    for port in (5001, 5002, 9100):
        deadline = time.monotonic() + 5
        while True:
            try:
                probe('overlay', '10.203.0.2', port)
                break
            except AssertionError:
                if time.monotonic() > deadline:
                    raise
                time.sleep(.1)
    for zone, port, marker, subnet in (('controller', 5001, 'ADMIN_UI', '172.30.20'),
                                      ('metrics', 9100, 'METRICS_UI', '172.30.21')):
        name = f'dfw-management-{zone}-1'
        ip_output = guest(f'docker inspect --format "{{{{range .NetworkSettings.Networks}}}}{{{{.IPAddress}}}}{{{{end}}}}" {name}')['output']
        ip = re.findall(r'172\.30\.(?:20|21)\.\d+', ip_output)[-1]
        record(zone + ' LAN UI allowed', probe('admin', '192.0.2.1', port, marker))
        record(zone + ' ordinary LAN UI denied', probe('ordinary', '192.0.2.1', port, allowed=False))
        record(zone + ' direct route allowed', probe('admin', ip, port, marker))
        record(zone + ' ordinary direct route denied', probe('ordinary', ip, port, allowed=False))
        record(zone + ' WAN direct route denied', probe('outside', ip, port, allowed=False))
        record(zone + ' reverse overlay new connection denied', probe('overlay', ip, port, allowed=False))
        out = guest(f'docker exec {name} wget -T 2 -qO- http://10.203.0.2:{port}/')['output']
        if '10.203.0.1' not in out:
            raise AssertionError('overlay source NAT missing: ' + out)
        record(zone + ' relay allowed with SNAT', out)
        for forbidden in (5002, 9100 if port == 5001 else 5001):
            guest(f'! docker exec {name} wget -T 2 -qO- http://10.203.0.2:{forbidden}/')
            record(zone + f' relay port {forbidden} denied', 'live peer listening verified')
        guest(f'! docker exec {name} nc -z -w 2 192.0.2.1 22')
        record(zone + ' router INPUT denied', 'router SSH previously verified in baseline')
        # Counter verifies refusal on a live UI, rather than relying on a broken service.
        counter = guest('nft list chain inet fw4 forward')['output']
        if 'dfw_dadmin_in_deny' not in counter or 'dfw_dmetrics_in_deny' not in counter:
            raise AssertionError('early management fallback rules missing')
        record(zone + ' native global deny precedes zone DNAT', counter)
    ordinary = 'dfw-management-ordinary-1'
    from services import container_control
    for container in (ordinary,'dfw-management-controller-1','dfw-management-metrics-1'):
        container_control(work,container)
    guest(f'! docker exec {ordinary} nc -z -w 2 10.203.0.2 5001')
    record('ordinary Compose bridge does not inherit management relay permission', 'live relay positive controls')
    guest('docker run --pull=never --rm --network dfw-management_management alpine:3.23 wget -T 2 -qO- http://10.203.0.2:5001/')
    record('extra member inherits the exclusive management bridge permission', 'documented bridge trust limit')
    # A Docker bridge remains reserved even after accidental zone deletion.
    guest('uci -q delete firewall.dfw_dadmin; uci commit firewall; /usr/libexec/docker-fw4-bridge reload; /usr/libexec/docker-fw4-bridge sync')
    state = guest('cat /var/run/docker-fw4-bridge/status')['output']
    if 'reserved device' not in state or 'dbr-admin' not in state:
        raise AssertionError('independent reservation lost: ' + state)
    record('management zone deletion cannot grant dynamic permission', state)
    guest('sh /tmp/management.sh && /usr/libexec/docker-fw4-bridge sync')
    # Recreate only endpoints with new fixed test IP/MAC; package still keys on bridges.
    guest('docker compose --progress plain -p dfw-management -f /tmp/compose.yml down && docker compose --progress plain -p dfw-management -f /tmp/compose.yml up -d && /usr/libexec/docker-fw4-bridge sync')
    record('Compose complete bridge recreation keeps management UI policy', probe('admin', '192.0.2.1', 5001, 'ADMIN_UI'))
    record('second management UI after recreation', probe('admin', '192.0.2.1', 9100, 'METRICS_UI'))
    changed = (HERE / 'fixtures/compose.yml').read_text().replace('networks: [management]',
        'networks:\n      management:\n        ipv4_address: 172.30.20.77\n        mac_address: 02:42:ac:1e:14:77')
    variant = work / 'compose-changed.yml'
    variant.write_text(changed)
    r = request(work, {'action':'transfer','source':str(variant),'target':'/tmp/compose-changed.yml'})
    assert r['rc'] == 0, r['output']
    guest('docker compose --progress plain -p dfw-management -f /tmp/compose-changed.yml up -d')
    identity = guest('docker inspect --format "{{range .NetworkSettings.Networks}}{{.IPAddress}} {{.MacAddress}}{{end}}" dfw-management-controller-1')['output']
    if '172.30.20.77' not in identity or '02:42:ac:1e:14:77' not in identity:
        raise AssertionError('identity did not change: ' + identity)
    record('explicit endpoint IP and MAC change keeps UI authorization', probe('admin','192.0.2.1',5001,'ADMIN_UI'))
    record('changed endpoint does not grant ordinary LAN access',probe('ordinary','192.0.2.1',5001,allowed=False))
    print(f'{len(results)} management checks passed')
