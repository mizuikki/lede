"""Protection semantics across check/apply/sync/status and the actual kernel."""
from fix_common import guest,status,record,save,restore


def test(work):
    rows=[]
    save(work,'dfw-matrix')
    cases=[
        ('all local',{},True,('local-loaded',)*3),
        ('all external',{'site.enabled':0,'main.external_guard':1,'main.external_host_guard':1,'main.external_ipv6_guard':1},True,('external-unverified',)*3),
        ('local forward/external host+IPv6',{'site.host_guard':0,'site.ipv6_guard':0,'main.external_host_guard':1,'main.external_ipv6_guard':1},True,('local-loaded','external-unverified','external-unverified')),
        ('external forward/local host+IPv6',{'site.forward_guard':0,'main.external_guard':1},True,('external-unverified','local-loaded','local-loaded')),
        ('missing forward',{'site.forward_guard':0},False,None),
        ('missing INPUT',{'site.host_guard':0},False,None),
        ('missing IPv6',{'site.ipv6_guard':0},False,None),
        ('total switch off with stale sub-switches',{'site.enabled':0,'main.external_guard':1},False,None),
        ('forward mode conflict',{'main.external_guard':1},False,None),
        ('INPUT mode conflict',{'main.external_host_guard':1},False,None),
        ('IPv6 mode conflict',{'main.external_ipv6_guard':1},False,None),
        ('strict gate cannot verify external protection',{'site.forward_guard':0,'main.external_guard':1,'main.startup_gate':1},False,None),
    ]
    try:
        for name,changes,valid,modes in cases:
            restore(work,'dfw-matrix')
            guest(work,'/etc/init.d/cron stop')
            if changes.get('site.enabled')==0:
                guest(work,'/usr/libexec/docker-fw4-bridge remove-guard --isolated-or-equivalent-protection')
            guest(work,'; '.join([f'uci set docker-fw4-bridge.{k}={v}' for k,v in changes.items()]+['uci commit docker-fw4-bridge']))
            for action in ('check','reload','sync'):
                r=guest(work,'/usr/libexec/docker-fw4-bridge '+action,False)
                if (r['rc']==0)!=valid:
                    raise AssertionError(name+' '+action+': '+r['output'])
            s=status(work)
            if s['configuration_valid']!=valid:
                raise AssertionError(s)
            if valid:
                if tuple(s['protection'][k] for k in ('forward','host','ipv6'))!=modes or not s['authorization_valid']:
                    raise AssertionError(s)
                if changes.get('site.enabled')==0 and s['static_table']!='absent':
                    raise AssertionError('external declarations did not yield absent local guard')
            elif s['authorization_valid'] or s['actual_leases']:
                raise AssertionError('invalid configuration retained authorization: '+str(s))
            record(work,'config-matrix',rows,name,s)
        restore(work,'dfw-matrix')
        guest(work,'/etc/init.d/cron stop; nft delete table inet docker_site_guard')
        s=status(work)
        if s['protection']['host']!='local-missing-or-stale' or s['authorization_valid']:
            raise AssertionError(s)
        guest(work,'/usr/libexec/docker-fw4-bridge sync')
        if not status(work)['authorization_valid']:
            raise AssertionError('deleted static table was not recovered')
        record(work,'config-matrix',rows,'actual missing local guard is reported and recovered','read-only status detects missing rules; sync restores verified guard')
        # All static load attempts fail, including worker recovery, while the old valid table is absent.
        out=guest(work,'''set -eu
/etc/init.d/cron stop
nft delete table inet docker_site_guard
mv /usr/sbin/nft /usr/sbin/nft.dfw-matrix
trap 'mv /usr/sbin/nft.dfw-matrix /usr/sbin/nft; /usr/libexec/docker-fw4-bridge reload; /usr/libexec/docker-fw4-bridge sync' EXIT
cat >/usr/sbin/nft <<'WRAP'
#!/bin/sh
case "$*" in *guard.nft*) exit 42;; esac
exec /usr/sbin/nft.dfw-matrix "$@"
WRAP
chmod +x /usr/sbin/nft
if /usr/libexec/docker-fw4-bridge reload; then exit 1; fi
if /usr/libexec/docker-fw4-bridge sync; then exit 1; fi
! /usr/sbin/nft.dfw-matrix list set inet fw4 dfb_sources | grep -q 'elements =' || exit 1
/usr/libexec/docker-fw4-bridge status
''')['output']
        record(work,'config-matrix',rows,'static load failure blocks renewal after valid runtime configuration',out)
        out=guest(work,'''set -eu
/etc/init.d/cron stop
mv /usr/bin/ucode /usr/bin/ucode.dfw-render
trap 'mv /usr/bin/ucode.dfw-render /usr/bin/ucode; uci -q del_list docker-fw4-bridge.main.protected_net=1.1.1.1/32; uci commit docker-fw4-bridge; /usr/libexec/docker-fw4-bridge reload; /usr/libexec/docker-fw4-bridge sync' EXIT
cat >/usr/bin/ucode <<'WRAP'
#!/bin/sh
if [ "$1" = /usr/share/docker-fw4-bridge/reconcile.uc ] && [ "$2" = render ]; then
 /usr/bin/ucode.dfw-render "$@" || exit $?
 uci add_list docker-fw4-bridge.main.protected_net=1.1.1.1/32
 uci commit docker-fw4-bridge
 exit 0
fi
exec /usr/bin/ucode.dfw-render "$@"
WRAP
chmod +x /usr/bin/ucode
if /usr/libexec/docker-fw4-bridge reload; then exit 1; fi
! nft list set inet fw4 dfb_sources | grep -q 'elements =' || exit 1
grep -q 'configuration changed during rendering' /var/run/docker-fw4-bridge/last_failure
''')['output']
        record(work,'config-matrix',rows,'configuration changing during render cannot stamp or activate an old snapshot',out)
    finally:
        restore(work,'dfw-matrix')
    print(f'{len(rows)} configuration protection matrix checks passed')
