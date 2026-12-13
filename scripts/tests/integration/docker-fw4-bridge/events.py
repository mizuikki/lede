"""Measure real net hotplug and a deliberately missed event through the cron entry."""
import json
import time
from driver import request


def test(work):
    results=[]
    def guest(cmd,ok=True):
        r=request(work,{'action':'guest','command':cmd})
        if ok and r['rc']: raise AssertionError(r['output'])
        return r
    def wait(prefix,timeout):
        end=time.monotonic()+timeout
        while time.monotonic()<end:
            r=guest('nft list set inet fw4 dfb_sources',False)
            if prefix in r['output']: return time.monotonic()
            time.sleep(.2)
        raise AssertionError('network authorization did not recover: '+prefix)
    def record(name,evidence):
        results.append({'name':name,'result':'PASS','evidence':evidence})
        (work/'results/events.json').write_text(json.dumps(results,indent=2))
    # Suppress periodic correction so only the actual kernel hotplug path can pass.
    guest('/etc/init.d/cron stop; /usr/libexec/docker-fw4-bridge sync')
    try:
        begin=time.monotonic()
        guest('docker network create --subnet 172.30.48.0/24 -o com.docker.network.bridge.name=dfevent0 dfw-event')
        ready=wait('172.30.48.0/24',12)
        record('real custom bridge hotplug authorizes without manual sync',{'seconds':ready-begin,'poll_interval_seconds':.2})
        out=guest('cat /sys/class/net/dfevent0/ifindex')['output']
        old=next(int(w) for w in out.split() if w.isdigit())
        guest('docker network rm dfw-event')
        end=time.monotonic()+12
        while time.monotonic()<end:
            if '172.30.48.0/24' not in guest('nft list set inet fw4 dfb_sources')['output']: break
            time.sleep(.2)
        else: raise AssertionError('deleted custom bridge retains live authorization')
        begin=time.monotonic()
        guest('docker network create --subnet 172.30.48.0/24 -o com.docker.network.bridge.name=dfevent0 dfw-event')
        wait('172.30.48.0/24',12)
        out=guest('cat /sys/class/net/dfevent0/ifindex')['output']
        new=next(int(w) for w in out.split() if w.isdigit())
        if new==old: raise AssertionError('test did not change interface identity')
        record('same device name recreated with a different kernel index',{'before':old,'after':new,'seconds':time.monotonic()-begin})
        guest('docker network rm dfw-event; /usr/libexec/docker-fw4-bridge sync')
        # Remove only this package's event hook briefly; retain crond and static protection.
        guest('mv /etc/hotplug.d/net/95-docker-fw4-bridge /tmp/dfw-hotplug.saved; /etc/init.d/cron start')
        try:
            begin=time.monotonic()
            guest('docker network create --subnet 172.30.49.0/24 dfw-missed-event')
            immediate=guest('nft list set inet fw4 dfb_sources')['output']
            if '172.30.49.0/24' in immediate: raise AssertionError('missed-event test unexpectedly synchronized immediately')
            ready=wait('172.30.49.0/24',75)
            record('real BusyBox cron recovers deliberately missed network event',{'seconds':ready-begin,'poll_interval_seconds':.2})
        finally:
            guest('mv /tmp/dfw-hotplug.saved /etc/hotplug.d/net/95-docker-fw4-bridge; docker network rm dfw-missed-event; /usr/libexec/docker-fw4-bridge sync')
    finally:
        guest('/etc/init.d/cron start; docker network rm dfw-event >/dev/null 2>&1 || true; /usr/libexec/docker-fw4-bridge sync')
    print(f'{len(results)} event/recovery checks passed')
