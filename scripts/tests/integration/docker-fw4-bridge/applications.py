"""Actual Dockge application operations through the two-VM EasyTier path.
Requires the documented application fixtures and private generated accounts.
"""
import json
from driver import request
from browser import Browser

def test(work,companion):
    results=[]
    def guest(w,cmd):
        r=request(w,{'action':'guest','command':cmd,'timeout':180})
        if r['rc']: raise AssertionError(r['output'])
        return r['output']
    def record(name,evidence):
        results.append({'name':name,'result':'PASS','evidence':evidence})
        (work/'results/applications.json').write_text(json.dumps(results,indent=2))
    b=Browser(work,'dfw-app-login')
    # A separate named browser tests real login, rather than only a retained session.
    b.open('http://192.0.2.1:5001/')
    b.call('localstorage-clear')
    b.call('cookie-clear')
    b.call('goto','http://192.0.2.1:5001/')
    snap=b.call('snapshot')
    if 'textbox "Username"' in snap:
        auth=json.loads((work/'dockge-auth.json').read_text())
        b.call('fill','getByRole("textbox", {name:"Username", exact:true})',auth['username'],private=True)
        b.call('fill','getByRole("textbox", {name:"Password", exact:true})',auth['password'],private=True)
        b.call('click','getByRole("button", {name:"Login", exact:true})')
    b.code('''async page => {
 await page.getByRole('link',{name:'Compose',exact:true}).waitFor({timeout:20000});
 await page.getByText('dfw-acceptance',{exact:true}).waitFor({timeout:20000});
}''')
    record('actual Dockge login and local stack list','fresh named browser; server-authenticated login')
    def ui_probe(role,host,allowed):
        r=request(work,{'action':'peer','role':role,'argv':['python3','-c',f'import urllib.request; print(urllib.request.urlopen("http://{host}:5001/",timeout=2).status)']})
        if allowed != (r['rc']==0): raise AssertionError(r['output'])
    ui_probe('admin','192.0.2.1',True)
    ui_probe('ordinary','192.0.2.1',False)
    ui_probe('outside','192.0.2.1',False)
    record('actual Dockge UI has management positive control and ordinary/WAN refusal','live LAN-bound actual application; routed WAN-to-LAN INPUT tested')
    version=guest(work,'docker exec dfw-dockge node -p "require(\'/app/package.json\').version"')
    record('real Dockge container version',version)
    for w,url,name in ((work,'http://192.0.2.1:5001/compose/dfw-acceptance','dfw-acceptance'),
                       (companion,'http://192.0.2.1:5001/compose/dfw-agent-check/10.203.0.2:5001','dfw-agent-check')):
        b.call('goto',url)
        b.code('''async page => {
 await page.getByRole('button',{name:'Start',exact:true}).waitFor({timeout:20000});
 await page.getByRole('button',{name:'Start',exact:true}).click();
 await page.getByRole('button',{name:'Stop',exact:true}).waitFor({timeout:60000});
}''',name+'-start.js')
        out=guest(w,f'test "$(docker inspect -f {{{{.State.Running}}}} {name}-witness-1)" = true')
        record(name+': UI starts real harmless Compose witness','real target guest Docker running state')
        b.code('''async page => {
 await page.getByRole('button',{name:'Stop',exact:true}).click();
 await page.getByRole('button',{name:'Start',exact:true}).waitFor({timeout:60000});
}''',name+'-stop.js')
        guest(w,f'test "$(docker inspect -f {{{{.State.Running}}}} {name}-witness-1)" = false')
        record(name+': UI stops actual Compose witness','real target guest Docker stopped state')
    relay=guest(work,'docker exec dfw-dockge curl -fsS --max-time 3 http://10.203.0.2:5001/ >/tmp/dfw-live-agent.html && grep -qi doctype /tmp/dfw-live-agent.html && head -c 40 /tmp/dfw-live-agent.html && easytier-cli --rpc-portal 127.0.0.1:15901 peer')
    if 'tcp' not in relay: raise AssertionError('real tunnel peer absent: '+relay)
    record('actual TCP EasyTier peer and permitted controller relay path',relay)
    authlog=guest(companion,"docker logs --tail 120 dfw-dockge-agent 2>&1 | grep '10.203.0.1'")
    record('real Agent sees the overlay SNAT source',authlog)
    from services import container_control
    for container in ('dfw-basic-client','dfw-management-metrics-1'):
        container_control(work,container)
        guest(work,f'! docker exec {container} nc -z -w 2 10.203.0.2 5001')
        guest(work,f'! docker exec {container} wget -T 2 -qO- http://10.203.0.2:5001/')
        record(container+': unauthorized actual Agent path rejected','live Agent and working controller positive control')
    b.close()
    print(f'{len(results)} actual application checks passed')
