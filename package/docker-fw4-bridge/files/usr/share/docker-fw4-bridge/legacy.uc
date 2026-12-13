// Only the explicit installation/migrate entry accepts a complete known legacy policy.
// Normal observation, sync, reload and cleanup always require ownership comments.
import { readfile, writefile } from 'fs';
import { configuration } from './config.uc';
import { array, modes, fail } from './policy.uc';
const owner='docker-fw4-bridge', ram='/var/run/docker-fw4-bridge/';
function canonical(v) {
 if(type(v)=='array') return map(v,canonical);
 if(type(v)!='object') return v;
 let r={}; for(let k in sort(keys(v))) {
  let statistics=k=='counter' && type(v[k])=='object' && length(keys(v[k]))==2 && index(['int','double'],type(v[k].packets))>=0 && index(['int','double'],type(v[k].bytes))>=0;
  r[k]=statistics?null:canonical(v[k]);
 } return r;
}
function equal(a,b) { return sprintf('%J',canonical(a))==sprintf('%J',canonical(b)); }
function meta(k,v) { return {match:{op:'==',left:{meta:{key:k}},right:v}}; }
function payload(k,f,v) { return {match:{op:'==',left:{payload:{protocol:k,field:f}},right:v}}; }
function prefix(s) { let a=split(s,'/'); return int(a[1])==(index(a[0],':')>=0?128:32)?a[0]:{prefix:{addr:a[0],len:int(a[1])}}; }
function reply() { return [{match:{op:'in',left:{ct:{key:'state'}},right:['established','related']}},{match:{op:'==',left:{ct:{key:'direction'}},right:'reply'}},{accept:null}]; }
function expected(c) {
 let m=modes(c), r={forward_guard:[],input_guard:[]};
 for(let family in ['ipv4','ipv6']) if(m.local[family=='ipv4'?'forward':'ipv6']) for(let d in array(c.site.source_device)) {
  push(r.forward_guard,[meta('nfproto',family),meta('iifname',d),...reply()]);
  for(let t in c.raw_targets) for(let s in array(t[family=='ipv4'?'subnet':'subnet6'])) push(r.forward_guard,[meta('iifname',d),meta('oifname',t.device),payload(family=='ipv4'?'ip':'ip6','daddr',prefix(s)),{accept:null}]);
  push(r.forward_guard,[meta('nfproto',family),meta('iifname',d),{counter:null},{drop:null}]);
 }
 if(m.local.host) for(let d in array(c.site.source_device)) {
  push(r.input_guard,[meta('iifname',d),...reply()]);
  push(r.input_guard,[meta('iifname',d),payload('icmpv6','type',{set:['destination-unreachable','packet-too-big','time-exceeded','parameter-problem','nd-router-advert','nd-neighbor-solicit','nd-neighbor-advert']}),{accept:null}]);
  for(let proto in ['tcp','udp']) for(let port in array(c.site['host_'+proto+'_port'])) push(r.input_guard,[meta('iifname',d),payload(proto,'dport',int(port)),{accept:null}]);
  push(r.input_guard,[meta('iifname',d),{counter:null},{drop:null}]);
 }
 return r;
}
let c=configuration().c, s=readfile(ARGV[0],1048577), text=readfile(ram+'guard.json',8388609), n;
if(s==null || !length(s) || length(s)>1048576 || text==null || length(text)>8388608) fail('guard migration observation unavailable');
try { n=json(text).nftables; } catch(e) { fail('invalid guard migration JSON'); }
if(type(n)!='array') fail('incomplete guard migration observation');
let tables=filter(n,o=>o.table), e=expected(c);
if(length(tables) && (length(tables)!=1 || tables[0].table.family!='inet' || tables[0].table.name!='docker_site_guard' || tables[0].table.comment!=owner)) fail('static table belongs to another component');
if(!length(tables)) s=replace(s,'add table inet docker_site_guard','create table inet docker_site_guard');
for(let name in ['forward_guard','input_guard']) {
 let found=filter(n,o=>o.chain?.name==name), rules=filter(n,o=>o.rule?.chain==name);
 if(!length(found)) {
  if(length(rules)) fail('rules without a static chain');
  s=replace(s,'add chain inet docker_site_guard '+name,'create chain inet docker_site_guard '+name); continue;
 }
 let chain=found[0].chain;
 if(length(found)!=1 || chain.type!='filter' || chain.hook!=(name=='forward_guard'?'forward':'input') || chain.prio!=-5 || chain.policy!='accept') fail('unexpected legacy chain structure: '+name);
 if(chain.comment==owner) {
  for(let o in rules) if(o.rule.comment!=owner) fail('static chain contains a foreign rule');
  continue;
 }
 if(chain.comment!=null || !equal(map(rules,o=>o.rule.expr),e[name])) fail('legacy rules do not match current site policy; preserve protection, resolve conflict or restore matching configuration before explicit migrate: '+name);
 for(let o in rules) if(o.rule.comment!=null && o.rule.comment!=owner) fail('legacy chain contains a foreign rule');
 // Both verified chains are replaced in the same nft transaction. No table flush.
 let declaration='add chain inet docker_site_guard '+name;
 s=replace(s,declaration,'flush chain inet docker_site_guard '+name+'\ndelete chain inet docker_site_guard '+name+'\ncreate chain inet docker_site_guard '+name);
}
writefile(ram+'guard.nft.apply',s);
