"""Disposable-guest lifecycle, whole-firewall-stop bypass and owned uninstall."""
import json
import time
from driver import request,ROOT

def test(work):
    results=[]
    def guest(cmd,ok=True):
        r=request(work,{'action':'guest','command':cmd,'timeout':180})
        if ok and r['rc']: raise AssertionError(r['output'])
        return r
    def record(name,evidence):
        results.append({'name':name,'result':'PASS','evidence':evidence})
        (work/'results/lifecycle.json').write_text(json.dumps(results,indent=2))
    def probe(port,allowed):
        r=request(work,{'action':'peer','role':'outside','argv':['python3','-c',f'import socket; s=socket.create_connection(("198.51.100.2",{port}),timeout=2); s.close()']})
        if allowed != (r['rc']==0): raise AssertionError(r['output'])
        return r
    guest('/usr/libexec/docker-fw4-bridge sync')
    guest('cp /etc/config/docker-fw4-bridge /tmp/dfw-lifecycle.config; uci export firewall >/tmp/dfw-lifecycle.firewall')
    probe(18090,False)
    try:
        guest('fw4 stop && nft list chain inet docker_site_guard forward_guard >/dev/null')
        probe(18090,False)
        record('plain fw4 stop preserves WAN publishing boundary','live legacy TCP publisher refused')
        guest('fw4 start && /usr/libexec/docker-fw4-bridge sync')
        guest('/etc/init.d/firewall stop; ! nft list table inet docker_site_guard >/dev/null 2>&1')
        probe(18090,True)
        record('whole firewall init stop is an explicitly observed unprotected bypass','real init invokes global flush; legacy publisher reachable')
    finally:
        guest('/etc/init.d/firewall start && /usr/libexec/docker-fw4-bridge reload && /usr/libexec/docker-fw4-bridge sync')
    probe(18090,False)
    record('normal firewall start plus package reload restores WAN protection','live publisher refused again')
    guest('/etc/init.d/dockerd restart; for n in $(seq 1 60); do docker info >/dev/null 2>&1 && break; sleep 1; done; /usr/libexec/docker-fw4-bridge sync; docker start dfw-basic-client dfw-publish >/dev/null')
    probe(18090,False)
    guest('docker exec dfw-basic-client wget -T 3 -qO- http://1.1.1.1:18081/ | grep -q DFW_PUBLIC_CONTROL')
    record('unchanged Docker init restart retains static boundary and recovers bridge egress','real daemon restart')
    guest('/usr/libexec/docker-fw4-bridge disable; test "$(uci get docker-fw4-bridge.main.enabled)" = 0; nft list chain inet docker_site_guard forward_guard >/dev/null; ! nft list set inet fw4 dfb_sources | grep -q "elements ="')
    probe(18090,False)
    record('persistent disable withdraws dynamics without removing static boundary','actual disabled UCI, empty finite set, live WAN negative')
    guest('cp /tmp/dfw-lifecycle.config /etc/config/docker-fw4-bridge; /usr/libexec/docker-fw4-bridge reload; /usr/libexec/docker-fw4-bridge sync')
    # Build-version reinstall is an actual opkg upgrade-path check; retain the custom conffile.
    r=request(work,{'action':'transfer','source':str(ROOT/'bin/packages/x86_64/base/docker-fw4-bridge_0.1.0-1_all.ipk'),'target':'/tmp/dfw-upgrade.ipk'})
    if r['rc']: raise AssertionError(r['output'])
    guest('opkg install --force-reinstall /tmp/dfw-upgrade.ipk; cmp /tmp/dfw-lifecycle.config /etc/config/docker-fw4-bridge; /usr/libexec/docker-fw4-bridge reload; /usr/libexec/docker-fw4-bridge sync')
    probe(18090,False)
    record('opkg package reinstall preserves site conffile and WAN guard','same release upgrade/removal path')
    # Explicitly isolate all Docker publishers in this guest before uninstall.
    guest('docker stop $(docker ps -q) >/dev/null; /usr/libexec/docker-fw4-bridge stop')
    refused=guest('opkg remove docker-fw4-bridge',False)
    guest('opkg status docker-fw4-bridge | grep -Eq "Status: .* installed$"')
    if 'Keep protection in place' not in refused['output']: raise AssertionError('guard removal was not rejected: '+refused['output'])
    record('unprepared package removal is refused with protection retained',refused['output'])
    # An unrelated object and cron task must survive preparation and removal.
    guest('''set -eu
nft add table inet dfw_unrelated
printf '# dfw-unrelated-cron\\n' >>/etc/crontabs/root
/usr/libexec/docker-fw4-bridge prepare-uninstall --isolated-or-equivalent-protection
opkg remove docker-fw4-bridge
! nft list table inet docker_site_guard >/dev/null 2>&1
nft list table inet dfw_unrelated >/dev/null
grep -q '^# dfw-unrelated-cron$' /etc/crontabs/root
uci export firewall >/tmp/dfw-firewall.after-uninstall
! uci -q get firewall.dfb_definitions
''')
    record('prepared uninstall cleans owned objects and retains unrelated firewall/cron objects','publishing isolated first; actual opkg removal')
    guest('opkg install /tmp/dfw-upgrade.ipk; cp /tmp/dfw-lifecycle.config /etc/config/docker-fw4-bridge; /usr/libexec/docker-fw4-bridge reload; /usr/libexec/docker-fw4-bridge sync; docker start dfw-basic-client dfw-publish >/dev/null; nft delete table inet dfw_unrelated; sed -i "/^# dfw-unrelated-cron$/d" /etc/crontabs/root')
    probe(18090,False)
    guest('docker exec dfw-basic-client wget -T 3 -qO- http://1.1.1.1:18081/ | grep -q DFW_PUBLIC_CONTROL')
    record('local reinstall/rollback restores previous site policy and ordinary egress','original native zones retained, actual rollback')
    print(f'{len(results)} lifecycle checks passed')
