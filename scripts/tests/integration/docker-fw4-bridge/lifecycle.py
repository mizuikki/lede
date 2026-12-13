"""Disposable-guest lifecycle, whole-firewall-stop bypass and owned uninstall."""
import json
import time
import uuid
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
        # Verify the same publisher from LAN before every refusal; a stopped container is not a pass.
        control=request(work,{'action':'peer','role':'admin','argv':['python3','-c',f'import urllib.request; print(urllib.request.urlopen("http://192.0.2.1:{port}/",timeout=2).read().decode())']})
        if control['rc'] or 'SERVICE' not in control['output']: raise AssertionError('publisher positive control unavailable: '+control['output'])
        code=(f'import urllib.request; print(urllib.request.urlopen("http://198.51.100.2:{port}/",timeout=2).read().decode())' if allowed else f'import socket; s=socket.create_connection(("198.51.100.2",{port}),timeout=2); s.close()')
        r=request(work,{'action':'peer','role':'outside','argv':['python3','-c',code]})
        if allowed != (r['rc']==0) or (allowed and 'SERVICE' not in r['output']): raise AssertionError(r['output'])
        return r
    guest('/usr/libexec/docker-fw4-bridge sync')
    guest('cp /etc/config/docker-fw4-bridge /tmp/dfw-lifecycle.config; uci export firewall >/tmp/dfw-lifecycle.firewall')
    probe(18090,False)
    try:
        guest('fw4 stop && nft list chain inet docker_site_guard forward_guard >/dev/null')
        probe(18090,False)
        record('plain fw4 stop preserves WAN publishing boundary','live TCP publisher refused')
        guest('fw4 start && /usr/libexec/docker-fw4-bridge sync')
        guest('/etc/init.d/firewall stop; ! nft list table inet docker_site_guard >/dev/null 2>&1')
        probe(18090,True)
        record('whole firewall init stop is an explicitly observed unprotected bypass','real init invokes global flush; publisher reachable')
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
    # A newer local-feed release exercises PKG_UPGRADE and retains the custom conffile.
    r=request(work,{'action':'transfer','source':str(__import__('upgrade').package()[0]),'target':'/tmp/dfw-upgrade.ipk'})
    if r['rc']: raise AssertionError(r['output'])
    from upgrade import prepare
    upgrade_command,upgrade_version=prepare(work)
    token=uuid.uuid4().hex
    probe_code="import socket,time,json\nwhile True:\n t=time.monotonic()\n try:\n  with socket.create_connection(('198.51.100.2',18090),timeout=.1): accepted=True\n except OSError: accepted=False\n print(json.dumps({'tag':'"+token+"','time':t,'accepted':accepted}),flush=True)\n time.sleep(.05)\n"
    handle=request(work,{'action':'peer','role':'outside','argv':['python3','-u','-c',probe_code],'background':True})
    guest("docker exec dfw-basic-client sh -c 'rm -f /tmp/upgrade-stop /tmp/upgrade-probes'; docker exec -d dfw-basic-client sh -c 'while test ! -f /tmp/upgrade-stop; do if wget -T 1 -qO- http://192.0.2.80:18082/ | grep -q DFW_PUBLIC_CONTROL; then echo ACCEPT >>/tmp/upgrade-probes; else echo REFUSE >>/tmp/upgrade-probes; fi; sleep .05; done'")
    try:
        guest(upgrade_command+' && opkg status docker-fw4-bridge | grep -q \'Version: '+upgrade_version+'\' && cmp /tmp/dfw-lifecycle.config /etc/config/docker-fw4-bridge && /usr/libexec/docker-fw4-bridge sync')
        windows=[]
        for command in ('fw4 reload','fw4 restart','/usr/libexec/docker-fw4-bridge reload'):
            begin=time.monotonic(); guest(command+' && /usr/libexec/docker-fw4-bridge sync'); windows.append({'command':command,'begin':begin,'end':time.monotonic()})
            probe(18090,False)
        guest('docker exec dfw-basic-client wget -T 3 -qO- http://1.1.1.1:18081/ | grep -q DFW_PUBLIC_CONTROL')
    finally:
        guest('docker exec dfw-basic-client touch /tmp/upgrade-stop')
        request(work,{'action':'service-stop','pid':handle['pid']})
    samples=[]
    for line in (work/'logs/outside-service.log').read_text().splitlines():
        try: item=json.loads(line)
        except ValueError: continue
        if item.get('tag')==token: samples.append(item)
    counts=guest("docker exec dfw-basic-client sh -c 'test -s /tmp/upgrade-probes && ! grep -q ACCEPT /tmp/upgrade-probes && grep -c REFUSE /tmp/upgrade-probes'")['output']
    if not samples or any(item['accepted'] for item in samples): raise AssertionError('upgrade WAN probe mismatch')
    for window in windows:
        if not any(window['begin']<=item['time']<=window['end'] for item in samples): raise AssertionError('reload window has no WAN samples: '+window['command'])
    record('actual local-feed upgrade preserves conffile and sampled LAN/WAN boundaries',{'WAN_accepted':0,'WAN_refused':len(samples),'WAN_samples':samples,'reload_windows':windows,'LAN_refusals':counts,'scope':'sampled connections, not every packet'})
    # Reinstalling the installed release is safe only after preparation with
    # publishers isolated or a real equivalent boundary; opkg uses removal.
    # Explicitly isolate all Docker publishers in this guest before uninstall.
    guest('docker stop $(docker ps -q) >/dev/null; docker start dfw-basic-client >/dev/null; /usr/libexec/docker-fw4-bridge stop')
    refused=guest('opkg remove docker-fw4-bridge',False)
    guest('opkg status docker-fw4-bridge | grep -Eq "Status: .* installed$"')
    if 'Keep protection in place' not in refused['output']: raise AssertionError('guard removal was not rejected: '+refused['output'])
    record('unprepared package removal is refused with protection retained',refused['output'])
    # Establish a real native replacement policy before removing the package rules.
    from services import http_control,container_control
    http_control(work,'server','192.0.2.80',18082,directory='legal')
    container_control(work,'dfw-basic-client')
    guest('''set -eu
id=$(docker network inspect -f '{{.Id}}' dfw-basic)
dev=br-$(printf '%s' "$id" | cut -c1-12)
uci set firewall.dfw_replacement=zone
uci set firewall.dfw_replacement.name=dfreplace
uci set firewall.dfw_replacement.device="$dev"
uci set firewall.dfw_replacement.input=REJECT
uci set firewall.dfw_replacement.output=ACCEPT
uci set firewall.dfw_replacement.forward=REJECT
uci set firewall.dfw_replacement_allow=rule
uci set firewall.dfw_replacement_allow.src='*'
uci set firewall.dfw_replacement_allow.device="$dev"
uci set firewall.dfw_replacement_allow.direction=in
uci set firewall.dfw_replacement_allow.dest=lan
uci set firewall.dfw_replacement_allow.dest_ip=192.0.2.80
uci set firewall.dfw_replacement_allow.dest_port=18082
uci set firewall.dfw_replacement_allow.proto=tcp
uci set firewall.dfw_replacement_allow.target=ACCEPT
uci commit firewall
fw4 reload
''')
    out=guest('''set -eu
mv /usr/sbin/nft /usr/sbin/nft.dfw-cleanup
trap 'mv /usr/sbin/nft.dfw-cleanup /usr/sbin/nft' EXIT
cat >/usr/sbin/nft <<'WRAP'
#!/bin/sh
case "$*" in *cleanup.nft*) exit 42;; esac
exec /usr/sbin/nft.dfw-cleanup "$@"
WRAP
chmod +x /usr/sbin/nft
if /usr/libexec/docker-fw4-bridge prepare-uninstall --isolated-or-equivalent-protection; then exit 1; fi
! test -f /var/run/docker-fw4-bridge/uninstall-safe || exit 1
uci -q get firewall.dfb_wake
/usr/sbin/nft.dfw-cleanup list table inet docker_site_guard >/dev/null
/usr/sbin/nft.dfw-cleanup list set inet fw4 dfb_sources >/dev/null
''')['output']
    record('failed cleanup transaction cannot mark an incomplete uninstall safe',out)
    out=guest('''set -eu
nft add rule inet fw4 forward ip daddr @dfb_protected counter comment "foreign-cleanup-reference"
if /usr/libexec/docker-fw4-bridge prepare-uninstall --isolated-or-equivalent-protection; then exit 1; fi
! test -f /var/run/docker-fw4-bridge/uninstall-safe || exit 1
nft list chain inet fw4 forward | grep -q foreign-cleanup-reference
nft list set inet fw4 dfb_protected >/dev/null
nft list chain inet docker_site_guard forward_guard >/dev/null
handle=$(nft -a list chain inet fw4 forward | awk '/foreign-cleanup-reference/ {print $NF}')
nft delete rule inet fw4 forward handle "$handle"
''')['output']
    record('foreign rule reference prevents set deletion and retains the foreign rule',out)
    # An unrelated object and cron task must survive preparation and removal.
    guest('''set -eu
nft add table inet dfw_unrelated
printf '# dfw-unrelated-cron\\n' >>/etc/crontabs/root
/usr/libexec/docker-fw4-bridge prepare-uninstall --isolated-or-equivalent-protection
/usr/libexec/docker-fw4-bridge reload
! test -f /var/run/docker-fw4-bridge/uninstall-safe || exit 1
if opkg remove docker-fw4-bridge; then exit 1; fi
/usr/libexec/docker-fw4-bridge prepare-uninstall --isolated-or-equivalent-protection
uci set docker-fw4-bridge.main.permission_ttl=240
uci commit docker-fw4-bridge
if opkg remove docker-fw4-bridge; then exit 1; fi
opkg status docker-fw4-bridge | grep -Eq 'Status: .* installed$'
cp /tmp/dfw-lifecycle.config /etc/config/docker-fw4-bridge
/usr/libexec/docker-fw4-bridge prepare-uninstall --isolated-or-equivalent-protection
/usr/libexec/docker-fw4-bridge prepare-uninstall --isolated-or-equivalent-protection
opkg remove docker-fw4-bridge
! nft list table inet docker_site_guard >/dev/null 2>&1 || exit 1
nft list table inet dfw_unrelated >/dev/null
grep -q '^# dfw-unrelated-cron$' /etc/crontabs/root
uci export firewall >/tmp/dfw-firewall.after-uninstall
! uci -q get firewall.dfb_wake || exit 1
! nft list set inet fw4 dfb_sources >/dev/null 2>&1 || exit 1
! nft list set inet fw4 dfb_interfaces >/dev/null 2>&1 || exit 1
! nft list set inet fw4 dfb_protected >/dev/null 2>&1 || exit 1
! nft list table inet docker_bridge_guard >/dev/null 2>&1 || exit 1
! nft list table inet fw4 | grep -E 'dfb_|docker-fw4-bridge' || exit 1
! test -d /var/run/docker-fw4-bridge || exit 1
docker exec dfw-basic-client wget -T 3 -qO- http://192.0.2.80:18082/ | grep -q DFW_PUBLIC_CONTROL
''')
    record('prepared uninstall cleans owned objects and retains unrelated firewall/cron objects','publishing isolated first; actual opkg removal')
    guest('set -eu; opkg install /tmp/docker-fw4-bridge_'+upgrade_version+'_all.ipk; cp /tmp/dfw-lifecycle.config /etc/config/docker-fw4-bridge; /usr/libexec/docker-fw4-bridge reload; /usr/libexec/docker-fw4-bridge sync; /usr/libexec/docker-fw4-bridge prepare-uninstall --isolated-or-equivalent-protection; opkg install --force-reinstall /tmp/docker-fw4-bridge_'+upgrade_version+'_all.ipk; cmp /tmp/dfw-lifecycle.config /etc/config/docker-fw4-bridge; /usr/libexec/docker-fw4-bridge reload; /usr/libexec/docker-fw4-bridge sync')
    record('enabled same-version reinstall retains configuration under equivalent protection','actual prepare plus force-reinstall of the installed release, protection restored')
    guest('set -eu; uci delete firewall.dfw_replacement; uci delete firewall.dfw_replacement_allow; uci commit firewall; opkg install --force-downgrade /tmp/dfw-upgrade.ipk; cp /tmp/dfw-lifecycle.config /etc/config/docker-fw4-bridge; /usr/libexec/docker-fw4-bridge reload; /usr/libexec/docker-fw4-bridge sync; docker start dfw-basic-client dfw-publish >/dev/null; nft delete table inet dfw_unrelated; sed -i "/^# dfw-unrelated-cron$/d" /etc/crontabs/root')
    guest("opkg status docker-fw4-bridge | grep -q 'Version: "+__import__('upgrade').package()[1]+"'")
    probe(18090,False)
    guest('docker exec dfw-basic-client wget -T 3 -qO- http://1.1.1.1:18081/ | grep -q DFW_PUBLIC_CONTROL')
    record('local reinstall/rollback restores previous site policy and ordinary egress','original native zones retained, actual rollback')
    print(f'{len(results)} lifecycle checks passed')
