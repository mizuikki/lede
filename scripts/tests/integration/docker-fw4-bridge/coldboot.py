"""Three real power cycles on one disk, then one invalid strict-gate boot."""
import json
import re
import time
from driver import request,up,ROOT


def test(work):
    results=[]

    def guest(cmd,success=True):
        r=request(work,{'action':'guest','command':cmd})
        if success and r['rc']: raise AssertionError(r['output'])
        return r

    def record(name,evidence):
        results.append({'name':name,'result':'PASS','evidence':evidence})
        (work/'results/coldboot.json').write_text(json.dumps(results,indent=2))

    def powercycle():
        log=work/'logs/outside-service.log'
        offset=log.stat().st_size if log.exists() else 0
        request(work,{'action':'down'})
        deadline=time.monotonic()+20
        while (work/'control.sock').exists():
            if time.monotonic()>deadline: raise RuntimeError('shutdown cleanup incomplete')
            time.sleep(.1)
        begin=time.monotonic()
        up(work,ROOT/'bin/targets/x86/64/openwrt-x86-64-generic-ext4-combined-efi.img.gz')
        return begin,offset

    def probe_statistics(offset):
        raw=(work/'logs/outside-service.log').read_bytes()[offset:].decode(errors='replace')
        rows=[]
        for line in raw.splitlines():
            try: r=json.loads(line)
            except ValueError: continue
            if 'accepted' in r: rows.append(r)
        if not rows: raise AssertionError('boot-time WAN probes missing')
        if any(r['accepted'] for r in rows): raise AssertionError('WAN connection accepted during boot: '+raw)
        gaps=[]
        previous={}
        for row in rows:
            key=(row['host'],row['port'])
            if key in previous: gaps.append(row['time']-previous[key])
            previous[key]=row['time']
        return {'probes':len(rows),'accepted':0,'largest_same_target_gap_seconds':max(gaps,default=0)}

    def ui(port,marker):
        r=request(work,{'action':'peer','role':'admin','argv':['python3','-c',
            f'import urllib.request; print(urllib.request.urlopen("http://192.0.2.1:{port}/",timeout=2).read().decode())']})
        if r['rc'] or marker not in r['output']: raise AssertionError(r['output'])
        return r['output']

    guest('docker update --restart unless-stopped dfw-publish dfw-host && docker start dfw-publish dfw-host >/dev/null')
    old=re.findall(r'[0-9a-f]{8}-[0-9a-f-]{27,}',guest('cat /proc/sys/kernel/random/boot_id')['output'])[-1]
    for cycle in range(1,4):
        begin,offset=powercycle()
        deadline=time.monotonic()+90
        while True:
            try:
                ui(5001,'ADMIN_UI'); ui(9100,'METRICS_UI')
                break
            except AssertionError:
                if time.monotonic()>deadline: raise
                time.sleep(.5)
        current=re.findall(r'[0-9a-f]{8}-[0-9a-f-]{27,}',guest('cat /proc/sys/kernel/random/boot_id')['output'])[-1]
        if current==old: raise AssertionError('boot ID unchanged')
        old=current
        public=work/'transfer/public'
        request(work,{'action':'peer','role':'upstream','background':True,'argv':['python3','-m','http.server','18081','--bind','1.1.1.1','--directory',str(public)]})
        deadline=time.monotonic()+90
        while True:
            r=guest('docker exec dfw-basic-client wget -T 2 -qO- http://1.1.1.1:18081/ | grep -q DFW_PUBLIC_CONTROL',False)
            if r['rc']==0: break
            if time.monotonic()>deadline: raise AssertionError(r['output'])
            time.sleep(.5)
        stats=probe_statistics(offset)
        stats['ui_and_dynamic_recovery_seconds']=time.monotonic()-begin
        stats['boot_id']=current
        record(f'cold boot {cycle}: two management UIs and dynamic HTTP recover; WAN probes refused',stats)
    guest('uci set docker-fw4-bridge.main.permission_ttl=60; uci commit docker-fw4-bridge')
    begin,offset=powercycle()
    guest('! /etc/init.d/dockerd running && ! pidof dockerd && cat /var/run/docker-fw4-bridge/last_failure && cat /var/run/docker-fw4-bridge/gate_state')
    record('invalid strict startup configuration prevents Docker restoration',probe_statistics(offset))
    guest('uci set docker-fw4-bridge.main.permission_ttl=180; uci commit docker-fw4-bridge; /usr/libexec/docker-fw4-bridge boot')
    deadline=time.monotonic()+90
    while True:
        try: ui(5001,'ADMIN_UI'); break
        except AssertionError:
            if time.monotonic()>deadline: raise
            time.sleep(.5)
    record('strict startup recovers after correcting the configuration','same disk, no manual daemon bypass')
    print(f'{len(results)} cold-boot checks passed')


def static_failure(work):
    def guest(cmd,success=True):
        r=request(work,{'action':'guest','command':cmd})
        if success and r['rc']: raise AssertionError(r['output'])
        return r
    command='''set -eu
test ! -f /usr/sbin/nft.dfw-real
mv /usr/sbin/nft /usr/sbin/nft.dfw-real
cat >/usr/sbin/nft <<'SHIM'
#!/bin/sh
case "$*" in *guard.nft*) exit 42;; esac
exec /usr/sbin/nft.dfw-real "$@"
SHIM
chmod +x /usr/sbin/nft
sync
'''
    guest(command)
    request(work,{'action':'down'})
    deadline=time.monotonic()+20
    while (work/'control.sock').exists():
        if time.monotonic()>deadline: raise RuntimeError('shutdown incomplete')
        time.sleep(.1)
    try:
        up(work,ROOT/'bin/targets/x86/64/openwrt-x86-64-generic-ext4-combined-efi.img.gz')
        state=guest('! pidof dockerd && ! /etc/init.d/dockerd running && cat /var/run/docker-fw4-bridge/last_failure && cat /var/run/docker-fw4-bridge/gate_state')['output']
        if 'static-protection-failed' not in state: raise AssertionError('static guard failure not diagnosed: '+state)
        result={'result':'PASS','name':'static guard load failure prevents strict Docker restoration','evidence':state}
        (work/'results/static-gate-failure.json').write_text(json.dumps(result,indent=2))
    finally:
        guest('mv /usr/sbin/nft.dfw-real /usr/sbin/nft; /usr/libexec/docker-fw4-bridge boot')
    deadline=time.monotonic()+90
    while True:
        r=guest('docker info >/dev/null 2>&1',False)
        if r['rc']==0: break
        if time.monotonic()>deadline: raise AssertionError(r['output'])
        time.sleep(.5)
    print('static protection failure and recovery gate passed')
