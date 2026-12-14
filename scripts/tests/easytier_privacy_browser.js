// Run with playwright-cli run-code on an authenticated, isolated synthetic two-node LuCI lab.
// The VM must use the fixture addresses from the local acceptance setup, never production.
async (page) => {
 const base='http://192.168.5.1/cgi-bin/luci/admin/vpn/easytier/';
 const checks={}, pageErrors=[]; page.on('pageerror',e=>pageErrors.push(e.message));
 await page.goto(base+'status', {waitUntil:'networkidle'});
 await page.waitForTimeout(4000);
 checks.http = await page.evaluate(() => !window.isSecureContext && !navigator.clipboard);
 const initial=await page.evaluate(()=>ETPrivacy.enabled()); checks.defaultOff=!initial;
 const live=await page.evaluate(async()=>({status:await (await fetch('api_status')).json(),conn:await (await fetch('api_conninfo?parts=node,peer,route,stats,cmdline')).json()}));
 const fixtures={
 node:'| Virtual IP | 10.144.0.1/24 |\n| Hostname | 测试 home |\n| Peer ID | 123456789 |\n| Listener 1 | tcp://0.0.0.0:11010 |\n| Listener 2 | udp://0.0.0.0:11010 |\n| Listener 10 | wg://[2001:db8::10]:11011 |\n| Version | 2.7.0-r6 |',
 peer:'| ipv4 | hostname | cost | lat(ms) | loss | rx | tx | tunnel | NAT | version |\n| 10.144.0.1/24 | 测试 home | p2p | 1.2 | 0.0% | 1.2 MB | 18 KB | udp,tcp | PortRestrictedCone | 2.7.0 |',
 route:'| Hostname | Next Hop Hostname | Proxy CIDRs | Path Length |\n| 测试 peer | 测试 home | 192.168.9.0/24 | 2 |',
 connector:'URL: udp://host.example:11010/private?q=name#name',
 stun:'| STUN Server | NAT Type | Port |\n| stun.example | Symmetric | 3478 |',
 peer_center:'| Node ID | Hostname | Direct Peers |\n| 987654321 | 测试 peer | 123456789(测试 home[10.144.0.1/24]): 1ms |',
 vpn_portal:'Name: 测试 portal\nPublic Key: identifier-public-key\nPort: 11011',
 proxy:'| Source | Destination | State | Transport Type |\n| 192.168.9.0/24 | 10.144.0.1/24 | Established | tcp |',
 acl:'CacheHits: 12\nName: 测试 acl\nAction: Allow\nSource IPs: 192.168.9.0/24\nPorts: 80',
 mapped_listener:'| Listener | Port | Protocol |\n| udp://host.example:11010/private | 11010 | udp |',
 stats:'| metric_name | value | labels |\n| traffic_bytes_rx_by_instance | 3.63 KiB | network_name="测试 network with spaces",from_instance_id="123456789" |',
 cmdline:'Core Version: 2.7.0-r6\nRuntime RPC Portal: 127.0.0.1:15888\nCore Binary: /private/path\nStartup Mode: config'
 };
 const forbidden=['测试 home','测试 peer','测试 network','10.144.0.1','192.168.9','123456789','987654321','host.example','stun.example','identifier-public-key','/private/path','acc-home','acc-peer','easytier0','0.0.0.0','2001:db8::10'];
 const inspect=()=>page.evaluate(()=>[document.querySelector('#easytier_status').outerHTML,document.querySelector('#tun_interface_card').outerHTML,document.querySelector('.et-conninfo-container').outerHTML].join('\n'));
 const safe=s=>forbidden.every(v=>!s.includes(v));
 // Fulfill refreshes with known fixtures while retaining a real instance identity.
 await page.route('**/api_conninfo*',r=>r.fulfill({json:{instance_id:live.status.instance_id,...fixtures}}));
 await page.evaluate(({fixtures,id})=>updateConnInfo({instance_id:id,...fixtures}),{fixtures,id:live.status.instance_id});
 const normalDOM=await inspect(); checks.normalVisible=normalDOM.includes('测试 home')&&normalDOM.includes('测试 network with spaces');
 await page.locator('.et-tab[data-et-tab="peer"]').click(); await page.waitForTimeout(500);
 await page.locator('.et-conninfo-container').screenshot({path:'privacy-normal.png',animations:'disabled'});
 await page.locator('#easytier_status').screenshot({path:'privacy-status-normal.png',animations:'disabled'});
 await page.locator('#tun_interface_info').screenshot({path:'privacy-tun-normal.png',animations:'disabled'});
 await page.locator('#et_privacy_toggle').focus(); await page.keyboard.press('Space');
 checks.keyboardToggle=await page.evaluate(()=>ETPrivacy.enabled());
 checks.fullDOM=safe(await inspect());
 const contents={};
 for(const tab of ['node','peer','route','connector','stun','peercenter','vpnportal','proxy','acl','mappedlistener','stats','cmdline']) {
  await page.locator(`.et-tab[data-et-tab="${tab}"]`).click();
  contents[tab]=await page.locator('#tab_'+tab).innerText();
  checks[tab]=safe(contents[tab]) && contents[tab].length>0;
 }
 checks.diagnostics=contents.peer.includes('1.2') && contents.peer.includes('udp') && contents.stun.includes('3478') && contents.stats.includes('3.63 KiB') && contents.cmdline.includes('15888') && contents.cmdline.includes('2.7.0-r6');
 checks.relations=['node','peer','route'].every(k=>contents[k].includes('节点 A')||contents[k].includes('Node A'));
 checks.numberedListeners=[1,2,10].every(n=>contents.node.includes('Listener '+n)||contents.node.includes('监听器 '+n));
 checks.listenerEndpoints=/tcp:\/\/(?:Address|地址) [A-Z]+:11010/.test(contents.node)&&/udp:\/\/(?:Address|地址) [A-Z]+:11010/.test(contents.node)&&contents.node.includes('wg://')&&contents.node.includes(':11011');
 checks.realPeerDiagnostics=/p2p/i.test(contents.peer)&&['udp,tcp','PortRestrictedCone','1.2 MB','18 KB','0.0%','2.7.0'].every(v=>contents.peer.includes(v));
 checks.listenerAssociation=await page.evaluate(()=>ETPrivacy.field('Listener 1','tcp://0.0.0.0:11010').split('://')[1]===ETPrivacy.field('Listener 2','udp://0.0.0.0:11010').split('://')[1]);
 checks.closedProtocolList=await page.evaluate(()=>['udp,home','tcp,10.144.0.1','udp,','tcp/udp','<img>'].every(v=>ETPrivacy.field('tunnel',v)===ETPrivacy.hidden));
 checks.costForms=await page.evaluate(()=>['Local','p2p','relay(2)','12'].every(v=>ETPrivacy.field('cost',v)===v)&&ETPrivacy.field('cost','relay(home)')===ETPrivacy.hidden);
 await page.locator('.et-tab[data-et-tab="peer"]').click();
 await page.locator('button[onclick="copyPrivateSummary(this)"]').click();
 await page.evaluate(()=>{const t=document.createElement('textarea');t.id='peer_paste';document.body.appendChild(t);t.focus();});await page.keyboard.press('Control+V');
 const peerCopy=await page.locator('#peer_paste').inputValue();await page.locator('#peer_paste').evaluate(e=>e.remove());
 checks.peerCopy=safe(peerCopy)&&['p2p','udp,tcp','PortRestrictedCone','1.2 MB','18 KB'].every(v=>peerCopy.includes(v));

 await page.locator('.et-tab[data-et-tab="peer"]').click();
 await page.waitForTimeout(500);
 await page.locator('.et-conninfo-container').screenshot({path:'privacy-enabled.png',animations:'disabled'});
 await page.locator('#easytier_status').screenshot({path:'privacy-status-enabled.png',animations:'disabled'});
 await page.locator('#tun_interface_info').screenshot({path:'privacy-tun-enabled.png',animations:'disabled'});
 await page.setViewportSize({width:390,height:844});
 await page.locator('.et-conninfo-container').screenshot({path:'privacy-mobile.png',animations:'disabled'});
 checks.narrowToggle=await page.locator('#et_privacy_toggle').isVisible();
 await page.setViewportSize({width:1280,height:900});
 await page.locator('.et-tab[data-et-tab="cmdline"]').click();
 // OS clipboard roundtrip on HTTP, both existing copy and one-shot anonymized copy.
 await page.locator('#tab_cmdline .et-copy-btn').click();
 const pasted=await page.evaluate(()=>{const t=document.createElement('textarea');t.id='paste_test';document.body.appendChild(t);t.focus();return true;});
 await page.keyboard.press('Control+V');
 const clip=await page.locator('#paste_test').inputValue();
 checks.clipboard=safe(clip)&&clip.includes('15888'); await page.locator('#paste_test').evaluate(e=>e.remove());
 // Explicit failure must expose only a safe manual copy payload.
 await page.evaluate(()=>{window.savedExec=document.execCommand;document.execCommand=()=>false;});
 await page.locator('#tab_cmdline .et-copy-btn').click();
 const manual=await page.locator('#et_copy_fallback').inputValue();
 checks.copyFailure=safe(manual)&&manual.includes('15888')&&await page.locator('#et_copy_fallback').isVisible();
 await page.evaluate(()=>document.execCommand=window.savedExec);
 await page.locator('#et_privacy_toggle').uncheck();
 checks.restore=(await inspect()).includes('测试 home');
 await page.locator('.et-tab[data-et-tab="stats"]').click();
 await page.locator('button[onclick="copyPrivateSummary(this)"]').click();
 await page.evaluate(()=>{const t=document.createElement('textarea');t.id='paste_test';document.body.appendChild(t);t.focus();}); await page.keyboard.press('Control+V');
 const oneShot=await page.locator('#paste_test').inputValue(); await page.locator('#paste_test').evaluate(e=>e.remove());
 checks.oneShot=safe(oneShot)&&oneShot.includes('3.63 KiB')&&!(await page.evaluate(()=>ETPrivacy.enabled()));
 // Observe all updates after enabling, including delayed responses and hidden panels.
 await page.locator('#et_privacy_toggle').check();
 await page.evaluate((forbidden)=>{
  window.privacyLeaks=[];window.observer=new MutationObserver(()=>{
   const root=document.querySelector('.et-conninfo-container').outerHTML+document.querySelector('#tun_interface_card').outerHTML;
   if(forbidden.some(v=>root.includes(v))) window.privacyLeaks.push(root);
  }); window.observer.observe(document.body,{subtree:true,childList:true,attributes:true,characterData:true});
 },forbidden);
 await page.unroute('**/api_conninfo*');
 await page.route('**/api_conninfo*',async r=>{await new Promise(f=>setTimeout(f,700));await r.fulfill({json:{instance_id:live.status.instance_id,...fixtures}});});
 await page.locator('#et_conninfo_refresh').click(); await page.waitForTimeout(1500);
 checks.delayed=await page.evaluate(()=>window.privacyLeaks.length===0);
 await page.evaluate(()=>{window.observer.disconnect();});
 await page.reload({waitUntil:'networkidle'}); await page.waitForTimeout(4000);
 checks.reload=await page.evaluate(()=>ETPrivacy.enabled()); checks.reloadDOM=safe(await inspect());
 // Two independent contexts keep independent preferences.
 const other=await page.context().browser().newContext({storageState:await page.context().storageState()});
 const p2=await other.newPage();await p2.goto(base+'status',{waitUntil:'networkidle'});
 checks.contextIsolation=!(await p2.evaluate(()=>ETPrivacy.enabled()));await other.close();
 const denied=await page.context().browser().newContext({storageState:await page.context().storageState()});
 await denied.addInitScript(()=>{Object.defineProperty(window,'sessionStorage',{get(){throw Error('blocked')}})});
 const p3=await denied.newPage();await p3.goto(base+'status',{waitUntil:'networkidle'});await p3.locator('#et_privacy_toggle').check();
 checks.storageDenied=await p3.evaluate(()=>ETPrivacy.enabled()&&!ETPrivacy.storageOK());await denied.close();
 checks.noPageErrors=pageErrors.length===0;
 checks.instanceReset=await page.evaluate(()=>{
  updateConnInfo({instance_id:'synthetic-old',node:'| Hostname | old-node |'});
  updateConnInfo({instance_id:'synthetic-new',node:'| Hostname | new-node |'});
  updateConnInfo({instance_id:'synthetic-new',peer:'| Hostname |\n| new-peer |'});
  updateConnInfo({instance_id:'synthetic-old',node:'| Hostname | retired-node |'});
  updateConnInfo({instance_id:'synthetic-new',node:'| Hostname | new-node |'});
  updateConnInfo({instance_id:'synthetic-old',node:'| Hostname | retired-node |'});
  return !document.querySelector('#tab_node').innerText.includes('retired-node') && !document.querySelector('#tab_stats').innerText;
 });
 await page.unroute('**/api_conninfo*');
 await page.evaluate(()=>ETPrivacy.set(false));
 return JSON.stringify({checks,contents,clip,oneShot,liveNetworkVisible:JSON.stringify(live.conn).includes('network_name')});
}
