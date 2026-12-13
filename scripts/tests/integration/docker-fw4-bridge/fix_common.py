"""Small helpers for real firmware fixes; every assertion keeps its failure output."""
import json
from driver import request


def guest(work, command, ok=True, timeout=240):
    r=request(work, {'action':'guest','command':command,'timeout':timeout})
    if ok and r['rc']:
        raise AssertionError(r['output'])
    return r


def status(work):
    text=guest(work,'/usr/libexec/docker-fw4-bridge status')['output'].replace('\r','')
    lines=[s for s in text.splitlines() if s.startswith('{ ') or s.startswith('{"')]
    if len(lines)!=1:
        raise AssertionError('expected exactly one current-state JSON: '+text)
    return json.loads(lines[0])


def record(work, suite, rows, name, evidence):
    rows.append({'name':name,'result':'PASS','evidence':evidence})
    (work/'results'/f'{suite}.json').write_text(json.dumps(rows,indent=2))


def save(work, name):
    guest(work,f'cp /etc/config/docker-fw4-bridge /root/{name}.config; /etc/init.d/cron stop; /usr/libexec/docker-fw4-bridge sync')


def restore(work, name):
    guest(work,f'uci revert docker-fw4-bridge; cp /root/{name}.config /etc/config/docker-fw4-bridge; /usr/libexec/docker-fw4-bridge reload; /usr/libexec/docker-fw4-bridge sync')
