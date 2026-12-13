"""Upgrade a prepared 0.1.0 firmware guest while probing the managed LAN boundary."""
import time
from pathlib import Path
from driver import request,ROOT
from fix_common import guest,record
from services import http_control,container_control


def test(work, package=None, expect_exposure=False, old_version="0.1.0-1", new_version=None, before_upgrade=None, conservative=False):
    rows=[]
    package=package or __import__('upgrade').package()[0]
    new_version=new_version or __import__('upgrade').package()[1]
    guest(work,"opkg status docker-fw4-bridge | grep -q 'Version: "+old_version+"'")
    guest(work,"for attempt in $(seq 1 60); do docker version --format '{{.Server.Version}}' 2>/dev/null | grep -qx 29.6.1 && break; sleep 1; done; docker version --format '{{.Server.Version}}' | grep -qx 29.6.1")
    http_control(work,'upstream','1.1.1.1',18081)
    http_control(work,'server','192.0.2.80',18082,directory='legal')
    positive=request(work,{'action':'peer','role':'admin','argv':['python3','-c','import urllib.request; print(urllib.request.urlopen("http://192.0.2.80:18082/",timeout=2).read().decode())']})
    if positive['rc'] or 'DFW_PUBLIC_CONTROL' not in positive['output']: raise AssertionError('LAN peer positive control failed: '+positive['output'])
    guest(work,'docker start dfw-basic-client >/dev/null; /usr/libexec/docker-fw4-bridge reload; /usr/libexec/docker-fw4-bridge sync; /etc/init.d/cron stop')
    container_control(work,'dfw-basic-client')
    guest(work,'''set -eu
uci set firewall.dfw_migration_wide=rule
uci set firewall.dfw_migration_wide.src='*'
uci set firewall.dfw_migration_wide.dest='*'
uci set firewall.dfw_migration_wide.proto=all
uci set firewall.dfw_migration_wide.target=ACCEPT
uci commit firewall
fw4 reload
/usr/libexec/docker-fw4-bridge sync
! docker exec dfw-basic-client wget -T 1 -qO- http://192.0.2.80:18082/ || exit 1
docker exec dfw-basic-client wget -T 3 -qO- http://1.1.1.1:18081/ | grep -q DFW_PUBLIC_CONTROL
''')
    record(work,'migration',rows,'old deployed raw rules protect an authorized bridge even with a broad native allow','same live LAN/public service controls')
    if before_upgrade: before_upgrade(work)
    r=request(work,{'action':'transfer','source':str(package),'target':'/tmp/dfw-migration.ipk'})
    if r['rc']: raise AssertionError(r['output'])
    upgrade_steps='''
if /usr/libexec/docker-fw4-bridge reload; then echo 0 >/tmp/dfw-migrate-reload; else echo 1 >/tmp/dfw-migrate-reload; fi
if /usr/libexec/docker-fw4-bridge sync; then echo 0 >/tmp/dfw-migrate-sync; else echo 1 >/tmp/dfw-migrate-sync; fi
''' if conservative else '/usr/libexec/docker-fw4-bridge reload\n/usr/libexec/docker-fw4-bridge sync\n'
    install_step='if opkg install /tmp/dfw-migration.ipk; then echo 0 >/tmp/dfw-migration-opkg; else echo 1 >/tmp/dfw-migration-opkg; fi\n' if conservative else 'opkg install /tmp/dfw-migration.ipk\n'
    guest(work,'''set -eu
docker exec dfw-basic-client rm -f /tmp/dfw-migration-stop /tmp/dfw-migration-probes
for n in $(seq 1 8); do
 docker exec -d dfw-basic-client sh -c 'while test ! -f /tmp/dfw-migration-stop; do if wget -T 1 -qO- http://192.0.2.80:18082/ | grep -q DFW_PUBLIC_CONTROL; then echo ACCEPT >>/tmp/dfw-migration-probes; else echo REFUSE >>/tmp/dfw-migration-probes; fi; sleep .05; done'
done
'''+install_step+upgrade_steps+'''docker exec dfw-basic-client touch /tmp/dfw-migration-stop
''')
    deadline=time.monotonic()+5
    while True:
        r=guest(work,'docker exec dfw-basic-client sh -c \'! ps | grep "while test" | grep -v grep\'',False)
        if not r['rc']: break
        if time.monotonic()>deadline: raise AssertionError('migration probe workers did not exit')
        time.sleep(.1)
    counts=guest(work,'docker exec dfw-basic-client sh -c \'echo ACCEPT=$(grep -c ACCEPT /tmp/dfw-migration-probes); echo REFUSE=$(grep -c REFUSE /tmp/dfw-migration-probes)\'')['output']
    import re
    accepted=int(re.findall(r'ACCEPT=(\d+)',counts)[-1]); refused=int(re.findall(r'REFUSE=(\d+)',counts)[-1])
    if not refused or (accepted>0)!=expect_exposure:
        raise AssertionError('migration isolation mismatch: '+counts)
    record(work,'migration',rows,'actual old-to-new upgrade probes',{'accepted':accepted,'refused':refused,'parallel_probes':8,'expected_exposure':expect_exposure,'scope':'sampled connections; no claim of a continuous zero window'})
    if conservative:
        guest(work,"set -eu; test $(cat /tmp/dfw-migrate-reload) = 1; test $(cat /tmp/dfw-migrate-sync) = 1; opkg status docker-fw4-bridge | grep -q 'Version: "+new_version+"'")
        return rows
    guest(work,"opkg status docker-fw4-bridge | grep -q 'Version: "+new_version+"' && /usr/libexec/docker-fw4-bridge sync && docker exec dfw-basic-client wget -T 3 -qO- http://1.1.1.1:18081/ | grep -q DFW_PUBLIC_CONTROL && ! docker exec dfw-basic-client wget -T 1 -qO- http://192.0.2.80:18082/")
    positive=request(work,{'action':'peer','role':'admin','argv':['python3','-c','import urllib.request; print(urllib.request.urlopen("http://192.0.2.80:18082/",timeout=2).read().decode())']})
    if positive['rc'] or 'DFW_PUBLIC_CONTROL' not in positive['output']: raise AssertionError('LAN peer control failed after upgrade: '+positive['output'])
    guest(work,'uci delete firewall.dfw_migration_wide; uci commit firewall; /usr/libexec/docker-fw4-bridge reload; /usr/libexec/docker-fw4-bridge sync')
    record(work,'migration',rows,'upgraded package preserves public egress and rejects the same live LAN target','real network controls after upgrade')
    print('old-to-new package migration checks passed')
