"""A real old-to-new upgrade with live LAN publisher and sampled WAN refusals."""
import json,time
from driver import request,HERE
from fix_common import guest,record
from migration import test as upgrade
from services import http_control


def test(work):
    rows=[]
    r=request(work,{'action':'transfer','source':str(HERE/'fixtures/respond.sh'),'target':'/tmp/dfw-migration-respond.sh'})
    if r['rc']:raise AssertionError(r['output'])
    guest(work,'chmod +x /tmp/dfw-migration-respond.sh')
    http_control(work,'upstream','1.1.1.1',18081)
    guest(work,"for attempt in $(seq 1 60); do docker version --format '{{.Server.Version}}' 2>/dev/null | grep -qx 29.6.1 && break; sleep 1; done; docker version --format '{{.Server.Version}}' | grep -qx 29.6.1")
    guest(work,'''set -eu
docker network create --subnet 172.30.88.0/24 -o com.docker.network.bridge.name=dbr-mpub dfw-migration-publisher
docker run -d --pull=never --name dfw-migration-publisher --network dfw-migration-publisher -p 18090:80 -e TEST_MARKER=DFW_MIGRATION_PUBLISHER -v /tmp/dfw-migration-respond.sh:/respond:ro alpine:3.23 busybox nc -lk -p 80 -e /respond
uci set docker-fw4-bridge.migration_publisher=network
uci set docker-fw4-bridge.migration_publisher.name=dfw-migration-publisher
uci set docker-fw4-bridge.migration_publisher.policy=unmanaged
uci commit docker-fw4-bridge
uci set firewall.dfw_mpub=zone
uci set firewall.dfw_mpub.name=mpub
uci set firewall.dfw_mpub.device=dbr-mpub
uci set firewall.dfw_mpub.input=REJECT
uci set firewall.dfw_mpub.output=ACCEPT
uci set firewall.dfw_mpub.forward=REJECT
uci set firewall.dfw_migration_pub=rule
uci set firewall.dfw_migration_pub.src='*'
uci set firewall.dfw_migration_pub.dest='*'
uci set firewall.dfw_migration_pub.proto=tcp
uci set firewall.dfw_migration_pub.dest_port=80
uci set firewall.dfw_migration_pub.target=ACCEPT
uci commit firewall
fw4 reload
/usr/libexec/docker-fw4-bridge sync
''')
    def positive():
        r=request(work,{'action':'peer','role':'admin','argv':['python3','-c','import urllib.request; print(urllib.request.urlopen("http://192.0.2.1:18090/",timeout=2).read().decode())']})
        if r['rc'] or 'DFW_MIGRATION_PUBLISHER' not in r['output']:raise AssertionError('live publisher LAN positive failed: '+r['output'])
    deadline=time.monotonic()+10
    while True:
        try: positive();break
        except AssertionError:
            if time.monotonic()>deadline:raise
            time.sleep(.1)
    code='''import socket,time,json
while True:
 t=time.monotonic()
 try:
  with socket.create_connection(('198.51.100.2',18090),timeout=.1): accepted=True
 except OSError: accepted=False
 print(json.dumps({'tag':'migration-publisher','time':t,'accepted':accepted}),flush=True)
 time.sleep(.05)
'''
    handle=request(work,{'action':'peer','role':'outside','argv':['python3','-u','-c',code],'background':True})
    try:
        upgrade(work)
        positive()
    finally:request(work,{'action':'service-stop','pid':handle['pid']})
    samples=[]
    for line in (work/'logs/outside-service.log').read_text().splitlines():
        try: r=json.loads(line)
        except ValueError:continue
        if r.get('tag')=='migration-publisher':samples.append(r)
    if not samples or any(x['accepted'] for x in samples):raise AssertionError('WAN migration probe mismatch: '+str(samples))
    record(work,'migration-wan',rows,'actual published service stays reachable from LAN and sampled WAN connections refuse',{'accepted':0,'refused':len(samples),'samples':samples,'scope':'sampled interval, not a proof of zero exposure for every packet'})
    guest(work,'set -eu; docker rm -f dfw-migration-publisher; docker network rm dfw-migration-publisher; uci delete firewall.dfw_migration_pub; uci delete firewall.dfw_mpub; uci commit firewall; uci delete docker-fw4-bridge.migration_publisher; uci commit docker-fw4-bridge; /usr/libexec/docker-fw4-bridge reload; /usr/libexec/docker-fw4-bridge sync')
    return rows
