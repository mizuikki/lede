"""Actual LuCI login and Save & Apply inside the isolated management peer."""
import json
import secrets
import time
from browser import Browser
from driver import request

def test(work):
    def guest(cmd):
        r=request(work,{'action':'guest','command':cmd,'timeout':180})
        if r['rc']: raise AssertionError(r['output'])
        return r['output']
    guest('cp -p /etc/shadow /tmp/dfw-luci-shadow.saved')
    password=secrets.token_urlsafe(24)
    source=work/'transfer/luci-password.sh'
    source.write_text('printf "%s\\n" "'+password+'" "'+password+'" | passwd root\n');source.chmod(0o600)
    b=Browser(work,'dfw-luci-test')
    try:
        r=request(work,{'action':'transfer','source':str(source),'target':'/tmp/luci-password.sh'})
        if r['rc']: raise AssertionError(r['output'])
        guest('sh /tmp/luci-password.sh && rm /tmp/luci-password.sh');source.unlink()
        b.open('http://192.0.2.1/cgi-bin/luci/admin/network/firewall')
        b.call('fill','input[name="luci_password"]',password,private=True)
        b.call('click','getByRole("button",{name:"Log in",exact:true})')
        b.code('async page => { await page.getByRole("heading",{name:"Firewall - Zone Settings",exact:true}).waitFor({timeout:15000}); }')
        for checked in (True,False):
            b.code('async page => { await page.locator(\'[id$="-drop_invalid"] input[type="checkbox"]\').'+('check' if checked else 'uncheck')+'(); await page.getByText("Save & Apply",{exact:true}).click(); }')
            end=time.monotonic()+110
            while True:
                text=b.call('snapshot')
                if 'Applying configuration changes' not in text: break
                if time.monotonic()>end: raise AssertionError('LuCI configuration confirmation timed out')
                time.sleep(.5)
            if checked: guest('test "$(uci get firewall.@defaults[0].drop_invalid)" = 1')
            else: guest('test "$(uci -q get firewall.@defaults[0].drop_invalid || echo 0)" = 0')
            guest('fw4 check && nft list chain inet docker_site_guard forward_guard >/dev/null && /usr/libexec/docker-fw4-bridge sync && docker exec dfw-basic-client wget -T 2 -qO- http://1.1.1.1:18081/ | grep -q DFW_PUBLIC_CONTROL')
        (work/'results/luci.json').write_text(json.dumps({'result':'PASS','name':'actual LuCI login, policy save/apply and restoration','guard_retained':True,'dynamic_egress_restored':True},indent=2))
        print('actual LuCI save/apply and restoration passed')
    finally:
        source.unlink(missing_ok=True)
        b.close()
        guest('cp -p /tmp/dfw-luci-shadow.saved /etc/shadow; rm -f /tmp/luci-password.sh')
