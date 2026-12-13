"""Measure an actual native LAN stream when a new early routed-hook drop is added."""
import json
import time
from driver import request
from fix_common import guest
from services import protocol


def test(work):
    protocol(work,'stream',18095)
    guest(work,'uci set firewall.@defaults[0].flow_offloading=1; uci set firewall.@defaults[0].flow_offloading_hw=0; uci commit firewall; fw4 reload; /usr/libexec/docker-fw4-bridge sync')
    path=work/'results/native-offload-stream.json'
    path.unlink(missing_ok=True)
    code=f'''import json,socket,time
from pathlib import Path
p=Path({str(path)!r})
s=socket.create_connection(('1.1.1.1',18095),timeout=2)
s.settimeout(2)
greeting=s.recv(1024).decode()
total=0
while True:
 s.sendall(b'DFW_OFFLOAD_STREAM')
 total+=len(s.recv(1024))
 temporary=p.with_suffix('.new'); temporary.write_text(json.dumps({{'bytes':total,'local':s.getsockname(),'greeting':greeting}})); temporary.replace(p)
 time.sleep(.1)
'''
    handle=request(work,{'action':'peer','role':'server','argv':['python3','-u','-c',code],'background':True})
    try:
        deadline=time.monotonic()+10
        while True:
            state=request(work,{'action':'service-status','pid':handle['pid']})
            if not state['running']: raise AssertionError('native stream exited: '+state['log'])
            try: sample=json.loads(path.read_text())
            except (FileNotFoundError,json.JSONDecodeError): sample={}
            if sample.get('bytes',0)>=200: break
            if time.monotonic()>deadline: raise AssertionError('native stream positive control unavailable')
            time.sleep(.1)
        before=sample['bytes']
        observation=guest(work,"if test -r /proc/net/nf_conntrack; then grep 'src=192.0.2.80 dst=1.1.1.1' /proc/net/nf_conntrack | grep 'dport=18095' || true; else echo conntrack-proc-unavailable; fi; nft list flowtable inet fw4 ft",False)['output']
        measured=time.monotonic()
        guest(work,'''set -eu
cat <<'NFT' | nft -f -
table inet dfw_native_offload {
 chain test { type filter hook forward priority -6; policy accept;
 iifname "br-lan" oifname "eth1" ip saddr 192.0.2.80 ip daddr 1.1.1.1 tcp dport 18095 counter drop comment "dfw-native-new-flow-drop"
 }
}
NFT
''')
        new=request(work,{'action':'peer','role':'server','argv':['python3','-c','import socket; s=socket.create_connection(("1.1.1.1",18095),timeout=2); s.close()']})
        if not new['rc']: raise AssertionError('new native connection bypassed the early drop')
        time.sleep(3)
        after=json.loads(path.read_text())['bytes']
        counters=guest(work,'nft list table inet dfw_native_offload')['output']
        result={'before_bytes':before,'after_bytes':after,'after_drop_seconds':time.monotonic()-measured,'post_new_probe_seconds':3,'conntrack_offload_flag_observed':'[OFFLOAD]' in observation,'old_stream_continues':after>before,'new_connection_refused':True,'conntrack_and_flowtable_observation':observation,'drop_counter':counters}
        (work/'results/native-offload.json').write_text(json.dumps(result,indent=2))
        return result
    finally:
        request(work,{'action':'service-stop','pid':handle['pid']})
        guest(work,'nft delete table inet dfw_native_offload',False)
