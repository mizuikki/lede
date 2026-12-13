"""Runtime WAN coverage: absent, late, lost, restored and explicitly asymmetric."""
from fix_common import guest,status,record,save,restore


def test(work):
    rows=[]
    from driver import request
    from services import container_control
    container_control(work,'dfw-publish')
    positive=request(work,{'action':'peer','role':'admin','argv':['python3','-c','import urllib.request; print(urllib.request.urlopen("http://192.0.2.1:18090/",timeout=2).read().decode())']})
    if positive['rc'] or 'SERVICE' not in positive['output']: raise AssertionError('live publisher control failed')
    def wan_refused():
        r=request(work,{'action':'peer','role':'outside','argv':['python3','-c','import socket; s=socket.create_connection(("198.51.100.2",18090),timeout=1); s.close()']})
        if not r['rc']: raise AssertionError('WAN publishing exposed during coverage degradation')
    wan_refused()
    save(work,'dfw-coverage')
    try:
        guest(work,'uci set docker-fw4-bridge.site.source_device=wan9; uci commit docker-fw4-bridge; /usr/libexec/docker-fw4-bridge check')
        for action in ('reload','sync'):
            if guest(work,'/usr/libexec/docker-fw4-bridge '+action,False)['rc']==0:
                raise AssertionError('absent sole WAN source accepted')
        s=status(work)
        if 'wan9' not in s['coverage']['missing_devices'] or 'eth1' not in s['coverage']['uncovered_exits'] or s['actual_leases']:
            raise AssertionError(s)
        wan_refused()
        record(work,'coverage',rows,'syntactically valid typo cannot protect the actual single WAN',s)
        restore(work,'dfw-coverage')
        guest(work,'uci add_list docker-fw4-bridge.site.source_device=dfwan2; uci add_list docker-fw4-bridge.main.internet_device=dfwan2; uci commit docker-fw4-bridge')
        if guest(work,'/usr/libexec/docker-fw4-bridge reload',False)['rc']==0:
            raise AssertionError('late second WAN did not degrade authorization')
        if status(work)['authorization_valid']:
            raise AssertionError('partial multi-WAN coverage signed leases')
        wan_refused()
        record(work,'coverage',rows,'multi-WAN partial absence blocks new authorization',status(work))
        guest(work,'ip link add dfwan2 type dummy; ip link set dfwan2 up; ip addr add 203.0.113.2/24 dev dfwan2; /usr/libexec/docker-fw4-bridge sync')
        if not status(work)['authorization_valid']:
            raise AssertionError('late device did not recover without configuration reload')
        record(work,'coverage',rows,'late WAN recovers using the same applied configuration',status(work))
        guest(work,'ip link del dfwan2')
        if guest(work,'/usr/libexec/docker-fw4-bridge sync',False)['rc']==0:
            raise AssertionError('lost WAN signed leases')
        s=status(work)
        if s['actual_leases'] or 'dfwan2' not in s['coverage']['missing_devices']:
            raise AssertionError(s)
        wan_refused()
        record(work,'coverage',rows,'WAN disappearance withdraws authorization',s)
        guest(work,'ip link add dfwan2 type dummy; ip link set dfwan2 up; ip addr add 203.0.113.2/24 dev dfwan2; /usr/libexec/docker-fw4-bridge sync')
        if not status(work)['authorization_valid']:
            raise AssertionError('restored WAN failed to recover')
        record(work,'coverage',rows,'restored WAN resumes finite authorization',status(work))
        # Two exits need not be the ingress devices: explicit mapping accounts for asymmetry.
        guest(work,'uci set docker-fw4-bridge.site.source_device=eth1; uci set docker-fw4-bridge.asymmetric=coverage; uci set docker-fw4-bridge.asymmetric.internet_device=dfwan2; uci add_list docker-fw4-bridge.asymmetric.source_device=eth1; uci commit docker-fw4-bridge; /usr/libexec/docker-fw4-bridge check; /usr/libexec/docker-fw4-bridge reload; /usr/libexec/docker-fw4-bridge sync')
        if not status(work)['authorization_valid']:
            raise AssertionError('declared asymmetric device mapping rejected')
        record(work,'coverage',rows,'explicit asymmetric exit-to-source mapping avoids equality restriction',status(work))
    finally:
        guest(work,'ip link del dfwan2 2>/dev/null || true')
        restore(work,'dfw-coverage')
    guest(work,'docker exec dfw-basic-client wget -T 3 -qO- http://1.1.1.1:18081/ | grep -q DFW_PUBLIC_CONTROL')
    record(work,'coverage',rows,'normal single WAN still carries actual public HTTP','working container and real isolated server')
    print(f'{len(rows)} WAN coverage checks passed')
