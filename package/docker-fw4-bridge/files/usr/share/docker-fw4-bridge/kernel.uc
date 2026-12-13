// Bounded JSON observations, ownership checks and handle-based transactions.
import { readfile, writefile } from 'fs';
import { configuration, read_config } from './config.uc';
import { modes, coverage, array, definitions, forward, allow, fail, device, interface_values, lease_elements } from './policy.uc';
const ram='/var/run/docker-fw4-bridge/';
const owner='docker-fw4-bridge';
function objects(path) {
	let s=readfile(path,8388609), n;
	if (s==null || length(s)>8388608) fail('kernel observation unavailable or oversized');
	try { n=json(s); } catch(e) { fail('invalid kernel JSON'); }
	if (type(n?.nftables)!='array') fail('incomplete kernel observation');
	for(let o in n.nftables) {
		if(type(o)!='object') fail('invalid kernel object');
		for(let k in ['table','set','chain','rule','metainfo']) if(o[k]!=null && type(o[k])!='object') fail('invalid kernel object type');
		if(o.rule && type(o.rule.expr)!='array') fail('invalid kernel rule expressions');
		if(o.set?.elem!=null && type(o.set.elem)!='array') fail('invalid kernel set elements');
	}
	return n.nftables;
}
function chains_owned(n, priority) {
 for(let name in ['forward_guard','input_guard']) {
  let found=filter(n,o=>o.chain?.name==name);
  if(!length(found)) continue;
  let c=found[0].chain;
  if(length(found)!=1 || c.comment!=owner) fail('chain is unmarked or foreign: '+name+'; preserve it and resolve the conflict explicitly');
  if(c.type!='filter' || c.hook!=(name=='input_guard'?'input':'forward') || c.prio!=priority || c.policy!='accept') fail('unexpected owned chain structure: '+name);
 }
}
function guard_owned(n) {
 let t=filter(n,o=>o.table?.family=='inet' && o.table?.name=='docker_site_guard');
 if (!length(t)) return false;
 if (length(t)!=1 || t[0].table.comment!=owner) fail('static table belongs to another component');
 chains_owned(n,-5);
 for(let o in n) if(o.rule && index(['forward_guard','input_guard'],o.rule.chain)>=0 && o.rule.comment!=owner) fail('static chain contains a foreign rule');
 return true;
}
function dynamic_owned(n) {
	for (let name in ['dfb_sources','dfb_interfaces','dfb_protected']) {
		let found=filter(n,o=>o.set?.family=='inet' && o.set?.table=='fw4' && o.set?.name==name);
		if (length(found) && (length(found)!=1 || found[0].set.comment!=owner)) fail('dynamic set belongs to another component: '+name);
	}
}
function signature(n, guard) {
	let out=[];
	for (let o in n) {
		if (guard && o.chain && index(['forward_guard','input_guard'],o.chain.name)>=0) {
			let c=o.chain; push(out,{name:c.name,type:c.type,hook:c.hook,prio:c.prio,policy:c.policy,comment:c.comment});
		}
		let r=o.rule;
		if (r && (guard ? index(['forward_guard','input_guard'],r.chain)>=0 : r.comment==owner)) {
			push(out,{chain:r.chain,comment:r.comment,expr:map(r.expr,e=>e.counter ? {counter:null}:e)});
		}
	}
	return sprintf('%J',out);
}
function cleanup(n) {
	let s='';
	for (let o in n) {
		let r=o.rule;
		if (r?.family=='inet' && r.table=='fw4' && r.comment==owner) {
			if (!match(r.chain,/^[A-Za-z0-9_]+$/) || int(r.handle)<=0) fail('invalid owned rule handle');
			s+=sprintf('delete rule inet fw4 %s handle %d\n',r.chain,r.handle);
		}
	}
	return s;
}
function bridge_owned(n) {
 let t=filter(n,o=>o.table?.name=='docker_bridge_guard' && o.table.family=='inet');
 if (!length(t)) return false;
 if (length(t)!=1 || t[0].table.comment!=owner) fail('dynamic barrier table belongs to another component');
 chains_owned(n,-4);
 for(let o in n) if(o.set && index(['dfb_sources','dfb_interfaces','dfb_protected'],o.set.name)>=0 && o.set.comment!=owner) fail('dynamic barrier set belongs to another component');
 for(let o in n) if(o.rule && index(['forward_guard','input_guard'],o.rule.chain)>=0 && o.rule.comment!=owner) fail('dynamic barrier contains a foreign rule');
 return true;
}
function barrier(c,n,transaction) {
 bridge_owned(n);
 let s=(length(filter(n,o=>o.table))?'add':'create')+' table inet docker_bridge_guard { comment "docker-fw4-bridge"; }\n';
 for(let line in filter(split(definitions(c),'\n'),r=>length(r))) {
  let name=match(line,/^set ([a-z_]+)/)[1];
  if(!length(filter(n,o=>o.set?.name==name))) s+='create set inet docker_bridge_guard '+substr(line,4)+'\n';
 }
 for(let pair in [['forward_guard','forward'],['input_guard','input']]) s+=(length(filter(n,o=>o.chain?.name==pair[0]))?'add':'create')+' chain inet docker_bridge_guard '+pair[0]+' { comment "docker-fw4-bridge"; type filter hook '+pair[1]+' priority -4; policy accept; }\nflush chain inet docker_bridge_guard '+pair[0]+'\n';
 s+=replace(transaction,/ inet fw4 /g,' inet docker_bridge_guard ');
 for(let line in filter(split(forward(c),'\n'),r=>length(r))) s+='add rule inet docker_bridge_guard forward_guard '+line+' comment "docker-fw4-bridge"\n';
 s+='add rule inet docker_bridge_guard input_guard meta iif @dfb_interfaces counter drop comment "docker-fw4-bridge"\n';
 return s;
}
function dynamic(c,n,bridge) {
	dynamic_owned(n);
	if (!length(filter(n,o=>o.chain?.name=='forward')) || !length(filter(n,o=>o.chain?.name=='input'))) fail('native fw4 chains unavailable');
	let s=cleanup(n), defs=filter(split(definitions(c),'\n'),r=>length(r));
	for (let line in defs) {
		let name=match(line,/^set ([a-z_]+)/)[1];
		if (!length(filter(n,o=>o.set?.name==name))) s+='create set inet fw4 '+substr(line,4)+'\n';
	}
	// All owned sets were checked together before any mutation.
	let transaction=readfile(ram+'transaction.nft',1048577);
	if (transaction==null || length(transaction)>1048576) fail('dynamic transaction unavailable');
	s+=transaction;
	s+=barrier(c,bridge,transaction);
	// insert prepends: emit in reverse to retain the deliberate restriction order.
	let early=filter(split(forward(c),'\n'),r=>length(r));
	for (let i=length(early)-1;i>=0;i--) s+='insert rule inet fw4 forward '+early[i]+' comment "'+owner+'"\n';
	s+='insert rule inet fw4 input meta iif @dfb_interfaces counter drop comment "'+owner+'"\n';
	let native=filter(n,o=>o.rule?.chain=='forward' && o.rule.comment!=owner);
	let reject=filter(native,o=>length(filter(o.rule.expr,e=>e.jump?.target=='handle_reject')));
	let rules=filter(split(allow(c),'\n'),r=>length(r));
	for (let rule in rules) s+=(length(reject)?'insert':'add')+' rule inet fw4 forward '+(length(reject)?sprintf('handle %d ',reject[-1].rule.handle):'')+rule+' comment "'+owner+'"\n';
	return s;
}
let action=ARGV[0], dir=ARGV[1] || ram;
if(action=='restore-barrier') {
 let c=configuration().c, n=objects(dir+'fw4.json'), b=objects(dir+'bridge.json');
 let set=filter(n,o=>o.set?.name=='dfb_interfaces' && o.set.comment==owner)[0]?.set;
 writefile(ram+'restore-barrier.nft','');
 if(c.main.enabled!='1' && !length(set?.elem || [])) exit(0);
 dynamic_owned(n);
 bridge_owned(b);
 let complete=length(filter(b,o=>o.chain && index(['forward_guard','input_guard'],o.chain.name)>=0))==2 && length(filter(b,o=>o.set && index(['dfb_sources','dfb_interfaces','dfb_protected'],o.set.name)>=0))==3;
 let expected=readfile(ram+'bridge.expected');
 if((complete && expected!=null && trim(expected)==trim(signature(b,true))) || !length(set?.elem || [])) exit(0);
 let transaction='flush set inet fw4 dfb_sources\nflush set inet fw4 dfb_interfaces\n';
 for(let value in interface_values(set.elem)) {
  if(type(value)=='string' && device(value)) transaction+='add element inet fw4 dfb_interfaces { "'+value+'" }\n';
  else if(type(value)=='int' && value>0 && value<=2147483647) transaction+=sprintf('add element inet fw4 dfb_interfaces { %d }\n',value);
  else fail('invalid previous managed interface');
 }
 writefile(ram+'restore-barrier.nft',barrier(c,b,transaction)); exit(0);
}
if (action=='bridge-owned') { bridge_owned(objects(dir+'bridge.json')); exit(0); }
if (action=='bridge-signature') { print(signature(objects(dir+'bridge.json'),true)); exit(0); }
if (action=='guard-owned') { guard_owned(objects(dir+'guard.json')); exit(0); }
if (action=='dynamic-signature') { print(signature(objects(dir+'fw4.json'))); exit(0); }
if (action=='guard-signature') { print(signature(objects(dir+'guard.json'),true)); exit(0); }
if (action=='dynamic') { writefile(ram+'transaction.nft',dynamic(configuration().c,objects(dir+'fw4.json'),objects(dir+'bridge.json'))); exit(0); }
if (action=='cleanup-bridge') {
 let n=objects(dir+'bridge.json'), s=''; bridge_owned(n);
 for(let name in ['forward_guard','input_guard']) if(length(filter(n,o=>o.chain?.name==name))) s+='flush chain inet docker_bridge_guard '+name+'\ndelete chain inet docker_bridge_guard '+name+'\n';
 for(let name in ['dfb_sources','dfb_interfaces','dfb_protected']) if(length(filter(n,o=>o.set?.name==name))) s+='delete set inet docker_bridge_guard '+name+'\n';
 let foreign=filter(n,o=>!(o.metainfo || o.table || o.rule || (o.chain && index(['forward_guard','input_guard'],o.chain.name)>=0) || (o.set && index(['dfb_sources','dfb_interfaces','dfb_protected'],o.set.name)>=0)));
 if(length(filter(n,o=>o.table)) && !length(foreign)) s+='delete table inet docker_bridge_guard\n';
 writefile(ram+'cleanup-bridge.nft',s); exit(0);
}
if (action=='cleanup') {
	let n=objects(dir+'fw4.json'), s=cleanup(n);
	for (let name in ['dfb_sources','dfb_interfaces','dfb_protected']) for (let o in n) if (o.set?.name==name && o.set.comment==owner) s+='delete set inet fw4 '+name+'\n';
	writefile(ram+'cleanup.nft',s); exit(0);
}
if (action=='withdraw') {
	let n=objects(dir+'fw4.json');
	let bridge=objects(dir+'bridge.json');
	try { if(bridge_owned(bridge) && length(filter(bridge,o=>o.set?.name=='dfb_sources' && o.set.comment==owner))) print('flush set inet docker_bridge_guard dfb_sources\n'); } catch(e) {}
	if (length(filter(n,o=>o.set?.name=='dfb_sources' && o.set.comment==owner))) print('flush set inet fw4 dfb_sources\n');
	exit(0);
}
if (action=='coverage') {
	let links=json(readfile(dir+'addresses.json',1048577)), devices={};
	if (type(links)!='array') fail('device observation unavailable');
	for (let l in links) if (index(l.flags || [],'UP')>=0) devices[l.ifname]=true;
	let cov=coverage(configuration().c,devices);
	print(sprintf('%J\n',cov)); if (!cov.valid) exit(1); exit(0);
}
if (action!='status') fail('unknown kernel action');
let observation_errors=filter(split(trim(readfile(dir+'errors') || ''),'\n'),s=>length(s));
function observed(name) { try {return objects(dir+name+'.json');} catch(e) {push(observation_errors,name);return [];} }
let now=time(), conf=read_config(false,true), c=null, config_error=null;
try { c=configuration().c; } catch(e) { config_error=e.message || 'configuration invalid'; }
let disk=read_config(true,true), persisted=disk.raw, persistent=persisted.main || {}, m=modes(conf.raw), result={time:now,enabled:disk.loaded?persistent.enabled=='1':null,stopped:readfile(ram+'stopped')!=null,configuration_valid:c!=null,configuration_error:config_error,guard:m.result.forward,host_guard:m.result.host,ipv6_guard:m.result.ipv6};
function saved(name) { let s=readfile(ram+name); if (s==null) return null; try {return json(s);} catch(e) {return trim(s);} }
result.persistent_configuration_available=disk.loaded;
result.persistent_configuration={enabled:persistent.enabled=='1',auto_internet:persistent.auto_internet=='1',site_enabled:persisted.site?.enabled=='1',startup_gate:persistent.startup_gate=='1'};
result.current_configuration={enabled:conf.raw.main?.enabled=='1',auto_internet:conf.raw.main?.auto_internet=='1',site_enabled:conf.raw.site?.enabled=='1'};
result.pending_configuration_changes=sprintf('%J',persisted)!=sprintf('%J',conf.raw);
conf.u.foreach('firewall','defaults',s=>{result.offload=s.flow_offloading=='1' || s.flow_offloading_hw=='1';});
result.last_success=saved('last_success'); result.last_failure={time:saved('last_failure_time'),reason:saved('last_failure')}; result.last_success_snapshot=saved('status'); result.gate_state=saved('gate_state');
let static_n=observed('guard'), fw=observed('fw4'), static_owned=false;
try { static_owned=guard_owned(static_n); } catch(e) { result.static_error=e.message; }
result.static_table=!length(filter(static_n,o=>o.table))?'absent':static_owned?'owned':length(filter(static_n,o=>o.table?.comment==owner))?'ownership-conflict':'foreign';
let expected=readfile(ram+'guard.expected'), actual=signature(static_n,true);
result.static_matches=static_owned && expected!=null && trim(expected)==trim(actual);
let rendered=saved('guard.actual_config'); result.static_configuration_matches=sprintf('%J',rendered)==sprintf('%J',{site:conf.raw.site,targets:conf.raw.targets});
result.static_pending_configuration=saved('guard.config');
result.static_loaded_configuration=rendered;
let expected_rules=null, actual_rules=json(actual);
try {expected_rules=json(expected);} catch(e) {}
result.static_boundaries={};
for(let k in ['forward','host','ipv6']) {
 let chain=k=='host'?'input_guard':'forward_guard';
 result.static_boundaries[k]=static_owned && result.static_configuration_matches && type(expected_rules)=='array' && sprintf('%J',filter(expected_rules,o=>o.chain==chain || o.name==chain))==sprintf('%J',filter(actual_rules,o=>o.chain==chain || o.name==chain));
}
result.protection={};
for (let k in ['forward','host','ipv6']) result.protection[k]=m.result[k]=='local' ? (result.static_boundaries[k]?'local-loaded':'local-missing-or-stale') : m.result[k];
let devices={};
try { for (let l in json(readfile(dir+'addresses.json',1048577))) if (index(l.flags || [],'UP')>=0) devices[l.ifname]=true; } catch(e) {}
result.coverage=c ? coverage(c,devices) : {valid:false,missing_devices:[],uncovered_exits:[],mode:'configuration-invalid'};
result.configured_protection=m.result;
if(!result.coverage.valid) for(let k in ['forward','host','ipv6']) if(result.protection[k]=='local-loaded') result.protection[k]='local-incomplete-coverage';
result.guard=result.protection.forward;result.host_guard=result.protection.host;result.ipv6_guard=result.protection.ipv6;
let leases=[], sets_ok=true;
try { dynamic_owned(fw); } catch(e) {sets_ok=false;result.dynamic_error=e.message;}
for (let o in fw) if (o.set?.name=='dfb_sources' && o.set.comment==owner) leases=lease_elements(o.set.elem || []);
result.actual_fw4_leases=leases;
let barrier_n=observed('bridge'), barrier_expected=readfile(ram+'bridge.expected'), barrier_ok=false;
try { barrier_ok=bridge_owned(barrier_n) && barrier_expected!=null && trim(barrier_expected)==trim(signature(barrier_n,true)); } catch(e) {result.barrier_error=e.message;}
result.dynamic_barrier_matches=barrier_ok;
let barrier_leases=[];
for(let o in barrier_n) if(o.set?.name=='dfb_sources' && o.set.comment==owner) barrier_leases=lease_elements(o.set.elem || []);
result.actual_barrier_leases=barrier_leases;
leases=filter(leases,a=>length(filter(barrier_leases,b=>sprintf('%J',a.value)==sprintf('%J',b.value))));
result.actual_leases=leases;
let dyn_expected=readfile(ram+'dynamic.expected');
result.dynamic_rules_match=barrier_ok && sets_ok && dyn_expected!=null && trim(dyn_expected)==trim(signature(fw));
result.cron={process_running:trim(readfile(dir+'cron.running') || '')=='1',service_enabled:trim(readfile(dir+'cron.enabled') || '')=='1',task_present:index(readfile('/etc/crontabs/root') || '', '* * * * * /usr/libexec/docker-fw4-bridge wake # docker-fw4-bridge')>=0};
let protect_ok=c!=null && !length(filter(['forward','host','ipv6'],k=>index(['local-loaded','external-unverified'],result.protection[k])<0));
result.degraded_reasons=[];
if(result.pending_configuration_changes) push(result.degraded_reasons,'pending-configuration-changes');
if (!c) push(result.degraded_reasons,'configuration-invalid');
if (!result.coverage.valid) push(result.degraded_reasons,'WAN-coverage-incomplete');
if (!protect_ok) push(result.degraded_reasons,'protection-incomplete');
if (!result.dynamic_rules_match) push(result.degraded_reasons,'dynamic-rules-missing-or-stale');
if (result.enabled && !(result.cron.process_running && result.cron.service_enabled && result.cron.task_present)) push(result.degraded_reasons,'minute-correction-unavailable');
if (result.last_failure.time>result.last_success) push(result.degraded_reasons,'latest-sync-failed');
result.kernel_authorization_present=result.dynamic_rules_match && length(leases)>0;
if((!result.enabled || result.stopped) && length(leases)) push(result.degraded_reasons,'leases-remain-after-withdrawal');
result.authorization_valid=result.enabled && result.current_configuration.enabled && !result.stopped && protect_ok && result.coverage.valid && result.dynamic_rules_match && length(leases)>0;
result.state=result.enabled===false?'disabled':result.stopped?'stopped':!length(leases) && protect_ok && result.coverage.valid && result.dynamic_rules_match && result.last_success_snapshot?.accepted?.[0] && !(result.last_failure.time>result.last_success)?'expired':length(result.degraded_reasons)?'degraded':!length(leases)?'idle':'active';
result.kernel_observation=length(observation_errors)?'unavailable':'available';
result.observation_errors=observation_errors;
if(length(observation_errors)) {
 result.authorization_valid=false; result.kernel_authorization_present=null; result.actual_leases=null;
 result.dynamic_rules_match=false;
 if(index(observation_errors,'guard')>=0) {result.static_table='unknown';for(let k in ['forward','host','ipv6']) if(m.result[k]=='local') result.protection[k]='local-unverified';}
 result.guard=result.protection.forward;result.host_guard=result.protection.host;result.ipv6_guard=result.protection.ipv6;
 push(result.degraded_reasons,'kernel-observation-unavailable');
 result.state=result.enabled===false?'disabled':result.stopped?'stopped':'degraded';
}
print(sprintf('%J\n',result));
exit(length(observation_errors)?1:0);
