"""Three samples at 1, 10 and 30 explicitly authorized bridge networks."""
import json
from driver import request,HERE


def test(work):
    r=request(work,{'action':'transfer','source':str(HERE/'fixtures/performance.sh'),'target':'/tmp/dfw-performance.sh'})
    if r['rc']:
        raise AssertionError(r['output'])
    results=[]
    for n in (1,10,30):
        r=request(work,{'action':'guest','command':f'sh /tmp/dfw-performance.sh {n}','timeout':180})
        results.append({'networks':n,'output':r['output'],'returncode':r['rc']})
        (work/'results/performance.json').write_text(json.dumps(results,indent=2))
        if r['rc'] or f'NO_UCI_WRITES n={n}' not in r['output']:
            raise AssertionError(r['output'])
    print('9 performance samples collected')
