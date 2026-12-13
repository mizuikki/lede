// Native libuci merge commit through a private, unique package alias. A savedir
// alone still reads /tmp/.uci/<package> in this libuci and is not isolation.
import { cursor } from 'uci';
import { readfile, writefile } from 'fs';
import { fail } from './policy.uc';
let action=ARGV[0], dir=ARGV[1], alias=ARGV[2], mode=ARGV[3], check=mode=='check';
let package=action=='disable'?'docker-fw4-bridge':'firewall';
let shared=cursor(), changed=false, plan={};
function pending() {
 let changes=shared.changes(package);
 if(changes==null || length(changes[package] || [])) fail('pending UCI '+package+' changes; save or revert them explicitly before persistence');
}
let u;
if(mode!='commit') {
 u=cursor(dir,dir+'/delta','');
 if(!u || !u.load(alias)) fail('persistent UCI configuration unavailable');
}
function contents(s) {
 if(!s) return null;
 let r={}; for(let k in keys(s)) if(substr(k,0,1)!='.') r[k]=s[k];
 r.section_type=s['.type']; return r;
}
function same(a,b) {
 a=contents(a); b=contents(b);
 if(!a || !b) return a==b;
 if(length(keys(a))!=length(keys(b))) return false;
 for(let k in keys(a)) if(sprintf('%J',a[k])!=sprintf('%J',b[k])) return false;
 return true;
}
function owned(s,entry) {
 if(!s || s['.type']!='include') return false;
 let want=entry=='wake'?{type:'script',path:'/usr/share/docker-fw4-bridge/firewall.include',fw4_compatible:'1'}:{type:'nftables',path:'/var/run/docker-fw4-bridge/'+entry+'.nft',position:entry=='definitions'?'table-prepend':entry=='guard'?'ruleset-append':entry=='allow'?'chain-append':'chain-prepend'};
 if(index(['forward','input','allow'],entry)>=0) want.chain=entry=='allow'?'forward':entry;
 // UCI .type and the option named type are distinct.
 for(let k in keys(want)) if(s[k]!=want[k]) return false;
 for(let k in keys(s)) if(substr(k,0,1)!='.' && want[k]==null) return false;
 return true;
}
if(mode=='commit') {
 // Validate the affected owned objects again; native merge commit retains other
 // components' disk changes. No shared delta is imported or cleared.
 let original=json(readfile(dir+'/plan',1048576)), disk=cursor();
 if(!original || !disk.load('/etc/config/'+package)) fail('UCI write plan unavailable');
 for(let name in keys(original)) {
  let current=disk.get_all(package,name), old=original[name];
  if(action=='disable' ? current?.['.type']!=old?.['.type'] || current?.enabled!=old?.enabled : !same(current,old)) fail('owned UCI object changed during persistence: '+name);
 }
 pending();
 // The alias and native temporary commit file must share the target filesystem.
 let commit=cursor(ARGV[4],dir+'/delta','');
 if(!commit || !commit.load(alias) || !commit.commit(alias)) fail('isolated UCI commit failed; previous kernel protection retained');
 exit(0);
}
if(action=='disable') {
 if(u.get(alias,'main')!='globals') fail('main UCI section is not owned');
 if(u.get(alias,'main','enabled')!='0') { plan.main=u.get_all(alias,'main'); if(!u.set(alias,'main','enabled','0')) fail('UCI disable failed'); changed=true; }
} else if(action=='ensure' || action=='remove') {
 for(let entry in ['definitions','forward','input','allow','guard','wake']) {
  let name='dfb_'+entry, disk=u.get_all(alias,name), current=shared.get_all(package,name);
  if(!same(disk,current)) fail('pending changes overlap package include: '+name+'; save or revert them explicitly');
  if(entry=='wake' && action=='ensure') {
   if(disk && !owned(disk,entry)) fail('include section belongs to another component: '+name);
   if(!disk) {
    plan[name]=null;
    if(!u.set(alias,name,'include') || !u.set(alias,name,'type','script') || !u.set(alias,name,'path','/usr/share/docker-fw4-bridge/firewall.include') || !u.set(alias,name,'fw4_compatible','1')) fail('UCI include creation failed');
    changed=true;
   }
  } else if(disk) {
   if(owned(disk,entry)) { plan[name]=disk; if(!u.delete(alias,name)) fail('UCI include removal failed'); changed=true; }
   else if(action=='ensure' && entry!='wake') fail('legacy include section belongs to another component: '+name);
  }
 }
} else fail('unknown settings operation');
if(changed) {
 pending();
 if(!check) {
  if(!writefile(dir+'/plan',sprintf('%J',plan)) || !u.save(alias)) fail('isolated UCI staging failed');
  exit(10);
 }
}
