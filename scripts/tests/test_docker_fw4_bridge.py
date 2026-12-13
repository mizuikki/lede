"""Behavior tests execute the shipped ucode modules, never a Python reimplementation."""
import json
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[2]
MODULES = ROOT / 'package/docker-fw4-bridge/files/usr/share/docker-fw4-bridge'


def interpreter():
    if shutil.which('ucode'):
        return ['ucode']
    r = ROOT / 'build_dir/target-x86_64_musl/root-x86'
    if (r / 'usr/bin/ucode').exists():
        return [str(r / 'lib/ld-musl-x86_64.so.1'), '--library-path',
                f'{r}/lib:{r}/usr/lib', str(r / 'usr/bin/ucode'), '-L', f'{r}/usr/lib/ucode/*.so']
    return None


@unittest.skipUnless(interpreter(), 'ucode runtime unavailable; install ucode to execute policy tests')
class DockerBridgePolicyTests(unittest.TestCase):
    def run_ucode(self, code, success=True):
        with tempfile.TemporaryDirectory() as d:
            script = Path(d) / 'test.uc'
            script.write_text(f'import * as p from {json.dumps(str(MODULES / "policy.uc"))};\n'
                              f'import * as d from {json.dumps(str(MODULES / "discover.uc"))};\n' + code)
            r = subprocess.run(interpreter() + [str(script)], capture_output=True, text=True)
        if success:
            self.assertEqual(r.returncode, 0, r.stderr)
            return r.stdout
        self.assertNotEqual(r.returncode, 0)
        return r.stderr

    def test_default_disabled_and_no_authorization(self):
        self.assertEqual(self.run_ucode('let c=p.validate({}); print(p.forward(c));'),
                         'meta oif @dfb_interfaces ct direction original counter drop\n'
                         'meta iif @dfb_interfaces meta nfproto ipv6 counter drop\n'
                         'meta iif @dfb_interfaces meta iif . ip saddr != @dfb_sources counter drop\n'
                         'meta iif @dfb_interfaces ip daddr @dfb_protected counter drop\n'
                         'meta iif @dfb_interfaces counter drop\n')

    def test_unsafe_activation_rejected(self):
        err = self.run_ucode('p.validate({main:{enabled:"1", internet_device:["eth1"]}});', False)
        self.assertIn('guard required', err)

    def test_protection_configuration_matrix(self):
        base={'main':{'enabled':'1','internet_device':['eth1']},
              'site':{'enabled':'1','host_guard':'1','ipv6_guard':'1','source_device':['eth1']}}
        cases=[({},True),
               ({'site':{'enabled':'0'},'main':{'external_guard':'1'}},False),
               ({'site':{'enabled':'0'},'main':{'external_guard':'1','external_host_guard':'1','external_ipv6_guard':'1'}},True),
               ({'site':{'forward_guard':'0'},'main':{'external_guard':'1'}},True),
               ({'site':{'host_guard':'0','ipv6_guard':'0'},'main':{'external_host_guard':'1','external_ipv6_guard':'1'}},True),
               ({'site':{'forward_guard':'0'}},False),
               ({'site':{'host_guard':'0'}},False),
               ({'site':{'ipv6_guard':'0'}},False),
               ({'main':{'external_guard':'1'}},False),
               ({'main':{'external_host_guard':'1'}},False),
               ({'main':{'external_ipv6_guard':'1'}},False),
               ({'site':{'forward_guard':'0'},'main':{'external_guard':'1','startup_gate':'1'}},False)]
        for change,valid in cases:
            c=json.loads(json.dumps(base))
            for section,values in change.items(): c[section].update(values)
            with self.subTest(change=change):
                out=self.run_ucode('let c=p.validate('+json.dumps(c)+');print(sprintf("%J",c.protection.result));',valid)
                if valid and c['site']['enabled']=='0':
                    self.assertEqual(set(json.loads(out).values()),{'external-unverified'})

    def test_runtime_coverage_and_explicit_asymmetry(self):
        c={'main':{'enabled':'1','internet_device':['eth1']},
           'site':{'enabled':'1','host_guard':'1','ipv6_guard':'1','source_device':['wan9']}}
        out=self.run_ucode('let c=p.validate('+json.dumps(c)+');print(sprintf("%J",p.coverage(c,{eth1:true})));')
        r=json.loads(out)
        self.assertFalse(r['valid'])
        self.assertEqual(r['missing_devices'],['wan9'])
        self.assertEqual(r['uncovered_exits'],['eth1'])
        c['site']['source_device']=['eth1']
        c['main']['internet_device']=['eth1','pppoe-wan']
        c['coverage']=[{'internet_device':'pppoe-wan','source_device':['eth1']}]
        code='let c=p.validate('+json.dumps(c)+');'
        self.assertTrue(json.loads(self.run_ucode(code+'print(sprintf("%J",p.coverage(c,{eth1:true,"pppoe-wan":true})));'))['valid'])
        self.assertFalse(json.loads(self.run_ucode(code+'print(sprintf("%J",p.coverage(c,{eth1:true})));'))['valid'])
        c['coverage'][0]['source_device']=['unknown']
        self.run_ucode('p.validate('+json.dumps(c)+');',False)

    def test_static_transaction_only_flushes_owned_chains(self):
        out=self.run_ucode('let c=p.validate({site:{enabled:"1",forward_guard:"0",host_guard:"1",ipv6_guard:"1",source_device:["eth1"]}});print(p.guard_rules(c));')
        self.assertNotIn('flush table',out)
        self.assertNotIn('delete table',out)
        self.assertIn('flush chain inet docker_site_guard forward_guard',out)
        self.assertNotIn('meta nfproto ipv4',out)
        self.assertIn('meta nfproto ipv6',out)
        self.assertIn('add rule inet docker_site_guard input_guard',out)

    def test_actual_nft_interface_element_shapes(self):
        out=self.run_ucode('print(sprintf("%J",p.interface_values([8,"br-test",{elem:{val:12}},{val:"br-other"}])));')
        self.assertEqual(json.loads(out),[8,'br-test',12,'br-other'])
        for value in (0,-1,2147483648,'lo','not/device',{'elem':{'val':{}}}):
            with self.subTest(value=value):
                self.run_ucode('p.interface_values(['+json.dumps(value)+']);',False)

    def test_zero_json_expiry_is_a_live_subsecond_element(self):
        out=self.run_ucode('print(sprintf("%J",p.lease_elements([{elem:{val:{concat:[8,"172.30.40.0/24"]},expires:0}}])));')
        self.assertEqual(json.loads(out),[{'value':{'concat':[8,'172.30.40.0/24']},'expires_seconds':0}])

    def test_all_shipped_ucode_entrypoints_compile(self):
        for name in ('kernel.uc','reconcile.uc','settings.uc'):
            with self.subTest(name=name):
                r=subprocess.run(interpreter()+['-c','-o','/dev/null',str(MODULES/name)],capture_output=True,text=True)
                self.assertEqual(r.returncode,0,r.stderr)

    def test_normal_ownership_requires_actual_chain_and_rule_marks(self):
        table={'table':{'family':'inet','name':'docker_site_guard','comment':'docker-fw4-bridge'}}
        chain={'chain':{'family':'inet','table':'docker_site_guard','name':'input_guard','comment':'docker-fw4-bridge','type':'filter','hook':'input','prio':-5,'policy':'accept'}}
        rule={'rule':{'family':'inet','table':'docker_site_guard','chain':'input_guard','comment':'docker-fw4-bridge','expr':[{'counter':{'packets':0,'bytes':0}}]}}
        for chain_mark,rule_mark,valid in [('docker-fw4-bridge','docker-fw4-bridge',True),(None,None,False),(None,'docker-fw4-bridge',False),('docker-fw4-bridge',None,False),('docker-fw4-bridge','foreign',False)]:
            with self.subTest(chain=chain_mark,rule=rule_mark), tempfile.TemporaryDirectory() as directory:
                c=json.loads(json.dumps(chain));r=json.loads(json.dumps(rule))
                c['chain']['comment']=chain_mark;r['rule']['comment']=rule_mark
                (Path(directory)/'guard.json').write_text(json.dumps({'nftables':[table,c,r]}))
                result=subprocess.run(interpreter()+[str(MODULES/'kernel.uc'),'guard-owned',directory+'/'],capture_output=True,text=True)
                self.assertEqual(result.returncode==0,valid,result.stderr)

    def test_config_validation(self):
        for c in ({'main': {'permission_ttl': '60'}}, {'main': {'reserved_device': ['br-+']}},
                  {'main': {'protected_net': ['192.168.1.9/24']}},
                  {'main': {'reconcile_seconds': '30'}},
                  {'networks': [{'name': 'abc', 'policy': 'management'}]},
                  {'targets': [{'device': 'br-lan', 'subnet': ['192.0.2.0/24']},
                               {'device': 'guest', 'subnet': ['192.0.2.0/25']}]}):
            with self.subTest(c=c):
                self.run_ucode('p.validate(' + json.dumps(c) + ');', False)

    def test_prefix_and_device_injection(self):
        self.run_ucode('for(let s in ["1.2.3.4/24","01.2.3.0/24","256.0.0.0/8","::/0","0.0.0.0/0"]) '
                       'if(p.cidr(s)) die("unsafe prefix"); '
                       'for(let s in ["br-+","x\\\";drop","../eth1","lo"]) if(p.device(s)) die("unsafe device");')

    def test_ipv6_targets_and_ports(self):
        self.run_ucode('if(!p.cidr6("2001:db8:1::/64")) die("valid IPv6 prefix"); '
                       'for(let s in ["2001:db8::1/64","::::/64","2001:db8::/0","1:2:3/64"]) '
                       'if(p.cidr6(s)) die("invalid IPv6 prefix"); '
                       'if(p.port("0") || p.port("65536") || !p.port("5001")) die("port validation");')

    def test_host_guards_require_explicit_authorization_and_validate_ports(self):
        good={'main':{'enabled':'1','internet_device':['eth1']},
              'site':{'enabled':'1','source_device':['eth1'],'host_guard':'1','ipv6_guard':'1','host_tcp_port':['5001']}}
        self.run_ucode('let c=p.validate('+json.dumps(good)+'); print(p.guard_rules(c));')
        for bad in ('0','65536','5001;drop','22-80'):
            good['site']['host_tcp_port']=[bad]
            self.run_ucode('p.validate('+json.dumps(good)+');',False)
        self.run_ucode('p.validate({targets:[{device:"br-lan",subnet6:["2001:db8::/32"]},'
                       '{device:"guest",subnet6:["2001:db8:1::/64"]}]});',False)

    def test_device_wildcards_and_negation(self):
        self.run_ucode('if(!p.zone_device_matches(["br-+"],"br-compose")) die("prefix"); '
                       'if(p.zone_device_matches(["br-lan+"],"br-compose")) die("unrelated prefix"); '
                       'if(p.zone_device_matches(["!br-+"],"br-compose")) die("negation"); '
                       'if(!p.zone_device_matches(["*","!br-lan"],"br-compose")) die("mixed match"); '
                       'if(p.zone_device_matches(["*","!br-lan"],"br-lan")) die("negative override");')

    def test_restrictions_precede_native_rules_but_allow_is_separate(self):
        out=self.run_ucode('let c=p.validate({main:{internet_device:["eth1"]}}); print(p.forward(c),"---",p.allow(c));')
        before,after=out.split('---')
        self.assertNotIn('accept',before)
        self.assertIn('oifname != { "eth1" } counter drop',before)
        self.assertIn('@dfb_sources oifname "eth1" counter accept',after)

    def fixture(self, mutation='', zones='[]'):
        return '''let id="aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa";
let n={Id:id,Name:'test_default',Driver:'bridge',Scope:'local',Internal:false,EnableIPv6:false,
 IPAM:{Driver:'default',Config:[{Subnet:'172.30.40.0/24'}]},Options:{}};
let k={'br-aaaaaaaaaaaa':{ifindex:12,bridge:true,prefixes:['172.30.40.0/24']}};
let c=p.validate({main:{auto_internet:'1'}});
''' + mutation + f'\nprint(sprintf("%J",d.discover(c,[n],k,{zones})));'

    def test_ordinary_bridge(self):
        r = json.loads(self.run_ucode(self.fixture()))
        self.assertEqual(r['accepted'][0]['ifindex'], 12)
        self.assertEqual(r['rejected'], [])

    def test_ineligible_networks(self):
        for change in ('n.Internal=true;', 'n.Options=[];', 'n.Options["com.docker.network.bridge.enable_ip_masquerade"]="garbage";', 'n.EnableIPv6=true;', 'n.Driver="host";',
                       'n.Scope="swarm";', 'n.Id="deadbeef";', 'n.Name="bridge";',
                       'n.Options["com.docker.network.bridge.gateway_mode_ipv4"]="nat-unprotected";',
                       'n.Options["com.docker.network.bridge.enable_ip_masquerade"]="false";',
                       'k["br-aaaaaaaaaaaa"].prefixes=[];',
                       'c.main.reserved_device=["br-aaaaaaaaaaaa"];',
                       'c.networks=[{name:"test_default",policy:"unmanaged"}];'):
            with self.subTest(change=change):
                r = json.loads(self.run_ucode(self.fixture(change)))
                self.assertEqual(r['accepted'], [])
                self.assertEqual(len(r['rejected']), 1)

    def test_explicit_and_ambiguous_zones(self):
        for z in ('[{devices:["br-aaaaaaaaaaaa"],subnets:[]}]',
                  '[{devices:[],subnets:[p.cidr("172.30.0.0/16")]}]',
                  '[{devices:[],subnets:[],ambiguous:true}]'):
            self.assertFalse(json.loads(self.run_ucode(self.fixture(zones=z)))['accepted'])

    def test_duplicate_ownership_rejects_all(self):
        code = self.fixture().split('print(')[0]
        code += 'let b={...n, Id:"bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb", Options:{"com.docker.network.bridge.name":"br-aaaaaaaaaaaa"}}; '
        code += 'print(sprintf("%J",d.discover(c,[n,b],k,[])));'
        self.assertFalse(json.loads(self.run_ucode(code))['accepted'])

    def test_guard_is_ipv4_and_reply_direction_only(self):
        out = self.run_ucode('let c=p.validate({site:{enabled:"1",source_device:["eth1"]},'
                             'targets:[{device:"br-lan",subnet:["192.0.2.0/24"]}]});print(p.guard_rules(c));')
        self.assertIn('ct direction reply', out)
        self.assertIn('meta nfproto ipv4 iifname "eth1" counter drop', out)
        self.assertIn('priority -5', out)
        self.assertNotIn('flush ruleset', out)


if __name__ == '__main__':
    unittest.main()
