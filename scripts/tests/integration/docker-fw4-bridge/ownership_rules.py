"""Actual marked chains and foreign rule identities during normal lifecycle."""
import json
from fix_common import guest as _guest,record
SELF='/usr/libexec/docker-fw4-bridge '

def guest(work, command, ok=True):
    return _guest(work,'set -eu; '+command,ok)



def table(work):
    out=guest(work,'nft -j list table inet docker_site_guard')['output'].replace('\r','')
    lines=[x for x in out.splitlines() if x.startswith('{"nftables"')]
    if len(lines)!=1:raise AssertionError('missing real nft JSON: '+out)
    return json.loads(lines[0])['nftables']


def normalized(v):
    if isinstance(v,list):return [normalized(x) for x in v]
    if isinstance(v,dict):return {k:normalized(x) for k,x in v.items() if k not in ('packets','bytes')}
    return v


def test(work, label='fresh-current'):
    rows=[]
    guest(work,SELF+'reload; '+SELF+'sync; /etc/init.d/cron stop')
    # Missing current runtime pieces must be restored before native reload can
    # erase its restriction rules. The wrapper checks the actual pre-reload state.
    for missing in ('table','chain','set','rules'):
        guest(work,SELF+'reload; '+SELF+'sync; /etc/init.d/cron stop')
        command={'table':'nft delete table inet docker_bridge_guard',
                 'chain':'nft flush chain inet docker_bridge_guard input_guard; nft delete chain inet docker_bridge_guard input_guard',
                 'rules':'nft flush chain inet docker_bridge_guard input_guard',
                 'set':'nft flush chain inet docker_bridge_guard forward_guard; nft delete set inet docker_bridge_guard dfb_sources'}[missing]
        guest(work,command)
        guest(work,'''mv /sbin/fw4 /sbin/fw4.dfw-recovery
cat >/sbin/fw4 <<'WRAP'
#!/bin/sh
set -eu
nft list chain inet docker_bridge_guard input_guard >/dev/null
nft list chain inet docker_bridge_guard forward_guard >/dev/null
for name in dfb_sources dfb_interfaces dfb_protected; do nft list set inet docker_bridge_guard "$name" >/dev/null; done
exec /sbin/fw4.dfw-recovery "$@"
WRAP
chmod +x /sbin/fw4''')
        try:
            guest(work,SELF+'reload; '+SELF+'sync')
            guest(work,'docker exec dfw-basic-client wget -T 3 -qO- http://1.1.1.1:18081/ | grep -q DFW_PUBLIC_CONTROL; ! docker exec dfw-basic-client wget -T 2 -qO- http://192.0.2.80:18082/')
            record(work,'ownership-rules',rows,'missing runtime '+missing+' is recovered before native reload','actual 2 chains and 3 sets checked before fw4; live public/LAN controls')
        finally:
            guest(work,'mv /sbin/fw4.dfw-recovery /sbin/fw4')
    for chain in ('input_guard','forward_guard'):
        guest(work,'cp /var/run/docker-fw4-bridge/guard.nft /tmp/ownership-guard; nft flush chain inet docker_site_guard '+chain+'; nft delete chain inet docker_site_guard '+chain+'; nft add chain inet docker_site_guard '+chain)
        before=table(work)
        for action in ('reload','sync','remove-guard --isolated-or-equivalent-protection'):
            if guest(work,SELF+action,False)['rc']==0: raise AssertionError('unmarked chain was adopted')
            if normalized(table(work))!=normalized(before): raise AssertionError('unmarked chain changed')
        record(work,'ownership-rules',rows,'unmarked '+chain+' is never adopted','exact table/chain handles and contents retained across reload/sync/removal')
        guest(work,'nft delete chain inet docker_site_guard '+chain+'; '+SELF+'reload; '+SELF+'sync')
    for chain in ('input_guard','forward_guard'):
        hook='input' if chain=='input_guard' else 'forward'
        guest(work,'nft flush chain inet docker_site_guard '+chain+'; nft delete chain inet docker_site_guard '+chain+'; nft add chain inet docker_site_guard '+chain+' \'{ type filter hook '+hook+' priority 5; policy accept; comment "docker-fw4-bridge"; }\'')
        before=table(work)
        for action in ('reload','sync','remove-guard --isolated-or-equivalent-protection'):
            if guest(work,SELF+action,False)['rc']==0: raise AssertionError('malformed marked chain was accepted')
            if normalized(table(work))!=normalized(before): raise AssertionError('malformed chain changed')
        record(work,'ownership-rules',rows,'malformed marked '+chain+' is conservatively retained','wrong priority with owner comment refuses reload/sync/removal without mutation')
        guest(work,'nft delete chain inet docker_site_guard '+chain+'; '+SELF+'reload; '+SELF+'sync')
    n=table(work)
    chains=[o['chain'] for o in n if 'chain' in o and o['chain']['name'] in ('input_guard','forward_guard')]
    if len(chains)!=2 or any(c.get('comment')!='docker-fw4-bridge' or c.get('type')!='filter' or c.get('prio')!=-5 or c.get('policy')!='accept' or c.get('hook')!=('input' if c['name']=='input_guard' else 'forward') for c in chains):raise AssertionError('actual static chain ownership or hook attributes incorrect')
    if any(o['rule'].get('comment')!='docker-fw4-bridge' for o in n if 'rule' in o):raise AssertionError('actual package rules unmarked')
    record(work,'ownership-rules',rows,label+' has two actually marked kernel chains and rules',{'chains':chains,'rules':[o['rule'] for o in n if 'rule' in o]})
    guest(work,"nft add counter inet docker_site_guard ownership_foreign '{ packets 7 bytes 42; }'; nft add chain inet docker_site_guard ownership_foreign; nft add rule inet docker_site_guard ownership_foreign ip saddr 192.0.2.226 counter name ownership_foreign; nft -j list counter inet docker_site_guard ownership_foreign >/tmp/dfw-ownership-counter")
    try:
        for chain,comment in (('input_guard',''),('forward_guard',''),('input_guard',' comment "explicit-foreign"'),('forward_guard',' comment "explicit-foreign"'),('input_guard',' name ownership_foreign'),('forward_guard',' name ownership_foreign comment "explicit-named"')):
            guest(work,'nft add rule inet docker_site_guard '+chain+' ip saddr 192.0.2.227 counter'+comment)
            before=table(work)
            foreign=[o['rule'] for o in before if 'rule' in o and o['rule']['chain']==chain and o['rule'].get('comment')!='docker-fw4-bridge']
            if len(foreign)!=1:raise AssertionError('foreign insertion not observed')
            for action,success in (('sync',False),('reload',False),('start',False),('remove-guard --isolated-or-equivalent-protection',False),('prepare-uninstall --isolated-or-equivalent-protection',False),('fw4 reload',True)):
                cmd=action if action.startswith('fw4') else SELF+action
                r=guest(work,cmd,False)
                if (r['rc']==0)!=success:raise AssertionError('unexpected ownership result '+action+': '+r['output'])
                after=table(work)
                actual=[o['rule'] for o in after if 'rule' in o and o['rule'].get('handle')==foreign[0]['handle']]
                if normalized(actual)!=normalized(foreign):raise AssertionError('foreign handle/expression/body changed: '+action)
                guest(work,'nft -j list counter inet docker_site_guard ownership_foreign >/tmp/dfw-ownership-counter-after; cmp /tmp/dfw-ownership-counter /tmp/dfw-ownership-counter-after')
                record(work,'ownership-rules',rows,label+' '+chain+(' marked' if foreign[0].get('comment') else ' unmarked')+' foreign rule survives '+action,{'handle':foreign[0]['handle'],'expr':foreign[0]['expr'],'action_rc':r['rc']})
            guest(work,'nft delete rule inet docker_site_guard '+chain+' handle '+str(foreign[0]['handle'])+'; '+SELF+'reload; '+SELF+'sync; /etc/init.d/cron stop')
        handles=[c['handle'] for c in chains]
        guest(work,SELF+'start; '+SELF+'reload; '+SELF+'start; '+SELF+'sync')
        current=[o['chain']['handle'] for o in table(work) if 'chain' in o and o['chain']['name'] in ('input_guard','forward_guard')]
        if current!=handles:raise AssertionError('marked chains were replaced by repeated initialization')
        record(work,'ownership-rules',rows,label+' repeated start/reload retains actual chain identities',current)
    finally:
        guest(work,'nft flush chain inet docker_site_guard ownership_foreign; nft delete chain inet docker_site_guard ownership_foreign; nft delete counter inet docker_site_guard ownership_foreign')
    print(f'{len(rows)} actual rule ownership checks passed')
