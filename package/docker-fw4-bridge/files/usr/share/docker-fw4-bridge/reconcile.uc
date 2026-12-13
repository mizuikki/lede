import { readfile, writefile, stat, rename } from 'fs';
import { array, cidr, device, blocked, zone_device_matches, guard_rules, fail } from './policy.uc';
import { discover } from './discover.uc';
const ram = '/var/run/docker-fw4-bridge/';
import { configuration, authority } from './config.uc';
let conf=configuration(), u=conf.u, raw=conf.raw, c=conf.c;
if (ARGV[0] == 'generation') { print(sprintf('%J\n',authority(u,raw))); exit(0); }
if (ARGV[0] == 'own-config') { print(sprintf('%J\n',{site:raw.site,targets:raw.targets})); exit(0); }
if (c.main.enabled=='1' || c.site.enabled=='1') {
 if (u.get('firewall','dfb_wake')!='include' || u.get('firewall','dfb_wake','type')!='script' || u.get('firewall','dfb_wake','path')!='/usr/share/docker-fw4-bridge/firewall.include' || u.get('firewall','dfb_wake','fw4_compatible')!='1' || u.get('firewall','dfb_wake','enabled')=='0') fail('required owned fw4 script include missing or disabled');
}

if (ARGV[0] == 'gate-devices') { print(join(' ', [...array(c.site.source_device), ...array(c.main.internet_device), ...map(c.targets,t=>t.device)])); exit(0); }
if (ARGV[0] == 'check') { print('configuration valid\n'); exit(0); }
if (ARGV[0] == 'render') {
 writefile(ram+'guard.nft.new',c.site.enabled=='1'?guard_rules(c):'');
 exit(0);
}
let state={time:time(),enabled:c.main.enabled=='1',guard:c.protection.result.forward,host_guard:c.protection.result.host,ipv6_guard:c.protection.result.ipv6,ttl:c.ttl};
if (c.main.enabled != '1') fail('dynamic authorization disabled');
u.foreach('firewall', 'defaults', s => {
	state.offload = s.flow_offloading == '1' || s.flow_offloading_hw == '1';
});
let runtime = json(readfile(ram + 'interfaces.json', 1048577));
let links = json(readfile(ram + 'addresses.json', 1048577));
let networks = json(readfile(ram + 'networks.json', 1048577));
if (type(networks) != 'array' || type(links) != 'array' || type(runtime?.interface) != 'array') fail('incomplete observations');
let kernel = {};
for (let l in links) {
	if (!device(l.ifname)) continue;
	let prefixes = [];
	for (let a in l.addr_info || []) {
		if (a.family != 'inet') continue;
		let parts = split(a.local, '.'), value = 0;
		for (let p in parts) value = value * 256 + int(p);
		let b = 2 ** (32 - a.prefixlen); value -= value % b;
		push(prefixes, sprintf('%d.%d.%d.%d/%d', int(value / 16777216), int(value / 65536) % 256, int(value / 256) % 256, value % 256, a.prefixlen));
	}
	kernel[l.ifname] = { ifindex: l.ifindex, bridge: stat('/sys/class/net/' + l.ifname + '/bridge') != null, prefixes };
}
let zones = [];
u.foreach('firewall', 'zone', s => {
	let z = { devices: [], subnets: [], ambiguous: false };
	for (let d in array(s.device)) { if (zone_device_matches([d], 'test') == null) z.ambiguous = true; else push(z.devices, d); }
	for (let n in array(s.subnet)) { let p = cidr(n); if (!p) z.ambiguous = true; else push(z.subnets, p); }
	for (let n in array(s.network)) {
		let matches = filter(runtime.interface, i => i.interface == n);
		let configured = u.get('network', n, 'device');
		if (configured) { if (!device(configured)) z.ambiguous = true; else push(z.devices, configured); }
		if (!length(matches) && !configured) z.ambiguous = true;
		for (let m in matches) for (let d in [m.device, m.l3_device]) if (d) { if (!device(d)) z.ambiguous = true; else push(z.devices, d); }
	}
	push(zones, z);
});
u.foreach('network', 'device', s => { if (s.type == 'bridge' && device(s.name)) push(zones, {devices:[s.name],subnets:[]}); });
for (let d in array(c.main.internet_device)) if (!kernel[d]) fail('internet device unavailable');
let found = discover(c, networks, kernel, zones);
let protected_prefixes = [...blocked, ...array(c.main.protected_net), ...map(c.targets,t=>t.net.text)];
for (let name in kernel) for (let prefix in kernel[name].prefixes) if (cidr(prefix)) push(protected_prefixes, prefix);
for (let n in networks) for (let item in n.IPAM?.Config || []) if (cidr(item.Subnet)) push(protected_prefixes, item.Subnet);
let transaction = 'flush set inet fw4 dfb_sources\nflush set inet fw4 dfb_interfaces\nflush set inet fw4 dfb_protected\n';
transaction += sprintf('add element inet fw4 dfb_protected { %s }\n', join(', ', protected_prefixes));
for (let a in found.accepted) transaction += sprintf('add element inet fw4 dfb_interfaces { %d }\nadd element inet fw4 dfb_sources { %d . %s timeout %ds }\n', a.ifindex, a.ifindex, a.subnet, c.ttl);
writefile(ram + 'transaction.nft', transaction);
state.accepted = map(found.accepted, a => ({ device: a.device, ifindex: a.ifindex, subnet: a.subnet }));
state.rejected = found.rejected;
state.valid_until = state.time + c.ttl;
writefile(ram + 'status.new', sprintf('%J\n', state));
