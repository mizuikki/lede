"""Current state remains distinct from historical success, with read-only queries."""
import time
from fix_common import guest,status,record,save,restore


def test(work):
    rows=[]
    save(work,'dfw-state')
    try:
        s=status(work)
        if not s['authorization_valid'] or not s['last_success_snapshot']['accepted']:
            raise AssertionError(s)
        guest(work,'/usr/libexec/docker-fw4-bridge stop')
        s=status(work)
        if s['state']!='stopped' or s['actual_leases'] or not s['enabled'] or not s['last_success_snapshot']['accepted']:
            raise AssertionError(s)
        record(work,'state',rows,'temporary stop keeps current configuration and historical success separate',s)
        restore(work,'dfw-state')
        guest(work,'/usr/libexec/docker-fw4-bridge disable')
        s=status(work)
        if s['state']!='disabled' or s['enabled'] or s['actual_leases'] or not s['last_success_snapshot']['accepted'] or s['cron']['task_present']:
            raise AssertionError(s)
        record(work,'state',rows,'persistent disable reports disabled with empty actual authorization',s)
        restore(work,'dfw-state')
        guest(work,'/etc/init.d/cron stop; flock -w 30 /var/run/docker-fw4-bridge/lock true; nft delete table inet docker_site_guard')
        s=status(work)
        if s['state']!='degraded' or s['static_table']!='absent' or s['authorization_valid']:
            raise AssertionError(s)
        # Repeated status is read-only; it must not reconstruct missing protection or renew a lease.
        s2=status(work)
        if s2['static_table']!='absent' or s2['last_success']!=s['last_success']:
            raise AssertionError(s2)
        record(work,'state',rows,'read-only status detects missing static protection without repairing or renewing',s2)
        guest(work,'/usr/libexec/docker-fw4-bridge sync')
        s=status(work)
        if not s['authorization_valid'] or s['protection']['host']!='local-loaded':
            raise AssertionError(s)
        record(work,'state',rows,'explicit sync recovers the actual local guard',s)
        out=guest(work,'''set -eu
mv /usr/bin/docker /usr/bin/docker.dfw-state
trap 'mv /usr/bin/docker.dfw-state /usr/bin/docker' EXIT
cat >/usr/bin/docker <<'WRAP'
#!/bin/sh
case "$*" in *'network inspect'*) echo '[]'; exit 0;; esac
exec /usr/bin/docker.dfw-state "$@"
WRAP
chmod +x /usr/bin/docker
if /usr/libexec/docker-fw4-bridge sync; then exit 1; fi
/usr/libexec/docker-fw4-bridge status
''')['output']
        s=status(work)
        if s['authorization_valid'] or s['actual_leases'] or s['state']!='degraded' or not s['last_failure']['reason']:
            raise AssertionError(s)
        record(work,'state',rows,'failed sync reports degradation, actual withdrawal and retained diagnostic history',s)
        guest(work,'/usr/libexec/docker-fw4-bridge sync')
        # Hold the writer lock through expiry so no queued correction can renew the injected lease.
        out=guest(work,'''set -eu
/etc/init.d/cron stop
exec 9>/var/run/docker-fw4-bridge/lock
flock -w 30 9
trap 'flock -u 9' EXIT
id=$(docker network inspect -f '{{.Id}}' dfw-basic)
dev=br-$(printf '%s' "$id" | cut -c1-12)
idx=$(cat /sys/class/net/$dev/ifindex)
for table in fw4 docker_bridge_guard; do
 printf 'flush set inet %s dfb_sources\nadd element inet %s dfb_sources { %s . 172.30.40.0/24 timeout 2s }\n' "$table" "$table" "$idx" | nft -f -
done
saw_zero=0
for n in $(seq 1 80); do
 /usr/libexec/docker-fw4-bridge status >/tmp/dfw-expiry-status
 if ucode -e 'import {readfile} from "fs"; let s=json(readfile("/tmp/dfw-expiry-status")); exit(length(s.actual_leases || []) && s.actual_leases[0].expires_seconds==0?0:1);'; then
  saw_zero=1
  ucode -e 'import {readfile} from "fs"; let s=json(readfile("/tmp/dfw-expiry-status")); if(s.state=="expired" || !s.authorization_valid) die("zero rounded expiry was discarded");'
 fi
 if ucode -e 'import {readfile} from "fs"; exit(json(readfile("/tmp/dfw-expiry-status")).state=="expired"?0:1);'; then break; fi
 ucode -e 'sleep(50)'
done
test "$saw_zero" = 1
ucode -e 'import {readfile} from "fs"; let s=json(readfile("/tmp/dfw-expiry-status")); if(s.state!="expired" || length(s.actual_leases) || !s.last_success_snapshot.accepted[0]) die("expiry state mismatch"); print(sprintf("%J",s));'
! nft list set inet fw4 dfb_sources | grep -q expires || exit 1
! nft list set inet docker_bridge_guard dfb_sources | grep -q expires || exit 1
! docker exec dfw-basic-client wget -T 2 -qO- http://1.1.1.1:18081/ || exit 1
wget -T 3 -qO- http://1.1.1.1:18081/ | grep -q DFW_PUBLIC_CONTROL
''')['output']
        record(work,'state',rows,'subsecond live elements and actual expiry override historical snapshot time',out)
        guest(work,'/usr/libexec/docker-fw4-bridge sync')
        if not status(work)['authorization_valid']:
            raise AssertionError('expired authorization failed to recover')
        record(work,'state',rows,'fresh successful sync recovers after observed expiry',status(work))
        guest(work,'fw4 restart; /usr/libexec/docker-fw4-bridge sync')
        if not status(work)['authorization_valid']:
            raise AssertionError('native restart did not recover current state')
        record(work,'state',rows,'restart restores actual owned rules and leases',status(work))
        guest(work,'/etc/init.d/cron stop; nft flush set inet docker_bridge_guard dfb_sources')
        mirror=status(work)
        if mirror['actual_leases'] or mirror['authorization_valid'] or not mirror['actual_fw4_leases']:
            raise AssertionError('one-table lease loss was presented as current permission: '+str(mirror))
        record(work,'state',rows,'current permission requires matching live leases in both tables',mirror)
        guest(work,'/usr/libexec/docker-fw4-bridge sync')
        out=guest(work,'''set -eu
/etc/init.d/cron stop
exec 9>/var/run/docker-fw4-bridge/lock
flock -w 30 9
trap 'uci -q delete firewall.dfw_reload_wide; uci -q delete firewall.dfb_wake.enabled; uci commit firewall; flock -u 9; /usr/libexec/docker-fw4-bridge reload; /usr/libexec/docker-fw4-bridge sync' EXIT
uci set firewall.dfb_wake.enabled=0
uci set firewall.dfw_reload_wide=rule
uci set firewall.dfw_reload_wide.src='*'
uci set firewall.dfw_reload_wide.dest='*'
uci set firewall.dfw_reload_wide.proto=all
uci set firewall.dfw_reload_wide.target=ACCEPT
uci commit firewall
fw4 reload
! nft list chain inet fw4 forward | grep -q docker-fw4-bridge || exit 1
nft list chain inet docker_bridge_guard forward_guard >/dev/null
docker exec dfw-basic-client wget -T 3 -qO- http://1.1.1.1:18081/ | grep -q DFW_PUBLIC_CONTROL
! docker exec dfw-basic-client wget -T 2 -qO- http://192.0.2.80:18082/ || exit 1
! docker exec dfw-basic-client nc -z -w 2 192.0.2.1 22 || exit 1
id=$(docker network inspect -f '{{.Id}}' dfw-basic)
dev=br-$(printf '%s' "$id" | cut -c1-12)
idx=$(cat /sys/class/net/$dev/ifindex)
for table in fw4 docker_bridge_guard; do
 printf 'flush set inet %s dfb_sources\nadd element inet %s dfb_sources { %s . 172.30.40.0/24 timeout 2s }\n' "$table" "$table" "$idx" | nft -f -
done
for n in $(seq 1 8); do
 nft list set inet docker_bridge_guard dfb_sources | grep -q expires || break
 sleep 1
done
! nft list set inet docker_bridge_guard dfb_sources | grep -q expires || exit 1
! docker exec dfw-basic-client wget -T 2 -qO- http://1.1.1.1:18081/ || exit 1
nft list chain inet docker_bridge_guard forward_guard
''')['output']
        record(work,'state',rows,'independent finite barrier protects the native reload window even with a broad site allow',out)
        out=guest(work,'''set -eu
/etc/init.d/cron stop
before=$(cat /var/run/docker-fw4-bridge/last_success)
mv /usr/sbin/nft /usr/sbin/nft.dfw-observe
trap 'mv /usr/sbin/nft.dfw-observe /usr/sbin/nft' EXIT
cat >/usr/sbin/nft <<'WRAP'
#!/bin/sh
case "$*" in *'list table'*) exit 42;; esac
exec /usr/sbin/nft.dfw-observe "$@"
WRAP
chmod +x /usr/sbin/nft
if /usr/libexec/docker-fw4-bridge status >/tmp/dfw-unknown-status; then exit 1; fi
ucode -e 'import {readfile} from "fs"; let s=json(readfile("/tmp/dfw-unknown-status")); if(s.state!="degraded" || s.enabled!==true || s.kernel_observation!="unavailable" || s.actual_leases!==null || s.authorization_valid!==false || !s.last_success_snapshot) die("unknown observation was misreported"); print(sprintf("%J",s));'
test "$(cat /var/run/docker-fw4-bridge/last_success)" = "$before"
''')['output']
        record(work,'state',rows,'failed kernel observation reports unknown state and retains configuration/history without renewal',out)
        guest(work,'cp /etc/config/docker-fw4-bridge /root/dfw-state-valid.config; printf \'not-uci "\' >/etc/config/docker-fw4-bridge')
        try:
            bad=status(work)
            if bad['configuration_valid'] or bad['authorization_valid'] or bad['state']!='degraded' or bad['enabled'] is not None:
                raise AssertionError('malformed UCI was misreported: '+str(bad))
            record(work,'state',rows,'malformed persisted UCI is unavailable and degraded rather than falsely disabled',bad)
        finally:
            guest(work,'cp /root/dfw-state-valid.config /etc/config/docker-fw4-bridge; /usr/libexec/docker-fw4-bridge reload; /usr/libexec/docker-fw4-bridge sync')
        guest(work,'uci set docker-fw4-bridge.main.enabled=0')
        s=status(work)
        if not s['persistent_configuration']['enabled'] or s['current_configuration']['enabled'] or not s['pending_configuration_changes']:
            raise AssertionError(s)
        record(work,'state',rows,'pending UCI changes are distinguishable from persisted configuration',s)
        guest(work,'uci revert docker-fw4-bridge')
    finally:
        restore(work,'dfw-state')
    print(f'{len(rows)} current-state checks passed')
