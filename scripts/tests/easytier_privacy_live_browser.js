// Run against an authenticated isolated dual-node 2.7.0 lab (fixture-home / fixture-peer).
// Collects all live sections; unpopulated sections still require the synthetic regression cases.
async page=>{
 await page.setViewportSize({width:1600,height:1600});
 const checks={}, errors=[];page.on('pageerror',e=>errors.push(e.message));
 await page.goto('http://192.168.5.1/cgi-bin/luci/admin/vpn/easytier/status',{waitUntil:'networkidle'});await page.waitForTimeout(4000);await page.locator('#et_privacy_toggle').uncheck();
 const locale=(await page.evaluate(()=>ETPrivacy.hidden)).includes('隐私')?'zh_cn':'en';
 const conn={},fields=['node','peer','route','connector','stun','peer_center','vpn_portal','proxy','acl','mapped_listener','stats','cmdline'];
 for(const part of fields){const r=await page.evaluate(async p=>(await fetch('api_conninfo?nocache=1&parts='+p)).json(),part);conn[part]=r[part];}
 const status=await page.evaluate(async()=>(await fetch('api_status')).json());
 await page.evaluate(data=>updateConnInfo(data),{instance_id:status.instance_id,...conn});
 checks.liveDualNode=conn.peer.includes('fixture-peer')&&conn.peer.includes('p2p')&&/udp,tcp|tcp,udp/.test(conn.peer);
 const aliases=()=>page.evaluate(()=>({tcp:ETPrivacy.field('Listener 1','tcp://0.0.0.0:11010'),udp:ETPrivacy.field('Listener 2','udp://0.0.0.0:11010'),node:ETPrivacy.field('hostname','fixture-home')}));
 const tabs={node:'node',peer:'peer',route:'route',connector:'connector',stun:'stun',peer_center:'peercenter',vpn_portal:'vpnportal',proxy:'proxy',acl:'acl',mapped_listener:'mappedlistener',stats:'stats',cmdline:'cmdline'};
 const contents={},normal={};
 for(const [part,id] of Object.entries(tabs)){
  await page.locator(`.et-tab[data-et-tab="${id}"]`).click();normal[part]=await page.locator('#tab_'+id).innerText();
  if(['node','peer'].includes(part))await page.locator('.et-conninfo-container').screenshot({path:locale+'-'+part+'-normal.png',animations:'disabled'});
  if(part==='node'){await page.locator('#tab_node').evaluate(e=>e.scrollIntoView({block:'center',inline:'nearest'}));await page.waitForTimeout(400);await page.locator('#tab_node').screenshot({path:locale+'-node-normal-table.png',animations:'disabled'});}
 }
 checks.normalNetwork=normal.stats.includes('fixture network 中文');
 checks.normalIdentities=normal.node.includes('fixture-home')&&normal.peer.includes('fixture-peer')&&normal.node.includes('tcp://0.0.0.0:11010');
 await page.locator('#et_privacy_toggle').check();const before=await aliases();
 for(const [part,id] of Object.entries(tabs)){
  await page.locator(`.et-tab[data-et-tab="${id}"]`).click();contents[part]=await page.locator('#tab_'+id).innerText();
  if(['node','peer','route','connector','stats'].includes(part)){
   await page.setViewportSize({width:part==='route'?2200:1600,height:1600});await page.waitForTimeout(400);
   await page.locator('.et-conninfo-container').screenshot({path:locale+'-'+part+'-private.png',animations:'disabled'});
   if(part==='node'){await page.locator('#tab_node').evaluate(e=>e.scrollIntoView({block:'center',inline:'nearest'}));await page.waitForTimeout(400);await page.locator('#tab_node').screenshot({path:locale+'-node-private-table.png',animations:'disabled'});}
  }
 }
 const converted=await page.evaluate(conn=>Object.fromEntries(Object.entries(conn).map(([k,v])=>[k,ETPrivacy.text(v,k,true)])),conn);
 const sensitive=['fixture-home','fixture-peer','fixture network','10.144.0','192.168.5.1','198.51.100','0.0.0.0','easytier0'];
 for(const row of conn.node.split('\n')){const cells=row.split('|').map(v=>v.trim());if(/^(Peer ID|Interface IPv6)$/.test(cells[1])&&cells[2])sensitive.push(cells[2]);}
 for(const id of (conn.stats.match(/[0-9a-f]{8}-[0-9a-f-]{27,}/g)||[]))sensitive.push(id);
 checks.privateDOM=await page.evaluate(sensitive=>!sensitive.some(v=>[document.querySelector('.et-conninfo-container').outerHTML,document.querySelector('#tun_interface_card').outerHTML].join('').includes(v)),sensitive);
 checks.listeners=['Listener 1','Listener 2'].every(v=>converted.node.includes(v))&&converted.node.includes(before.tcp)&&converted.node.includes(before.udp)&&before.tcp.split('://')[1]===before.udp.split('://')[1];
 checks.chineseLabels=locale==='en'?contents.node.includes('Listener 1'):contents.node.includes('监听器 1')&&contents.node.includes('监听器 2');
 checks.peerDiagnostics=['Local','p2p','0.0%','Unknown','2.7.0-8b7f1f01'].every(v=>converted.peer.includes(v))&&/udp,tcp|tcp,udp/.test(converted.peer)&&/[0-9.]+ [kMGT]?B/.test(converted.peer);
 checks.routeDiagnostics=converted.route.includes('DIRECT')&&converted.route.includes('Local')&&converted.route.includes('| 1 |');
 checks.connector=converted.connector.includes('Connected')&&converted.connector.includes('tcp://')&&converted.connector.includes('udp://')&&converted.connector.includes(':11010');
 checks.stats=converted.stats.includes('src_peer_id=')&&converted.stats.includes('method_name=')&&converted.stats.includes('status=success')&&converted.stats.includes('traffic_control_');
 checks.cmdline=converted.cmdline.includes('Startup Mode: config')&&converted.cmdline.includes('Console Log Level: error')&&converted.cmdline.includes('2.7.0-8b7f1f01');
 await page.locator('.et-tab[data-et-tab="peer"]').click();
 await page.locator('button[onclick="copyPrivateSummary(this)"]').evaluate(button=>button.addEventListener('click',()=>{window.expectedPeerCopy=ETPrivacy.text(connSnapshot.peer,'peer',true);},{capture:true,once:true}));
 await page.locator('button[onclick="copyPrivateSummary(this)"]').click();
 await page.evaluate(()=>{const t=document.createElement('textarea');t.id='real_paste';document.body.appendChild(t);t.focus();});await page.keyboard.press('Control+V');const copy=await page.locator('#real_paste').inputValue();await page.locator('#real_paste').evaluate(e=>e.remove());
 const expectedPeerCopy=await page.evaluate(()=>window.expectedPeerCopy);
 checks.copyMatches=copy.includes(expectedPeerCopy)&&expectedPeerCopy.includes('p2p')&&sensitive.every(v=>!copy.includes(v));
 await page.locator('#et_conninfo_refresh').click();await page.waitForTimeout(2000);
 const fresh=await page.evaluate(async()=>(await fetch('api_conninfo?parts=node,peer,route&nocache=1')).json());await page.evaluate(data=>updateConnInfo(data),fresh);
 checks.refresh=JSON.stringify(before)===JSON.stringify(await aliases())&&(await page.locator('#tab_peer').innerText()).match(/p2p/i)!==null;
 await page.setViewportSize({width:390,height:844});await page.locator('.et-conninfo-container').screenshot({path:locale+'-mobile.png',animations:'disabled'});
 checks.narrow=await page.locator('#et_privacy_toggle').isVisible();
 // The installed Design theme moves horizontal scrolling onto the table.
 // Verify the actual overflow owner, rather than assuming the outer wrapper.
 const scrollDetails=await page.evaluate(()=>{
  const candidates=[...document.querySelectorAll('#tab_peer .et-table-container, #tab_peer table')];
  const e=candidates.find(e=>/auto|scroll/.test(getComputedStyle(e).overflowX)&&e.scrollWidth>e.clientWidth);
  if(!e)return {missing:true};
  e.scrollLeft=e.scrollWidth;
  return {target:e.className,width:e.clientWidth,total:e.scrollWidth,left:e.scrollLeft};
 });
 await page.waitForTimeout(300);
 checks.scroll=await page.evaluate(()=>[...document.querySelectorAll('#tab_peer .et-table-container, #tab_peer table')].some(e=>/auto|scroll/.test(getComputedStyle(e).overflowX)&&e.scrollWidth>e.clientWidth&&e.scrollLeft>0));
 await page.setViewportSize({width:1600,height:1000});
 for(let i=0;i<3;i++){await page.locator('#et_privacy_toggle').uncheck();await page.locator('#et_privacy_toggle').check();}
 checks.repeat=JSON.stringify(before)===JSON.stringify(await aliases());
 // Supplement unavailable live services and the production-like NAT table with
 // version-matched synthetic data, rendered by the real LuCI page.
 const simulated={
  peer:'| ipv4 | hostname | cost | lat(ms) | loss | rx | tx | tunnel | NAT | version |\n| 10.144.0.1 | fixture-home | p2p | 9.46 | 0.0% | 1.2 MB | 18 KB | udp,tcp | PortRestrictedCone | 2.7.0 |\n| 10.144.0.2 | fixture-peer | relay(2) | 20.00 | 0.1% | 3.4 MB | 25 KB | tcp,udp | NoPAT | 2.7.0 |',
  proxy:'| src | dst | start_time | state | transport_type |\n| 198.51.100.1:10809 | 10.144.0.1:80 | 2026-12-14 12:34:56 | SynReceived | Kcp |',
  stun:'stun info: StunInfo {\n udp_nat_type: PortRestricted,\n tcp_nat_type: NoPAT,\n public_ip: "198.51.100.1",\n min_port: 3478,\n max_port: 65535,\n}',
  mapped_listener:'response: [\n MappedListener {\n url: Some(\n Url {\n url: "udp://fixture.example:11010",\n },\n ),\n },\n]',
  acl:'Name: fixture-rule\nAction: Allow\nDirection: inbound\nProtocol: 1\nPorts: 80\nMatched: 12\nSource IPs: 198.51.100.1/32'
 };
 await page.route('**/api_conninfo*',r=>r.fulfill({json:{instance_id:status.instance_id,...simulated}}));
 await page.evaluate(data=>updateConnInfo(data),{instance_id:status.instance_id,...simulated});
 const simulationContents={};
 for(const [part,raw] of Object.entries(simulated)){
  const id=tabs[part];await page.locator(`.et-tab[data-et-tab="${id}"]`).click();await page.waitForTimeout(400);
  await page.locator('.et-conninfo-container').screenshot({path:locale+'-'+part+'-simulated-private.png',animations:'disabled'});
  simulationContents[part]=await page.evaluate(({raw,id})=>ETPrivacy.text(raw,id,true),{raw,id});
 }
 checks.simulatedPeer=['p2p','relay(2)','udp,tcp','tcp,udp','PortRestrictedCone','NoPAT','9.46','0.0%','1.2 MB','18 KB'].every(v=>simulationContents.peer.includes(v));
 checks.simulatedProxy=[':10809',':80','SynReceived','Kcp','2026-12-14 12:34:56'].every(v=>simulationContents.proxy.includes(v));
 checks.simulatedStun=['PortRestricted','NoPAT','3478','65535'].every(v=>simulationContents.stun.includes(v));
 checks.simulatedMapped=simulationContents.mapped_listener.includes('udp://')&&simulationContents.mapped_listener.includes(':11010');
 checks.simulatedACL=['Allow','inbound','Protocol: 1','Ports: 80','Matched: 12','/32'].every(v=>simulationContents.acl.includes(v));
 checks.simulatedSafe=['fixture-home','fixture-peer','fixture-rule','fixture.example','198.51.100.1','10.144.0'].every(v=>!JSON.stringify(simulationContents).includes(v));
 await page.locator('.et-tab[data-et-tab="peer"]').click();await page.locator('#et_privacy_toggle').uncheck();
 await page.locator('.et-conninfo-container').screenshot({path:locale+'-peer-simulated-normal.png',animations:'disabled'});
 await page.unroute('**/api_conninfo*');await page.evaluate(data=>updateConnInfo(data),{instance_id:status.instance_id,...conn});
 await page.locator('#et_privacy_toggle').uncheck();checks.restore=(await page.locator('#tab_node').innerText()).includes('fixture-home');
 checks.noErrors=errors.length===0;
 return JSON.stringify({checks,conn,normal,contents,converted,copy,expectedPeerCopy,simulationContents,scrollDetails});
}
