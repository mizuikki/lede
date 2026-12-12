"""Legitimate non-Docker IPv6 forwarding still obeys native fw4 after guard admission."""
import json
import subprocess
from driver import request

def test(work):
    def guest(cmd):
        r=request(work,{'action':'guest','command':cmd})
        if r['rc']: raise AssertionError(r['output'])
        return r['output']
    peers={r:(p,i) for r,p,i in (line.split() for line in (work/'peers').read_text().splitlines())}
    def route(role,*args):
        pid,inode=peers[role]
        assert subprocess.check_output(['sudo','-n','readlink',f'/proc/{pid}/ns/net'],text=True).strip()==inode
        subprocess.run(['sudo','-n','nsenter','-t',pid,'-n','ip','-6','route',*args],check=True)
    route('outside','replace','2001:db8:1::/64','via','2001:db8:2::2')
    route('server','replace','2001:db8:2::/64','via','2001:db8:1::1')
    public=work/'transfer/ipv6';public.mkdir(exist_ok=True);(public/'index.html').write_text('DFW_IPV6_SERVER')
    request(work,{'action':'peer','role':'server','background':True,'argv':['python3','-m','http.server','18098','--bind','2001:db8:1::80','--directory',str(public)]})
    def probe(role,allowed):
        r=request(work,{'action':'peer','role':role,'argv':['python3','-c','import urllib.request; print(urllib.request.urlopen("http://[2001:db8:1::80]:18098/",timeout=3).read().decode())']})
        if allowed and (r['rc'] or 'DFW_IPV6_SERVER' not in r['output']): raise AssertionError(r['output'])
        if not allowed and not r['rc']: raise AssertionError('IPv6 native deny bypassed')
    try:
        probe('admin',True)
        guest('uci set firewall.dfw_ipv6_test=rule; uci set firewall.dfw_ipv6_test.src="*"; uci set firewall.dfw_ipv6_test.device=eth1; uci set firewall.dfw_ipv6_test.direction=in; uci set firewall.dfw_ipv6_test.dest=lan; uci set firewall.dfw_ipv6_test.family=ipv6; uci set firewall.dfw_ipv6_test.dest_ip=2001:db8:1::80; uci set firewall.dfw_ipv6_test.dest_port=18098; uci set firewall.dfw_ipv6_test.proto=tcp; uci set firewall.dfw_ipv6_test.target=ACCEPT; uci commit firewall; fw4 reload; /usr/libexec/docker-fw4-bridge sync')
        probe('outside',True)
        guest('uci set firewall.dfw_ipv6_test.target=REJECT; uci commit firewall; fw4 reload; /usr/libexec/docker-fw4-bridge sync')
        probe('outside',False)
        (work/'results/ipv6.json').write_text(json.dumps({'result':'PASS','name':'real permitted non-Docker IPv6 forwarding and subsequent native rejection','positive_control':'live LAN IPv6 HTTP server'},indent=2))
    finally:
        guest('uci -q delete firewall.dfw_ipv6_test; uci commit firewall; fw4 reload; /usr/libexec/docker-fw4-bridge sync')
        route('outside','del','2001:db8:1::/64');route('server','del','2001:db8:2::/64')
    print('real non-Docker IPv6 forwarding and native deny passed')
