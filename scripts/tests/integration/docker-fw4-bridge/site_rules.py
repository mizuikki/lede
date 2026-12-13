"""Automatically managed bridges still obey native public-destination denies."""
import json
import re
from driver import request


def test(work):
    def guest(cmd,ok=True):
        r=request(work,{'action':'guest','command':cmd})
        if ok and r['rc']: raise AssertionError(r['output'])
        return r
    from services import container_control
    container_control(work,'dfw-basic-client')
    out=guest('docker network inspect --format "{{.Id}}" dfw-basic')['output']
    identity=next(s for s in out.split() if re.fullmatch('[0-9a-f]{64}',s))
    bridge='br-'+identity[:12]
    guest('uci -q delete firewall.dfw_public_deny; uci commit firewall; /usr/libexec/docker-fw4-bridge reload; /usr/libexec/docker-fw4-bridge sync')
    control=guest('docker exec dfw-basic-client wget -T 2 -qO- http://1.1.1.1:18096/')['output']
    if 'DFW_PROTOCOL' not in control: raise AssertionError(control)
    guest(f'uci set firewall.dfw_public_deny=rule; uci set firewall.dfw_public_deny.src="*"; uci set firewall.dfw_public_deny.device={bridge}; uci set firewall.dfw_public_deny.direction=in; uci set firewall.dfw_public_deny.dest=wan; uci set firewall.dfw_public_deny.dest_ip=1.1.1.1; uci set firewall.dfw_public_deny.dest_port=18096; uci set firewall.dfw_public_deny.proto=tcp; uci set firewall.dfw_public_deny.target=REJECT; uci commit firewall; /usr/libexec/docker-fw4-bridge reload; /usr/libexec/docker-fw4-bridge sync')
    try:
        result=guest('docker exec dfw-basic-client wget -T 2 -qO- http://1.1.1.1:18096/',False)
        if result['rc']==0: raise AssertionError('dynamic authorization bypasses native site denial')
        counters=guest('nft list chain inet fw4 forward')['output']
        if not re.search(r'counter packets [1-9][0-9]* bytes [0-9]+.*dfw_public_deny',counters): raise AssertionError(counters)
        artifact={'result':'PASS','name':'native site public denial precedes dynamic allow','evidence':counters}
        (work/'results/site-rules.json').write_text(json.dumps(artifact,indent=2))
    finally:
        guest('uci delete firewall.dfw_public_deny; uci commit firewall; /usr/libexec/docker-fw4-bridge reload; /usr/libexec/docker-fw4-bridge sync')
    print('native site denial and public positive control passed')
