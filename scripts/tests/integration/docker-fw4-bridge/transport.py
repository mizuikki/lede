"""Real HTTP/HTTPS/DNS/UDP paths and SNAT, with independent endpoint controls."""
import json
import time
import subprocess
from driver import request,HERE


def test(work):
    results=[]
    def guest(cmd,success=True):
        r=request(work,{'action':'guest','command':cmd})
        if success and r['rc']: raise AssertionError(r['output'])
        return r
    def peer(role,argv,success=True):
        r=request(work,{'action':'peer','role':role,'argv':argv})
        if success and r['rc']: raise AssertionError(r['output'])
        return r
    def record(name,evidence):
        results.append({'name':name,'result':'PASS','evidence':evidence})
        (work/'results/transport.json').write_text(json.dumps(results,indent=2))
    tls = work / 'tls'
    tls.mkdir(mode=0o700,exist_ok=True)
    if not (tls / 'key.pem').exists():
        subprocess.run(['openssl','req','-x509','-newkey','rsa:2048','-noenc','-keyout',str(tls/'key.pem'),
                        '-out',str(tls/'cert.pem'),'-days','2','-subj','/CN=1.1.1.1','-addext','subjectAltName=IP:1.1.1.1'],
                       check=True,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
        (tls/'key.pem').chmod(0o600)
    for mode,port in (('http',18096),('tls',18443),('dns',53),('udp',18094),('stream',18095)):
        argv=['python3',str(HERE/'fixtures/services.py'),mode,'--port',str(port)]
        if mode=='tls': argv+=['--cert',str(tls/'cert.pem'),'--key',str(tls/'key.pem')]
        request(work,{'action':'peer','role':'upstream','argv':argv,'background':True,'privilege':'bind' if mode=='dns' else None})
    deadline=time.monotonic()+5
    while True:
        r=peer('upstream',['python3','-c','import urllib.request; print(urllib.request.urlopen("http://1.1.1.1:18096/",timeout=1).read().decode())'],False)
        if r['rc']==0 and 'DFW_PROTOCOL' in r['output']: break
        if time.monotonic()>deadline: raise AssertionError(r['output'])
        time.sleep(.1)
    guest('docker start dfw-basic-client >/dev/null; /usr/libexec/docker-fw4-bridge sync')
    out=guest('docker exec dfw-basic-client wget -T 3 -qO- http://1.1.1.1:18096/')['output']
    if '"source": "198.51.100.2"' not in out: raise AssertionError('HTTP source NAT missing: '+out)
    record('ordinary bridge real HTTP with WAN SNAT',out)
    out=guest('docker exec dfw-basic-client wget --no-check-certificate -T 3 -qO- https://1.1.1.1:18443/')['output']
    if 'DFW_PROTOCOL' not in out or '198.51.100.2' not in out: raise AssertionError(out)
    record('real TLS application traffic with WAN SNAT',out)
    out=guest('docker exec dfw-basic-client nslookup -type=A public.dfw.test 1.1.1.1')['output']
    if '1.1.1.1' not in out or 'public.dfw.test' not in out: raise AssertionError(out)
    record('real UDP DNS through authorized public destination',out)
    out=guest('docker exec dfw-basic-client sh -c "printf DFW_UDP | busybox nc -u -w 2 1.1.1.1 18094"')['output']
    if 'DFW_PROTOCOL' not in out or '198.51.100.2' not in out: raise AssertionError(out)
    record('real UDP datagram and WAN SNAT',out)
    out=guest('docker exec dfw-basic-client wget -T 3 -qO- http://1.1.1.1:18096/large | wc -c')['output']
    if not any(s.isdigit() and int(s)>32768 for s in out.split()): raise AssertionError('large response incomplete: '+out)
    record('large TCP response crosses the configured MTU',out)
    # MTU 1200 on a new Docker-owned bridge exercises fragmentation/MSS without changing host sysctls.
    guest('docker network create --subnet 172.30.46.0/24 -o com.docker.network.driver.mtu=1200 dfw-mtu; docker run -d --pull=never --name dfw-mtu-client --network dfw-mtu alpine:3.23 sleep 86400; /usr/libexec/docker-fw4-bridge sync')
    try:
        out=guest('docker exec dfw-mtu-client ip link show eth0; docker exec dfw-mtu-client wget -T 3 -qO- http://1.1.1.1:18096/large | wc -c')['output']
        if 'mtu 1200' not in out or not any(s.isdigit() and int(s)>32768 for s in out.split()): raise AssertionError(out)
        record('1200-byte Docker MTU carries a large real HTTP response',out)
    finally:
        guest('docker rm -f dfw-mtu-client >/dev/null; docker network rm dfw-mtu >/dev/null; /usr/libexec/docker-fw4-bridge sync')
    print(f'{len(results)} transport checks passed')
