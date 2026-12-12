"""Prepare real Dockge and EasyTier in two disposable firmware guests.
Accounts and witness stacks are then created through the actual application UI.
"""
import secrets
import time
from driver import request,ROOT,HERE
from connect import connect

def test(work,companion):
    def guest(w,cmd):
        r=request(w,{'action':'guest','command':cmd,'timeout':240})
        if r['rc']: raise AssertionError(r['output'])
        return r['output']
    def transfer(w,p,target):
        r=request(w,{'action':'transfer','source':str(p),'target':target})
        if r['rc']: raise AssertionError(r['output'])
    connect(work,companion)
    guest(companion,'uci set network.lan.ipaddr=192.0.2.1; uci set network.wan.proto=static; uci set network.wan.ipaddr=198.51.100.3; uci set network.wan.netmask=255.255.255.0; uci set network.wan.gateway=198.51.100.1; uci commit network; /etc/init.d/network reload')
    for w in (work,companion):
        transfer(w,ROOT/'tmp/dfw-development/transfer/alpine.tar','/tmp/alpine.tar')
        guest(w,'docker load -i /tmp/alpine.tar && rm /tmp/alpine.tar')
        image=ROOT/'tmp/dfw-development/transfer/dockge.tar'
        if not image.exists(): raise RuntimeError('run download-image.py first')
        transfer(w,image,'/opt/dockge.tar')
        guest(w,'docker load -i /opt/dockge.tar && rm /opt/dockge.tar')
    guest(companion,'uci set docker-fw4-bridge.site.enabled=1; uci set docker-fw4-bridge.site.host_guard=1; uci set docker-fw4-bridge.site.ipv6_guard=1; uci add_list docker-fw4-bridge.site.source_device=eth1; uci add_list docker-fw4-bridge.site.host_tcp_port=11077; uci commit docker-fw4-bridge; uci set firewall.dfw_tunnel=rule; uci set firewall.dfw_tunnel.src=wan; uci set firewall.dfw_tunnel.src_ip=198.51.100.2/32; uci set firewall.dfw_tunnel.dest_port=11077; uci set firewall.dfw_tunnel.proto=tcp; uci set firewall.dfw_tunnel.target=ACCEPT; uci commit firewall; /usr/libexec/docker-fw4-bridge reload')
    identity=secrets.token_hex(10);secret=secrets.token_urlsafe(32)
    for w,address,port,rpc in ((companion,'10.203.0.2',11077,15902),(work,'10.203.0.1',11078,15901)):
        config='instance_name = "dfw-test"\nipv4 = "'+address+'"\nlisteners = ["tcp://'+('198.51.100.3' if w==companion else '198.51.100.2')+':'+str(port)+'"]\n[network_identity]\nnetwork_name = "dfw-'+identity+'"\nnetwork_secret = "'+secret+'"\n'
        if w==work: config+='[[peer]]\nuri = "tcp://198.51.100.3:11077"\n'
        p=w/'transfer/easytier-test.toml';p.write_text(config);p.chmod(0o600)
        transfer(w,p,'/tmp/dfw-easytier.toml');p.unlink()
        guest(w,f'easytier-core --config-file /tmp/dfw-easytier.toml --dev-name dfwet0 --rpc-portal 127.0.0.1:{rpc} >/tmp/dfw-easytier.log 2>&1 & echo $! >/tmp/dfw-easytier.pid')
    guest(work,'uci -q delete network.overlay || true; uci commit network; /etc/init.d/network reload; uci set firewall.dfw_overlay.device=dfwet0; uci commit firewall; /usr/libexec/docker-fw4-bridge reload; /usr/libexec/docker-fw4-bridge sync; docker stop dfw-management-controller-1 >/dev/null; docker start dfw-management-metrics-1 >/dev/null')
    guest(companion,'docker network create --subnet 172.30.47.0/24 -o com.docker.network.bridge.name=dbr-agent dfw-agent-net')
    transfer(companion,HERE/'fixtures/agent-firewall.sh','/tmp/agent-firewall.sh');guest(companion,'sh /tmp/agent-firewall.sh')
    for w,name,network in ((work,'dfw-dockge','dfw-management_management'),(companion,'dfw-dockge-agent','dfw-agent-net')):
        # Stack mount paths agree on host and container, as upstream Dockge requires.
        guest(w,f'mkdir -p /root/dfw-dockge/data /opt/stacks; docker run -d --pull=never --restart unless-stopped --name {name} --network {network} -p 192.0.2.1:5001:5001 -v /var/run/docker.sock:/var/run/docker.sock -v /root/dfw-dockge/data:/app/data -v /opt/stacks:/opt/stacks -e DOCKGE_STACKS_DIR=/opt/stacks louislam/dockge:1' if w==work else f'mkdir -p /root/dfw-dockge/data /opt/stacks; docker run -d --pull=never --restart unless-stopped --name {name} --network {network} -p 5001:5001 -v /var/run/docker.sock:/var/run/docker.sock -v /root/dfw-dockge/data:/app/data -v /opt/stacks:/opt/stacks -e DOCKGE_STACKS_DIR=/opt/stacks louislam/dockge:1')
    end=time.monotonic()+40
    while True:
        out=guest(work,'easytier-cli --rpc-portal 127.0.0.1:15901 peer')
        if '10.203.0.2/24' in out and 'tcp' in out: break
        if time.monotonic()>end: raise AssertionError('real EasyTier peer unavailable')
        time.sleep(.5)
    print('two real applications prepared; create private test accounts and witness stacks through the documented UI phase')
