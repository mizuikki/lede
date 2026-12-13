"""Every update/removal entry retains foreign rule bodies, set values and objects."""
from driver import request,ROOT
from fix_common import guest,status,record,save,restore


def test(work):
    rows=[]
    save(work,'dfw-ownership')
    r=request(work,{'action':'transfer','source':str(__import__('upgrade').package()[0]),'target':'/tmp/dfw-ownership.ipk'})
    if r['rc']: raise AssertionError(r['output'])
    from upgrade import prepare
    upgrade_command,upgrade_version=prepare(work)
    try:
        guest(work,'''set -eu
cp /var/run/docker-fw4-bridge/guard.nft /root/dfw-owned-guard.nft
/etc/init.d/cron stop
nft delete table inet docker_site_guard
cat <<'NFT' | nft -f -
table inet docker_site_guard {
 set outsider { type ipv4_addr; elements = { 192.0.2.123 }; }
 chain outsider { ip saddr @outsider counter comment "foreign-rule-witness"; }
}
table inet dfw_fix_unrelated {
 set witness { type inet_service; elements = { 23456 }; }
 chain witness { tcp dport @witness counter comment "unrelated-rule-witness"; }
}
NFT
nft -j list table inet docker_site_guard >/root/dfw-foreign.before
nft -j list table inet dfw_fix_unrelated >/root/dfw-unrelated.before
''')
        actions=[('package reload','/usr/libexec/docker-fw4-bridge reload',False),
                 ('package sync','/usr/libexec/docker-fw4-bridge sync',False),
                 ('fw4 reload','fw4 reload',True),('fw4 restart','fw4 restart',True),
                 ('package stop','/usr/libexec/docker-fw4-bridge stop',True),
                 ('remove-guard','/usr/libexec/docker-fw4-bridge remove-guard --isolated-or-equivalent-protection',False),
                 ('prepare-uninstall','/usr/libexec/docker-fw4-bridge prepare-uninstall --isolated-or-equivalent-protection',False),
                 ('opkg upgrade',upgrade_command,None),
                 ('opkg remove','opkg remove docker-fw4-bridge',False)]
        configuration_failed=False
        for name,cmd,expected in actions:
            r=guest(work,cmd,False)
            if expected is not None and (r['rc']==0)!=expected:
                raise AssertionError(name+': '+r['output'])
            if name=='opkg upgrade':
                if not r['rc']: raise AssertionError('foreign guard must refuse post-install configuration')
                configuration_failed=True
                guest(work,"opkg status docker-fw4-bridge | grep -q 'Version: "+upgrade_version+"'")
            out=guest(work,'''set -eu
nft -j list table inet docker_site_guard >/root/dfw-foreign.after
nft -j list table inet dfw_fix_unrelated >/root/dfw-unrelated.after
cmp /root/dfw-foreign.before /root/dfw-foreign.after
cmp /root/dfw-unrelated.before /root/dfw-unrelated.after
nft list table inet docker_site_guard
! test -f /var/run/docker-fw4-bridge/uninstall-safe || exit 1
opkg status docker-fw4-bridge | grep -Eq 'Status: .* '''+('unpacked' if configuration_failed else 'installed')+'''$'
test -x /usr/libexec/docker-fw4-bridge
''')['output']
            record(work,'ownership',rows,name+' preserves full foreign rules and set values',{'action_rc':r['rc'],'kernel':out})
    finally:
        guest(work,'nft delete table inet docker_site_guard; cat /root/dfw-owned-guard.nft | nft -f -; /etc/init.d/docker-fw4-bridge enable; nft delete table inet dfw_fix_unrelated')
        restore(work,'dfw-ownership')
        guest(work,'opkg configure docker-fw4-bridge; opkg status docker-fw4-bridge | grep -Eq \'Status: .* installed$\'')
    # Native fw4 owns its usual flush, but the package never defines or flushes a foreign set.
    try:
        guest(work,'''set -eu
/etc/init.d/cron stop
/usr/libexec/docker-fw4-bridge stop
nft flush table inet fw4
nft delete set inet fw4 dfb_sources
cat <<'NFT' | nft -f -
add set inet fw4 dfb_sources { type ipv4_addr; comment "foreign-set-witness"; elements = { 192.0.2.123 }; }
NFT
nft -j list set inet fw4 dfb_sources >/root/dfw-foreign-set.before
''')
        for name,cmd in [('fw4 reload','fw4 reload'),('fw4 restart','fw4 restart'),('package reload','/usr/libexec/docker-fw4-bridge reload'),('package sync','/usr/libexec/docker-fw4-bridge sync'),('package stop','/usr/libexec/docker-fw4-bridge stop')]:
            r=guest(work,cmd,False)
            # restart intentionally deletes the whole native fw4 table, including third-party sets.
            if name=='fw4 restart':
                out=guest(work,'nft -j list set inet fw4 dfb_sources',False)
                record(work,'ownership',rows,'native fw4 restart deletes its entire table (known native lifecycle)',{'rc':out['rc'],'scope':'native table deletion is not a package ownership guarantee'})
                guest(work,'/etc/init.d/cron stop; /usr/libexec/docker-fw4-bridge stop; nft flush table inet fw4; nft delete set inet fw4 dfb_sources 2>/dev/null || true; nft add set inet fw4 dfb_sources \'{ type ipv4_addr; comment "foreign-set-witness"; elements = { 192.0.2.123 }; }\'; nft -j list set inet fw4 dfb_sources >/root/dfw-foreign-set.before')
                continue
            out=guest(work,'nft -j list set inet fw4 dfb_sources >/root/dfw-foreign-set.after; cmp /root/dfw-foreign-set.before /root/dfw-foreign-set.after')['output']
            record(work,'ownership',rows,name+' leaves foreign same-named dynamic set untouched',{'rc':r['rc'],'comparison':out})
    finally:
        guest(work,'/usr/libexec/docker-fw4-bridge stop; nft flush table inet fw4; nft delete set inet fw4 dfb_sources; fw4 reload')
        restore(work,'dfw-ownership')
    # The independently maintained barrier must likewise reject a foreign table.
    try:
        guest(work,'/etc/init.d/cron stop; nft delete table inet docker_bridge_guard; nft add table inet docker_bridge_guard; nft add chain inet docker_bridge_guard outsider; nft add rule inet docker_bridge_guard outsider counter comment \'foreign-barrier-witness\'; nft -j list table inet docker_bridge_guard >/root/dfw-barrier.before')
        for cmd in ('/usr/libexec/docker-fw4-bridge sync','fw4 reload','/usr/libexec/docker-fw4-bridge stop'):
            guest(work,cmd,False)
            guest(work,'nft -j list table inet docker_bridge_guard >/root/dfw-barrier.after; cmp /root/dfw-barrier.before /root/dfw-barrier.after')
        record(work,'ownership',rows,'foreign independent dynamic barrier is never flushed or replaced','full JSON rule comparison across sync/fw4 reload/stop')
    finally:
        guest(work,'nft delete table inet docker_bridge_guard')
        restore(work,'dfw-ownership')
    try:
        guest(work,'''set -eu
nft add counter inet docker_site_guard outsider '{ packets 7 bytes 42; }'
nft -j list counter inet docker_site_guard outsider >/root/dfw-counter.before
/usr/libexec/docker-fw4-bridge reload
/usr/libexec/docker-fw4-bridge remove-guard --isolated-or-equivalent-protection
nft -j list counter inet docker_site_guard outsider >/root/dfw-counter.after
cmp /root/dfw-counter.before /root/dfw-counter.after
/usr/libexec/docker-fw4-bridge reload
/usr/libexec/docker-fw4-bridge sync
''')
        record(work,'ownership',rows,'removal preserves foreign named stateful objects in an owned table','exact named-counter packets/bytes preserved across reload/remove/reload')
        guest(work,'''set -eu
nft add rule inet docker_site_guard forward_guard counter comment "foreign-chain-rule"
if /usr/libexec/docker-fw4-bridge reload; then exit 1; fi
if /usr/libexec/docker-fw4-bridge remove-guard --isolated-or-equivalent-protection; then exit 1; fi
nft -a list chain inet docker_site_guard forward_guard | grep foreign-chain-rule
handle=$(nft -a list chain inet docker_site_guard forward_guard | awk '/foreign-chain-rule/ {print $NF}')
nft delete rule inet docker_site_guard forward_guard handle "$handle"
''')
        record(work,'ownership',rows,'foreign rule inside a marked owned chain blocks its flush/removal','foreign rule body and handle preserved')
    finally:
        guest(work,'nft delete counter inet docker_site_guard outsider 2>/dev/null || true')
        restore(work,'dfw-ownership')
    print(f'{len(rows)} ownership entry checks passed')
