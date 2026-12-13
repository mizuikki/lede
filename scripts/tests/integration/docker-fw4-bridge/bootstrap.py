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
    guest('for n in $(seq 1 60); do docker version --format \'{{.Server.Version}}\' 2>/dev/null | grep -qx 29.6.1 && test -d /sys/class/net/docker0/bridge && break; sleep 1; done; docker version --format \'{{.Server.Version}}\' | grep -qx 29.6.1 && test -d /sys/class/net/docker0/bridge && opkg status docker-fw4-bridge')
    record('fresh package preserves default Docker bridge','kernel bridge and opkg status')
    guest('uci set network.lan.ipaddr=192.0.2.1; uci commit network; /etc/init.d/network reload')
    guest('uci set network.wan.proto=static; uci set network.wan.ipaddr=198.51.100.2; uci set network.wan.netmask=255.255.255.0; uci set network.wan.gateway=198.51.100.1; uci commit network; /etc/init.d/network reload')
    package=__import__('upgrade').package()[0]
    r=request(work,{'action':'transfer','source':str(package),'target':'/tmp/dfw-default.ipk'})
    if r['rc']: raise AssertionError(r['output'])
    guest('set -eu; cp /etc/config/docker-fw4-bridge /tmp/dfw-default-conffile; uci set docker-fw4-bridge.main.permission_ttl=240; uci changes docker-fw4-bridge >/tmp/dfw-default-delta; if opkg remove docker-fw4-bridge; then exit 1; fi; cmp /tmp/dfw-default-conffile /etc/config/docker-fw4-bridge; uci changes docker-fw4-bridge >/tmp/dfw-default-after; cmp /tmp/dfw-default-delta /tmp/dfw-default-after; opkg status docker-fw4-bridge | grep -Eq "Status: .* installed$"; uci revert docker-fw4-bridge.main.permission_ttl')
    record('default uninstall preserves an unmodified conffile with pending user changes','actual opkg removal refuses, original disk and shared delta retained')
    guest('opkg remove docker-fw4-bridge && ! uci -q get firewall.dfb_wake && ! test -d /var/run/docker-fw4-bridge && ! nft list set inet fw4 dfb_sources >/dev/null 2>&1')
    record('default-disabled direct uninstall leaves no include, RAM state or owned kernel set','actual opkg remove before first activation')
    guest('opkg install /tmp/dfw-default.ipk && test "$(uci -q get docker-fw4-bridge.main.enabled)" = 0')
    record('default-disabled reinstall preserves the disabled conffile','actual opkg install')
    guest('opkg install --force-reinstall /tmp/dfw-default.ipk && test "$(uci get docker-fw4-bridge.main.enabled)" = 0 && /etc/init.d/docker-fw4-bridge enabled && ! nft list table inet docker_site_guard >/dev/null 2>&1')
    record('same-version default-off reinstall initializes the native service','actual force-reinstall while no protection is active')
    source=ROOT/'tmp/dfw-development/transfer/alpine.tar'
    if not source.is_file():
        raise RuntimeError('export verified public alpine:3.23 image into tmp/dfw-development/transfer/alpine.tar first')
    r=request(work,{'action':'transfer','source':str(source),'target':'/tmp/alpine.tar'})
    if r['rc']:
        raise AssertionError(r['output'])
    guest('docker load -i /tmp/alpine.tar && rm /tmp/alpine.tar')
    from services import http_control, container_control
    http_control(work,'upstream','1.1.1.1',18081)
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
    container_control(work,'dfw-basic-client')
    guest('! docker exec dfw-basic-client wget -T 2 -qO- http://1.1.1.1:18081/')
    record('original ordinary Docker custom bridge egress failure reproduced',guest('docker exec dfw-basic-client ip route; nft list chain inet fw4 forward')['output'])
    guest('uci set docker-fw4-bridge.main.enabled=1; uci set docker-fw4-bridge.main.auto_internet=1; uci add_list docker-fw4-bridge.main.internet_device=eth1; uci add_list docker-fw4-bridge.main.reserved_device=dbr-admin; uci add_list docker-fw4-bridge.main.reserved_device=dbr-metrics; uci set docker-fw4-bridge.site.enabled=1; uci set docker-fw4-bridge.site.host_guard=1; uci set docker-fw4-bridge.site.ipv6_guard=1; uci add_list docker-fw4-bridge.site.source_device=eth1; uci set docker-fw4-bridge.lan=ingress_target; uci set docker-fw4-bridge.lan.device=br-lan; uci add_list docker-fw4-bridge.lan.subnet=192.0.2.0/24; uci add_list docker-fw4-bridge.lan.subnet6=2001:db8:1::/64; uci commit docker-fw4-bridge; /usr/libexec/docker-fw4-bridge reload; /usr/libexec/docker-fw4-bridge sync')
    guest('docker exec dfw-basic-client wget -T 2 -qO- http://1.1.1.1:18081/ | grep -q DFW_PUBLIC_CONTROL')
    record('opt-in package fixes the same custom bridge without Docker or fw4 patches','HTTP positive control after activation')
    guest('docker run --rm --pull=never alpine:3.23 wget -T 2 -qO- http://1.1.1.1:18081/ | grep -q DFW_PUBLIC_CONTROL')
    record('default bridge continues working with dynamic authorization enabled','same unchanged default bridge')
    guest('uci set network.overlay=interface; uci set network.overlay.proto=static; uci set network.overlay.device=eth2; uci set network.overlay.ipaddr=10.203.0.1; uci set network.overlay.netmask=255.255.255.0; uci set network.overlay.ip6addr=2001:db8:3::1/64; uci set network.lan.ip6addr=2001:db8:1::1/64; uci set network.wan.ip6addr=2001:db8:2::2/64; uci commit network; /etc/init.d/network reload; /usr/libexec/docker-fw4-bridge reload')
    print(f'{len(results)} fresh firmware/bootstrap checks passed')
