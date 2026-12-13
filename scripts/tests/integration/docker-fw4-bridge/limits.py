"""Real CLI isolation, untrusted labels, bounded snapshots and event storms."""
import json
from driver import request

def test(work):
    results=[]
    def guest(cmd,ok=True):
        r=request(work,{'action':'guest','command':cmd,'timeout':180})
        if ok and r['rc']: raise AssertionError(r['output'])
        return r['output']
    def record(name,evidence):
        results.append({'name':name,'result':'PASS','evidence':evidence})
        (work/'results/limits.json').write_text(json.dumps(results,indent=2))
    from services import container_control
    container_control(work,'dfw-basic-client')
    guest('/etc/init.d/cron stop; /usr/libexec/docker-fw4-bridge sync')
    try:
        record('misnamed global authority is rejected by config check',guest('uci rename docker-fw4-bridge.main=incorrect; if /usr/libexec/docker-fw4-bridge check; then uci rename docker-fw4-bridge.incorrect=main; exit 1; fi; uci rename docker-fw4-bridge.incorrect=main'))
        record('Docker context, config and remote endpoint environment cannot change the fixed local query',guest('DOCKER_CONTEXT=nonexistent DOCKER_HOST=unix:///tmp/nonexistent.sock DOCKER_CONFIG=/tmp/nonexistent /usr/libexec/docker-fw4-bridge sync && nft list set inet fw4 dfb_sources | grep -q 172.30.40.0/24'))
        record('Docker CLI children do not inherit controller/writer locks',guest('''set -eu
mv /usr/bin/docker /usr/bin/docker.dfw-real
trap 'mv /usr/bin/docker.dfw-real /usr/bin/docker' EXIT
cat >/usr/bin/docker <<'WRAP'
#!/bin/sh
for fd in 8 9 1000; do test ! -e "/proc/$$/fd/$fd" || exit 44; done
exec /usr/bin/docker.dfw-real "$@"
WRAP
chmod +x /usr/bin/docker
/usr/libexec/docker-fw4-bridge sync
'''))
        guest('docker network create --subnet 172.30.54.0/24 --label "untrusted=] [" dfw-label-test >/dev/null; /usr/libexec/docker-fw4-bridge sync; nft list set inet fw4 dfb_sources | grep -q 172.30.54.0/24')
        record('bracket strings in untrusted Docker labels do not corrupt array merging','actual API label and successful finite subnet authorization')
        guest('docker network rm dfw-label-test >/dev/null; /usr/libexec/docker-fw4-bridge sync')
        for mode,inject in [('network count',"for n in $(seq 1 129); do printf '%064x\\n' \"$n\"; done; exit 0"),('response body',"awk 'BEGIN { printf \"[\\\"\"; for(n=0;n<1100000;n++) printf \"A\"; print \"\\\"]\" }'; exit 0")]:
            selector='network ls' if mode=='network count' else 'network inspect'
            script='''set -eu
mv /usr/bin/docker /usr/bin/docker.dfw-real
trap 'mv /usr/bin/docker.dfw-real /usr/bin/docker; /usr/libexec/docker-fw4-bridge sync' EXIT
cat >/usr/bin/docker <<'WRAP'
#!/bin/sh
case "$*" in *'SELECTOR'*) INJECT;; esac
exec /usr/bin/docker.dfw-real "$@"
WRAP
chmod +x /usr/bin/docker
if /usr/libexec/docker-fw4-bridge sync; then exit 1; fi
! nft list set inet fw4 dfb_sources | grep -q 'elements =' || exit 1
nft list chain inet docker_site_guard forward_guard >/dev/null
cat /var/run/docker-fw4-bridge/last_failure
'''.replace('SELECTOR',selector).replace('INJECT',inject)
            record('bounded '+mode+' failure withdraws old grants',guest(script))
        out=guest('''set -eu
uci export firewall >/tmp/dfw-storm-fw.before
uci export docker-fw4-bridge >/tmp/dfw-storm-config.before
mv /sbin/fw4 /sbin/fw4.dfw-real
trap 'mv /sbin/fw4.dfw-real /sbin/fw4' EXIT
cat >/sbin/fw4 <<'WRAP'
#!/bin/sh
printf 'call\\n' >>/tmp/dfw-storm-reloads
exec /sbin/fw4.dfw-real "$@"
WRAP
chmod +x /sbin/fw4
: >/tmp/dfw-storm-reloads
for n in $(seq 1 30); do ip link add vethdf$n type veth peer name vethdp$n; ip link del vethdf$n; done
sleep 3
/usr/libexec/docker-fw4-bridge sync
uci export firewall >/tmp/dfw-storm-fw.after
uci export docker-fw4-bridge >/tmp/dfw-storm-config.after
cmp /tmp/dfw-storm-fw.before /tmp/dfw-storm-fw.after
cmp /tmp/dfw-storm-config.before /tmp/dfw-storm-config.after
test ! -s /tmp/dfw-storm-reloads
''')
        record('real 30-veth creation/deletion storm has no UCI writes or whole-fw4 calls',out)
        out=guest('''set -eu
mv /usr/bin/docker /usr/bin/docker.dfw-real
trap 'mv /usr/bin/docker.dfw-real /usr/bin/docker; /usr/libexec/docker-fw4-bridge sync' EXIT
cat >/usr/bin/docker <<'WRAP'
#!/bin/sh
case "$*" in *'network inspect'*) : >/tmp/dfw-kill-query; sleep 30; exit 1;; esac
exec /usr/bin/docker.dfw-real "$@"
WRAP
chmod +x /usr/bin/docker
rm -f /tmp/dfw-kill-query
setsid /usr/libexec/docker-fw4-bridge sync & writer=$!
for n in $(seq 1 30); do test ! -f /tmp/dfw-kill-query || break; sleep 1; done
test -f /tmp/dfw-kill-query
kill -KILL -"$writer"
wait "$writer" 2>/dev/null || true
sleep 9
flock -w 3 /var/run/docker-fw4-bridge/lock true
nft list chain inet docker_site_guard forward_guard >/dev/null
''')
        record('SIGKILL during actual discovery releases writer lock and retains static protection',out)
    finally:
        guest('/etc/init.d/cron start; /usr/libexec/docker-fw4-bridge sync')
    print(f'{len(results)} CLI/limit/storm checks passed')
