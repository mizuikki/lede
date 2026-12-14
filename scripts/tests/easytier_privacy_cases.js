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
for(const [tab,text] of Object.entries(cases)) {
 const out=p.text(text,tab);
 for(const value of ['10.144.0.1','192.168.9','123456789','987654321','测试','host.example','stun.example','identifier-public-key','/private','username','password','token']) assert(!out.includes(value),tab+': '+value+' in '+out);
 assert(out.length > 0);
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
