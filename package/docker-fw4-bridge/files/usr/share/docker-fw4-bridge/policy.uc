// Pure validation and rendering: all strings entering nft are constrained here.
export function fail(reason) { die(reason + '\n'); }
export function device(s) {
	return type(s) == 'string' && length(s) <= 15 && match(s, /^[A-Za-z0-9_][A-Za-z0-9_.-]*$/) && s != 'lo';
}
export function array(v) { return v == null ? [] : type(v) == 'array' ? v : [v]; }
export function cidr(s) {
	if (type(s) != 'string') return null;
	let m = match(s, /^(\d+)\.(\d+)\.(\d+)\.(\d+)\/(\d+)$/);
	if (!m) return null;
	let n = 0;
	for (let i = 1; i <= 4; i++) {
		if (int(m[i]) > 255 || sprintf('%d', int(m[i])) != m[i]) return null;
		n = n * 256 + int(m[i]);
	}
	let p = int(m[5]);
	if (p < 1 || p > 32 || sprintf('%d', p) != m[5]) return null;
	let block = 2 ** (32 - p);
	if (n % block) return null;
	return { text: s, start: n, end: n + block - 1, prefix: p };
}
export function cidr6(s) {
	if (type(s) != 'string' || !match(s, /^[0-9a-fA-F:]+\/[0-9]+$/)) return null;
	let v = split(s, '/'), prefix = int(v[1]), halves = split(v[0], '::');
	if (prefix < 1 || prefix > 128 || length(halves) > 2) return null;
	let left = length(halves[0]) ? split(halves[0], ':') : [], right = length(halves) > 1 && length(halves[1]) ? split(halves[1], ':') : [];
	let words = [...left];
	if (length(halves) == 2) {
		if (length(left) + length(right) >= 8) return null;
		for (let n = length(left) + length(right); n < 8; n++) push(words, '0');
	}
	words = [...words, ...right];
	if (length(words) != 8) return null;
	for (let n = 0; n < 8; n++) {
		if (!match(words[n], /^[0-9a-fA-F]{1,4}$/)) return null;
		let value = int(words[n], 16), bits = min(16, max(0, prefix - 16*n));
		if (value % (2 ** (16-bits))) return null;
	}
	return s;
}
export function ipv6_overlap(a, b) {
	let words = function(s) {
		let half = split(split(s,'/')[0],'::'), left = length(half[0]) ? split(half[0],':') : [], right = length(half)>1 && length(half[1]) ? split(half[1],':') : [];
		let result = [...left];
		if (length(half)==2) for (let n=length(left)+length(right);n<8;n++) push(result,'0');
		return map([...result,...right],w=>int(w,16));
	};
	let limit = min(int(split(a,'/')[1]),int(split(b,'/')[1])), wa=words(a), wb=words(b);
	for (let n=0;n<8;n++) {
		let bits=min(16,max(0,limit-16*n)), block=2 ** (16-bits);
		if (int(wa[n]/block)!=int(wb[n]/block)) return false;
	}
	return true;
}
export function port(s) { return type(s) == 'string' && match(s, /^[1-9][0-9]{0,4}$/) && int(s) <= 65535; }
export function overlap(a, b) { return a.start <= b.end && b.start <= a.end; }
export const blocked = ['0.0.0.0/8','10.0.0.0/8','100.64.0.0/10','127.0.0.0/8',
	'169.254.0.0/16','172.16.0.0/12','192.0.0.0/24','192.0.2.0/24',
	'192.88.99.0/24','192.168.0.0/16','198.18.0.0/15','198.51.100.0/24',
	'203.0.113.0/24','224.0.0.0/4','240.0.0.0/4'];
export function validate(c) {
	let g = c.main || {}, guard = c.site || {};
	for (let k in ['enabled','auto_internet','startup_gate','external_guard','external_host_guard','external_ipv6_guard'])
		if (!(g[k] == null || g[k] == '0' || g[k] == '1')) fail('invalid boolean: ' + k);
	for (let k in ['enabled','host_guard','ipv6_guard']) if (!(guard[k] == null || guard[k] == '0' || guard[k] == '1')) fail('invalid guard boolean');
	for (let k in ['host_tcp_port','host_udp_port']) for (let p in array(guard[k])) if (!port(p)) fail('invalid host port');
	let ttl = int(g.permission_ttl || '180');
	if (ttl < 120 || ttl > 600 || sprintf('%d', ttl) != (g.permission_ttl || '180')) fail('TTL must be 120..600 seconds');
	if ((g.reconcile_seconds || '60') != '60') fail('cron supports only 60 seconds');
	for (let k in ['reserved_device','internet_device'])
		for (let d in array(g[k])) if (!device(d)) fail('invalid device: ' + k);
	for (let d in array(guard.source_device)) if (!device(d)) fail('invalid WAN device');
	for (let n in array(g.protected_net)) if (!cidr(n)) fail('invalid protected prefix');
	if (g.enabled == '1' && !length(array(g.internet_device))) fail('internet_device required');
	if (g.enabled == '1' && guard.enabled != '1' && g.external_guard != '1') fail('static or explicit external guard required');
	if (g.enabled == '1' && guard.host_guard != '1' && g.external_host_guard != '1') fail('local host guard or explicit external host guard required');
	if (g.enabled == '1' && guard.ipv6_guard != '1' && g.external_ipv6_guard != '1') fail('IPv6 guard or explicit external IPv6 guard required');
	if (g.external_host_guard == '1' && guard.host_guard == '1') fail('mutually exclusive host guard modes');
	if (g.external_ipv6_guard == '1' && guard.ipv6_guard == '1') fail('mutually exclusive IPv6 guard modes');
	if (g.external_guard == '1' && guard.enabled == '1') fail('mutually exclusive guard modes');
	if (guard.enabled == '1' && !length(array(guard.source_device))) fail('static WAN device required');
	if (g.startup_gate == '1' && guard.enabled != '1') fail('startup gate requires local static guard');
	let targets = [], targets6 = [];
	for (let t in c.targets || []) {
		if (!device(t.device)) fail('invalid ingress target device');
		if (index(array(g.reserved_device), t.device) >= 0 || index(array(guard.source_device), t.device) >= 0) fail('reserved/WAN ingress target');
		if (!length(array(t.subnet)) && !length(array(t.subnet6))) fail('target subnet required');
		for (let s in array(t.subnet6)) {
			if (!cidr6(s)) fail('invalid IPv6 target subnet');
			for (let old in targets6) if (ipv6_overlap(s,old)) fail('overlapping IPv6 ingress targets');
			push(targets6,s);
		}
		for (let s in array(t.subnet)) {
			let n = cidr(s);
			if (!n) fail('invalid target subnet');
			for (let old in targets) if (overlap(n, old.net)) fail('overlapping ingress targets');
			push(targets, { device: t.device, net: n });
		}
	}
	for (let n in c.networks || [])
		if (!match(n.name || '', /^[A-Za-z0-9][A-Za-z0-9_.-]{0,127}$/) || index(['internet','unmanaged'], n.policy) < 0)
			fail('invalid network policy');
	return { main: g, site: guard, targets, raw_targets: c.targets || [], ttl, networks: c.networks || [] };
}
export function guard_rules(c) {
	let s = 'table inet docker_site_guard { comment "docker-fw4-bridge"; }\nflush table inet docker_site_guard\ntable inet docker_site_guard {\ncomment "docker-fw4-bridge"\nchain forward_guard { type filter hook forward priority -5; policy accept;\n';
	for (let d in array(c.site.source_device)) {
		s += sprintf('meta nfproto ipv4 iifname "%s" ct state established,related ct direction reply accept\n', d);
		for (let t in c.targets) s += sprintf('meta nfproto ipv4 iifname "%s" oifname "%s" ip daddr %s accept\n', d, t.device, t.net.text);
		s += sprintf('meta nfproto ipv4 iifname "%s" counter drop\n', d);
	}
	if (c.site.ipv6_guard == '1') for (let d in array(c.site.source_device)) {
		s += sprintf('meta nfproto ipv6 iifname "%s" ct state established,related ct direction reply accept\n', d);
		for (let t in c.raw_targets || []) for (let n in array(t.subnet6)) s += sprintf('meta nfproto ipv6 iifname "%s" oifname "%s" ip6 daddr %s accept\n', d, t.device, n);
		s += sprintf('meta nfproto ipv6 iifname "%s" counter drop\n', d);
	}
	s += '}\n';
	if (c.site.host_guard == '1') {
		s += 'chain input_guard { type filter hook input priority -5; policy accept;\n';
		for (let d in array(c.site.source_device)) {
			s += sprintf('iifname "%s" ct state established,related ct direction reply accept\n', d);
			// Required IPv6 neighbour discovery; this does not authorize listening ports.
			s += sprintf('iifname "%s" meta l4proto ipv6-icmp icmpv6 type { nd-neighbor-solicit, nd-neighbor-advert, nd-router-advert, destination-unreachable, packet-too-big, time-exceeded, parameter-problem } accept\n', d);
			for (let proto in ['tcp','udp']) for (let p in array(c.site['host_' + proto + '_port'])) s += sprintf('iifname "%s" %s dport %s accept\n', d, proto, p);
			s += sprintf('iifname "%s" counter drop\n', d);
		}
		s += '}\n';
	}
	return s + '}\n';
}
export function definitions(c) {
	return sprintf('set dfb_sources { comment "docker-fw4-bridge"; type iface_index . ipv4_addr; flags interval,timeout; timeout %ds; }\nset dfb_interfaces { comment "docker-fw4-bridge"; type iface_index; }\nset dfb_protected { comment "docker-fw4-bridge"; type ipv4_addr; flags interval; auto-merge; elements = { %s }; }\n', c.ttl, join(', ', [...blocked, ...array(c.main.protected_net), ...map(c.targets, t => t.net.text)]));
}
export function forward(c) {
	let s = 'meta oif @dfb_interfaces ct direction original counter drop\nmeta iif @dfb_interfaces meta nfproto ipv6 counter drop\nmeta iif @dfb_interfaces meta iif . ip saddr != @dfb_sources counter drop\nmeta iif @dfb_interfaces ip daddr @dfb_protected counter drop\n';
	let devices = array(c.main.internet_device);
	if (length(devices)) s += sprintf('meta iif @dfb_interfaces oifname != { %s } counter drop\n',join(', ',map(devices,d=>sprintf('"%s"',d))));
	else s += 'meta iif @dfb_interfaces counter drop\n';
	return s;
}
export function allow(c) {
	let s = '';
	for (let d in array(c.main.internet_device)) s += sprintf('meta iif . ip saddr @dfb_sources oifname "%s" counter accept\n', d);
	return s + 'meta iif @dfb_interfaces counter drop\n';
}

// Native fw4 device prefix and negation semantics, without regular expression interpolation.
export function zone_device_matches(patterns, name) {
	let positive = [], negative = [];
	for (let raw in patterns) {
		if (type(raw) != 'string') return null;
		let pattern = trim(raw), inverted = substr(pattern,0,1) == '!';
		if (inverted) pattern = trim(substr(pattern,1));
		let prefix = substr(pattern,-1) == '+' || substr(pattern,-1) == '*';
		let base = prefix ? substr(pattern,0,-1) : pattern;
		if (pattern != '*' && (!device(base) && base != 'lo')) return null;
		let matched = pattern == '*' || (prefix ? substr(name,0,length(base)) == base : name == base);
		push(inverted ? negative : positive, matched);
	}
	return (length(positive) ? index(positive,true) >= 0 : true) && index(negative,true) < 0;
}
