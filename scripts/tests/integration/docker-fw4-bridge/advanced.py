"""Real transaction/worker faults, old sessions and independent table recovery."""
import json
import re
import time
from driver import request,HERE

def test(work):
    results=[]
    def guest(cmd,ok=True):
        r=request(work,{'action':'guest','command':cmd,'timeout':240})
        if ok and r['rc']: raise AssertionError(r['output'])
        return r
    def record(name,evidence):
        results.append({'name':name,'result':'PASS','evidence':evidence})
        (work/'results/advanced.json').write_text(json.dumps(results,indent=2))
    from services import container_control
    container_control(work,'dfw-basic-client')
    guest('/etc/init.d/cron stop; /usr/libexec/docker-fw4-bridge sync')
    try:
        # An empty successful Docker snapshot withdraws all candidates; it is not an API failure.
        out=guest('''set -eu
mv /usr/bin/docker /usr/bin/docker.dfw-real
trap 'mv /usr/bin/docker.dfw-real /usr/bin/docker; /usr/libexec/docker-fw4-bridge sync' EXIT
cat >/usr/bin/docker <<'WRAP'
#!/bin/sh
case "$*" in *'network ls'*) exit 0;; esac
exec /usr/bin/docker.dfw-real "$@"
WRAP
chmod +x /usr/bin/docker
/usr/libexec/docker-fw4-bridge sync
! nft list set inet fw4 dfb_sources | grep -q 'elements =' || exit 1
! /usr/bin/docker.dfw-real exec dfw-basic-client wget -T 2 -qO- http://1.1.1.1:18081/ || exit 1
''')['output']
        record('successful empty snapshot withdraws authorization',out)
        # Same-named unowned independent table cannot be flushed or removed by the package.
        out=guest('''set -eu
cp /var/run/docker-fw4-bridge/guard.nft /tmp/dfw-guard.saved
{ echo 'delete table inet docker_site_guard'; printf 'table inet docker_site_guard {\\n chain unrelated {\\n }\\n}\\n'; } | nft -f -
trap '{ echo "delete table inet docker_site_guard"; cat /tmp/dfw-guard.saved; } | nft -f -; /usr/libexec/docker-fw4-bridge reload; /usr/libexec/docker-fw4-bridge sync' EXIT
if /usr/libexec/docker-fw4-bridge reload; then exit 1; fi
nft list chain inet docker_site_guard unrelated >/dev/null
if /usr/libexec/docker-fw4-bridge remove-guard --isolated-or-equivalent-protection; then exit 1; fi
nft list chain inet docker_site_guard unrelated >/dev/null
''')['output']
        record('ownership collision retains unrelated table and rejects reload/removal',out)
        out=guest('nft delete table inet docker_site_guard; /usr/libexec/docker-fw4-bridge sync; nft list chain inet docker_site_guard forward_guard >/dev/null')['output']
        record('full snapshot sync recreates a deliberately deleted owned static table',out)
        from services import protocol
        protocol(work,'stream',18095)
        from offload import test as native_offload
        record('native old stream versus a new routed-hook drop; software offload enabled',native_offload(work))
        for offload in (0,1):
            guest(f'uci set firewall.@defaults[0].flow_offloading_hw=0; uci set firewall.@defaults[0].flow_offloading={offload}; uci commit firewall; fw4 reload; /usr/libexec/docker-fw4-bridge sync')
            guest('docker exec dfw-basic-client sh -c "killall nc >/dev/null 2>&1 || true"')
            guest('docker exec -d dfw-basic-client sh -c \'rm -f /tmp/stream.log; (while sleep .2; do echo STREAM; done) | nc 1.1.1.1 18095 >/tmp/stream.log\'')
            time.sleep(3)
            before=guest('docker exec dfw-basic-client wc -c /tmp/stream.log')['output']
            guest('/usr/libexec/docker-fw4-bridge stop; ! docker exec dfw-basic-client wget -T 2 -qO- http://1.1.1.1:18081/')
            first=guest('docker exec dfw-basic-client wc -c /tmp/stream.log')['output']
            time.sleep(3)
            after=guest('docker exec dfw-basic-client wc -c /tmp/stream.log')['output']
            def size(s):
                return int(re.findall(r'\n([0-9]+) +/tmp/stream.log',s.replace('\r',''))[-1])
            a,b,c=map(size,(before,first,after))
            if a<20: raise AssertionError('stream never became established')
            if not offload and c>b: raise AssertionError(f'nonoffloaded old stream escaped early restrictions: {a}, {b}, {c}')
            record(f'old TCP session after withdrawal; software offload={offload}',{'before_bytes':a,'at_withdrawal_bytes':b,'after_3s_bytes':c,'continues':c>b,'new_connections_refused':True})
            guest('docker exec dfw-basic-client sh -c "killall nc >/dev/null 2>&1 || true"; /usr/libexec/docker-fw4-bridge start; /usr/libexec/docker-fw4-bridge sync; /etc/init.d/cron stop')
        # Independent transaction failure + failed active withdrawal leaves finite old leases.
        # Use the supported minimum TTL to keep this destructive test bounded.
        guest('uci set docker-fw4-bridge.main.permission_ttl=120; uci commit docker-fw4-bridge; /usr/libexec/docker-fw4-bridge reload; /usr/libexec/docker-fw4-bridge sync; /etc/init.d/cron stop')
        script='''set -eu
mv /usr/sbin/nft /usr/sbin/nft.dfw-real
trap 'mv /usr/sbin/nft.dfw-real /usr/sbin/nft; uci set docker-fw4-bridge.main.permission_ttl=180; uci commit docker-fw4-bridge; /usr/libexec/docker-fw4-bridge reload; /usr/libexec/docker-fw4-bridge sync' EXIT
cat >/usr/sbin/nft <<'WRAP'
#!/bin/sh
case "$*" in *transaction.nft*|*withdraw.nft*) exit 42;; esac
exec /usr/sbin/nft.dfw-real "$@"
WRAP
chmod +x /usr/sbin/nft
if /usr/libexec/docker-fw4-bridge sync; then exit 1; fi
/usr/sbin/nft.dfw-real list set inet fw4 dfb_sources | grep -q 'elements ='
cat /var/run/docker-fw4-bridge/last_failure
for n in $(seq 1 130); do
 if ! /usr/sbin/nft.dfw-real list set inet fw4 dfb_sources | grep -q 'expires'; then printf 'EXPIRED_SECONDS=%s\\n' "$n"; break; fi
 sleep 1
done
! docker exec dfw-basic-client wget -T 2 -qO- http://1.1.1.1:18081/ || exit 1
wget -T 3 -qO- http://1.1.1.1:18081/ | grep -q DFW_PUBLIC_CONTROL
/usr/sbin/nft.dfw-real list chain inet docker_site_guard forward_guard >/dev/null
'''
        begin=time.monotonic();out=guest(script)['output']
        if 'EXPIRED_SECONDS=' not in out: raise AssertionError('lease did not expire')
        record('failed atomic transaction and failed withdrawal retain only finite old lease',{'elapsed_seconds':time.monotonic()-begin,'output':out})
        # A killed writer cannot renew grants; verify its lock is released and no pending event is needed.
        out=guest('''set -eu
/etc/init.d/cron stop
flock /var/run/docker-fw4-bridge/lock -c 'sleep 3' & locker=$!
/usr/libexec/docker-fw4-bridge sync & writer=$!
sleep 1
kill -KILL "$writer"
sleep 3
wait "$writer" 2>/dev/null || true
flock -w 3 /var/run/docker-fw4-bridge/lock true
/usr/libexec/docker-fw4-bridge sync
nft list chain inet docker_site_guard forward_guard >/dev/null
''')['output']
        record('SIGKILL of waiting writer releases process and full correction restores grants',out)
    finally:
        guest('uci set firewall.@defaults[0].flow_offloading=1; uci commit firewall; /etc/init.d/cron start; /usr/libexec/docker-fw4-bridge start; /usr/libexec/docker-fw4-bridge sync')
    print(f'{len(results)} advanced fault/session checks passed')
