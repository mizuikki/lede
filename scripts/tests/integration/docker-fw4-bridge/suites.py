"""Live suites; assertions include a reachable positive control."""
import json
from pathlib import Path
import time
from driver import request


def test(work, suite):
    if suite != 'basic':
        raise ValueError('supported suite: basic')
    results = []

    def guest(command):
        result = request(work, {'action': 'guest', 'command': command})
        if result['rc']:
            raise AssertionError(result['output'])
        return result['output']

    def check(name, command):
        output = guest(command)
        results.append({'name': name, 'result': 'PASS', 'output': output})

    # Preparing the site belongs to the caller; default-install validation is a separate suite.
    public = work / 'transfer/public'
    public.mkdir(exist_ok=True)
    (public / 'index.html').write_text('DFW_PUBLIC_CONTROL\n')
    request(work, {'action': 'peer', 'role': 'upstream', 'background': True,
                   'argv': ['python3', '-m', 'http.server', '18081', '--bind', '1.1.1.1',
                            '--directory', str(public)]})
    deadline = time.monotonic() + 10
    while True:
        r = request(work, {'action': 'peer', 'role': 'upstream',
                          'argv': ['python3', '-c', 'import urllib.request; print(urllib.request.urlopen("http://1.1.1.1:18081",timeout=1).read().decode())']})
        if r['rc'] == 0 and 'DFW_PUBLIC_CONTROL' in r['output']:
            break
        if time.monotonic() > deadline:
            raise AssertionError('public control service unavailable: ' + r['output'])
        time.sleep(.1)
    check('fw4 syntax on guest kernel', 'fw4 check')
    check('ordinary bridge discovery and atomic set update',
          '/usr/libexec/docker-fw4-bridge sync && nft list set inet fw4 dfb_sources | grep -q 172.30.40.0/24')
    guest('docker inspect dfw-basic-client >/dev/null 2>&1 || docker run -d --pull=never --name dfw-basic-client --network dfw-basic alpine:3.23 sleep 86400')
    guest('docker start dfw-basic-client >/dev/null')
    check('real container HTTP public egress',
          'docker exec dfw-basic-client wget -T 3 -qO- http://1.1.1.1:18081/ | grep -q DFW_PUBLIC_CONTROL')
    request(work, {'action': 'peer', 'role': 'server', 'background': True,
                   'argv': ['python3', '-m', 'http.server', '18082', '--bind', '192.0.2.80', '--directory', str(public)]})
    # Confirm LAN target works from the permitted management peer before negative probing.
    r = request(work, {'action': 'peer', 'role': 'admin',
                      'argv': ['python3', '-c', 'import urllib.request; print(urllib.request.urlopen("http://192.0.2.80:18082",timeout=3).read().decode())']})
    if r['rc'] != 0 or 'DFW_PUBLIC_CONTROL' not in r['output']:
        raise AssertionError('LAN positive control failed: ' + r['output'])
    check('container to live LAN target refused',
          '! docker exec dfw-basic-client wget -T 2 -qO- http://192.0.2.80:18082/')
    check('static guard survives plain fw4 stop',
          'fw4 stop && nft list chain inet docker_site_guard forward_guard && fw4 start')
    (work / 'results/basic.json').write_text(json.dumps(results, indent=2))
    print(f'{len(results)} live checks passed')
