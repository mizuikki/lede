"""Start on a real old firmware: preserve unknown rules, fail atomically, retry."""
from fix_common import guest,record
from migration import test as upgrade
from migration_owner import table,normalized,test as owned
from driver import request
from services import container_control
SELF='/usr/libexec/docker-fw4-bridge '


def test(work):
    rows=[];before=[]
    def inject(w):
        guest(w,"nft add rule inet docker_site_guard input_guard ip saddr 192.0.2.227 counter; nft add rule inet docker_site_guard forward_guard ip saddr 192.0.2.228 counter comment 'explicit-before-upgrade'; nft add counter inet docker_site_guard migration_counter '{ packets 7 bytes 42; }'")
        before.extend(o['rule'] for o in table(w) if 'rule' in o and any(e.get('match',{}).get('right') in ('192.0.2.227','192.0.2.228') for e in o['rule']['expr']))
        if len(before)!=2:raise AssertionError('pre-existing foreign witnesses missing')
        guest(w,'nft -j list counter inet docker_site_guard migration_counter >/tmp/dfw-legacy-counter')
    upgrade(work,before_upgrade=inject,conservative=True)
    after=[o['rule'] for o in table(work) if 'rule' in o and o['rule'].get('handle') in [r['handle'] for r in before]]
    if normalized(after)!=normalized(before):raise AssertionError('upgrade removed pre-existing foreign rule')
    guest(work,'fw4 reload; nft -j list counter inet docker_site_guard migration_counter >/tmp/dfw-counter-after; cmp /tmp/dfw-legacy-counter /tmp/dfw-counter-after')
    after=[o['rule'] for o in table(work) if 'rule' in o and o['rule'].get('handle') in [r['handle'] for r in before]]
    if normalized(after)!=normalized(before):raise AssertionError('native reload removed retained legacy foreign rule')
    record(work,'migration-conflicts',rows,'real old upgrade conservatively retains both unmarked and marked foreign rules',before)
    for r in before:guest(work,'nft delete rule inet docker_site_guard '+r['chain']+' handle '+str(r['handle']))
    # Fail the actual atomic guard submission and confirm neither chain changes.
    # Represent a partially marked historical state using an atomic replacement
    # of one verified laboratory chain; the other remains genuinely old.
    guest(work,"nft -j list chain inet docker_site_guard forward_guard >/tmp/dfw-partial.json; ucode -e '\''import {readfile,writefile} from \"fs\"; let n=json(readfile(\"/tmp/dfw-partial.json\")).nftables, c=filter(n,o=>o.chain)[0].chain, r=[]; delete c.handle; c.comment=\"docker-fw4-bridge\"; push(r,{flush:{chain:{family:c.family,table:c.table,name:c.name}}},{delete:{chain:{family:c.family,table:c.table,name:c.name}}},{add:{chain:c}}); for(let o in n) if(o.rule) { delete o.rule.handle; o.rule.comment=\"docker-fw4-bridge\"; push(r,{add:{rule:o.rule}}); } writefile(\"/tmp/dfw-partial-apply.json\",sprintf(\"%J\",{nftables:r}));'\''; nft -j -f /tmp/dfw-partial-apply.json")
    original=table(work)
    guest(work,"mv /usr/sbin/nft /usr/sbin/nft.dfw-migration; printf '%s\\n' '#!/bin/sh' 'case \"$*\" in *guard.nft.apply*) exit 42;; esac' 'exec /usr/sbin/nft.dfw-migration \"$@\"' >/usr/sbin/nft; chmod +x /usr/sbin/nft")
    try:
        for _ in range(2):
            if not guest(work,SELF+'migrate',False)['rc']:raise AssertionError('failed guard submission accepted')
            if normalized(table(work))!=normalized(original):raise AssertionError('failed atomic migration modified static state')
        record(work,'migration-conflicts',rows,'guard transaction failure and retry leave both actual old chains intact','two failures, same handles and rule bodies; counters may increase')
    finally:guest(work,'mv /usr/sbin/nft.dfw-migration /usr/sbin/nft')
    # A changed site declaration is not evidence of the old rules' ownership.
    guest(work,'uci add_list docker-fw4-bridge.site.host_tcp_port=5009; uci commit docker-fw4-bridge')
    if not guest(work,SELF+'migrate',False)['rc']:raise AssertionError('unknown legacy policy was accepted')
    if normalized(table(work))!=normalized(original):raise AssertionError('configuration mismatch modified legacy guard')
    guest(work,'uci delete docker-fw4-bridge.site.host_tcp_port; uci commit docker-fw4-bridge; '+SELF+'migrate; '+SELF+'sync; nft -j list counter inet docker_site_guard migration_counter >/tmp/dfw-counter-after; cmp /tmp/dfw-legacy-counter /tmp/dfw-counter-after')
    container_control(work,'dfw-basic-client')
    guest(work,'docker exec dfw-basic-client wget -T 3 -qO- http://1.1.1.1:18081/ | grep -q DFW_PUBLIC_CONTROL; ! docker exec dfw-basic-client wget -T 1 -qO- http://192.0.2.80:18082/ || exit 1')
    record(work,'migration-conflicts',rows,'matching policy restoration completes migration without reboot','ordinary egress restored, same live LAN denied, foreign named counter intact')
    guest(work,'uci delete firewall.dfw_migration_wide; uci commit firewall; '+SELF+'reload; '+SELF+'sync; nft delete counter inet docker_site_guard migration_counter')
    owned(work,'recovered-old-upgrade')
    return rows
