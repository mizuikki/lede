"""Real Passwall/Xray redirect and a stopped-proxy leak control in the guest."""
import json
import time
from driver import request,HERE

def test(work):
    results=[]
    def guest(cmd,ok=True):
        r=request(work,{'action':'guest','command':cmd,'timeout':180})
        if ok and r['rc']: raise AssertionError(r['output'])
        return r
    def peer(cmd,ok=True):
        r=request(work,{'action':'peer','role':'ordinary','argv':cmd})
        if ok and r['rc']: raise AssertionError(r['output'])
        return r
    def record(name,evidence):
        results.append({'name':name,'result':'PASS','evidence':evidence})
        (work/'results/passwall.json').write_text(json.dumps(results,indent=2))
    from services import protocol,start,container_control
    protocol(work,'http',18096)
    container_control(work,'dfw-basic-client')
    start(work,'upstream',['python3','-u',str(HERE/'fixtures/socks.py')],'1.1.1.1',1080,'import socket; s=socket.create_connection(("1.1.1.1",1080),timeout=.5); s.sendall(b"\\x05\\x01\\x00"); assert s.recv(2)==b"\\x05\\x00"; print("DFW_SOCKS_READY")','DFW_SOCKS_READY')
    guest('cp /etc/config/passwall /tmp/dfw-passwall.saved')
    try:
        guest('''set -eu
uci set passwall.dfw=nodes
uci set passwall.dfw.type=Xray
uci set passwall.dfw.protocol=socks
uci set passwall.dfw.address=1.1.1.1
uci set passwall.dfw.port=1080
uci set passwall.@global[0].enabled=1
uci set passwall.@global[0].node=dfw
uci set passwall.@global[0].udp_node=nil
uci set passwall.@global[0].client_proxy=1
uci set passwall.@global[0].localhost_proxy=0
uci set passwall.@global[0].node_socks_bind_local=0
uci set passwall.@global[0].dns_redirect=0
uci set passwall.@global[0].tcp_proxy_mode=proxy
uci set passwall.@global[0].udp_proxy_mode=disable
uci set passwall.@global_forwarding[0].tcp_redir_ports=18096
uci set passwall.@global_forwarding[0].udp_redir_ports=disable
uci set passwall.@global_delay[0].start_delay=0
uci set passwall.@global_delay[0].start_daemon=0
uci commit passwall
/etc/init.d/passwall restart
''')
        guest('for n in $(seq 1 40); do nft list ruleset | grep -q "tcp dport 18096.*redirect" && break; sleep 1; done; nft list ruleset | grep -q "tcp dport 18096.*redirect"')
        argv=['python3','-c','import urllib.request; print(urllib.request.urlopen("http://1.1.1.1:18096/",timeout=3).read().decode())']
        end=time.monotonic()+40
        while True:
            r=peer(argv,False)
            if r['rc']==0 and 'DFW_PROTOCOL' in r['output']: break
            if time.monotonic()>end: raise AssertionError(r['output'])
            time.sleep(.3)
        logs=(work/'logs/upstream-service.log').read_text()
        if 'DFW_SOCKS source=198.51.100.2' not in logs: raise AssertionError('LAN HTTP bypassed actual SOCKS node')
        record('native Passwall and Xray proxy legitimate LAN HTTP through isolated SOCKS node',r['output'])
        socks_control=request(work,{'action':'peer','role':'admin','argv':['python3','-c','import socket; s=socket.create_connection(("192.0.2.1",1070),timeout=2); s.sendall(b"\\x05\\x01\\x00"); assert s.recv(2)==b"\\x05\\x00"; print("DFW_LOCAL_SOCKS_READY")']})
        if socks_control['rc'] or 'DFW_LOCAL_SOCKS_READY' not in socks_control['output']: raise AssertionError('real LAN SOCKS positive control failed: '+socks_control['output'])
        guest('nft list ruleset | grep -q PSW && /usr/libexec/docker-fw4-bridge sync && ! docker exec dfw-basic-client nc -z -w 2 192.0.2.1 1070 && nft list chain inet docker_bridge_guard input_guard | grep -E "counter packets [1-9]"')
        record('ordinary bridge cannot use router proxy INPUT to bypass isolation','actual managed INPUT negative')
        guest('docker network create --subnet 172.30.52.0/24 -o com.docker.network.bridge.name=dproxy0 dfw-proxy-test; /usr/libexec/docker-fw4-bridge sync; ! nft list set inet fw4 dfb_sources | grep -q 172.30.52.0/24')
        record('reserved proxy bridge is excluded while Passwall is running','kernel device and finite set observation')
        # Stop only the real Xray process launched by the test configuration, retain PSW redirect.
        guest('''set -eu
pids=$(ps w | awk '/xray run/ && /passwall/ && !/awk/ {print $1}')
test -n "$pids"
kill $pids
''')
        r=peer(argv,False)
        if not r['rc']: raise AssertionError('LAN direct leak after proxy exit: '+r['output'])
        guest('nft list ruleset | grep -q PSW; nft list chain inet docker_site_guard forward_guard >/dev/null')
        record('retained Passwall redirect fails closed when its test proxy exits',r['output'])
    finally:
        guest('/etc/init.d/passwall stop; cp /tmp/dfw-passwall.saved /etc/config/passwall; docker network rm dfw-proxy-test >/dev/null 2>&1 || true; /usr/libexec/docker-fw4-bridge reload; /usr/libexec/docker-fw4-bridge sync')
    print(f'{len(results)} Passwall checks passed')
