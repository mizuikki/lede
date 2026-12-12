"""Real Docker legacy publishing, WAN guard, INPUT/IPv6 and legal DNAT control."""
import json
import re
import time
from driver import request


def test(work):
    results = []

    def guest(command):
        r = request(work, {'action':'guest','command':command})
        if r['rc']:
            raise AssertionError(r['output'])
        return r['output']

    def record(name, evidence):
        results.append({'name':name,'result':'PASS','evidence':evidence})
        (work / 'results/publishing.json').write_text(json.dumps(results,indent=2))

    def probe(role, host, port, allowed, marker='SERVICE'):
        address = '[' + host + ']' if ':' in host else host
        r = request(work,{'action':'peer','role':role,'argv':['python3','-c',
            'import urllib.request; print(urllib.request.urlopen('+repr(f'http://{address}:{port}/')+',timeout=2).read().decode())']})
        if allowed and (r['rc'] or marker not in r['output']):
            raise AssertionError(r['output'])
        if not allowed and r['rc'] == 0:
            raise AssertionError('unauthorized connection succeeded: '+r['output'])
        return r['output']

    guest('docker rm -f dfw-publish >/dev/null 2>&1 || true; docker network inspect dfw-publish-net >/dev/null 2>&1 || docker network create --subnet 172.30.45.0/24 -o com.docker.network.bridge.name=dbr-publish dfw-publish-net')
    guest('uci set firewall.dfw_publish=zone; uci set firewall.dfw_publish.name=dpub; uci set firewall.dfw_publish.device=dbr-publish; uci set firewall.dfw_publish.input=REJECT; uci set firewall.dfw_publish.output=ACCEPT; uci set firewall.dfw_publish.forward=REJECT; uci set firewall.dfw_publish_allow=rule; uci set firewall.dfw_publish_allow.src="*"; uci set firewall.dfw_publish_allow.device=br-lan; uci set firewall.dfw_publish_allow.direction=in; uci set firewall.dfw_publish_allow.dest=dpub; uci set firewall.dfw_publish_allow.dest_port=18090; uci set firewall.dfw_publish_allow.proto=tcp; uci set firewall.dfw_publish_allow.target=ACCEPT; uci commit firewall; /usr/libexec/docker-fw4-bridge reload')
    guest('docker inspect dfw-publish >/dev/null 2>&1 || docker run -d --pull=never --name dfw-publish --network dfw-publish-net -p 18090:18090 -v /root/dfw-fixtures/response.sh:/respond:ro alpine:3.23 busybox nc -lk -p 18090 -e /respond')
    guest('docker start dfw-publish >/dev/null')
    deadline=time.monotonic()+10
    while True:
        try:
            control=probe('admin','192.0.2.1',18090,True)
            break
        except AssertionError:
            if time.monotonic()>deadline:
                raise
            time.sleep(.1)
    record('legacy wildcard LAN publishing positive control',control)
    record('WAN wildcard TCP publishing refused',probe('outside','198.51.100.2',18090,False))
    guest('nft flush set inet fw4 dfb_sources')
    record('empty dynamic set retains independent WAN protection',probe('outside','198.51.100.2',18090,False))
    guard=guest('nft list chain inet docker_site_guard forward_guard')
    if not re.search(r'meta nfproto ipv4 iifname "eth1" counter packets [1-9][0-9]* ',guard):
        raise AssertionError('guard counter did not show refusal: '+guard)
    record('independent guard counters show real refused packets',guard)
    # Docker proxy uses a host IPv6 socket for this IPv4-only bridge.
    proxy=guest('ps w | grep docker-proxy | grep 18090')
    record('IPv6 proxy LAN positive control',probe('admin','2001:db8:1::1',18090,True))
    record('IPv6 proxy INPUT publishing refused',probe('outside','2001:db8:2::2',18090,False))
    record('IPv6 host listener observed separately',proxy)
    guest('docker inspect dfw-host >/dev/null 2>&1 || docker run -d --pull=never --name dfw-host --network host -v /root/dfw-fixtures/response.sh:/respond:ro alpine:3.23 busybox nc -lk -p 18091 -e /respond')
    guest('docker start dfw-host >/dev/null')
    record('host network listener positive control',probe('admin','192.0.2.1',18091,True))
    record('host network WAN INPUT refused',probe('outside','198.51.100.2',18091,False))
    record('host network IPv6 INPUT refused',probe('outside','2001:db8:2::2',18091,False))
    # Native DNAT for a declared non-Docker target; the guard still leaves fw4 in charge.
    public=work/'transfer/legal'
    public.mkdir(exist_ok=True)
    (public/'index.html').write_text('DFW_PUBLIC_CONTROL')
    request(work,{'action':'peer','role':'server','background':True,'argv':['python3','-m','http.server','18082','--bind','192.0.2.80','--directory',str(public)]})
    control=probe('admin','192.0.2.80',18082,True,marker='DFW_PUBLIC_CONTROL')
    guest('uci set firewall.dfw_legal=redirect; uci set firewall.dfw_legal.src=wan; uci set firewall.dfw_legal.src_dport=18092; uci set firewall.dfw_legal.dest=lan; uci set firewall.dfw_legal.dest_ip=192.0.2.80; uci set firewall.dfw_legal.dest_port=18082; uci set firewall.dfw_legal.proto=tcp; uci set firewall.dfw_legal.target=DNAT; uci commit firewall; /usr/libexec/docker-fw4-bridge reload')
    record('legal non-Docker WAN DNAT remains reachable',probe('outside','198.51.100.2',18092,True,marker='DFW_PUBLIC_CONTROL'))
    guest('uci set firewall.dfw_deny_legal=rule; uci set firewall.dfw_deny_legal.src="*"; uci set firewall.dfw_deny_legal.device=eth1; uci set firewall.dfw_deny_legal.direction=in; uci set firewall.dfw_deny_legal.dest=lan; uci set firewall.dfw_deny_legal.dest_port=18082; uci set firewall.dfw_deny_legal.proto=tcp; uci set firewall.dfw_deny_legal.target=REJECT; uci commit firewall; /usr/libexec/docker-fw4-bridge reload')
    record('guard permit does not override later fw4 rejection',probe('outside','198.51.100.2',18092,False))
    guest('uci delete firewall.dfw_deny_legal; uci commit firewall; /usr/libexec/docker-fw4-bridge reload; /usr/libexec/docker-fw4-bridge sync')
    print(f'{len(results)} publishing checks passed')
