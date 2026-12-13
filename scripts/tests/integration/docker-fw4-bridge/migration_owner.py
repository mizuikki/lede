"""Actual marked chains and foreign rule identities after a live upgrade."""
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
    n=table(work)
    chains=[o['chain'] for o in n if 'chain' in o and o['chain']['name'] in ('input_guard','forward_guard')]
    if len(chains)!=2 or any(c.get('comment')!='docker-fw4-bridge' or c.get('type')!='filter' or c.get('prio')!=-5 or c.get('policy')!='accept' or c.get('hook')!=('input' if c['name']=='input_guard' else 'forward') for c in chains):raise AssertionError('actual static chain ownership or hook attributes incorrect')
    if any(o['rule'].get('comment')!='docker-fw4-bridge' for o in n if 'rule' in o):raise AssertionError('actual package rules unmarked')
    record(work,'migration-ownership',rows,label+' has two actually marked kernel chains and rules',{'chains':chains,'rules':[o['rule'] for o in n if 'rule' in o]})
    guest(work,"nft add counter inet docker_site_guard migration_foreign '{ packets 7 bytes 42; }'; nft add chain inet docker_site_guard migration_foreign; nft add rule inet docker_site_guard migration_foreign ip saddr 192.0.2.226 counter name migration_foreign; nft -j list counter inet docker_site_guard migration_foreign >/tmp/dfw-migration-counter")
    try:
        for chain,comment in (('input_guard',''),('forward_guard',''),('input_guard',' comment "explicit-foreign"'),('forward_guard',' comment "explicit-foreign"')):
            guest(work,'nft add rule inet docker_site_guard '+chain+' ip saddr 192.0.2.227 counter'+comment)
            before=table(work)
            foreign=[o['rule'] for o in before if 'rule' in o and o['rule']['chain']==chain and o['rule'].get('comment')!='docker-fw4-bridge']
            if len(foreign)!=1:raise AssertionError('foreign insertion not observed')
            for action,success in (('sync',False),('reload',False),('start',False),('migrate',False),('remove-guard --isolated-or-equivalent-protection',False),('prepare-uninstall --isolated-or-equivalent-protection',False),('fw4 reload',True)):
                cmd=action if action.startswith('fw4') else SELF+action
                r=guest(work,cmd,False)
                if (r['rc']==0)!=success:raise AssertionError('unexpected ownership result '+action+': '+r['output'])
                after=table(work)
                actual=[o['rule'] for o in after if 'rule' in o and o['rule'].get('handle')==foreign[0]['handle']]
                if normalized(actual)!=normalized(foreign):raise AssertionError('foreign handle/expression/body changed: '+action)
                guest(work,'nft -j list counter inet docker_site_guard migration_foreign >/tmp/dfw-migration-counter-after; cmp /tmp/dfw-migration-counter /tmp/dfw-migration-counter-after')
                record(work,'migration-ownership',rows,label+' '+chain+(' marked' if comment else ' unmarked')+' foreign rule survives '+action,{'handle':foreign[0]['handle'],'expr':foreign[0]['expr'],'action_rc':r['rc']})
            guest(work,'nft delete rule inet docker_site_guard '+chain+' handle '+str(foreign[0]['handle'])+'; '+SELF+'reload; '+SELF+'sync; /etc/init.d/cron stop')
        handles=[c['handle'] for c in chains]
        guest(work,SELF+'migrate; '+SELF+'start; '+SELF+'migrate; '+SELF+'sync')
        current=[o['chain']['handle'] for o in table(work) if 'chain' in o and o['chain']['name'] in ('input_guard','forward_guard')]
        if current!=handles:raise AssertionError('marked chains were replaced by repeated migration')
        record(work,'migration-ownership',rows,label+' repeated start/migrate retains actual chain identities',current)
    finally:
        guest(work,'nft flush chain inet docker_site_guard migration_foreign; nft delete chain inet docker_site_guard migration_foreign; nft delete counter inet docker_site_guard migration_foreign')
    print(f'{len(rows)} actual migration ownership checks passed')
