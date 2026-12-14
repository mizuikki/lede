/* Behavioral checks run against the actual feed template, not a duplicate converter. */
const fs = require('fs'), vm = require('vm'), assert = require('assert');
const app = process.argv[2];
const source = fs.readFileSync(app + '/luasrc/view/easytier/privacy.htm', 'utf8')
  .match(/<script[^>]*>([\s\S]*?)<\/script>/)[1].replace(/<%:(.*?)%>/g, '$1');
function page(stored, blocked) {
  const storage = new Map(stored ? [['easytier.privacy', '1']] : []);
  const c = { URL, Map, sessionStorage: {getItem(k) { if (blocked) throw Error(); return storage.get(k); }, setItem(k,v) { if (blocked) throw Error(); storage.set(k,v); }} };
  vm.createContext(c); vm.runInContext(source,c); return {p:c.ETPrivacy,storage};
}
const {p,storage} = page(false,false);
assert.equal(p.enabled(),false);
const raw = '| Virtual IP | 10.144.0.1/24 |\n| Hostname | 测试 home |\n| Peer ID | 123456789 |\n| Version | 2.7.0-r5 |';
assert.equal(p.text(raw,'node'),raw);
p.instance('A'); p.set(true);
const node = p.text(raw,'node');
assert(node.includes('Node A') && node.includes('2.7.0-r5') && node.includes('/24'));
const cases = {
 node:raw,
 peer:'| Peer ID | Hostname | IPv4 Address | Latency(ms) | Tunnel Protocol | NAT Type |\n| 123456789 | 测试 home | 10.144.0.1/24 | 1.2 | udp | FullCone |',
 route:'| Hostname | Next Hop Hostname | Proxy CIDRs | Path Length |\n| 测试 peer | 测试 home | 192.168.9.0/24 | 2 |',
 connector:'URL: udp://username:password@host.example:11010/private?q=token#name',
 stun:'| STUN Server | NAT Type | Port |\n| stun.example | Symmetric | 3478 |',
 peercenter:'| Node ID | Hostname | Direct Peers |\n| 987654321 | 测试 peer | 123456789(测试 home[10.144.0.1/24]): 1ms |',
 vpnportal:'Name: 测试 portal\nPublic Key: identifier-public-key\nPort: 11011',
 proxy:'| Source | Destination | State | Transport Type |\n| 192.168.9.0/24 | 10.144.0.1/24 | Established | tcp |',
 acl:'CacheHits: 12\nName: 测试 acl\nAction: Allow\nSource IPs: 192.168.9.0/24\nPorts: 80',
 mappedlistener:'| Listener | Port | Protocol |\n| udp://host.example:11010/private | 11010 | udp |',
 stats:'| metric_name | value | labels |\n| traffic_bytes_rx_by_instance | 3.63 KiB | network_name="测试 network",from_instance_id="123456789" |',
 cmdline:'Core Version: 2.7.0-r5\nRuntime RPC Portal: 127.0.0.1:15888\nCore Binary: /private/path\nStartup Mode: config'
};
const retained = {
 node:['Node A','2.7.0-r5','/24'], peer:['1.2','udp','FullCone'], route:['/24','2'],
 connector:['udp://',':11010'], stun:['Symmetric','3478'], peercenter:[': 1ms'],
 vpnportal:['11011'], proxy:['Established','tcp'], acl:['CacheHits: 12','Allow','80'],
 mappedlistener:['udp://',':11010'], stats:['traffic_bytes_rx_by_instance','3.63 KiB'], cmdline:['2.7.0-r5','15888','config']
};
for(const [tab,text] of Object.entries(cases)) {
 const out=p.text(text,tab);
 for(const value of ['10.144.0.1','192.168.9','123456789','987654321','测试','host.example','stun.example','identifier-public-key','/private','username','password','token']) assert(!out.includes(value),tab+': '+value+' in '+out);
 assert(out.length > 0);
 for(const diagnostic of retained[tab]) assert(out.includes(diagnostic),tab+": missing "+diagnostic);
}
assert(p.text(cases.peer,'peer').includes('Node A'));
assert(p.text(cases.route,'route').includes('Node A'));
const beforeSort=p.field('hostname','测试 home');
p.text('| Peer ID | Hostname |\n| 987654321 | 测试 peer |\n| 123456789 | 测试 home |','peer');
assert.equal(p.field('hostname','测试 home'),beforeSort);
assert(p.text(cases.stats,'stats').includes('3.63 KiB'));
assert(p.text(cases.stun,'stun').includes('3478'));
assert(p.text(cases.acl,'acl').includes('12'));
assert.equal(p.field('ipv6','2001:db8::1'),p.field('ipv6','2001:0db8:0:0:0:0:0:1'));
assert.equal(p.text('unrecognized <img onerror=x> 198.51.100.1','peer'),p.hidden);
assert(!p.text('| unknown-hostname |\n| 测试 home |','peer').includes('测试'));
assert(!p.text('| hostname |\n| 测试 home | secret extra |','peer').includes('secret'));
p.set(false); assert.equal(p.text(raw,'node'),raw);
assert(!p.text(raw,'node',true).includes('10.144.0.1')); assert.equal(p.enabled(),false);
assert.deepEqual([...storage], [['easytier.privacy','0']]);
assert.equal(page(true,false).p.enabled(),true); assert.equal(page(false,false).p.enabled(),false);
const blocked=page(false,true).p; blocked.set(true); assert(blocked.enabled() && !blocked.storageOK());
p.text('| Peer ID | Hostname |\n| 111 | shared-host |\n| 222 | shared-host |', 'peer');
assert.notEqual(p.field('peer id','111'),p.field('peer id','222'));
const before=p.field('peer id','123456789'); p.instance(''); p.instance('A'); assert.equal(p.field('peer id','123456789'),before);
const gen=p.generation(); assert(p.instance('B')); assert(p.generation() > gen);
p.set(true); assert(p.text('| Hostname | 测试 peer |','node').includes('Node A'));
console.log('PASS: 12 sections, stable aliases, recovery, storage isolation, IPv6, unknown formats');

// P1-P15: v2.7.0's actual Markdown headers and cost_to_str / protocol join contract.
const fix = page(false,false).p;
const realNode='| Listener 1 | tcp://0.0.0.0:11010 |\n| Listener 2 | udp://0.0.0.0:11010 |\n| Listener 10 | quic://[2001:db8::10]:65535 |';
const realPeer='| ipv4 | hostname | cost | lat(ms) | loss | rx | tx | tunnel | NAT | version |\n| 10.144.0.1 | fixture-home | p2p | 9.46 | 0.0% | 1.2 MB | 18 KB | udp,tcp | PortRestrictedCone | 2.7.0 |';
fix.set(true);
const tests={
 P1(){const out=fix.text(realNode,'node');for(const n of [1,2,10])assert(out.includes('Listener '+n+' |'));},
 P2(){const out=fix.text(realNode,'node');assert(out.includes('tcp://Address A:11010')&&out.includes('udp://Address A:11010'));},
 P3(){for(const v of ['tcp://198.51.100.1:80','udp://[2001:db8::10]:65535','ws://fixture.example:443','2001:db8::10','fixture.example:11010']){const out=fix.field('Listener 10',v);assert(out.includes('Address ')&&!out.includes('fixture.example')&&!out.includes('db8')&&!out.includes('198.51'));}},
 P4(){assert.equal(fix.field('Listener 1','TCP://[2001:0db8:0:0:0:0:0:10]:11010').split('://')[1],fix.field('Listener 2','UDP://[2001:db8::10]:11010').split('://')[1]);for(const proto of ['tcp','udp','quic','ws','wss','wg'])assert.equal(fix.field('listener 2',proto+'://fixture.example:11010').split('://')[1],fix.field('Listener 10','tcp://fixture.example:11010').split('://')[1]);},
 P5(){assert(fix.text(realPeer,'peer').includes('| p2p |'));assert.equal(fix.field('cost','P2P'),'P2P');},
 P6(){for(const v of ['Local','relay(2)','Relay(10)','relay( -1 )','0','2','12.5'])assert.equal(fix.field('cost',v),v);for(const v of ['relay(home)','relay(2147483648)','relay','2 hops home','p2p home'])assert.equal(fix.field('cost',v),fix.hidden);},
 P7(){for(const v of ['udp,tcp','tcp,udp','UDP, TCP','udp ,tcp','tcp','quic,ws,wss,wg'])assert.equal(fix.field('tunnel',v),v);},
 P8(){for(const v of ['udp,home','tcp,198.51.100.1','udp,tcp<script>','udp,','tcp,,udp','tcp/udp','udp home','tcp;udp','t c p'])assert.equal(fix.field('tunnel',v),fix.hidden);},
 P9(){const out=fix.text(realPeer,'peer');for(const v of ['9.46','0.0%','1.2 MB','18 KB','udp,tcp','PortRestrictedCone','2.7.0'])assert(out.includes(v),out);for(const nat of ['NoPAT','Restricted','PortRestricted','SymUdpFirewall','SymmetricEasyInc','SymmetricEasyDec'])assert.equal(fix.field('NAT',nat),nat);},
 P10(){const once=fix.text(realNode,'node');for(let n=0;n<4;n++){fix.set(false);assert.equal(fix.text(realNode,'node'),realNode);assert.equal(fix.text(realPeer,'peer'),realPeer);fix.set(true);assert.equal(fix.text(realNode,'node'),once);}},
 P11(){assert.equal(fix.text(realPeer,'peer',true),fix.text(realPeer,'peer'));fix.set(false);assert.equal(fix.text(realPeer,'peer',true),(()=>{fix.set(true);return fix.text(realPeer,'peer');})());},
 P12(){for(const label of ['Hostname 1','Listener 1 extra','Listener -1','Listener1','Listener 2 private','Private Key 1']){const out=fix.text('| '+label+' | fixture-secret |','node');assert(!out.includes(label)&&!out.includes('fixture-secret'));}assert.equal(fix.field('password','fixture-secret'),fix.hidden);},
 P13(){// Converter receives raw English CLI labels in either locale; translated aliases stay local.
 const c={URL,sessionStorage:{getItem(){return '1'},setItem(){}}};vm.createContext(c);vm.runInContext(source.replace(/'Address'/g,"'地址'").replace(/'Hidden in privacy mode'/g,"'该内容在隐私模式下隐藏'"),c);const out=c.ETPrivacy.text(realNode,'node');assert(out.includes('Listener 1 | tcp://地址 A:11010'));},
 P14(){assert(!fix.text(realPeer,'peer').includes('fixture-home'));const route='| ipv4 | hostname | next_hop_ipv4 | next_hop_hostname | path_len | path_latency | version |\n| 10.144.0.1 | fixture-home | DIRECT | DIRECT | 1 | 10 | 2.7.0 |';const out=fix.text(route,'route');assert(out.includes('| DIRECT | DIRECT | 1 | 10 | 2.7.0 |'));assert.equal(fix.field('next_hop_hostname','Local'),'Local');assert.notEqual(fix.field('hostname','Local'),'Local');},
 P15(){for(const v of ['tcp://0.0.0.0:65536','udp://[not-ip]:80','tcp://999.999.999.999:80','tcp://fixture.example:abc','javascript://fixture.example:80','tcp://<img>:80','tcp://host name:80','tcp://[2001:db8::1','unknown free text'])assert.equal(fix.field('Listener 1',v),fix.hidden,v);const out=fix.text('| Listener 1 | tcp://fixture.example:80/<script>?token=fixture-secret |','node');assert(out.includes(':80')&&!out.includes('script')&&!out.includes('secret'));assert(!fix.text('| hostname | cost | tunnel |\n| <svg onload=x> | p2p<script> | udp,<img> |','peer').includes('<'));}
};
for(const [name,run] of Object.entries(tests)){run();console.log('PASS '+name);}

const captured=JSON.parse(fs.readFileSync(__dirname+'/fixtures/easytier-2.7.0-cli.json','utf8'));
const capturePage=page(false,false).p;
const observed={
 node:['Listener 1','Listener 2','tcp://','udp://',':11010','Unknown'],
 peer:['Local','p2p','udp,tcp','0.0%','2.25 kB','2.60 kB','Unknown','2.7.0-8b7f1f01'],
 route:['DIRECT','Local','0.226','500','path_len','2.7.0-8b7f1f01'],
 connector:['udp://','tcp://',':11010','Connected'],
 peer_center:['Node ',': 1ms'],
 acl:['CacheMaxSize: 1024','CacheSize: 0'],
 stats:['traffic_control_bytes_rx_by_instance','1.36 KiB','dst_peer_id=Node ','src_peer_id=Node ','method_name=get_global_peer_map','service_name=PeerCenterRpc','status=success'],
 cmdline:['Startup Mode: config','Core Version: 2.7.0-8b7f1f01','Console Log Level: error','Auto Configure Interface: 0','Firmware Managed']
};
for(const [tab,raw] of Object.entries(captured)){
 capturePage.set(false);assert.equal(capturePage.text(raw,tab),raw);
 capturePage.set(true);const out=capturePage.text(raw,tab==='peer_center'?'peercenter':tab);
 for(const sensitive of ['fixture-home','fixture-peer','fixture network','192.168.5.1','198.51.100','10.144.0','2402685522','589858366','fdb0:','4757131d','easytier0','/usr/bin','/etc/easytier'])assert(!out.includes(sensitive),tab+': '+out);
 for(const diagnostic of observed[tab]||[])assert(out.includes(diagnostic),tab+': '+diagnostic+' missing from '+out);
 assert.equal(capturePage.text(raw,tab,true),out);
 console.log('PASS captured '+tab+(observed[tab]?' diagnostics':' (unpopulated/error response; covered synthetically)'));
}
for(const [label,v] of [['metric name','tcp_proxy_connect'],['metric name','udp_broadcast_relay_packets_forwarded'],['metric name','vpn_portal_client_bytes_tx'],['status','success'],['protocol','UDP'],['direction','inbound'],['action','Allow']])assert.equal(capturePage.field(label,v),v);
for(const [label,v] of [['metric name','traffic_fixture_home'],['method name','private_method'],['service name','private_service'],['status','success_home']])assert.equal(capturePage.field(label,v),capturePage.hidden);
console.log('PASS version-matched metric names, diagnostic labels and closed unknown values');

// Populated, version-matched examples for partitions not populated in the live lab.
const supplements={
 proxy:{raw:'| src | dst | start_time | state | transport_type |\n| 198.51.100.1:10809 | 10.144.0.1:80 | 2026-12-14 12:34:56 | SynReceived | Kcp |',keep:[':10809',':80','2026-12-14 12:34:56','SynReceived','Kcp']},
 stun:{raw:'stun info: StunInfo {\n udp_nat_type: PortRestricted,\n tcp_nat_type: NoPAT,\n public_ip: "198.51.100.1",\n min_port: 3478,\n max_port: 65535,\n}',keep:['PortRestricted','NoPAT','min_port: 3478','max_port: 65535']},
 mapped_listener:{raw:'response: [\n MappedListener {\n url: Some(\n Url {\n url: "udp://fixture.example:11010",\n },\n ),\n },\n]',keep:['udp://',':11010']},
 vpn_portal:{raw:'portal_name: wireguard\nlistener: [2001:db8::1]:11011\nclient: fixture-user\nvirtual_ip: 10.144.0.1\npeer_id: 123456789\nendpoint: 198.51.100.1:80\nPrivate Key: fixture-secret',keep:['portal_name: wireguard',':11011',':80','peer_id: Node ']}
};
for(const [tab,{raw,keep}] of Object.entries(supplements)){capturePage.set(false);assert.equal(capturePage.text(raw,tab),raw);capturePage.set(true);const out=capturePage.text(raw,tab);for(const v of keep)assert(out.includes(v),tab+': '+out);for(const v of ['fixture.example','fixture-user','fixture-secret','198.51.100.1','10.144.0.1','123456789','2001:db8'])assert(!out.includes(v));console.log('PASS simulated '+tab);}
for(const v of ['SynReceived','ConnectingDst','Connected','Closed','ClosingSrc','ClosingDst'])assert.equal(capturePage.field('state',v),v);
assert.equal(capturePage.field('transport_type','Kcp'),'Kcp');assert.equal(capturePage.field('tunnel','udp,kcp'),capturePage.hidden);
assert.equal(capturePage.field('start_time','2026-12-14 12:34:56 fixture-home'),capturePage.hidden);
for(const v of ['0','1','2','3','4','5','TCP','UDP','ICMP','ICMPv6','Any'])assert.equal(capturePage.field('Protocol',v),v);
assert.equal(capturePage.field('Protocol','1 fixture-home'),capturePage.hidden);assert.equal(capturePage.field('tunnel','1'),capturePage.hidden);
console.log('PASS ACL protocols retain defined numeric and named values');
assert.equal(capturePage.field('version','unknown'),'unknown');assert.equal(capturePage.field('version','unknown fixture-home'),capturePage.hidden);
