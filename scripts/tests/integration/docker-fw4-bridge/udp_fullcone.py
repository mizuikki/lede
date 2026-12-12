"""UDP publishing and a genuine LAN Fullcone mapping reached from another peer."""
import json
import subprocess
import time
from driver import request,HERE


def test(work):
    results=[]
    def guest(cmd):
        r=request(work,{'action':'guest','command':cmd})
        if r['rc']: raise AssertionError(r['output'])
        return r['output']
    def peer(role,code,background=False):
        r=request(work,{'action':'peer','role':role,'argv':['python3','-c',code],'background':background})
        if not background and r['rc']: raise AssertionError(r['output'])
        return r
    def record(name,evidence):
        results.append({'name':name,'result':'PASS','evidence':evidence})
        (work/'results/udp-fullcone.json').write_text(json.dumps(results,indent=2))
    r=request(work,{'action':'transfer','source':str(HERE/'fixtures/udp-response.sh'),'target':'/root/dfw-fixtures/udp-response.sh'})
    if r['rc']: raise AssertionError(r['output'])
    guest('docker rm -f dfw-udp-publish >/dev/null 2>&1 || true')
    guest('chmod +x /root/dfw-fixtures/udp-response.sh; docker inspect dfw-udp-publish >/dev/null 2>&1 || docker run -d --pull=never --name dfw-udp-publish --network dfw-publish-net -p 18097:18097/udp -v /root/dfw-fixtures/udp-response.sh:/respond:ro alpine:3.23 sh -c "while true; do busybox nc -u -l -p 18097 -e /respond; done"')
    guest('uci set firewall.dfw_udp_allow=rule; uci set firewall.dfw_udp_allow.src="*"; uci set firewall.dfw_udp_allow.device=br-lan; uci set firewall.dfw_udp_allow.direction=in; uci set firewall.dfw_udp_allow.src_ip=192.0.2.91/32; uci set firewall.dfw_udp_allow.dest=dpub; uci set firewall.dfw_udp_allow.dest_port=18097; uci set firewall.dfw_udp_allow.proto=udp; uci set firewall.dfw_udp_allow.target=ACCEPT; uci set firewall.dfw_udp_deny=rule; uci set firewall.dfw_udp_deny.src="*"; uci set firewall.dfw_udp_deny.dest=dpub; uci set firewall.dfw_udp_deny.dest_port=18097; uci set firewall.dfw_udp_deny.proto=udp; uci set firewall.dfw_udp_deny.target=REJECT; uci commit firewall; /usr/libexec/docker-fw4-bridge reload')
    code='import socket,time; s=socket.socket(socket.AF_INET,socket.SOCK_DGRAM); s.settimeout(2); s.sendto(b"probe"+bytes([10]),("192.0.2.1",18097)); time.sleep(.1); s.sendto(b"probe"+bytes([10]),("192.0.2.1",18097)); print(s.recv(1024).decode())'
    out=peer('admin',code)['output']
    if 'DFW_UDP_PUBLISH' not in out: raise AssertionError(out)
    record('real LAN UDP publishing positive control',out)
    for role,host in (('ordinary','192.0.2.1'),('outside','198.51.100.2')):
        r=request(work,{'action':'peer','role':role,'argv':['python3','-c',code.replace('192.0.2.1',host)]})
        if r['rc']==0: raise AssertionError(role+' unauthorized UDP reply: '+r['output'])
        record(role+' UDP publishing refused','same real listening server and positive control')
    # Add only the simulation service route in the existing peer namespace.
    for line in (work/'peers').read_text().splitlines():
        role,pid,inode=line.split()
        if role=='server':
            assert subprocess.check_output(['sudo','-n','readlink',f'/proc/{pid}/ns/net'],text=True).strip()==inode
            p=subprocess.run(['sudo','-n','nsenter','-t',pid,'-n','ip','route','add','1.1.1.1/32','via','192.0.2.1'],capture_output=True,text=True)
            if p.returncode and 'File exists' not in p.stderr: raise AssertionError(p.stderr)
    mapping=work/'results/fullcone-mapping.json'
    mapping.unlink(missing_ok=True)
    done=work/'results/fullcone-received.json'
    done.unlink(missing_ok=True)
    code=f'''import json,socket
from pathlib import Path
s=socket.socket(socket.AF_INET,socket.SOCK_DGRAM)
s.bind(('192.0.2.80',18100));s.settimeout(8)
s.sendto(b'FULLCONE_INITIAL',('1.1.1.1',18094))
r=json.loads(s.recv(4096));Path({str(mapping)!r}).write_text(json.dumps(r))
data,remote=s.recvfrom(4096)
Path({str(done)!r}).write_text(json.dumps({{'body':data.decode(),'remote':remote}}))
'''
    peer('server',code,True)
    deadline=time.monotonic()+8
    while not mapping.exists():
        if time.monotonic()>deadline: raise AssertionError('LAN Fullcone initial mapping missing')
        time.sleep(.05)
    observed=json.loads(mapping.read_text())
    if observed['source']!='198.51.100.2': raise AssertionError(observed)
    peer('outside',f'import socket; s=socket.socket(socket.AF_INET,socket.SOCK_DGRAM); s.sendto(b"FULLCONE_EXTERNAL",("198.51.100.2",{observed["port"]}))')
    while not done.exists():
        if time.monotonic()>deadline: raise AssertionError('third-party Fullcone datagram did not reach the declared LAN target')
        time.sleep(.05)
    delivered=json.loads(done.read_text())
    if delivered['body']!='FULLCONE_EXTERNAL' or delivered['remote'][0]!='198.51.100.90': raise AssertionError(delivered)
    record('LAN Fullcone mapping accepts another WAN peer through declared target boundary',delivered)
    print(f'{len(results)} UDP/Fullcone checks passed')
