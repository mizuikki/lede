#!/usr/bin/env python3
"""Fresh-image EasyTier manager acceptance in isolated OpenWrt guests."""

from __future__ import annotations

import json
import os
from pathlib import Path
import re
import secrets
import shlex
import signal
import time

REPO = Path(__file__).resolve().parents[4]
import common  # noqa: E402

WORK = Path(os.environ["EASYTIER_ACCEPT_WORK"]).resolve()
common.WORK = WORK
common.CANDIDATE_IMG_GZ = REPO / "bin/targets/x86/64/openwrt-x86-64-generic-ext4-combined-efi.img.gz"

from common import (  # noqa: E402
    AdminBrowser,
    GuestVM,
    build_toml,
    configure_vm_network,
    copy_ovmf_vars,
    create_overlay_disk,
    prepare_raw_image,
    start_peer_bg,
)


checks: list[dict] = []


def record(name: str, passed: bool, detail=None):
    row = {"name": name, "result": "PASS" if passed else "FAIL"}
    if detail is not None:
        row["detail"] = detail
    checks.append(row)
    print(f"[{row['result']}] {name}", flush=True)
    if not passed:
        raise RuntimeError("acceptance failed: " + name)


def guest(vm: GuestVM, command: str, timeout: int = 90) -> str:
    result = vm.cmd(command, timeout=timeout)
    if result["rc"] != 0:
        raise RuntimeError(f"guest command failed ({result['rc']}): {result['output'][:500]}")
    return result["output"]


def json_result(raw: str):
    match = re.search(r"### Result\s*\n\"(\{.*\})\"", raw, re.S)
    if match:
        return json.loads(json.loads('"' + match.group(1) + '"'))
    match = re.search(r"(\{[\s\S]*\})", raw)
    if match:
        return json.loads(match.group(1))
    raise ValueError("browser script did not return JSON: " + raw[:2000])


def marked_json(raw: str, start: str, end: str):
    payload = raw.split(start, 1)[1].split(end, 1)[0].strip()
    return json.loads(payload)


def make_peer_config(name, ip, secret, device, listen_port, router_port):
    return "\n".join([
        f'instance_name = "{name}"',
        f'hostname = "{name}"',
        f'ipv4 = "{ip}/24"',
        "dhcp = false",
        "stun_servers = []",
        "stun_servers_v6 = []",
        f'listeners = ["tcp://0.0.0.0:{listen_port}", "udp://0.0.0.0:{listen_port}"]',
        "",
        "[network_identity]",
        f'network_name = "accept-{name[-1]}"',
        f'network_secret = "{secret}"',
        "",
        "[[peer]]",
        f'uri = "tcp://198.51.100.10:{router_port}"',
        "",
        "[[peer]]",
        f'uri = "udp://198.51.100.10:{router_port}"',
        "",
        "[flags]",
        "private_mode = true",
        "enable_ipv6 = false",
        "enable_encryption = true",
        f'dev_name = "{device}"',
        "accept_dns = false",
        "disable_upnp = true",
        "",
    ])


def browser_login(browser: AdminBrowser, password: str):
    raw = browser.code(f"""
async page => {{
  const errors = [];
  page.on('pageerror', error => errors.push(error.message));
  await page.goto('http://192.168.5.1/cgi-bin/luci/', {{waitUntil:'networkidle'}});
  if (await page.locator('input[name="luci_password"]').count()) {{
    await page.locator('input[name="luci_username"]').fill('root');
    await page.locator('input[name="luci_password"]').fill({json.dumps(password)});
    await page.locator('input[type="submit"],button[type="submit"]').first().click();
    await page.waitForLoadState('networkidle');
  }}
  await page.goto('http://192.168.5.1/cgi-bin/luci/admin/vpn/easytier-manager', {{waitUntil:'networkidle'}});
  await page.locator('#etm-status').waitFor({{timeout:20000}});
  return JSON.stringify({{url:page.url(),heading:await page.locator('h2').first().innerText(),errors}});
}}
""", "manager-login.js", timeout=60)
    return json_result(raw)


def browser_create(browser: AdminBrowser, values: dict):
    script = f"""
async page => {{
  await page.locator('#etm-create-id').fill({json.dumps(values['id'])});
  await page.locator('#etm-create-label').fill({json.dumps(values['label'])});
  await page.locator('#etm-create-name').fill({json.dumps(values['name'])});
  await page.locator('#etm-create-secret').fill({json.dumps(values['secret'])});
  await page.locator('#etm-create-address').fill({json.dumps(values['address'])});
  await page.locator('#etm-create-device').fill({json.dumps(values['device'])});
  await page.locator('#etm-create-port').fill({json.dumps(str(values['rpc_port']))});
  await page.locator('#etm-create-listen-port').fill({json.dumps(str(values['listen_port']))});
  await page.locator('#etm-create-peer').fill({json.dumps(values.get('peer',''))});
  await page.locator('#etm-status').evaluate(el => {{ el.textContent = 'creating-network'; el.classList.remove('alert-message-error'); }});
  await page.locator('#etm-create').click();
  await page.waitForFunction(() => {{
    const status = document.querySelector('#etm-status');
    return status?.classList.contains('alert-message-error') ||
      ['The network was saved as a disabled draft. Core was not started.', '网络已保存为未启用草稿。Core 未启动。'].includes(status?.innerText);
  }}, null, {{timeout:30000}});
  const status = await page.locator('#etm-status').innerText();
  const picker = {{selected:await page.locator('#etm-picker').inputValue(), options:await page.locator('#etm-picker option').evaluateAll(nodes => nodes.map(node => ({{value:node.value,text:node.textContent}})))}};
  const form = {{ id:await page.locator('#etm-create-id').inputValue(), label:await page.locator('#etm-create-label').inputValue(),
    name:await page.locator('#etm-create-name').inputValue(), address:await page.locator('#etm-create-address').inputValue(),
    device:await page.locator('#etm-create-device').inputValue(), rpcPort:await page.locator('#etm-create-port').inputValue(),
    listenerPort:await page.locator('#etm-create-listen-port').inputValue(), peerLength:(await page.locator('#etm-create-peer').inputValue()).length }};
  return JSON.stringify({{status, picker, form, failed:await page.locator('#etm-status').evaluate(el => el.classList.contains('alert-message-error')), sourceVisible:await page.locator('#etm-source').isVisible()}});
}}
"""
    return json_result(browser.code(script, f"create-{values['id']}.js", timeout=45))


def browser_disable_stun(browser: AdminBrowser, id: str):
    raw = browser.code(f"""async page => {{
  await page.locator('#etm-picker').selectOption({json.dumps(id)});
  await page.locator('#etm-status').evaluate(el => {{ el.textContent = 'loading-source'; }});
  await page.locator('#etm-load-source').click();
  await page.waitForFunction(() => document.querySelector('#etm-status')?.innerText !== 'loading-source' &&
    (document.querySelector('#etm-source')?.value || '').includes('network_identity'), null, {{timeout:30000}});
  const editor = page.locator('#etm-source');
  const source = await editor.inputValue();
  if (!source.includes('stun_servers = []')) {{
    await editor.fill('stun_servers = []\\nstun_servers_v6 = []\\n' + source);
    await page.locator('#etm-status').evaluate(el => {{ el.textContent = 'pending'; }});
    await page.locator('#etm-save').click();
    await page.waitForFunction(() => {{
      const status = document.querySelector('#etm-status');
      return status?.classList.contains('alert-message-error') || ['Draft saved.', '草稿已保存。'].includes(status?.innerText);
    }}, null, {{timeout:15000}});
  }}
  return JSON.stringify({{status:await page.locator('#etm-status').innerText()}});
}}""", "disable-stun.js", timeout=60)
    return json_result(raw)


def browser_apply(browser: AdminBrowser, enabled: bool = True):
    raw = browser.code(f"""
async page => {{
  const start = page.locator('#etm-start-after-apply');
  if ({'true' if enabled else 'false'}) await start.check(); else await start.uncheck();
  await page.locator('#etm-status').evaluate(el => {{ el.textContent = 'pending'; }});
  await page.locator('#etm-apply').click();
  let completed = false;
  try {{
    await page.waitForFunction(() => {{
      const status = document.querySelector('#etm-status');
      return status?.classList.contains('alert-message-error') || ['Configuration applied.', '配置已应用。'].includes(status?.innerText);
    }}, null, {{timeout:60000}});
    completed = true;
  }} catch (e) {{}}
  return JSON.stringify({{status:await page.locator('#etm-status').innerText(), failed:await page.locator('#etm-status').evaluate(el => el.classList.contains('alert-message-error')), completed, source: (await page.locator('#etm-source').inputValue()).slice(0,80)}});
}}
""", "apply.js", timeout=80)
    return json_result(raw)


def browser_async_regressions(browser: AdminBrowser):
    script = """async page => {
  async function delayRpc(method, id) {
    let release;
    let entered;
    let held = false;
    let count = 0;
    const seen = [];
    const gate = new Promise(resolve => { release = resolve; });
    const requestSeen = new Promise(resolve => { entered = resolve; });
    const matcher = '**/*';
    await page.route(matcher, async route => {
      const request = route.request();
      const body = route.request().postData() || '';
      seen.push({url:request.url(),method:request.method(),methodFound:body.includes(method),idFound:body.includes(id),bodyLength:body.length});
      if (!held && body.includes(method) && body.includes(id)) {
        count++;
        held = true;
        entered(body);
        await gate;
      }
      await route.continue();
    });
    return { requestSeen, release, seen, get count() { return count; }, remove:() => page.unroute(matcher) };
  }

  const sourceDelay = await delayRpc('get_source', 'net_a');
  await page.locator('#etm-picker').selectOption('net_a');
  await page.locator('#etm-load-source').click();
  const sourceRequest = await Promise.race([sourceDelay.requestSeen, page.waitForTimeout(8000).then(() => { throw new Error('source RPC was not intercepted: ' + JSON.stringify(sourceDelay.seen)); })]);
  await page.locator('#etm-picker').selectOption('net_b');
  sourceDelay.release();
  await page.waitForTimeout(500);
  const lateSourceDiscarded = await page.locator('#etm-source').inputValue() === '' && await page.locator('#etm-source').isHidden();
  await sourceDelay.remove();

  const privacyDelay = await delayRpc('get_source', 'net_a');
  await page.locator('#etm-picker').selectOption('net_a');
  await page.locator('#etm-load-source').click();
  await Promise.race([privacyDelay.requestSeen, page.waitForTimeout(8000).then(() => { throw new Error('privacy source RPC was not intercepted: ' + JSON.stringify(privacyDelay.seen)); })]);
  await page.locator('#etm-privacy').click();
  await page.waitForFunction(() => document.querySelector('#etm-source')?.hidden === true, null, {timeout:10000});
  privacyDelay.release();
  await page.waitForTimeout(500);
  const privacySourceDiscarded = await page.locator('#etm-source').inputValue() === '' && await page.locator('#etm-source').isHidden();
  await privacyDelay.remove();
  await page.locator('#etm-privacy').click();

  const diagnosisDelay = await delayRpc('diagnose', 'net_a');
  await page.locator('#etm-picker').selectOption('net_a');
  await page.locator('#etm-status').evaluate(el => { el.textContent = 'pending'; });
  await page.locator('#etm-diagnose').click();
  await Promise.race([diagnosisDelay.requestSeen, page.waitForTimeout(8000).then(() => { throw new Error('diagnosis RPC was not intercepted: ' + JSON.stringify(diagnosisDelay.seen)); })]);
  await page.locator('#etm-picker').selectOption('net_b');
  diagnosisDelay.release();
  await page.waitForTimeout(500);
  await page.evaluate(() => Object.defineProperty(navigator, 'clipboard', {configurable:true, value:{writeText:async value => { window.etmCopiedStatus = value; }}}));
  await page.locator('#etm-copy').click();
  await page.waitForFunction(() => typeof window.etmCopiedStatus === 'string', null, {timeout:5000});
  const copied = JSON.parse(await page.evaluate(() => window.etmCopiedStatus));
  const staleDiagnosisDiscarded = copied.diagnosis === null;
  await diagnosisDelay.remove();

  await page.locator('#etm-load-source').click();
  await page.waitForFunction(() => (document.querySelector('#etm-source')?.value || '').includes('network_identity'), null, {timeout:10000});
  await page.locator('#etm-start-after-apply').uncheck();
  const applyDelay = await delayRpc('apply', 'net_b');
  await page.locator('#etm-status').evaluate(el => { el.textContent = 'pending'; });
  await page.locator('#etm-apply').click();
  await Promise.race([applyDelay.requestSeen, page.waitForTimeout(8000).then(() => { throw new Error('apply RPC was not intercepted: ' + JSON.stringify(applyDelay.seen)); })]);
  const controlsLocked = await page.locator('#etm-apply').isDisabled() && await page.locator('#etm-picker').isDisabled();
  await page.locator('#etm-apply').dispatchEvent('click');
  await page.waitForTimeout(250);
  applyDelay.release();
  await page.waitForFunction(() => ['Configuration applied.', '配置已应用。'].includes(document.querySelector('#etm-status')?.innerText), null, {timeout:60000});
  const applyCalls = applyDelay.count;
  await applyDelay.remove();
  return JSON.stringify({lateSourceDiscarded, privacySourceDiscarded, staleDiagnosisDiscarded, controlsLocked,
    applyCalls, intercepted:sourceRequest.includes('net_a')});
}"""
    return json_result(browser.code(script, "async-regressions.js", timeout=100))


def browser_chain_action(browser: AdminBrowser, id: str, index: int, action: int):
    raw = browser.code(f"""async page => {{
  await page.locator('#etm-picker').selectOption({json.dumps(id)});
  await page.locator('#etm-status').evaluate(el => {{ el.textContent = 'waiting-for-source'; }});
  await page.locator('#etm-load-source').click();
  await page.waitForFunction(() => document.querySelector('#etm-status')?.innerText !== 'waiting-for-source' &&
    (document.querySelector('#etm-source')?.value || '').includes('acl_v1'), null, {{timeout:15000}});
  const chains = page.locator('[data-chain] select');
  for (const chain of await chains.all()) await chain.selectOption({json.dumps(str(action))});
  await page.locator('#etm-sync-form').click();
  const source = await page.locator('#etm-source').inputValue();
  return JSON.stringify({{chainCount:await chains.count(),actions:await chains.evaluateAll(nodes => nodes.map(node => node.value)),
    sourceActions:[...source.matchAll(/^default_action\\s*=\\s*([0-9]+)/gm)].map(match => match[1])}});
}}""", f"acl-{id}-{action}.js", timeout=30)
    return json_result(raw)


def resource_sample(router: GuestVM, count: int, load: bool):
    for id in ("net_b", "net_c", "net_d"):
        enabled = id == "net_b" if count == 2 else id in ("net_b", "net_c", "net_d") if count == 4 else False
        if count == 1 or count == 2 or count == 4:
            reply = json.loads(guest(router, f"ubus call luci.easytier-manager set_enabled '{{\"id\":\"{id}\",\"enabled\":{str(enabled).lower()}}}'"))
            if reply.get("ok") is not True:
                raise RuntimeError(f"resource sizing failed to set {id}: {reply}")
    time.sleep(2)

    def snapshot():
        for attempt in range(6):
            raw_pids = guest(router, "pidof easytier-core || true").strip()
            pids = [int(value) for value in raw_pids.split() if value.isdigit()]
            rows = []
            for pid in pids:
                line = guest(router, f"""p={pid}
rss=$(awk '/^VmRSS:/ {{print $2; exit}}' /proc/$p/status 2>/dev/null)
if test -r /proc/$p/smaps; then
  set -- $(awk '/^Pss:/ {{pss += $2; seen=1}} END {{printf "%d %d", pss+0, seen+0}}' /proc/$p/smaps 2>/dev/null)
  pss=$1 pss_available=$2
else
  pss=0 pss_available=0
fi
threads=$(awk '/^Threads:/ {{print $2; exit}}' /proc/$p/status 2>/dev/null)
ticks=$(awk '{{print $14+$15}}' /proc/$p/stat 2>/dev/null)
printf '%s %s %s %s %s\\n' "$rss" "$pss" "$pss_available" "$threads" "$ticks"
""").strip()
                values = line.split()
                if len(values) != 5 or not all(value.isdigit() for value in values):
                    continue
                values = [int(value) for value in values]
                rows.append({"pid":pid,"rss_kb":values[0],"pss_kb":values[1],"pss_available":bool(values[2]),
                             "threads":values[3],"cpu_ticks":values[4]})
            if len(rows) == len(pids) and rows:
                break
            time.sleep(1)
        sampled_pids = [row["pid"] for row in rows]
        return {"pids":sampled_pids,"processes":rows,"rss_kb":sum(row["rss_kb"] for row in rows),
                "pss_kb":sum(row["pss_kb"] for row in rows),"threads":sum(row["threads"] for row in rows),
                "cpu_ticks":sum(row["cpu_ticks"] for row in rows),
                "pss_available":bool(rows) and all(row["pss_available"] for row in rows)}

    start = snapshot()
    ping_pid = None
    if load:
        guest(router, "rm -f /tmp/easytier-resource-ping.log")
        ping_pid = guest(router, "ping -q -c 4 -W 2 10.144.0.2 >/tmp/easytier-resource-ping.log 2>&1 & echo $!").strip().splitlines()[-1]
    time.sleep(6 if load else 5)
    end = snapshot()
    ping = guest(router, "cat /tmp/easytier-resource-ping.log 2>/dev/null || true") if load else ""
    for _ in range(8):
        if not load or re.search(r"[0-9]+(?:\.[0-9]+)?% packet loss", ping):
            break
        time.sleep(1)
        ping = guest(router, "cat /tmp/easytier-resource-ping.log 2>/dev/null || true")
    loss = "not-run"
    for words in (line.split() for line in ping.splitlines()):
        for index, word in enumerate(words[:-2]):
            if word.endswith("%") and words[index + 1:index + 3] == ["packet", "loss"]:
                loss = "0% packet loss" if float(word[:-1]) == 0 else f"{word} packet loss"
                break
    return {"instances_expected":count,"load":"light-ping" if load else "idle", "start":start,"end":end,
            "cpu_ticks_over_5s":end["cpu_ticks"] - start["cpu_ticks"],
            "ping_loss":loss,
            "ping_pid":ping_pid,"ping_output":ping[-500:] if load else ""}


def main():
    os.umask(0o077)
    if os.getuid() == 0 or os.environ.get("EASYTIER_ACCEPT_WORK") is None:
        raise RuntimeError("run through run.sh in the isolated lab namespace")
    if not common.CANDIDATE_IMG_GZ.is_file():
        raise RuntimeError("build the candidate EFI image first")

    password = "Easytier-Accept-" + secrets.token_urlsafe(12)
    secret_a = "synthetic-only-a-" + secrets.token_hex(12)
    secret_b = "synthetic-only-b-" + secrets.token_hex(12)
    secret_c = "synthetic-only-c-" + secrets.token_hex(12)
    raw = WORK / "disks/candidate.raw"
    router_disk, peer_disk = WORK / "disks/router.qcow2", WORK / "disks/peer.qcow2"
    router_vars, peer_vars = WORK / "disks/router-vars.fd", WORK / "disks/peer-vars.fd"
    raw.unlink(missing_ok=True)
    prepare_raw_image(common.CANDIDATE_IMG_GZ, raw)
    create_overlay_disk(raw, router_disk)
    create_overlay_disk(raw, peer_disk)
    copy_ovmf_vars(router_vars)
    copy_ovmf_vars(peer_vars)
    router = GuestVM("manager_router", router_disk, router_vars, "tap1lan", "tap1wan", "52:54:00:73:01", allow_reboot=True)
    peer = GuestVM("manager_peer", peer_disk, peer_vars, "tap2lan", "tap2wan", "52:54:00:74:01")
    browser = None
    image_server = None
    try:
        router.start()
        peer.start()
        configure_vm_network(router, "manager-router", "192.168.5.1", "198.51.100.10", "198.51.100.20", root_pass=password)
        configure_vm_network(peer, "manager-peer", "192.168.6.1", "198.51.100.20", "198.51.100.10")
        for vm in (router, peer):
            guest(vm, """uci set firewall.lab_wan_et.dest_port='11010 11020 11021 11030'
uci commit firewall
/etc/init.d/firewall reload >/dev/null 2>&1 || /etc/init.d/firewall restart >/dev/null 2>&1
""")
        guest(router, """uci set firewall.lab_easytier=zone
uci set firewall.lab_easytier.name='lab_easytier_a'
uci add_list firewall.lab_easytier.device='et_net_a'
uci set firewall.lab_easytier.input='ACCEPT'
uci set firewall.lab_easytier.output='ACCEPT'
uci set firewall.lab_easytier.forward='REJECT'
uci set firewall.lab_easytier_b=zone
uci set firewall.lab_easytier_b.name='lab_easytier_b'
uci add_list firewall.lab_easytier_b.device='et_net_b'
uci set firewall.lab_easytier_b.input='ACCEPT'
uci set firewall.lab_easytier_b.output='ACCEPT'
uci set firewall.lab_easytier_b.forward='REJECT'
uci set firewall.lab_easytier_c=zone
uci set firewall.lab_easytier_c.name='lab_easytier_c'
uci add_list firewall.lab_easytier_c.device='et_net_c'
uci set firewall.lab_easytier_c.input='ACCEPT'
uci set firewall.lab_easytier_c.output='ACCEPT'
uci set firewall.lab_easytier_c.forward='REJECT'
uci commit firewall
/etc/init.d/firewall reload >/dev/null 2>&1 || /etc/init.d/firewall restart >/dev/null 2>&1
""")
        package_state = guest(router, "for p in easytier-noweb easytier-manager luci-app-easytier-manager; do opkg status \"$p\"; done | sed -n '/^Package:/p;/^Version:/p'")
        record("final image installs the three local packages", all(x in package_state for x in (
            "Package: easytier-noweb", "Package: easytier-manager", "Package: luci-app-easytier-manager")))
        permissions = guest(router, "ls -ld /etc/easytier-manager /etc/easytier-manager/active /usr/bin/easytier-manager-tomlcheck | awk '{print substr($1,2) \" : \" $3 \" : \" $4}'")
        permission_lines = [line for line in permissions.splitlines() if line]
        record("installed manager directories and checker permissions", permission_lines == ["rwx------ : root : root", "rwx------ : root : root", "rwxr-xr-x : root : root"], permission_lines)
        checker_invalid_operation = json.loads(guest(router, "/usr/bin/easytier-manager-tomlcheck --unknown net_missing || true"))
        record("TOML checker returns stable structured operation errors",
               checker_invalid_operation.get("ok") is False and
               checker_invalid_operation.get("code") == "invalid_operation" and
               checker_invalid_operation.get("error") == "The requested operation is invalid." and
               isinstance(checker_invalid_operation.get("details"), dict), checker_invalid_operation)
        checker_unavailable = json.loads(guest(router, "/usr/bin/easytier-manager-tomlcheck --inspect-draft net_missing || true"))
        record("TOML checker returns stable structured configuration errors",
               checker_unavailable.get("ok") is False and
               checker_unavailable.get("code") == "config_unavailable" and
               isinstance(checker_unavailable.get("error"), str) and
               isinstance(checker_unavailable.get("details"), dict), checker_unavailable)
        firewall_before = guest(router, "uci export firewall")

        peer_a = make_peer_config("peer-a", "10.144.0.2", secret_a, "et_peer_a", 11010, 11010)
        peer_b = make_peer_config("peer-b", "10.145.0.2", secret_b, "et_peer_b", 11020, 11020)
        peer.put_file("/etc/easytier-peer/a.toml", peer_a, "0600")
        peer.put_file("/etc/easytier-peer/b.toml", peer_b, "0600")
        guest(peer, """/usr/bin/easytier-core -c /etc/easytier-peer/a.toml --rpc-portal 127.0.0.1:16001 --rpc-portal-whitelist 127.0.0.1/32 --console-log-level error >/tmp/easytier-peer-a.log 2>&1 &
/usr/bin/easytier-core -c /etc/easytier-peer/b.toml --rpc-portal 127.0.0.1:16002 --rpc-portal-whitelist 127.0.0.1/32 --console-log-level error >/tmp/easytier-peer-b.log 2>&1 &
""")
        peer_ports = guest(peer, "for n in $(seq 1 30); do netstat -lnt | grep -q ':11010 ' && break; sleep 1; done; netstat -lnt | grep -E ':11010 |:16001 |:16002 '")
        record("synthetic peer Core listeners are ready", ":11010 " in peer_ports and ":16001 " in peer_ports and ":16002 " in peer_ports, peer_ports)

        browser = AdminBrowser("easytier-manager-accept-" + secrets.token_hex(4))
        browser.open("http://192.168.5.1/cgi-bin/luci/")
        login = browser_login(browser, password)
        record("authenticated real LuCI manager route loads without browser errors",
               "admin/vpn/easytier-manager" in login["url"] and "EasyTier" in login["heading"] and not login["errors"], login)
        guest(router, "uci set luci.main.lang='en' && uci commit luci")
        browser.code("""async page => {
  await page.goto('http://192.168.5.1/cgi-bin/luci/admin/vpn/easytier-manager', {waitUntil:'networkidle'});
}""", "global-language-en.js", timeout=25)
        english = json_result(browser.code("""async page => {
  const menu = page.locator('a[href*="easytier-manager"]').first();
  return JSON.stringify({heading:(await page.locator('h2').first().textContent()).trim(),menu:(await menu.textContent())?.trim(),privacy:(await page.locator('#etm-privacy').textContent())?.trim()});
}""", "global-language-check-en.js", timeout=25))
        invalid_en = json_result(browser.code("""async page => {
  await page.locator('#etm-create-id').fill('Invalid ID');
  await page.locator('#etm-create').click();
  await page.waitForFunction(() => document.querySelector('#etm-status')?.classList.contains('alert-message-error'), null, {timeout:15000});
  return JSON.stringify({status:await page.locator('#etm-status').innerText()});
}""", "rpc-error-en.js", timeout=25))
        guest(router, "uci set luci.main.lang='zh-cn' && uci commit luci")
        browser.code("""async page => {
  await page.goto('http://192.168.5.1/cgi-bin/luci/admin/vpn/easytier-manager', {waitUntil:'networkidle'});
}""", "global-language-zh.js", timeout=25)
        chinese = json_result(browser.code("""async page => {
  const menu = page.locator('a[href*="easytier-manager"]').first();
  return JSON.stringify({heading:(await page.locator('h2').first().textContent()).trim(),menu:(await menu.textContent())?.trim(),privacy:(await page.locator('#etm-privacy').textContent())?.trim()});
}""", "global-language-check-zh.js", timeout=25))
        invalid_zh = json_result(browser.code("""async page => {
  await page.locator('#etm-create-id').fill('Invalid ID');
  await page.locator('#etm-create').click();
  await page.waitForFunction(() => document.querySelector('#etm-status')?.classList.contains('alert-message-error'), null, {timeout:15000});
  return JSON.stringify({status:await page.locator('#etm-status').innerText()});
}""", "rpc-error-zh.js", timeout=25))
        languages = {"english": english, "english_error": invalid_en.get("status"),
                     "chinese": chinese, "chinese_error": invalid_zh.get("status")}
        record("real browser follows the global LuCI language for menu, page, and RPC errors",
               english.get("heading") == "EasyTier multi-network manager" and
               english.get("menu") == "EasyTier multi-network manager" and english.get("privacy") == "Privacy mode" and
               "The network ID is invalid." in invalid_en.get("status", "") and
               chinese.get("heading") == "EasyTier 多网络管理器" and
               chinese.get("menu") == "EasyTier 多网络管理器" and chinese.get("privacy") == "隐私模式" and
               "网络 ID 无效。" in invalid_zh.get("status", ""), languages)
        translation = guest(router, "find /usr/lib/lua/luci/i18n -maxdepth 1 -type f -name 'easytier-manager.zh-cn.lmo' -print").strip()
        record("Chinese EasyTier manager translation is installed", bool(translation), translation)
        guest(router, f"mv {shlex.quote(translation)} /tmp/easytier-manager.zh-cn.lmo.acceptance-disabled")
        fallback_browser = AdminBrowser("easytier-manager-fallback-" + secrets.token_hex(4))
        fallback_browser.open("http://192.168.5.1/cgi-bin/luci/")
        fallback_login = browser_login(fallback_browser, password)
        fallback = json_result(fallback_browser.code("""async page => {
  const menu = page.locator('a[href*="easytier-manager"]').first();
  await page.locator('#etm-create-id').fill('Invalid ID');
  await page.locator('#etm-create').click();
  await page.waitForFunction(() => document.querySelector('#etm-status')?.classList.contains('alert-message-error'), null, {timeout:15000});
  return JSON.stringify({heading:(await page.locator('h2').first().textContent()).trim(),menu:(await menu.textContent())?.trim(),
    privacy:(await page.locator('#etm-privacy').textContent())?.trim(),error:await page.locator('#etm-status').innerText()});
}""", "missing-translation-fallback.js", timeout=30))
        fallback_browser.close()
        record("missing app translations fall back to English while LuCI remains in Chinese",
               "admin/vpn/easytier-manager" in fallback_login["url"] and not fallback_login["errors"] and
               fallback.get("heading") == "EasyTier multi-network manager" and
               fallback.get("menu") == "EasyTier multi-network manager" and
               fallback.get("privacy") == "Privacy mode" and
               "The network ID is invalid." in fallback.get("error", ""), fallback)
        guest(router, f"mv /tmp/easytier-manager.zh-cn.lmo.acceptance-disabled {shlex.quote(translation)}")
        assets = guest(router, """wget -q -O /dev/null http://127.0.0.1/luci-static/resources/view/easytier-manager/overview.js && echo view
wget -q -O /dev/null http://127.0.0.1/luci-static/resources/easytier-manager/toml-patch.js && echo editor
""")
        record("LuCI view and bundled TOML editor are served offline", "view" in assets and "editor" in assets)

        rpc_methods = guest(router, "ubus -v list luci.easytier-manager")
        rpc_invalid = json.loads(guest(router, "ubus call luci.easytier-manager create '{\"id\":\"\",\"label\":\"\",\"rpc_port\":15990,\"source\":\"\"}'"))
        record("manager RPC registers create and returns structured validation errors",
               "create" in rpc_methods and rpc_invalid.get("ok") is False and
               rpc_invalid.get("code") == "invalid_instance_id" and
               rpc_invalid.get("error") == "The network ID is invalid." and
               isinstance(rpc_invalid.get("details"), dict), rpc_invalid)
        rpc_probe = json.loads(guest(router, "ubus call luci.easytier-manager create '{\"id\":\"rpc_probe\",\"label\":\"RPC probe\",\"rpc_port\":15990,\"source\":\"synthetic test draft\"}'"))
        rpc_probe_deleted = json.loads(guest(router, "ubus call luci.easytier-manager delete '{\"id\":\"rpc_probe\"}'")) if rpc_probe.get("ok") else None
        record("typed manager RPC creates and deletes a synthetic probe with lock release",
               rpc_probe.get("ok") is True and rpc_probe_deleted is not None and rpc_probe_deleted.get("ok") is True,
               {"create": rpc_probe, "delete": rpc_probe_deleted})

        guest(router, "mkdir -p /var/run/easytier-manager-operation.lock && touch -t 200001010000 /var/run/easytier-manager-operation.lock")
        stale_lock_reply = json.loads(guest(router,
            "ubus call luci.easytier-manager set_label '{\"id\":\"missing_lock_probe\",\"label\":\"probe\"}'"))
        stale_lock_state = guest(router, "test ! -e /var/run/easytier-manager-operation.lock && test ! -e /var/run/easytier-manager-operation.lock.stale && echo stale-lock-cleared")
        guest(router, "mkdir -p /var/run/easytier-manager-operation.lock")
        fresh_lock_reply = json.loads(guest(router,
            "ubus call luci.easytier-manager set_label '{\"id\":\"missing_lock_probe\",\"label\":\"probe\"}'"))
        guest(router, "rm -rf /var/run/easytier-manager-operation.lock /var/run/easytier-manager-operation.lock.stale")
        record("stale lock without a heartbeat is recoverable while a fresh empty lock stays busy",
               stale_lock_reply.get("code") == "network_not_found" and
               "stale-lock-cleared" in stale_lock_state and fresh_lock_reply.get("code") == "manager_busy",
               {"stale_lock":stale_lock_reply,"fresh_lock":fresh_lock_reply,"stale_lock_state":stale_lock_state})

        storage_failure = guest(router, """set -eu
mount -t tmpfs -o size=4096,nr_inodes=64 tmpfs /etc/easytier-manager/drafts
trap 'umount /etc/easytier-manager/drafts' EXIT
source=$(awk 'BEGIN { for (i=0; i<8192; i++) printf "x" }')
request=$(printf '{\"id\":\"space_probe\",\"label\":\"Space probe\",\"rpc_port\":15991,\"source\":\"%s\"}' "$source")
reply=$(ubus call luci.easytier-manager create "$request")
umount /etc/easytier-manager/drafts
trap - EXIT
printf '%s\\n' "$reply"
if uci -q get easytier_manager.space_probe >/dev/null; then echo section-present; else echo section-absent; fi
test ! -e /etc/easytier-manager/drafts/space_probe.toml
echo no-partial-draft
""")
        storage_reply = json.loads(storage_failure.split("section-absent", 1)[0].strip())
        record("full draft storage rejects creation without committing partial state",
               storage_reply.get("ok") is False and storage_reply.get("code") == "draft_save_failed" and
               storage_reply.get("error") == "Could not save the disabled draft." and
               isinstance(storage_reply.get("details"), dict) and
               "section-absent" in storage_failure and "section-present" not in storage_failure and
               "no-partial-draft" in storage_failure,
               {"reply":storage_reply,"section_absent":"section-absent" in storage_failure,
                "partial_draft_absent": "no-partial-draft" in storage_failure})

        a_created = browser_create(browser, {"id":"net_a","label":"Synthetic A","name":"accept-a","secret":secret_a,
            "address":"10.144.0.1/24","device":"et_net_a","rpc_port":15901,"listen_port":11010,
            "peer":"tcp://198.51.100.20:11010\nudp://198.51.100.20:11010"})
        a_created["stun"] = browser_disable_stun(browser, "net_a")
        record("browser creates A as a disabled draft", a_created["sourceVisible"] and a_created["picker"]["selected"] == "net_a" and not a_created["failed"], a_created)
        browser.code("async page => { for (const s of await page.locator('[data-chain] select').all()) await s.selectOption('1'); await page.locator('#etm-sync-form').click(); }")
        valid_a = json.loads(guest(router, "ubus call luci.easytier-manager validate '{\"id\":\"net_a\"}'", timeout=30))
        if valid_a.get("ok") is not True:
            valid_a["core_check"] = guest(router, "/usr/bin/easytier-core --check-config -c /etc/easytier-manager/drafts/net_a.toml 2>&1; echo core_rc=$?")
            valid_a["manager_check"] = guest(router, "/usr/bin/easytier-manager-tomlcheck --check net_a 2>&1; echo manager_rc=$?")
            valid_a["draft"] = guest(router, "cat /etc/easytier-manager/drafts/net_a.toml")
        record("backend accepts the browser-generated A draft with Core", valid_a.get("ok") is True, valid_a)
        monitor_script = """i=0
while [ "$i" -lt 35 ]; do
  printf 'sample=%s time=%s procs=%s ' "$i" "$(date +%s)" "$(pidof easytier-core 2>/dev/null)" >>/tmp/easytier-manager-watch.log
  ubus call service list '{"name":"easytier-manager"}' | tr '\n' ' ' >>/tmp/easytier-manager-watch.log
  for p in $(pidof easytier-core 2>/dev/null); do printf 'cmdline=' >>/tmp/easytier-manager-watch.log; tr '\000' ' ' </proc/$p/cmdline >>/tmp/easytier-manager-watch.log 2>/dev/null || true; done
  grep -i '0100007F:3E1D ' /proc/net/tcp >>/tmp/easytier-manager-watch.log || true
  logread | grep -Ei 'easytier|core|panic|fatal' | tail -n 8 | tr '\n' ' ' >>/tmp/easytier-manager-watch.log
  sleep 1
  i=$((i+1))
done
"""
        router.put_file('/tmp/easytier-manager-watch.sh', monitor_script, '0700')
        guest(router, "start-stop-daemon -S -b -m -p /tmp/easytier-manager-watch.pid -x /bin/sh -- /tmp/easytier-manager-watch.sh; sleep 1; ls -l /tmp/easytier-manager-watch.log")
        guest(router, "date +%s >/tmp/easytier-manager-apply-start")
        applied_a = browser_apply(browser, False)
        guest(router, "date +%s >/tmp/easytier-manager-apply-done")
        initial_good = guest(router, "cmp -s /etc/easytier-manager/active/net_a.toml /etc/easytier-manager/last_good/net_a.toml && echo first-apply-copy")
        record("first successful disabled apply creates the initial last-known-good copy",
               applied_a["completed"] and not applied_a["failed"] and "first-apply-copy" in initial_good,
               {"apply":applied_a["status"],"last_good_matches_active":"first-apply-copy" in initial_good})
        enabled_a = json.loads(guest(router, "ubus call luci.easytier-manager set_enabled '{\"id\":\"net_a\",\"enabled\":true}'", timeout=60))
        runtime_a = ""
        if enabled_a.get("ok") is not True:
            runtime_a = guest(router, """echo service
ubus call service list '{\"name\":\"easytier-manager\"}'
echo watcher
cat /tmp/easytier-manager-watch.log
echo process
for p in $(pidof easytier-core 2>/dev/null); do tr '\\000' ' ' </proc/$p/cmdline; echo; readlink /proc/$p/exe; done
echo tcp
cat /proc/net/tcp
echo tun
ip tuntap show
ip -o -4 addr show
echo core-log
logread | grep -Ei 'easytier|core|net_a|failed|error|panic|fatal' | tail -n 80
""")
        if applied_a["failed"] or not applied_a["completed"]:
            identity_probe = """import * as fs from 'fs';
let service_process = fs.popen('/bin/ubus call service list "{}"', 'r');
let service_text = service_process ? service_process.read('all') : '';
if (service_process) service_process.close();
let service = json(service_text);
let instance = service?.['easytier-manager']?.instances?.net_a || {};
let pid = '' + (instance.pid || 0);
let executable = fs.readlink('/proc/' + pid + '/exe') || '';
let stat_text = fs.readfile('/proc/' + pid + '/stat') || '';
let stat_match = match(stat_text, /^[0-9]+ \\(.*\\) (.*)$/);
let stat_fields = stat_match ? split(stat_match[1], /\\s+/) : [];
let inodes = {};
for (let fd in fs.glob('/proc/' + pid + '/fd/*')) {
 let inode = match(fs.readlink(fd) || '', /^socket:\\[([0-9]+)\\]$/);
 if (inode) inodes[inode[1]] = true;
}
let rows = [];
for (let line in split(fs.readfile('/proc/net/tcp') || '', '\\n')) {
 let fields = split(trim(line), /\\s+/);
 if (length(fields) > 9 && fields[1] == '0100007F:3E1D')
  push(rows, { state: fields[3], inode: fields[9], owned: !!inodes[fields[9]] });
}
let interface_process = fs.popen('/sbin/ip -o -4 addr show dev et_net_a', 'r');
let interface_text = interface_process ? interface_process.read('all') : '';
if (interface_process) interface_process.close();
print(sprintf('%J\\n', { executable, starttime: stat_fields[19], rows, interfaces: interface_text }));
"""
            router.put_file('/tmp/easytier-identity-probe.uc', identity_probe, '0600')
            runtime_a = guest(router, """cat /tmp/easytier-manager-apply-start /tmp/easytier-manager-apply-done
ubus call service list '{\"name\":\"easytier-manager\"}'
cat /tmp/easytier-manager-watch.log
ls -l /dev/net/tun /etc/modules.d/30-tun 2>&1
lsmod | grep -E '^(tun|mqueue) ' || true
cat /proc/sys/kernel/printk
ip -o -4 addr show
cp /etc/easytier-manager/drafts/net_a.toml /etc/easytier-manager/active/net_a.toml
chmod 0600 /etc/easytier-manager/active/net_a.toml
uci set easytier_manager.net_a.enabled=1
uci commit easytier_manager
/etc/init.d/easytier-manager start_one net_a
sleep 2
ubus call luci.easytier-manager list '{}'
echo identity_probe
/usr/bin/ucode /tmp/easytier-identity-probe.uc
ubus call service list '{\"name\":\"easytier-manager\"}'
ip -o -4 addr show
/etc/init.d/easytier-manager stop_one net_a
uci set easytier_manager.net_a.enabled=0
uci commit easytier_manager
logread | grep -Ei 'easytier|net_a|failed|error|panic|fatal' | tail -n 80
echo cleanup-debug
cat /tmp/easytier-manager-cleanup-debug 2>/dev/null || true
ls -l /etc/easytier-manager/devices 2>&1
cat /etc/easytier-manager/devices/et_net_a /sys/class/net/et_net_a/ifalias 2>&1
""")
        record("enabling A starts its validated first applied configuration", enabled_a.get("ok") is True, {"enable":enabled_a,"runtime":runtime_a})
        perms_a = guest(router, "ls -l /etc/easytier-manager/active/net_a.toml | awk '{print substr($1,2) \" : \" $3 \" : \" $4}'")
        status_a = json.loads(guest(router, "ubus call service list '{\"name\":\"easytier-manager\"}'"))['easytier-manager']['instances']['net_a']
        record("A has root-only active config and a procd Core instance", perms_a.strip() == "rw------- : root : root" and status_a.get("running") is True)
        owned_a = guest(router, "test \"$(cat /etc/easytier-manager/devices/et_net_a)\" = net_a && test \"$(cat /sys/class/net/et_net_a/ifalias)\" = easytier-manager:net_a && echo owned")
        record("A persistent TUN has a matching private owner marker and kernel alias", owned_a.strip() == "owned", owned_a)
        acl_a = guest(router, "grep '^default_action' /etc/easytier-manager/active/net_a.toml")
        record("A explicit test ACL allows synthetic peer traffic", [line for line in acl_a.splitlines() if line] == ["default_action = 1"] * 3, acl_a)
        guest(peer, """uci set firewall.lab_easytier=zone
uci set firewall.lab_easytier.name='lab_peer_a'
uci add_list firewall.lab_easytier.device='et_peer_a'
uci set firewall.lab_easytier.input='ACCEPT'
uci set firewall.lab_easytier.output='ACCEPT'
uci set firewall.lab_easytier.forward='REJECT'
uci set firewall.lab_easytier_b=zone
uci set firewall.lab_easytier_b.name='lab_peer_b'
uci add_list firewall.lab_easytier_b.device='et_peer_b'
uci set firewall.lab_easytier_b.input='ACCEPT'
uci set firewall.lab_easytier_b.output='ACCEPT'
uci set firewall.lab_easytier_b.forward='REJECT'
uci commit firewall
/etc/init.d/firewall reload >/dev/null 2>&1 || /etc/init.d/firewall restart >/dev/null 2>&1
""")
        peer_a_state = guest(peer, "/usr/bin/easytier-cli -p 127.0.0.1:16001 -o json peer 2>&1")
        router_a_state = guest(router, "/usr/bin/easytier-cli -p 127.0.0.1:15901 -o json peer 2>&1")
        record("A and its synthetic peer establish an EasyTier peer route", "10.144.0.2" in router_a_state and "10.144.0.1" in peer_a_state,
               {"router": router_a_state[:1200], "peer": peer_a_state[:1200]})
        ping_a = guest(router, "ping -c 3 -W 2 10.144.0.2", timeout=30)
        record("A reaches its synthetic peer over EasyTier", "3 packets transmitted" in ping_a and "0% packet loss" in ping_a, ping_a[-250:])

        b_created = browser_create(browser, {"id":"net_b","label":"Synthetic B","name":"accept-b","secret":secret_b,
            "address":"10.145.0.1/24","device":"et_net_b","rpc_port":15902,"listen_port":11020,
            "peer":"tcp://198.51.100.20:11020\nudp://198.51.100.20:11020"})
        b_created["stun"] = browser_disable_stun(browser, "net_b")
        b_rows = json.loads(guest(router, "ubus call luci.easytier-manager list '{}'"))["instances"]
        record("browser creates B using independent RPC and listener ports",
               not b_created["failed"] and b_created["picker"]["selected"] == "net_b" and
               any(row["id"] == "net_b" and row["rpc_port"] == 15902 for row in b_rows),
               {"browser": b_created, "backend": b_rows})
        async_cases = browser_async_regressions(browser)
        record("real browser discards cross-network and privacy-mode late responses",
               async_cases["lateSourceDiscarded"] and async_cases["privacySourceDiscarded"] and
               async_cases["staleDiagnosisDiscarded"] and async_cases["intercepted"], async_cases)
        record("real browser serializes apply while a request is pending",
               async_cases["controlsLocked"] and async_cases["applyCalls"] == 1, async_cases)
        browser.code("async page => { for (const s of await page.locator('[data-chain] select').all()) await s.selectOption('1'); await page.locator('#etm-sync-form').click(); }")
        applied_b = browser_apply(browser, True)
        record("browser applies and enables B", applied_b["completed"] and not applied_b["failed"], applied_b)
        status_b = json.loads(guest(router, "ubus call service list '{\"name\":\"easytier-manager\"}'"))['easytier-manager']['instances']
        a_pid = status_b.get('net_a', {}).get('pid')
        b_pid = status_b.get('net_b', {}).get('pid')
        ping_b = guest(router, "ping -c 3 -W 2 10.145.0.2", timeout=30)
        record("B reaches its synthetic peer while A remains managed", "3 packets transmitted" in ping_b and "0% packet loss" in ping_b and bool(a_pid) and bool(b_pid), ping_b[-250:])
        tun_b_before = guest(router, "ip tuntap show dev et_net_b; ip -o -4 addr show dev et_net_b")
        tun_b_plain = re.sub(r"\x1b\[[0-9;]*m", "", tun_b_before)
        record("manager creates a persistent TUN before starting Core", "tun persist" in tun_b_plain and "10.145.0.1/24" in tun_b_plain, tun_b_before)
        owned_b = guest(router, "test \"$(cat /etc/easytier-manager/devices/et_net_b)\" = net_b && test \"$(cat /sys/class/net/et_net_b/ifalias)\" = easytier-manager:net_b && echo owned")
        record("B persistent TUN is bound to B's owner marker", owned_b.strip() == "owned", owned_b)
        secret_in_logs = guest(router, "logread | grep -F " + shlex.quote(secret_b) + " || true")
        record("Core process logs do not expose the network secret", not secret_in_logs, secret_in_logs)

        # Apply a deny ACL to A, prove it blocks the peer reply, then restore allow.
        acl_deny_source = browser_chain_action(browser, "net_a", 0, 2)
        acl_deny_apply = browser_apply(browser, True)
        denied_ping = guest(router, "ping -c 2 -W 1 10.144.0.2 >/tmp/acl-deny.log 2>&1; rc=$?; cat /tmp/acl-deny.log; echo ping_rc=$rc")
        denied_acl = guest(router, "grep '^default_action' /etc/easytier-manager/active/net_a.toml")
        record("A's inbound default-deny ACL blocks synthetic peer traffic", acl_deny_apply["completed"] and
               not acl_deny_apply["failed"] and "100% packet loss" in denied_ping and
               "ping_rc=1" in denied_ping and acl_deny_source["actions"] == ["2"] * 3 and
               acl_deny_source["sourceActions"] == ["2"] * 3 and
               [line for line in denied_acl.splitlines() if line] == ["default_action = 2"] * 3,
               {"apply":acl_deny_apply["status"],"ping":denied_ping[-250:],"form_chains":acl_deny_source["chainCount"],
                "actions":acl_deny_source["actions"],"source_actions":acl_deny_source["sourceActions"]})
        acl_allow_source = browser_chain_action(browser, "net_a", 0, 1)
        acl_allow_apply = browser_apply(browser, True)
        allowed_ping = guest(router, """for n in $(seq 1 30); do
  if ping -q -c 1 -W 2 10.144.0.2 >/tmp/acl-allow.log 2>&1; then cat /tmp/acl-allow.log; echo peer-ready; exit 0; fi
  sleep 1
done
cat /tmp/acl-allow.log
echo peer-not-ready
""", timeout=45)
        allowed_acl = guest(router, "grep '^default_action' /etc/easytier-manager/active/net_a.toml")
        record("A ACL allow restores the permitted peer path", acl_allow_apply["completed"] and
               not acl_allow_apply["failed"] and re.search(r"(^|[^0-9])0% packet loss", allowed_ping) is not None and
               "peer-ready" in allowed_ping and acl_allow_source["actions"] == ["1"] * 3 and
               acl_allow_source["sourceActions"] == ["1"] * 3 and
               [line for line in allowed_acl.splitlines() if line] == ["default_action = 1"] * 3,
               {"apply":acl_allow_apply["status"],"ping":allowed_ping[-250:],"form_chains":acl_allow_source["chainCount"],
                "actions":acl_allow_source["actions"],"source_actions":acl_allow_source["sourceActions"],
                "active_actions":[line.strip() for line in allowed_acl.splitlines() if line]})
        a_pid = json.loads(guest(router, "ubus call service list '{\"name\":\"easytier-manager\"}'"))['easytier-manager']['instances']['net_a']['pid']

        cross_route = guest(peer, "ip route replace 10.145.0.99/32 dev et_peer_a && ip route get 10.145.0.99")
        router_b_route = guest(router, "ip route get 10.145.0.99; cat /proc/sys/net/ipv4/ip_forward")
        cross_route_plain = re.sub(r"\x1b\[[0-9;]*m", "", cross_route)
        router_b_route_plain = re.sub(r"\x1b\[[0-9;]*m", "", router_b_route)
        tx_before = guest(router, "ip -s link show dev et_net_b | awk '/TX:/ {getline; print $2; exit}'").strip()
        cross_network = guest(peer, "ping -c 2 -W 1 10.145.0.99 >/tmp/cross-network.log 2>&1; rc=$?; cat /tmp/cross-network.log; echo ping_rc=$rc")
        time.sleep(1)
        tx_after = guest(router, "ip -s link show dev et_net_b | awk '/TX:/ {getline; print $2; exit}'").strip()
        lan_result = common.run_in_peer_root("ordinary", ["ping", "-c", "2", "-W", "1", "10.144.0.2"], timeout=10)
        wan_positive = guest(router, "ping -c 1 -W 1 198.51.100.20 >/tmp/wan-positive.log 2>&1; rc=$?; cat /tmp/wan-positive.log; echo ping_rc=$rc")
        guest(router, """nft add table inet etm_lab
nft 'add chain inet etm_lab output { type filter hook output priority -20; policy accept; }'
ip route replace 203.0.113.250/32 via 198.51.100.20 dev eth1
nft 'add rule inet etm_lab output oifname "eth1" ip daddr 203.0.113.250 icmp type echo-request counter drop'
""")
        wan_blocked = guest(router, "ping -c 2 -W 1 203.0.113.250 >/tmp/wan-blocked.log 2>&1; rc=$?; cat /tmp/wan-blocked.log; echo ping_rc=$rc; nft list chain inet etm_lab output")
        time.sleep(1)
        lan_capture_path = WORK / "logs/router-lan-icmp.capture"
        wan_capture_path = WORK / "logs/router-wan-icmp.capture"
        lan_capture = lan_capture_path.read_text(errors="replace") if lan_capture_path.exists() else ""
        wan_capture = wan_capture_path.read_text(errors="replace") if wan_capture_path.exists() else ""
        record("forwarding from A into B is denied by separate native firewall zones", "dev et_peer_a" in cross_route_plain and
               "dev et_net_b" in router_b_route_plain and "10.145.0.99" in router_b_route_plain and "ping_rc=1" in cross_network and
               "100% packet loss" in cross_network and tx_before == tx_after,
               {"peer_route":cross_route_plain,"router_route":router_b_route_plain,"result":cross_network[-500:],
                "b_tun_tx_packets_before":tx_before,"b_tun_tx_packets_after":tx_after})
        record("ordinary LAN client cannot forward into EasyTier A", lan_result.returncode != 0 and
               "10.144.0.2" in lan_capture and "192.168.5.92" in lan_capture,
               {"ping_rc":lan_result.returncode,"ping":(lan_result.stdout + lan_result.stderr)[-250:],"capture":lan_capture[-1600:]})
        wan_counter = re.search(r"counter packets ([0-9]+)", wan_blocked)
        record("local WAN capture sees only synthetic control and confirms blocked RFC 5737 traffic",
               "198.51.100.20" in wan_positive and "ping_rc=1" in wan_blocked and
               wan_counter is not None and int(wan_counter.group(1)) >= 1 and
               "198.51.100.10" in wan_capture and "198.51.100.20" in wan_capture and "203.0.113.250" not in wan_capture,
               {"control":wan_positive[-250:],"blocked":wan_blocked[-500:],"capture":wan_capture[-1600:]})

        # Keep A probes running for the full B transaction so the checks overlap the restart window.
        guest(peer, """rm -f /tmp/a-during-b.log /tmp/a-during-b.stop
cat >/tmp/a-during-b.sh <<'EOF'
while [ ! -e /tmp/a-during-b.stop ]; do
  started=$(date +%s)
  if ping -q -c 1 -W 2 10.144.0.1 >/tmp/a-during-b-last.log 2>&1; then rc=0; else rc=$?; fi
  printf '%s %s ' "$started" "$rc" >>/tmp/a-during-b.log
  grep -o '[0-9][0-9]*% packet loss' /tmp/a-during-b-last.log >>/tmp/a-during-b.log || true
  printf '\\n' >>/tmp/a-during-b.log
  sleep 1
done
EOF
chmod 0700 /tmp/a-during-b.sh
/tmp/a-during-b.sh >/dev/null 2>&1 </dev/null &
echo $! >/tmp/a-during-b.pid
""")
        time.sleep(2)
        ping_window_start = int(guest(peer, "date +%s").strip().splitlines()[-1])
        edit_b = json_result(browser.code("""async page => {
  await page.locator('#etm-picker').selectOption('net_b');
  await page.locator('#etm-load-source').click();
  await page.locator('#etm-hostname').fill('accept-b-updated');
  await page.locator('#etm-status').evaluate(el => { el.textContent = 'pending'; });
  await page.locator('#etm-apply').click();
  await page.waitForFunction(() => {
    const status = document.querySelector('#etm-status');
    return status?.classList.contains('alert-message-error') || ['Configuration applied.', '配置已应用。'].includes(status?.innerText);
  }, null, {timeout:60000});
  return JSON.stringify({status:await page.locator('#etm-status').innerText(), failed:await page.locator('#etm-status').evaluate(el => el.classList.contains('alert-message-error'))});
}""", "edit-b.js", timeout=80))
        ping_window_end = int(guest(peer, "date +%s").strip().splitlines()[-1])
        ping_finish = guest(peer, "touch /tmp/a-during-b.stop; for n in $(seq 1 10); do kill -0 \"$(cat /tmp/a-during-b.pid)\" 2>/dev/null || break; sleep 1; done; cat /tmp/a-during-b.log", timeout=20)
        after_b = json.loads(guest(router, "ubus call service list '{\"name\":\"easytier-manager\"}'"))['easytier-manager']['instances']
        after_a_pid = after_b.get('net_a', {}).get('pid')
        after_b_pid = after_b.get('net_b', {}).get('pid')
        manager_log_b = guest(router, "logread | grep -Ei 'rpcd|procd|easytier-manager' | tail -n 60")
        tun_b_after = guest(router, "ip tuntap show dev et_net_b 2>&1; ip -o -4 addr show dev et_net_b 2>&1")
        samples_during_apply = [line for line in ping_finish.splitlines()
                                if len(line.split()) >= 3 and ping_window_start <= int(line.split()[0]) <= ping_window_end]
        all_a_probes_succeeded = bool(samples_during_apply) and all("0% packet loss" in line for line in samples_during_apply)
        record("B Apply replaces only B while A PID and live traffic remain stable",
               not edit_b["failed"] and after_a_pid == a_pid and
               after_b_pid != b_pid and all_a_probes_succeeded,
               {"apply":edit_b["status"],"instances":after_b,"manager_log":manager_log_b,"tun_before":tun_b_before,"tun_after":tun_b_after,
                "a_pid_stable":after_a_pid == a_pid,
                "b_pid_changed":after_b_pid != b_pid,"ping_window":[ping_window_start,ping_window_end],
                "successful_a_samples_during_apply":samples_during_apply,
                "continuous_a_ping_log":ping_finish})

        invalid_restore = guest(router, """set -eu
cp /etc/easytier-manager/active/net_b.toml /etc/easytier-manager/recovery-before-invalid-restore-active.toml
cp /etc/easytier-manager/drafts/net_b.toml /etc/easytier-manager/recovery-before-invalid-restore-draft.toml
cp /etc/easytier-manager/last_good/net_b.toml /etc/easytier-manager/recovery-before-invalid-restore-good.toml
chmod 0600 /etc/easytier-manager/recovery-before-invalid-restore-*.toml
printf '\\ninvalid = [\\n' >> /etc/easytier-manager/last_good/net_b.toml
reply=$(ubus call luci.easytier-manager restore '{"id":"net_b"}')
mv /etc/easytier-manager/recovery-before-invalid-restore-good.toml /etc/easytier-manager/last_good/net_b.toml
printf 'invalid-restore-reply-start\\n%s\\ninvalid-restore-reply-end\\n' "$reply"
if cmp -s /etc/easytier-manager/active/net_b.toml /etc/easytier-manager/recovery-before-invalid-restore-active.toml; then echo active-unchanged; else echo active-changed; fi
if cmp -s /etc/easytier-manager/drafts/net_b.toml /etc/easytier-manager/recovery-before-invalid-restore-draft.toml; then echo draft-unchanged; else echo draft-changed; fi
rm -f /etc/easytier-manager/recovery-before-invalid-restore-active.toml /etc/easytier-manager/recovery-before-invalid-restore-draft.toml
""")
        invalid_restore_json = marked_json(invalid_restore, "invalid-restore-reply-start", "invalid-restore-reply-end")
        record("invalid last-good restore reports validation failure and preserves active and draft",
               invalid_restore_json.get("ok") is False and
               invalid_restore_json.get("code") == "restore_validation_failed" and
               invalid_restore_json.get("details", {}).get("cause") == "invalid_toml" and
               invalid_restore_json.get("details", {}).get("rollback_completed") is True and
               "active-unchanged" in invalid_restore and "draft-unchanged" in invalid_restore,
               {"reply":invalid_restore_json,"active_unchanged":"active-unchanged" in invalid_restore,
                "draft_unchanged":"draft-unchanged" in invalid_restore})
        guest(router, """set -eu
cp /etc/easytier-manager/last_good/net_b.toml /etc/easytier-manager/recovery-before-ui-invalid-restore.toml
chmod 0600 /etc/easytier-manager/recovery-before-ui-invalid-restore.toml
printf '\\ninvalid = [\\n' >> /etc/easytier-manager/last_good/net_b.toml
""")
        ui_invalid_restore = json_result(browser.code("""async page => {
  await page.evaluate(() => { window.confirm = () => true; });
  await page.locator('#etm-status').evaluate(el => { el.textContent = 'pending'; });
  await page.locator('#etm-restore').click();
  await page.waitForFunction(() => document.querySelector('#etm-status')?.classList.contains('alert-message-error'), null, {timeout:30000});
  return JSON.stringify({error:await page.locator('#etm-status').innerText(), failed:await page.locator('#etm-status').evaluate(el => el.classList.contains('alert-message-error'))});
}""", "invalid-restore-ui.js", timeout=45))
        guest(router, "mv /etc/easytier-manager/recovery-before-ui-invalid-restore.toml /etc/easytier-manager/last_good/net_b.toml")
        record("browser keeps the localized restore error after refreshing status",
               ui_invalid_restore["failed"] and "无法校验上一可用配置" in ui_invalid_restore["error"],
               ui_invalid_restore)

        # The prior active version is the last-good recovery target.
        restore = json_result(browser.code("""async page => {
  await page.evaluate(() => { window.confirm = () => true; });
  await page.locator('#etm-status').evaluate(el => { el.textContent = 'pending'; });
  await page.locator('#etm-restore').click();
  await page.waitForFunction(() => (document.querySelector('#etm-status')?.innerText || '') !== 'pending', null, {timeout:60000});
  return JSON.stringify({status:await page.locator('#etm-status').innerText(), failed:await page.locator('#etm-status').evaluate(el => el.classList.contains('alert-message-error'))});
}""", "restore-b.js", timeout=80))
        old_b = guest(router, "sed -n '/^hostname =/p' /etc/easytier-manager/active/net_b.toml || true")
        preserved_draft = guest(router, "sed -n '/^hostname =/p' /etc/easytier-manager/drafts/net_b.toml || true")
        record("B restore returns to the previous known-good config and keeps its draft",
               not restore["failed"] and old_b.strip() == 'hostname = "openwrt"' and
               preserved_draft.strip() == 'hostname = "accept-b-updated"',
               {"restore": restore["status"], "active_hostname": old_b.strip(),
                "draft_hostname":preserved_draft.strip()})
        second_restore = json_result(browser.code("""async page => {
  await page.evaluate(() => { window.confirm = message => { window.restoreConfirmation = message; return true; }; });
  await page.locator('#etm-status').evaluate(el => { el.textContent = 'pending'; });
  await page.locator('#etm-restore').click();
  await page.waitForFunction(() => (document.querySelector('#etm-status')?.innerText || '') !== 'pending', null, {timeout:60000});
  return JSON.stringify({status:await page.locator('#etm-status').innerText(),failed:await page.locator('#etm-status').evaluate(el => el.classList.contains('alert-message-error')),
    confirmation:await page.evaluate(() => window.restoreConfirmation)});
}""", "restore-b-second.js", timeout=80))
        toggled_b = guest(router, "sed -n '/^hostname =/p' /etc/easytier-manager/active/net_b.toml || true")
        retained_b = guest(router, "sed -n '/^hostname =/p' /etc/easytier-manager/drafts/net_b.toml || true")
        record("restore confirmation explains the recovery-copy swap and the next restore returns the prior active version",
               not second_restore["failed"] and toggled_b.strip() == 'hostname = "accept-b-updated"' and
               retained_b.strip() == 'hostname = "accept-b-updated"' and
               ("active config becomes the next recovery copy" in second_restore["confirmation"] or
                "当前已应用配置将成为下一份恢复副本" in second_restore["confirmation"]),
               {"status":second_restore["status"],"confirmation":second_restore["confirmation"],
                "active_hostname":toggled_b.strip(),"draft_hostname":retained_b.strip()})

        c_created = browser_create(browser, {"id":"net_c","label":"Synthetic C","name":"accept-c","secret":secret_c,
            "address":"10.146.0.1/24","device":"et_net_c","rpc_port":15903,"listen_port":11030,"peer":""})
        c_created["stun"] = browser_disable_stun(browser, "net_c")
        record("browser creates independent C without proxy or peer settings",
               not c_created["failed"] and c_created["picker"]["selected"] == "net_c", c_created)
        c_apply = browser_apply(browser, True)
        record("browser applies and starts no-peer C", c_apply["completed"] and not c_apply["failed"], c_apply)
        for action, expected in (("#etm-disable", False), ("#etm-enable", True)):
            browser.code(f"""async page => {{
  await page.evaluate(() => {{ window.confirm = () => true; document.querySelector('#etm-status').textContent = 'pending'; }});
  await page.locator('#etm-picker').selectOption('net_c');
  await page.locator('{action}').click();
  await page.waitForFunction(() => (document.querySelector('#etm-status')?.innerText || '') !== 'pending', null, {{timeout:50000}});
}}""", timeout=70)
            states = json.loads(guest(router, "ubus call service list '{\"name\":\"easytier-manager\"}'"))['easytier-manager']['instances']
            state = states.get("net_c", {})
            record("C " + ("enable" if expected else "disable") + " is isolated to C",
                   bool(state.get("running")) is expected, {"ui":browser.code("async page => await page.locator('#etm-status').innerText()"), "running":state.get("running")})
            tun_c = guest(router, "ip tuntap show dev et_net_c 2>&1; ip -o -4 addr show dev et_net_c 2>&1; ip -o link show dev et_net_c 2>&1")
            tun_c_plain = re.sub(r"\x1b\[[0-9;]*m", "", tun_c)
            if expected:
                record("reenabled C restores its TUN IPv4 address", "10.146.0.1/24" in tun_c_plain and "UP" in tun_c_plain, tun_c)
            else:
                record("disabled C keeps an addressless reusable TUN", "tun persist" in tun_c_plain and "inet " not in tun_c_plain and "state DOWN" in tun_c_plain, tun_c)
        owned_c = guest(router, "test \"$(cat /etc/easytier-manager/devices/et_net_c)\" = net_c && test \"$(cat /sys/class/net/et_net_c/ifalias)\" = easytier-manager:net_c && echo owned")
        record("C persistent TUN remains bound to C after disable and re-enable", owned_c.strip() == "owned", owned_c)

        # Duplicate listener ports are rejected before they can become active.
        dup = browser_create(browser, {"id":"net_d","label":"Synthetic D","name":"accept-d","secret":secret_c,
            "address":"10.147.0.1/24","device":"et_net_d","rpc_port":15904,"listen_port":11020,"peer":""})
        path_listener = json_result(browser.code("""async page => {
  const editor = page.locator('#etm-source');
  const source = await editor.inputValue();
  await editor.fill(source.replace('tcp://0.0.0.0:11020', 'ws://0.0.0.0:11020/')
    .replace('udp://0.0.0.0:11020', 'wss://0.0.0.0:11020/path'));
  await page.locator('#etm-status').evaluate(el => { el.textContent = 'pending'; });
  await page.locator('#etm-save').click();
  const status = page.locator('#etm-status');
  let message = '';
  let failed = false;
  for (let attempt = 0; attempt < 60; attempt++) {
    message = await status.innerText();
    failed = await status.evaluate(el => el.classList.contains('alert-message-error'));
    if (failed || ['Draft saved.', '草稿已保存。'].includes(message)) break;
    await page.waitForTimeout(250);
  }
  return JSON.stringify({saved:!failed,
    websocketPath:(await editor.inputValue()).includes('ws://0.0.0.0:11020/') && (await editor.inputValue()).includes('wss://0.0.0.0:11020/path')});
}""", "listener-path-edit.js", timeout=25))
        failed_apply = browser_apply(browser, True)
        duplicate_rpc = json.loads(guest(router, "ubus call luci.easytier-manager validate '{\"id\":\"net_d\"}'"))
        record("server rejects duplicate EasyTier listener port",
               path_listener["saved"] and path_listener["websocketPath"] and failed_apply["completed"] and failed_apply["failed"] and "监听端口" in failed_apply["status"] and
               duplicate_rpc.get("code") == "listener_port_conflict" and bool(duplicate_rpc.get("error")) and
               isinstance(duplicate_rpc.get("details"), dict),
               {"path_listener":path_listener,"browser":failed_apply,"rpc":duplicate_rpc})
        browser.code("async page => { await page.evaluate(() => { window.confirm = () => true; document.querySelector('#etm-status').textContent = 'pending'; }); await page.locator('#etm-delete').click(); await page.waitForFunction(() => document.querySelector('#etm-status')?.innerText !== 'pending'); }")

        guest(router, "ip tuntap add dev et_foreign mode tun user root && ip link set dev et_foreign alias acceptance-foreign && ip addr add 10.149.0.1/24 dev et_foreign && ip link set dev et_foreign up")
        foreign_before = guest(router, "ip tuntap show dev et_foreign; ip -o -4 addr show dev et_foreign; ip -o link show dev et_foreign")
        f_created = browser_create(browser, {"id":"net_f","label":"Synthetic foreign TUN","name":"accept-f","secret":secret_c,
            "address":"10.150.0.1/24","device":"et_foreign","rpc_port":15906,"listen_port":11050,"peer":""})
        f_created["stun"] = browser_disable_stun(browser, "net_f")
        f_apply = browser_apply(browser, True)
        record("manager refuses to start an instance on an unowned persistent TUN", f_apply["completed"] and
               f_apply["failed"], {"create":f_created["status"],"apply":f_apply["status"]})
        browser.code("""async page => {
  await page.evaluate(() => { window.confirm = () => true; document.querySelector('#etm-status').textContent = 'pending'; });
  await page.locator('#etm-picker').selectOption('net_f');
  await page.locator('#etm-delete').click();
  await page.waitForFunction(() => (document.querySelector('#etm-status')?.innerText || '') !== 'pending', null, {timeout:50000});
}""", "delete-foreign.js", timeout=70)
        foreign_after = guest(router, "ip tuntap show dev et_foreign; ip -o -4 addr show dev et_foreign; ip -o link show dev et_foreign; test ! -e /etc/easytier-manager/devices/et_foreign && echo no-manager-marker")
        foreign_before_plain = re.sub(r"\x1b\[[0-9;]*m", "", foreign_before)
        foreign_after_plain = re.sub(r"\x1b\[[0-9;]*m", "", foreign_after)
        foreign_preserved = all(value in foreign_before_plain and value in foreign_after_plain for value in
                                ("et_foreign: tun persist", "10.149.0.1/24", "alias acceptance-foreign"))
        record("deleting the rejected instance leaves the foreign TUN unchanged", foreign_preserved and
               "no-manager-marker" in foreign_after_plain and "et_foreign" not in foreign_after_plain.split("no-manager-marker", 1)[1],
               {"before":foreign_before_plain,"after":foreign_after_plain})

        e_created = browser_create(browser, {"id":"net_e","label":"Synthetic E","name":"accept-e","secret":secret_c,
            "address":"10.148.0.1/24","device":"et_net_e","rpc_port":15905,"listen_port":11040,"peer":""})
        e_created["stun"] = browser_disable_stun(browser, "net_e")
        record("browser creates independent E for owned-device deletion", not e_created["failed"], e_created)
        e_apply = browser_apply(browser, True)
        record("browser applies and enables E before deletion", e_apply["completed"] and not e_apply["failed"], e_apply)
        browser.code("""async page => {
  await page.evaluate(() => { window.confirm = () => true; document.querySelector('#etm-status').textContent = 'pending'; });
  await page.locator('#etm-picker').selectOption('net_e');
  await page.locator('#etm-delete').click();
  await page.waitForFunction(() => (document.querySelector('#etm-status')?.innerText || '') !== 'pending', null, {timeout:50000});
}""", timeout=70)
        e_rows = json.loads(guest(router, "ubus call luci.easytier-manager list '{}'"))["instances"]
        e_device = guest(router, "test ! -e /sys/class/net/et_net_e && test ! -e /etc/easytier-manager/devices/et_net_e && echo device-and-marker-absent")
        record("deleting E removes its managed Core, config and persistent TUN",
               not any(row["id"] == "net_e" for row in e_rows) and e_device.strip() == "device-and-marker-absent", {"rows":e_rows,"device":e_device})

        # Public status and diagnostics do not return config text or secrets.
        direct_diag = guest(router, "ubus call luci.easytier-manager diagnose '{\"id\":\"net_a\"}'", timeout=90)
        record("backend diagnostic returns an owned listener for A", '"listener_owned": true' in direct_diag, direct_diag[:4000])
        raw_stats = json.loads(guest(router, "/usr/bin/easytier-cli -p 127.0.0.1:15901 -o json stats prometheus", timeout=30))
        prometheus_text = raw_stats.get("prometheus_text") if isinstance(raw_stats, dict) else None
        record("EasyTier 2.7.0 JSON stats exposes prometheus_text",
               isinstance(prometheus_text, str) and len(prometheus_text) <= 131072,
               {"object":isinstance(raw_stats, dict), "prometheus_text_type":type(prometheus_text).__name__,
                "prometheus_text_length":len(prometheus_text) if isinstance(prometheus_text, str) else 0})
        diag = json_result(browser.code("""async page => {
  await page.locator('#etm-picker').selectOption('net_a');
  await page.locator('#etm-status').evaluate(el => { el.textContent = 'pending'; });
  await page.locator('#etm-diagnose').click();
  await page.waitForFunction(() => { const text = document.querySelector('#etm-status')?.innerText || ''; return !!text && text !== 'pending'; }, null, {timeout:60000});
  return JSON.stringify({status:await page.locator('#etm-status').innerText()});
}""", "diagnose-a.js", timeout=80))
        diag_status = diag["status"]
        diag_data = json.loads(direct_diag)
        diagnostic_errors = diag_data.get("diagnostic_errors", [])
        stats_metrics = diag_data.get("stats", [])
        metric_families = [
            "traffic_bytes_rx", "traffic_bytes_tx", "traffic_bytes_self_rx", "traffic_bytes_self_tx", "traffic_bytes_forwarded",
            "traffic_packets_rx", "traffic_packets_tx", "traffic_packets_self_rx", "traffic_packets_self_tx", "traffic_packets_forwarded"
        ]
        allowed_metrics = set(metric_families + [name + "_by_instance" for name in metric_families] + [
            "udp_fec_source_packets_tx", "udp_fec_source_bytes_tx", "udp_fec_repair_packets_tx", "udp_fec_repair_bytes_tx",
            "udp_fec_source_packets_rx", "udp_fec_source_bytes_rx", "udp_fec_repair_packets_rx", "udp_fec_repair_bytes_rx",
            "udp_fec_packets_recovered"
        ])
        stats_safe = isinstance(stats_metrics, list) and bool(stats_metrics) and all(
            isinstance(row, dict) and set(row) == {"name", "value"} and row.get("name") in allowed_metrics and
            isinstance(row.get("value"), str) and re.fullmatch(r"[0-9]{1,20}(?:\.[0-9]{1,6})?", row["value"])
            for row in stats_metrics)
        record("diagnostics expose allowlisted numeric stats without labels", stats_safe, stats_metrics)
        record("stats diagnostics use structured query errors and no longer report parser text",
               diag_data.get("listener_owned") is True and all(
                   isinstance(error, dict) and error.get("code") == "diagnostic_query_failed" and
                   isinstance(error.get("error"), str) and isinstance(error.get("details"), dict)
                   for error in diagnostic_errors),
               diagnostic_errors)
        record("browser diagnostics are rendered with global LuCI translations",
               "状态" in diag_status and "就绪状态" in diag_status and "流量指标" in diag_status,
               diag_status[:3000])
        rpc_public = guest(router, "ubus call luci.easytier-manager list '{}' && ubus call luci.easytier-manager diagnose '{\"id\":\"net_a\"}'")
        serialized = json.dumps(diag_data, ensure_ascii=False) + rpc_public
        record("diagnostics are PID-bound and redact source, Core config and test secrets",
               diag_data.get("listener_owned") is True and "network_secret" not in serialized and all(s not in serialized for s in (secret_a, secret_b, secret_c)), diag_data)

        stun_probe = guest(router, """set -eu
cp -p /usr/bin/easytier-cli /tmp/easytier-cli-real
restore_cli() {
  rm -f /usr/bin/easytier-cli
  mv /tmp/easytier-cli-real /usr/bin/easytier-cli
}
trap restore_cli EXIT
cat >/usr/bin/easytier-cli <<'EOF'
#!/bin/sh
printf '%s\\n' "$@" >/tmp/easytier-stun-args
printf '{"udp_nat_type":"Restricted","tcp_nat_type":"Symmetric"}\\n'
EOF
chmod 0755 /usr/bin/easytier-cli
positive=$(ubus call luci.easytier-manager stun '{}')
printf 'stun-positive-start\\n%s\\nstun-positive-end\\n' "$positive"
if grep -Fxq -- '-o' /tmp/easytier-stun-args && grep -Fxq json /tmp/easytier-stun-args && grep -Fxq stun /tmp/easytier-stun-args && ! grep -Fxq -- '-p' /tmp/easytier-stun-args; then echo global-cli-args; else echo selected-rpc-args; fi
restore_cli
trap - EXIT
""")
        stun_positive = marked_json(stun_probe, "stun-positive-start", "stun-positive-end")
        record("global STUN probe dispatches without selecting a running manager network",
               "global-cli-args" in stun_probe and stun_positive.get("ok") is True and
               stun_positive.get("result", {}).get("udp_nat_type") == "Restricted",
               {"result":stun_positive,"global_args":"global-cli-args" in stun_probe})

        legacy_secret = "synthetic-legacy-" + secrets.token_hex(12)
        legacy_source = build_toml("legacy-net", "10.148.0.1", "legacy-net", legacy_secret,
                                   dev_name="et_legacy", socket_mark=None, listen_port=11040)
        router.put_file("/etc/easytier/config.toml", legacy_source, "0600")
        legacy = json_result(browser.code("""async page => {
  await page.locator('#etm-picker').selectOption('net_a');
  await page.locator('#etm-status').evaluate(el => { el.textContent = 'pending'; });
  await page.locator('#etm-import').click();
  await page.waitForFunction(() => (document.querySelector('#etm-status')?.innerText || '') !== 'pending', null, {timeout:10000});
  const source = await page.locator('#etm-source').inputValue();
  return JSON.stringify({loaded:source.includes('legacy-net'),secretPresent:source.includes('synthetic-legacy-'),status:await page.locator('#etm-status').innerText()});
}""", "legacy-import.js", timeout=20))
        record("fixed-path legacy import loads only the explicit browser editor", legacy["loaded"] and legacy["secretPresent"] and legacy_secret not in legacy["status"])

        # Keep live diagnostic and source data in the page, then verify privacy clears both state and DOM.
        privacy = json_result(browser.code("""async page => {
  await page.evaluate(() => { window.confirm = () => true; Object.defineProperty(navigator, 'clipboard', {configurable:true, value:{writeText:async value => { window.etmCopiedStatus = value; }}}); });
  await page.locator('#etm-status').evaluate(el => { el.textContent = 'pending'; });
  await page.locator('#etm-diagnose').click();
  await page.waitForFunction(() => (document.querySelector('#etm-status')?.innerText || '') !== 'pending', null, {timeout:60000});
  await page.locator('#etm-privacy').click();
  await page.locator('#etm-copy').click();
  await page.waitForFunction(() => typeof window.etmCopiedStatus === 'string', null, {timeout:5000});
  const copied = JSON.parse(await page.evaluate(() => window.etmCopiedStatus));
  return JSON.stringify({
    sourceHidden:await page.locator('#etm-source').isHidden(),
    sourceCleared:await page.locator('#etm-source').inputValue()==='',
    peerCleared:await page.locator('textarea').evaluateAll(nodes => nodes.filter(el => el.id !== 'etm-source').every(el => el.value === '')),
    settingsHidden:await page.locator('#etm-name').evaluate(el => el.closest('section')?.hidden === true),
    aclCleared:await page.locator('[data-chain]').count()===0,
    createIdCleared:await page.locator('#etm-create-id').inputValue()==='',
    createSecretCleared:await page.locator('#etm-create-secret').inputValue()==='',
    diagnosisCleared:copied.diagnosis===null,
    secretInBody:(await page.locator('body').innerText()).includes('synthetic-'),
    secretInCopy:JSON.stringify(copied).includes('synthetic-'),
    addressInCopy:JSON.stringify(copied).includes('10.148.0.1')
  });
}""", "privacy.js", timeout=30))
        record("privacy mode clears editor, structured fields, diagnostics, and copied secrets",
               privacy["sourceHidden"] and privacy["sourceCleared"] and privacy["peerCleared"] and
               privacy["settingsHidden"] and privacy["aclCleared"] and privacy["createIdCleared"] and
               privacy["createSecretCleared"] and privacy["diagnosisCleared"] and
               not privacy["secretInBody"] and not privacy["secretInCopy"] and not privacy["addressInCopy"], privacy)
        browser.code("""async page => {
  await page.locator('#etm-status').evaluate(el => { el.textContent = 'pending'; });
  await page.locator('#etm-privacy').click();
  await page.waitForFunction(() => (document.querySelector('#etm-status')?.innerText || '') !== 'pending', null, {timeout:15000});
}""", "leave-privacy-mode.js", timeout=25)

        d_created = browser_create(browser, {"id":"net_d","label":"Synthetic D","name":"accept-d","secret":secret_c,
            "address":"10.151.0.1/24","device":"et_net_d","rpc_port":15904,"listen_port":11060,"peer":""})
        d_created["stun"] = browser_disable_stun(browser, "net_d")
        d_apply = browser_apply(browser, True)
        record("browser creates a fourth isolated network for resource sampling", d_apply["completed"] and
               not d_apply["failed"] and not d_created["failed"],
               {"create":d_created["status"],"apply":d_apply["status"]})

        guest(router, """set -eu
mkdir -p /etc/easytier-manager/pending/net_c
cp /etc/easytier-manager/active/net_c.toml /etc/easytier-manager/recovery-reference-net_c.toml
cp /etc/easytier-manager/drafts/net_c.toml /etc/easytier-manager/recovery-reference-draft-net_c.toml
chmod 0600 /etc/easytier-manager/recovery-reference-net_c.toml /etc/easytier-manager/recovery-reference-draft-net_c.toml
cp /etc/easytier-manager/recovery-reference-net_c.toml /etc/easytier-manager/pending/net_c/active.toml
cp /etc/easytier-manager/recovery-reference-draft-net_c.toml /etc/easytier-manager/pending/net_c/draft.toml
cp /etc/easytier-manager/last_good/net_c.toml /etc/easytier-manager/pending/net_c/last_good.toml
touch /etc/easytier-manager/pending/net_c/had_active /etc/easytier-manager/pending/net_c/had_draft /etc/easytier-manager/pending/net_c/had_last_good
chmod 0600 /etc/easytier-manager/pending/net_c/active.toml /etc/easytier-manager/pending/net_c/draft.toml /etc/easytier-manager/pending/net_c/last_good.toml
draft_revision=$(uci -q get easytier_manager.net_c.draft_revision)
active_revision=$(uci -q get easytier_manager.net_c.active_revision)
printf '{"id":"net_c","files":["active","draft","last_good"],"had_section":true,"display_name":"Synthetic C","enabled":true,"rpc_port":15903,"draft_revision":%s,"active_revision":%s}\\n' "$draft_revision" "$active_revision" > /etc/easytier-manager/pending/net_c/transaction.json
chmod 0600 /etc/easytier-manager/pending/net_c/transaction.json
printf 'interrupted candidate\\n' > /etc/easytier-manager/active/net_c.toml
printf 'interrupted candidate draft\\n' > /etc/easytier-manager/drafts/net_c.toml
chmod 0600 /etc/easytier-manager/active/net_c.toml
chmod 0600 /etc/easytier-manager/drafts/net_c.toml
uci set easytier_manager.net_c.enabled=0
uci commit easytier_manager
sync
""")
        router.q.kill(signal.SIGKILL)
        router.q.close(force=True)
        router.q = None
        router.start()
        recovery = guest(router, """for n in $(seq 1 60); do
  if test ! -e /etc/easytier-manager/pending/net_c && test "$(uci -q get easytier_manager.net_c.enabled)" = 1; then break; fi
  sleep 1
done
if test -e /etc/easytier-manager/pending/net_c; then echo pending-present; else echo pending-absent; fi
if cmp -s /etc/easytier-manager/active/net_c.toml /etc/easytier-manager/recovery-reference-net_c.toml; then echo active-restored-exact; else echo active-restore-mismatch; fi
if cmp -s /etc/easytier-manager/drafts/net_c.toml /etc/easytier-manager/recovery-reference-draft-net_c.toml; then echo draft-restored-exact; else echo draft-restore-mismatch; fi
printf 'enabled='; uci -q get easytier_manager.net_c.enabled || true
for n in $(seq 1 60); do
  if ip tuntap show dev et_net_c 2>/dev/null | grep -q 'persist' && test "$(cat /sys/class/net/et_net_c/ifalias 2>/dev/null)" = 'easytier-manager:net_c'; then break; fi
  sleep 1
done
if ip tuntap show dev et_net_c 2>/dev/null | grep -q 'persist'; then echo tun-persistent; else echo tun-missing; fi
if test "$(cat /sys/class/net/et_net_c/ifalias 2>/dev/null)" = 'easytier-manager:net_c'; then echo tun-owned; else echo tun-owner-mismatch; fi
""", timeout=90)
        recovered_c = {}
        for _ in range(60):
            recovered_list = json.loads(guest(router, "ubus call luci.easytier-manager list '{}'"))
            recovered_c = next((row for row in recovered_list["instances"] if row["id"] == "net_c"), {})
            if recovered_c.get("running") is True and recovered_c.get("local_ready") is True:
                break
            time.sleep(1)
        record("unclean power loss restores active and draft before starting C",
               "active-restored-exact" in recovery and "draft-restored-exact" in recovery and
               "pending-absent" in recovery and "enabled=1" in recovery and
               "tun-persistent" in recovery and "tun-owned" in recovery and
               recovered_c.get("running") is True and recovered_c.get("local_ready") is True,
               {"recovery":recovery,"manager_state":recovered_c})
        guest(router, "rm -f /etc/easytier-manager/recovery-reference-net_c.toml /etc/easytier-manager/recovery-reference-draft-net_c.toml")

        guest(router, """set -eu
mkdir -p /etc/easytier-manager/pending/net_c
cp /etc/easytier-manager/active/net_c.toml /etc/easytier-manager/recovery-reference-committed-net_c.toml
cp /etc/easytier-manager/recovery-reference-committed-net_c.toml /etc/easytier-manager/pending/net_c/active.toml
touch /etc/easytier-manager/pending/net_c/had_active
chmod 0600 /etc/easytier-manager/pending/net_c/active.toml /etc/easytier-manager/recovery-reference-committed-net_c.toml
draft_revision=$(uci -q get easytier_manager.net_c.draft_revision)
active_revision=$(uci -q get easytier_manager.net_c.active_revision)
printf '{"id":"net_c","files":["active","last_good"],"had_section":true,"display_name":"Synthetic C","enabled":true,"rpc_port":15903,"draft_revision":%s,"active_revision":%s}\\n' "$draft_revision" "$active_revision" > /etc/easytier-manager/pending/net_c/transaction.json
printf '1\\n' > /etc/easytier-manager/pending/net_c/committed
chmod 0600 /etc/easytier-manager/pending/net_c/transaction.json /etc/easytier-manager/pending/net_c/committed
printf '\\n# committed transaction candidate\\n' >> /etc/easytier-manager/active/net_c.toml
sync
""")
        router.q.kill(signal.SIGKILL)
        router.q.close(force=True)
        router.q = None
        router.start()
        committed_recovery = guest(router, """for n in $(seq 1 60); do
  if test ! -e /etc/easytier-manager/pending/net_c; then break; fi
  sleep 1
done
if test ! -e /etc/easytier-manager/pending/net_c; then echo committed-pending-cleaned; else echo committed-pending-present; fi
if grep -q 'committed transaction candidate' /etc/easytier-manager/active/net_c.toml; then echo committed-active-preserved; else echo committed-active-reverted; fi
""", timeout=90)
        committed_c = {}
        for _ in range(60):
            committed_list = json.loads(guest(router, "ubus call luci.easytier-manager list '{}'"))
            committed_c = next((row for row in committed_list["instances"] if row["id"] == "net_c"), {})
            if committed_c.get("running") is True and committed_c.get("local_ready") is True:
                break
            time.sleep(1)
        record("boot cleanup keeps committed config and starts C", "committed-pending-cleaned" in committed_recovery and
               "committed-active-preserved" in committed_recovery and committed_c.get("running") is True and
               committed_c.get("local_ready") is True,
               {"recovery":committed_recovery,"manager_state":committed_c})
        guest(router, "rm -f /etc/easytier-manager/recovery-reference-committed-net_c.toml")

        orphan_before_rows = json.loads(guest(router, "ubus call luci.easytier-manager list '{}'"))["instances"]
        orphan_before_c = next(row for row in orphan_before_rows if row["id"] == "net_c")
        guest(router, """set -eu
mkdir -p /etc/easytier-manager/pending/net_c
cp /etc/easytier-manager/active/net_c.toml /etc/easytier-manager/orphan-cleanup-active-net_c.toml
cp /etc/easytier-manager/drafts/net_c.toml /etc/easytier-manager/orphan-cleanup-draft-net_c.toml
printf 'stale active backup that must not be replayed\\n' > /etc/easytier-manager/pending/net_c/active.toml
touch /etc/easytier-manager/pending/net_c/had_active /etc/easytier-manager/pending/net_c/committed
chmod 0600 /etc/easytier-manager/pending/net_c/*
""")
        orphan_rpc = json.loads(guest(router,
            "ubus call luci.easytier-manager set_label '{\"id\":\"missing_orphan_probe\",\"label\":\"probe\"}'"))
        orphan_cleanup = guest(router, """set -eu
if test ! -e /etc/easytier-manager/pending/net_c; then echo orphan-pending-cleaned; else echo orphan-pending-present; fi
if cmp -s /etc/easytier-manager/active/net_c.toml /etc/easytier-manager/orphan-cleanup-active-net_c.toml; then echo active-not-replayed; else echo active-replayed; fi
if cmp -s /etc/easytier-manager/drafts/net_c.toml /etc/easytier-manager/orphan-cleanup-draft-net_c.toml; then echo draft-preserved; else echo draft-changed; fi
rm -f /etc/easytier-manager/orphan-cleanup-active-net_c.toml /etc/easytier-manager/orphan-cleanup-draft-net_c.toml
""")
        orphan_after_rows = json.loads(guest(router, "ubus call luci.easytier-manager list '{}'"))["instances"]
        orphan_after_c = next(row for row in orphan_after_rows if row["id"] == "net_c")
        record("transaction-free pending remnants are cleaned without replay or restarting live C",
               all(marker in orphan_cleanup for marker in
                   ("orphan-pending-cleaned", "active-not-replayed", "draft-preserved")) and
               orphan_rpc.get("code") == "network_not_found" and
               orphan_before_c.get("pid") == orphan_after_c.get("pid") and orphan_after_c.get("running") is True,
               {"rpc":orphan_rpc,"cleanup":orphan_cleanup,"pid_before":orphan_before_c.get("pid"),
                "pid_after":orphan_after_c.get("pid"),"running_after":orphan_after_c.get("running")})

        measurements = []
        for active_count in (1, 2, 4):
            idle = resource_sample(router, active_count, False)
            light = resource_sample(router, active_count, True)
            measurements.extend([idle, light])
        resources_valid = all(item["start"]["pids"] and item["end"]["pids"] and
                              len(item["start"]["pids"]) == item["instances_expected"] and
                              len(item["end"]["pids"]) == item["instances_expected"] and
                              item["end"]["rss_kb"] > 0 and item["end"]["threads"] > 0 and
                              (item["load"] == "idle" or item["ping_loss"] == "0% packet loss")
                              for item in measurements)
        record("candidate Core memory and CPU are measured idle and under light load at 1/2/4 instances",
               resources_valid, measurements)

        firewall_after = guest(router, "uci export firewall")
        record("manager does not alter native firewall configuration", firewall_after == firewall_before)
        backup = guest(router, "sysupgrade -b /tmp/easytier-manager-backup.tar.gz && tar -tzf /tmp/easytier-manager-backup.tar.gz | sort")
        backup_expected = ["etc/config/easytier_manager"]
        for directory in ("active", "drafts", "last_good"):
            backup_expected.extend(f"etc/easytier-manager/{directory}/net_{x}.toml" for x in "abc")
        backup_expected.extend(f"etc/easytier-manager/devices/et_net_{x}" for x in "abcd")
        missing_backup_paths = [path for path in backup_expected if path not in backup.splitlines()]
        record("sysupgrade backup includes UCI, drafts, active, recovery copies, and device ownership",
               not missing_backup_paths, {"missing":missing_backup_paths,"archive_paths":backup.splitlines()})

        before_restore_c = json.loads(guest(router, "ubus call luci.easytier-manager list '{}'"))["instances"]
        before_restore_c = next(row for row in before_restore_c if row["id"] == "net_c")
        guest(router, "uci set easytier_manager.net_c.display_name='Changed after backup' && uci commit easytier_manager && rm -f /etc/easytier-manager/active/net_c.toml")
        guest(router, "sysupgrade -r /tmp/easytier-manager-backup.tar.gz")
        restored = json.loads(guest(router, "ubus call luci.easytier-manager list '{}'"))
        restored_c = next(row for row in restored["instances"] if row["id"] == "net_c")
        restored_mode = guest(router, "ls -l /etc/easytier-manager/active/net_c.toml | awk '{print substr($1,2) \" : \" $3 \" : \" $4}'")
        restored_draft = guest(router, "test -s /etc/easytier-manager/drafts/net_c.toml && echo draft-restored")
        record("sysupgrade restore recovers dynamic UCI and root-only active config",
               restored_c["label"] == "Synthetic C" and restored_mode.strip() == "rw------- : root : root" and
               restored_c.get("enabled") is True and restored_c.get("running") is True and
               restored_c.get("local_ready") is True and "draft-restored" in restored_draft and
               restored_c.get("draft_revision") == before_restore_c.get("draft_revision"),
               {"restored":restored_c,"mode":restored_mode.strip(),"draft":restored_draft,
                "previous_draft_revision":before_restore_c.get("draft_revision")})

        image_server = start_peer_bg("admin", ["python3", "-m", "http.server", "8080", "--bind", "192.168.5.91",
            "--directory", str(common.CANDIDATE_IMG_GZ.parent)], WORK / "logs/firmware-http.log")
        image_url = "http://192.168.5.91:8080/" + common.CANDIDATE_IMG_GZ.name
        guest(router, f"wget -q -O /tmp/easytier-candidate.img.gz {image_url} && test -s /tmp/easytier-candidate.img.gz", timeout=90)
        router.cmd("true")
        router.q.expect(r"root@[^#]+#", timeout=15)
        router.q.sendline("sysupgrade /tmp/easytier-candidate.img.gz")
        router.wait_boot(wait_lan=True, timeout=300)
        rebooted = {"instances": []}
        for _ in range(60):
            rebooted = json.loads(guest(router, "ubus call luci.easytier-manager list '{}'", timeout=60))
            running_rows = {row["id"]:row for row in rebooted["instances"] if row["running"] is True}
            reboot_ids = set(running_rows)
            expected_reboot_ids = {"net_a", "net_b", "net_c", "net_d"}
            if expected_reboot_ids.issubset(reboot_ids) and all(running_rows[id].get("local_ready") is True for id in expected_reboot_ids):
                break
            time.sleep(1)
        ping_after_upgrade = guest(router, "ping -c 3 -W 2 10.144.0.2", timeout=30)
        ping_b_after_upgrade = guest(router, "ping -c 3 -W 2 10.145.0.2", timeout=30)
        record("real same-version sysupgrade cold-boots all enabled manager instances and preserves A traffic",
               expected_reboot_ids.issubset(reboot_ids) and
               all(running_rows[id].get("local_ready") is True for id in expected_reboot_ids) and
               "0% packet loss" in ping_after_upgrade and "0% packet loss" in ping_b_after_upgrade,
               {"running_ids":sorted(reboot_ids),"local_ready":{id:running_rows[id].get("local_ready") for id in expected_reboot_ids if id in running_rows},
                "a_ping_loss_zero":"0% packet loss" in ping_after_upgrade,
                "b_ping_loss_zero":"0% packet loss" in ping_b_after_upgrade})

        result = {"suite":"easytier-manager-final-image","checks":checks,
                  "summary":{"passed":sum(row["result"]=="PASS" for row in checks),"failed":sum(row["result"]!="PASS" for row in checks),"complete":True}}
        (WORK / "results/implementation.json").write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n")
        print(json.dumps(result["summary"], ensure_ascii=False), flush=True)
    finally:
        if browser:
            browser.close()
        if image_server:
            image_server.terminate()
            try:
                image_server.wait(timeout=5)
            except Exception:
                image_server.kill()
                image_server.wait(timeout=5)
        peer.close()
        router.close()


if __name__ == "__main__":
    try:
        main()
    except Exception as error:
        failed = {"suite":"easytier-manager-final-image","checks":checks,
                  "summary":{"passed":sum(row["result"]=="PASS" for row in checks),"failed":1,"complete":False},
                  "failure":str(error)}
        (Path(os.environ["EASYTIER_ACCEPT_WORK"]) / "results/implementation.json").write_text(
            json.dumps(failed, ensure_ascii=False, indent=2) + "\n")
        raise
