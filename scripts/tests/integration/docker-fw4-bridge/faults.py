"""Faults run only inside the disposable guest; every changed executable is restored."""
import json
import time
from driver import request


def test(work, ttl=False):
    results=[]

    def guest(command, success=True):
        r=request(work,{'action':'guest','command':command,'timeout':180})
        if success and r['rc']:
            raise AssertionError(r['output'])
        return r

    def record(name,evidence):
        results.append({'name':name,'result':'PASS','evidence':evidence})
        (work/'results/faults.json').write_text(json.dumps(results,indent=2))

    from services import container_control
    container_control(work,'dfw-basic-client')
    guest('/usr/libexec/docker-fw4-bridge sync && docker exec dfw-basic-client wget -T 2 -qO- http://1.1.1.1:18081/ | grep -q DFW_PUBLIC_CONTROL')
    for mode in ('incomplete','timeout'):
        script='''set -eu
mv /usr/bin/docker /usr/bin/docker.dfw-real
trap 'mv /usr/bin/docker.dfw-real /usr/bin/docker; /usr/libexec/docker-fw4-bridge sync >/dev/null 2>&1 || true' EXIT
cat >/usr/bin/docker <<'WRAPPER'
#!/bin/sh
if [ "$1" = --config ]; then
 case "$*" in
  *"network inspect"*) INJECT;;
 esac
fi
exec /usr/bin/docker.dfw-real "$@"
WRAPPER
chmod +x /usr/bin/docker
if /usr/libexec/docker-fw4-bridge sync; then echo 'fault accepted' >&2; exit 1; fi
nft list set inet fw4 dfb_sources | grep -q 'elements =' && exit 1
! docker exec dfw-basic-client wget -T 2 -qO- http://1.1.1.1:18081/ || exit 1
wget -T 3 -qO- http://1.1.1.1:18081/ | grep -q DFW_PUBLIC_CONTROL
nft list chain inet docker_site_guard forward_guard >/dev/null
cat /var/run/docker-fw4-bridge/last_failure
'''.replace('INJECT', "printf '[]\\n'; exit 0" if mode=='incomplete' else 'sleep 20; exit 1')
        begin=time.monotonic()
        evidence=guest(script)['output']
        record('Docker API '+mode+' withdraws new-flow authorization and preserves guard',{'seconds':time.monotonic()-begin,'output':evidence})
    begin=time.monotonic()
    guest('flock /var/run/docker-fw4-bridge/lock -c "sleep 3" & ucode -e \'sleep(200)\'; /usr/libexec/docker-fw4-bridge sync')
    record('manual sync waits for the single-writer lock',{'seconds':time.monotonic()-begin})
    script='''set -eu
uci add_list docker-fw4-bridge.main.protected_net=1.1.1.1/32
trap 'uci -q del_list docker-fw4-bridge.main.protected_net=1.1.1.1/32; uci commit docker-fw4-bridge; /usr/libexec/docker-fw4-bridge reload >/dev/null 2>&1; /usr/libexec/docker-fw4-bridge sync >/dev/null 2>&1' EXIT
uci commit docker-fw4-bridge
if /usr/libexec/docker-fw4-bridge sync; then echo 'old generation accepted'; exit 1; fi
nft list set inet fw4 dfb_sources | grep -q 'elements =' && exit 1
! docker exec dfw-basic-client wget -T 2 -qO- http://1.1.1.1:18081/ || exit 1
wget -T 3 -qO- http://1.1.1.1:18081/ | grep -q DFW_PUBLIC_CONTROL
'''
    record('changed configuration cannot submit old-generation authorization',guest(script)['output'])
    # Killing a writer and missing a hotplug event are compensated by the same manual/cron entry.
    guest('rm -f /var/run/docker-fw4-bridge/pending; /usr/libexec/docker-fw4-bridge sync')
    record('full snapshot correction does not require a network event',guest('nft list set inet fw4 dfb_sources')['output'])
    for action in ('reload','restart'):
        guest(f'fw4 {action} && nft list chain inet docker_site_guard forward_guard >/dev/null && /usr/libexec/docker-fw4-bridge sync')
        record('fw4 '+action+' recovers finite leases and retains static table','actual guest command')
    guest('/usr/libexec/docker-fw4-bridge stop; nft list chain inet docker_site_guard forward_guard >/dev/null; ! nft list set inet fw4 dfb_sources | grep -q "elements ="')
    record('stop withdraws dynamics while keeping static protection','actual guest command')
    guest('/usr/libexec/docker-fw4-bridge start && /usr/libexec/docker-fw4-bridge sync')
    if ttl:
        guest('/etc/init.d/cron stop; /usr/libexec/docker-fw4-bridge sync')
        begin=time.monotonic()
        allowed=0
        try:
            while time.monotonic()-begin<205:
                r=guest('docker exec dfw-basic-client wget -T 2 -qO- http://1.1.1.1:18081/',False)
                if r['rc']:
                    elapsed=time.monotonic()-begin
                    if elapsed<165:
                        raise AssertionError('lease failed before the expected TTL: '+r['output'])
                    container_control(work,'dfw-basic-client')
                    guest('wget -T 3 -qO- http://1.1.1.1:18081/ | grep -q DFW_PUBLIC_CONTROL && ! nft list set inet fw4 dfb_sources | grep -q expires')
                    record('default 180-second kernel lease expires for new connections without cron',{'seconds':elapsed,'probe_interval_seconds':5,'successful_samples':allowed})
                    break
                allowed+=1
                time.sleep(5)
            else:
                raise AssertionError('authorization outlived TTL')
        finally:
            guest('/etc/init.d/cron start; /usr/libexec/docker-fw4-bridge sync')
    print(f'{len(results)} fault/lifecycle checks passed')
