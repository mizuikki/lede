"""Unknown named-counter instrumentation must not be mistaken for old statistics."""
import json
from driver import request
from fix_common import guest,record
from migration import test as upgrade
from migration_owner import table,normalized
SELF='/usr/libexec/docker-fw4-bridge '


def test(work):
    rows=[];before=[]
    def inject(w):
        guest(w,"set -eu; nft add counter inet docker_site_guard legacy_instrument '{ packets 7 bytes 42; }'; handle=$(nft -a list chain inet docker_site_guard input_guard | awk '/iifname \"eth1\" counter .* drop/ {print $NF}'); test -n \"$handle\"; nft replace rule inet docker_site_guard input_guard handle \"$handle\" iifname \"eth1\" counter name legacy_instrument drop")
        before.extend(o['rule'] for o in table(w) if 'rule' in o and any(e.get('counter')=='legacy_instrument' for e in o['rule']['expr']))
        if len(before)!=1:raise AssertionError('real named counter reference not observed')
        guest(w,'nft -j list counter inet docker_site_guard legacy_instrument >/tmp/dfw-instrument-before')
    upgrade(work,before_upgrade=inject,conservative=True)
    actual=[o['rule'] for o in table(work) if 'rule' in o and o['rule'].get('handle')==before[0]['handle']]
    if normalized(actual)!=normalized(before):raise AssertionError('named-counter legacy rule lost its body/handle')
    guest(work,"set -eu; nft -j list counter inet docker_site_guard legacy_instrument >/tmp/dfw-instrument-after; ucode -e 'import {readfile} from \"fs\"; let a=filter(json(readfile(\"/tmp/dfw-instrument-before\")).nftables,o=>o.counter)[0].counter, b=filter(json(readfile(\"/tmp/dfw-instrument-after\")).nftables,o=>o.counter)[0].counter; if(a.handle!=b.handle || b.packets<a.packets || b.bytes<a.bytes) die(\"counter changed or reset\");'")
    record(work,'migration-named',rows,'named counter reference is not normalized as anonymous statistics',before)
    guest(work,'set -eu; nft replace rule inet docker_site_guard input_guard handle '+str(before[0]['handle'])+' iifname "eth1" counter drop; '+SELF+'migrate; '+SELF+'sync; opkg configure docker-fw4-bridge; nft list counter inet docker_site_guard legacy_instrument; docker exec dfw-basic-client wget -T 3 -qO- http://1.1.1.1:18081/ | grep -q DFW_PUBLIC_CONTROL; ! docker exec dfw-basic-client wget -T 1 -qO- http://192.0.2.80:18082/ || exit 1')
    record(work,'migration-named',rows,'explicit conflict resolution recovers without deleting the foreign counter','same counter handle/nondecreasing values; actual ordinary egress/LAN controls')
    guest(work,'uci delete firewall.dfw_migration_wide; uci commit firewall; '+SELF+'reload; '+SELF+'sync; nft delete counter inet docker_site_guard legacy_instrument')
    return rows
