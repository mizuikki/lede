"""Fresh firmware default-install and original custom-bridge failure controls."""
import json
import time
from driver import request,ROOT


def test(work):
    results=[]

    def guest(cmd,success=True):
        r=request(work,{'action':'guest','command':cmd})
        if success and r['rc']:
            raise AssertionError(r['output'])
        return r

    def record(name,evidence):
        results.append({'name':name,'result':'PASS','evidence':evidence})
        (work/'results/bootstrap.json').write_text(json.dumps(results,indent=2))

    default=guest('test "$(uci -q get docker-fw4-bridge.main.enabled)" = 0 && test "$(uci -q get docker-fw4-bridge.site.enabled)" = 0 && ! nft list table inet docker_site_guard')['output']
    record('fresh image package is installed with both policies disabled',default)
    guest('test -d /sys/class/net/docker0/bridge; opkg status docker-fw4-bridge')
    record('fresh package preserves default Docker bridge','kernel bridge and opkg status')
    guest('uci set network.lan.ipaddr=192.0.2.1; uci commit network; /etc/init.d/network reload')
    guest('uci set network.wan.proto=static; uci set network.wan.ipaddr=198.51.100.2; uci set network.wan.netmask=255.255.255.0; uci set network.wan.gateway=198.51.100.1; uci commit network; /etc/init.d/network reload')
    source=ROOT/'tmp/dfw-development/transfer/alpine.tar'
    if not source.is_file():
        raise RuntimeError('export verified public alpine:3.23 image into tmp/dfw-development/transfer/alpine.tar first')
    r=request(work,{'action':'transfer','source':str(source),'target':'/tmp/alpine.tar'})
    if r['rc']:
        raise AssertionError(r['output'])
    guest('docker load -i /tmp/alpine.tar && rm /tmp/alpine.tar')
    public=work/'transfer/public'
    public.mkdir(exist_ok=True)
    (public/'index.html').write_text('DFW_PUBLIC_CONTROL\n')
    request(work,{'action':'peer','role':'upstream','background':True,'argv':['python3','-m','http.server','18081','--bind','1.1.1.1','--directory',str(public)]})
    deadline=time.monotonic()+10
    while True:
        r=guest('wget -T 2 -qO- http://1.1.1.1:18081/ | grep -q DFW_PUBLIC_CONTROL',False)
        if r['rc']==0: break
        if time.monotonic()>deadline: raise AssertionError(r['output'])
        time.sleep(.1)
    record('isolated upstream is really reachable from the router','HTTP marker response')
    guest('docker run --rm --pull=never alpine:3.23 wget -T 2 -qO- http://1.1.1.1:18081/ | grep -q DFW_PUBLIC_CONTROL')
    record('unchanged default Docker bridge egress works','HTTP positive control')
    guest('docker network create --subnet 172.30.40.0/24 dfw-basic && docker run -d --pull=never --restart unless-stopped --name dfw-basic-client --network dfw-basic alpine:3.23 sleep 86400')
    guest('! docker exec dfw-basic-client wget -T 2 -qO- http://1.1.1.1:18081/')
    record('original ordinary Docker custom bridge egress failure reproduced',guest('docker exec dfw-basic-client ip route; nft list chain inet fw4 forward')['output'])
    guest('uci set docker-fw4-bridge.main.enabled=1; uci set docker-fw4-bridge.main.auto_internet=1; uci add_list docker-fw4-bridge.main.internet_device=eth1; uci add_list docker-fw4-bridge.main.reserved_device=dbr-admin; uci add_list docker-fw4-bridge.main.reserved_device=dbr-metrics; uci set docker-fw4-bridge.site.enabled=1; uci set docker-fw4-bridge.site.host_guard=1; uci set docker-fw4-bridge.site.ipv6_guard=1; uci add_list docker-fw4-bridge.site.source_device=eth1; uci set docker-fw4-bridge.lan=ingress_target; uci set docker-fw4-bridge.lan.device=br-lan; uci add_list docker-fw4-bridge.lan.subnet=192.0.2.0/24; uci add_list docker-fw4-bridge.lan.subnet6=2001:db8:1::/64; uci commit docker-fw4-bridge; /usr/libexec/docker-fw4-bridge reload; /usr/libexec/docker-fw4-bridge sync')
    guest('docker exec dfw-basic-client wget -T 2 -qO- http://1.1.1.1:18081/ | grep -q DFW_PUBLIC_CONTROL')
    record('opt-in package fixes the same custom bridge without Docker or fw4 patches','HTTP positive control after activation')
    guest('docker run --rm --pull=never alpine:3.23 wget -T 2 -qO- http://1.1.1.1:18081/ | grep -q DFW_PUBLIC_CONTROL')
    record('default bridge continues working with dynamic authorization enabled','same unchanged default bridge')
    guest('uci set network.overlay=interface; uci set network.overlay.proto=static; uci set network.overlay.device=eth2; uci set network.overlay.ipaddr=10.203.0.1; uci set network.overlay.netmask=255.255.255.0; uci set network.overlay.ip6addr=2001:db8:3::1/64; uci set network.lan.ip6addr=2001:db8:1::1/64; uci set network.wan.ip6addr=2001:db8:2::2/64; uci commit network; /etc/init.d/network reload; /usr/libexec/docker-fw4-bridge reload')
    print(f'{len(results)} fresh firmware/bootstrap checks passed')
