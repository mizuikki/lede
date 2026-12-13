// Pure validation and rendering: all strings entering nft are constrained here.
export function fail(reason) { die(reason + '\n'); }
export function device(s) {
	return type(s) == 'string' && length(s) <= 15 && match(s, /^[A-Za-z0-9_][A-Za-z0-9_.-]*$/) && s != 'lo';
}
export function array(v) { return v == null ? [] : type(v) == 'array' ? v : [v]; }
// nft represents untimed iface_index elements as scalar IDs or device names.
export function interface_values(values) {
	if (type(values) != 'array') fail('invalid previous interface elements');
	return map(values, entry => {
		let value = type(entry) == 'object' ? entry.elem?.val || entry.val : entry;
		if ((type(value) == 'string' && device(value)) || (type(value) == 'int' && value > 0 && value <= 2147483647)) return value;
		fail('invalid previous managed interface');
	});
}
export function lease_elements(values) {
	return map(values, entry => {
		let e = type(entry) == 'object' && type(entry.elem) == 'object' ? entry.elem : entry;
		// Dumped elements are live; JSON expires=0 is the remaining fraction of a second.
		return { value: type(e) == 'object' ? e.val || e : e,
			expires_seconds: type(e) == 'object' ? e.expires : null };
	});
}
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
export function modes(c) {
	let g = c.main || {}, s = c.site || {}, on = s.enabled == '1';
	let local = { forward: on && s.forward_guard != '0', host: on && s.host_guard == '1', ipv6: on && s.ipv6_guard == '1' };
	let external = { forward: g.external_guard == '1', host: g.external_host_guard == '1', ipv6: g.external_ipv6_guard == '1' };
	let result = {};
	for (let k in ['forward','host','ipv6']) result[k] = local[k] ? 'local' : external[k] ? 'external-unverified' : 'disabled';
	return { local, external, result };
}
// Syntax is checked before devices exist. Runtime coverage is a separate check.
export function coverage(c, devices) {
	let m = modes(c), sources = array(c.site.source_device), internet = array(c.main.internet_device);
	let missing = [], uncovered = [], local = m.local.forward || m.local.host || m.local.ipv6;
	for (let d in [...internet, ...(local ? sources : [])]) if (!devices[d] && index(missing,d)<0) push(missing,d);
	if (local) for (let d in internet) {
		let mapping = filter(c.coverage || [], v => v.internet_device == d);
		let incoming = length(mapping) ? array(mapping[0].source_device) : [d];
		if (!length(incoming) || length(filter(incoming, s => index(sources,s)<0 || !devices[s]))) push(uncovered,d);
	}
	return { valid: !length(missing) && !length(uncovered), missing_devices: missing, uncovered_exits: uncovered,
		mode: local ? 'local-device-coverage' : 'external-unverified' };
}
export function validate(c) {
	let g = c.main || {}, guard = c.site || {};
	for (let k in ['enabled','auto_internet','startup_gate','external_guard','external_host_guard','external_ipv6_guard'])
		if (!(g[k] == null || g[k] == '0' || g[k] == '1')) fail('invalid boolean: ' + k);
	for (let k in ['enabled','forward_guard','host_guard','ipv6_guard']) if (!(guard[k] == null || guard[k] == '0' || guard[k] == '1')) fail('invalid guard boolean');
	for (let k in ['host_tcp_port','host_udp_port']) for (let p in array(guard[k])) if (!port(p)) fail('invalid host port');
	let ttl = int(g.permission_ttl || '180');
	if (ttl < 120 || ttl > 600 || sprintf('%d', ttl) != (g.permission_ttl || '180')) fail('TTL must be 120..600 seconds');
	if ((g.reconcile_seconds || '60') != '60') fail('cron supports only 60 seconds');
	for (let k in ['reserved_device','internet_device'])
		for (let d in array(g[k])) if (!device(d)) fail('invalid device: ' + k);
	for (let d in array(guard.source_device)) if (!device(d)) fail('invalid WAN device');
	for (let n in array(g.protected_net)) if (!cidr(n)) fail('invalid protected prefix');
	if (g.enabled == '1' && !length(array(g.internet_device))) fail('internet_device required');
	let protection = modes({ main:g, site:guard });
	for (let k in ['forward','host','ipv6']) {
		if (protection.local[k] && protection.external[k]) fail('mutually exclusive ' + k + ' guard modes');
		if (g.enabled == '1' && protection.result[k] == 'disabled') fail(k + ' guard required: enable local site protection or explicitly declare external protection');
	}
	if (guard.enabled == '1' && !length(array(guard.source_device))) fail('static WAN device required');
	if (g.startup_gate == '1' && length(filter(['forward','host','ipv6'],k=>!protection.local[k]))) fail('startup gate requires all three local guards');
	let mappings = [], seen = {};
	for (let v in c.coverage || []) {
		if (!device(v.internet_device) || index(array(g.internet_device),v.internet_device)<0 || seen[v.internet_device]) fail('invalid or duplicate coverage exit');
		seen[v.internet_device] = true;
		if (!length(array(v.source_device))) fail('coverage sources required');
		for (let d in array(v.source_device)) if (!device(d) || index(array(guard.source_device),d)<0) fail('coverage source must be a declared site source');
		push(mappings,v);
	}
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
	return { main: g, site: guard, targets, raw_targets: c.targets || [], ttl, networks: c.networks || [], coverage:mappings, protection };
}
export function guard_rules(c) {
	// The single writer checks ownership before executing this transaction.
	// Only our chains are flushed; unrelated chains/sets in an owned table survive.
	let m = modes(c), s = 'add table inet docker_site_guard { comment "docker-fw4-bridge"; }\n';
	for (let chain in ['forward_guard','input_guard']) s += 'add chain inet docker_site_guard ' + chain + ' { comment "docker-fw4-bridge"; type filter hook ' + (chain=='forward_guard'?'forward':'input') + ' priority -5; policy accept; }\nflush chain inet docker_site_guard ' + chain + '\n';
	let forward_rules = '';
	if (m.local.forward) for (let d in array(c.site.source_device)) {
		forward_rules += sprintf('meta nfproto ipv4 iifname "%s" ct state established,related ct direction reply accept\n', d);
		for (let t in c.targets) forward_rules += sprintf('meta nfproto ipv4 iifname "%s" oifname "%s" ip daddr %s accept\n', d, t.device, t.net.text);
		forward_rules += sprintf('meta nfproto ipv4 iifname "%s" counter drop\n', d);
	}
	if (m.local.ipv6) for (let d in array(c.site.source_device)) {
		forward_rules += sprintf('meta nfproto ipv6 iifname "%s" ct state established,related ct direction reply accept\n', d);
		for (let t in c.raw_targets || []) for (let n in array(t.subnet6)) forward_rules += sprintf('meta nfproto ipv6 iifname "%s" oifname "%s" ip6 daddr %s accept\n', d, t.device, n);
		forward_rules += sprintf('meta nfproto ipv6 iifname "%s" counter drop\n', d);
	}
	let input_rules = '';
	if (m.local.host) {
		for (let d in array(c.site.source_device)) {
			input_rules += sprintf('iifname "%s" ct state established,related ct direction reply accept\n', d);
			// Required IPv6 neighbour discovery; this does not authorize listening ports.
			input_rules += sprintf('iifname "%s" meta l4proto ipv6-icmp icmpv6 type { nd-neighbor-solicit, nd-neighbor-advert, nd-router-advert, destination-unreachable, packet-too-big, time-exceeded, parameter-problem } accept\n', d);
			for (let proto in ['tcp','udp']) for (let p in array(c.site['host_' + proto + '_port'])) input_rules += sprintf('iifname "%s" %s dport %s accept\n', d, proto, p);
			input_rules += sprintf('iifname "%s" counter drop\n', d);
		}
	}
	for (let pair in [['forward_guard',forward_rules],['input_guard',input_rules]]) for (let rule in filter(split(pair[1],'\n'),r=>length(r))) s += 'add rule inet docker_site_guard ' + pair[0] + ' ' + rule + ' comment "docker-fw4-bridge"\n';
	return s;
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
