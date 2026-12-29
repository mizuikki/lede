import { array, cidr, overlap, device, zone_device_matches } from './policy.uc';
// The caller supplies kernel and UCI observations; no shell interpolation here.
export function discover(c, networks, kernel, zones) {
	let accepted = [], rejected = [], seen = {}, prefixes = [];
	for (let n in networks) {
		let why = null, o = n.Options || {}, id = n.Id || '';
		let d = o['com.docker.network.bridge.name'] || ('br-' + substr(id, 0, 12));
		let explicit = filter(c.networks, p => p.name == n.Name);
		if (length(explicit) > 1) why = 'ambiguous UCI policy';
		else if (length(explicit) && explicit[0].policy == 'unmanaged') why = 'explicitly unmanaged';
		else if (!(c.main.auto_internet == '1' || length(explicit))) why = 'not authorized by UCI';
		else if (type(n.Options) != 'object' || type(n.IPAM) != 'object') why = 'invalid network metadata';
		else if (!match(id, /^[0-9a-f]{64}$/) || !device(d)) why = 'invalid identity';
		else if (n.Driver != 'bridge' || n.Scope != 'local' || n.Internal !== false || n.EnableIPv6 !== false) why = 'unsupported driver/scope/internal/IPv6';
		else if (n.Name == 'bridge' || o['com.docker.network.bridge.default_bridge'] == 'true') why = 'default bridge';
		else if (index(['docker0','dproxy0','easytier0','easytier1', ...array(c.main.reserved_device)], d) >= 0) why = 'reserved device';
		else if (o['com.docker.network.bridge.gateway_mode_ipv4'] && o['com.docker.network.bridge.gateway_mode_ipv4'] != 'nat') why = 'unsupported gateway mode';
		else if ((o['com.docker.network.bridge.enable_ip_masquerade'] != null && o['com.docker.network.bridge.enable_ip_masquerade'] != 'true') || (o['com.docker.network.bridge.inhibit_ipv4'] != null && o['com.docker.network.bridge.inhibit_ipv4'] != 'false') || o['com.docker.network.bridge.trusted_host_interfaces']) why = 'unsupported bridge options';
		else if (!n.IPAM || n.IPAM.Driver != 'default' || length(n.IPAM.Config || []) != 1) why = 'unsupported IPAM';
		let subnet = cidr(n.IPAM?.Config?.[0]?.Subnet);
		if (!why && (!subnet || subnet.prefix > 30)) why = 'invalid IPv4 subnet';
		let k = kernel[d];
		if (!why && (!k || !k.bridge || !k.ifindex || index(k.prefixes, subnet.text) < 0)) why = 'kernel identity/subnet mismatch';
		if (!why && seen[d]) why = 'duplicate bridge ownership';
		seen[d] = true;
		// Any ambiguous UCI wildcard, negation, subnet or unresolved network is conservative.
		if (!why) for (let z in zones) {
			if (z.ambiguous || (length(z.devices) && zone_device_matches(z.devices,d) !== false) || length(filter(z.subnets, s => overlap(subnet, s)))) { why = 'explicit or ambiguous UCI zone'; break; }
		}
		if (!why) for (let s in prefixes) if (overlap(subnet, s)) { why = 'overlapping Docker subnet'; break; }
		if (why) push(rejected, { id: substr(id, 0, 12), device: device(d) ? d : null, reason: why });
		else { push(accepted, { id, device: d, ifindex: k.ifindex, subnet: subnet.text }); push(prefixes, subnet); }
	}
	// Reject both participants in duplicate ownership and subnet overlap, never first-wins.
	for (let a in accepted) for (let n in networks) {
		if (n.Id == a.id) continue;
		let d = n.Options?.['com.docker.network.bridge.name'] || ('br-' + substr(n.Id || '', 0, 12));
		let s = cidr(n.IPAM?.Config?.[0]?.Subnet);
		if (d == a.device || (s && overlap(cidr(a.subnet), s))) a.conflict = true;
	}
	for (let a in filter(accepted, a => a.conflict)) push(rejected, { id: substr(a.id, 0, 12), device: a.device, reason: 'conflicting ownership/subnet' });
	return { accepted: filter(accepted, a => !a.conflict), rejected };
}
