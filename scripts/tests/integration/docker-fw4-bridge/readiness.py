"""Actual delayed bind, reuse, collision, early exit and bounded timeout controls."""
import time
from driver import request
from services import start,http_probe,http_control,container_control
from fix_common import record,guest


def test(work):
    rows=[]
    code='''import time
from http.server import BaseHTTPRequestHandler,HTTPServer
time.sleep(.8)
class H(BaseHTTPRequestHandler):
 def do_GET(self):
  b=b'DFW_DELAYED_READY'; self.send_response(200); self.send_header('Content-Length',str(len(b))); self.end_headers(); self.wfile.write(b)
HTTPServer(('192.0.2.80',18120),H).serve_forever()
'''
    before=time.monotonic()
    r=start(work,'server',['python3','-c',code],'192.0.2.80',18120,http_probe('192.0.2.80',18120),'DFW_DELAYED_READY')
    elapsed=time.monotonic()-before
    if elapsed<.7: raise AssertionError('delayed service was accepted before listening')
    record(work,'readiness',rows,'delayed HTTP bind waits for the exact response marker',{'elapsed_seconds':elapsed,**r})
    r2=start(work,'server',['python3','-c',code],'192.0.2.80',18120,http_probe('192.0.2.80',18120),'DFW_DELAYED_READY')
    if r2['pid']!=r['pid'] or not r2['reused']:
        raise AssertionError('live owned service was duplicated')
    record(work,'readiness',rows,'repeat execution reuses the same owned live service',r2)
    try:
        start(work,'server',['python3','-c','import time; time.sleep(30)'],'192.0.2.80',18120,http_probe('192.0.2.80',18120),'DFW_DELAYED_READY')
    except RuntimeError as e:
        if 'port conflict' not in str(e): raise
        record(work,'readiness',rows,'occupied port is diagnosed before launching a replacement',str(e))
    else: raise AssertionError('port collision falsely passed readiness')
    try:
        start(work,'server',['python3','-c','raise SystemExit(23)'],'192.0.2.80',18121,http_probe('192.0.2.80',18121),'DFW_READY',timeout=2)
    except AssertionError as e:
        if 'exited' not in str(e): raise
        record(work,'readiness',rows,'early process exit is distinct from startup timeout',str(e))
    else: raise AssertionError('early exit passed readiness')
    before=time.monotonic()
    try:
        start(work,'server',['python3','-c','import time; time.sleep(30)'],'192.0.2.80',18122,http_probe('192.0.2.80',18122),'DFW_READY',timeout=1)
    except AssertionError as e:
        if 'deadline' not in str(e) or time.monotonic()-before>5: raise
        record(work,'readiness',rows,'live but non-listening process hits a bounded readiness deadline',str(e))
    else: raise AssertionError('non-listening process passed readiness')
    try:
        start(work,'server',['python3','-c',code],'192.0.2.80',18120,http_probe('192.0.2.80',18120),'WRONG_IDENTITY')
    except AssertionError as e:
        if 'identity mismatch' not in str(e): raise
        record(work,'readiness',rows,'wrong HTTP marker cannot pass a reachable positive control',str(e))
    else: raise AssertionError('wrong response identity passed readiness')
    # Repeated basic restores exactly these services after namespace recreation/cold boots.
    for _ in range(3):
        http_control(work,'upstream','1.1.1.1',18081)
        http_control(work,'server','192.0.2.80',18082,directory='legal')
    record(work,'readiness',rows,'three repeated control preparations keep the exact marker','same service identity and owned PID reused')
    guest(work,'docker run -d --pull=never --network none --name dfw-readiness-tools alpine:3.23 sleep 120')
    try:
        container_control(work,'dfw-readiness-tools')
        guest(work,'docker exec dfw-readiness-tools sh -c \'rm "$(command -v wget)"; command -v nc >/dev/null; ! command -v wget >/dev/null\'')
        try:
            container_control(work,'dfw-readiness-tools')
        except AssertionError as e:
            record(work,'readiness',rows,'missing wget fails the container prerequisite despite available nc',str(e))
        else: raise AssertionError('missing first tool was masked by the second tool')
        guest(work,'docker stop dfw-readiness-tools >/dev/null')
        try:
            container_control(work,'dfw-readiness-tools')
        except AssertionError as e:
            record(work,'readiness',rows,'a stopped container fails before any network negative control',str(e))
        else: raise AssertionError('stopped container passed the negative prerequisite')
    finally:
        guest(work,'docker rm -f dfw-readiness-tools >/dev/null')
    print(f'{len(rows)} service lifecycle/readiness checks passed')
