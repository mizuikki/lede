"""Normal and deliberately missed-event recovery at 1/10/30 existing ordinary bridges."""
import json
import time
from driver import request

def test(work):
    results=[]
    def guest(cmd):
        r=request(work,{'action':'guest','command':cmd,'timeout':180})
        if r['rc']: raise AssertionError(r['output'])
        return r['output']
    def wait(prefix,limit):
        begin=time.monotonic()
        while time.monotonic()-begin<limit:
            if prefix in guest('nft list set inet fw4 dfb_sources'): return time.monotonic()
            time.sleep(.2)
        raise AssertionError('density recovery timed out')
    for n in (1,10,30):
        guest(f'for i in $(seq 1 {n}); do docker network create --subnet "172.29.$i.0/24" dfw-density-$i >/dev/null; done; /usr/libexec/docker-fw4-bridge sync; /etc/init.d/cron stop')
        try:
            begin=time.monotonic();guest('docker network create --subnet 172.29.250.0/24 -o com.docker.network.bridge.name=dfden0 dfw-density-new >/dev/null')
            normal=wait('172.29.250.0/24',20)-begin
            guest('docker network rm dfw-density-new >/dev/null; /usr/libexec/docker-fw4-bridge sync; mv /etc/hotplug.d/net/95-docker-fw4-bridge /tmp/dfw-density-hook; /etc/init.d/cron start')
            begin=time.monotonic();guest('docker network create --subnet 172.29.251.0/24 dfw-density-missed >/dev/null')
            missed=wait('172.29.251.0/24',80)-begin
            results.append({'existing_fixture_bridges':n,'normal_recovery_seconds':normal,'missed_event_recovery_seconds':missed,'poll_interval_seconds':.2})
            (work/'results/density.json').write_text(json.dumps(results,indent=2))
        finally:
            guest(f'test ! -f /tmp/dfw-density-hook || mv /tmp/dfw-density-hook /etc/hotplug.d/net/95-docker-fw4-bridge; docker network rm dfw-density-new dfw-density-missed $(for i in $(seq 1 {n}); do echo dfw-density-$i; done) >/dev/null 2>&1 || true; /etc/init.d/cron start; /usr/libexec/docker-fw4-bridge sync')
    print('three density event/recovery samples passed')
