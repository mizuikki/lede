"""Full single-guest regression from a fresh final firmware overlay.
The optional two-guest actual application suite is a separate explicit phase.
"""
import json
from driver import request

def test(work):
    import bootstrap,luci,density,limits,ipv6,management,publishing,transport,udp_fullcone,upnp,passwall,site_rules,events,faults,advanced,coldboot,lifecycle
    from suites import test as basic
    phases=[]
    def run(name,fn):
        fn(work)
        phases.append(name)
        (work/'results/all.json').write_text(json.dumps({'passed_phases':phases,'complete':False},indent=2))
    run('bootstrap',bootstrap.test)
    run('basic',lambda w:basic(w,'basic'))
    for name,module in [('management',management),('publishing',publishing),('transport',transport),('udp-fullcone',udp_fullcone),('upnp',upnp),('passwall',passwall),('site-rules',site_rules),('events',events),('faults',faults),('advanced',advanced)]:
        run(name,module.test)
    from importlib import import_module
    for name in ('readiness','config-matrix','coverage','ownership','state','migration-owner','uci-isolation'):
        run(name,import_module(name.replace('-','_')).test)
    run('ipv6',ipv6.test)
    run('limits',limits.test)
    run('luci',luci.test)
    run('density',density.test)
    run('ttl',lambda w:faults.test(w,ttl=True))
    r=request(work,{'action':'guest','command':'/etc/init.d/dockerd disable; uci set docker-fw4-bridge.main.startup_gate=1; uci commit docker-fw4-bridge; /usr/libexec/docker-fw4-bridge reload'})
    if r['rc']: raise AssertionError(r['output'])
    run('coldboot',coldboot.test)
    run('static-gate-failure',coldboot.static_failure)
    # Power cycles recreate peer service processes; restore controls before lifecycle tests.
    basic(work,'basic')
    publishing.test(work)
    run('lifecycle',lifecycle.test)
    (work/'results/all.json').write_text(json.dumps({'passed_phases':phases,'complete':True,'separate_phases':['debug performance','two-VM actual applications','two-VM actual application setup']},indent=2))
    print('all single-guest firmware regression phases passed')
