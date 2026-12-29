#!/usr/bin/env python3
"""Fresh-image EasyTier manager acceptance in isolated OpenWrt guests."""

from __future__ import annotations

import json
import os
from pathlib import Path
import pexpect
import re
import secrets
import shlex
import signal
import sys
import time

REPO = Path(__file__).resolve().parents[4]
import common  # noqa: E402
import probes  # noqa: E402

WORK = Path(os.environ["EASYTIER_ACCEPT_WORK"]).resolve()
common.WORK = WORK
common.CANDIDATE_IMG_GZ = REPO / "bin/targets/x86/64/openwrt-x86-64-generic-ext4-combined-efi.img.gz"

from common import (  # noqa: E402
    AdminBrowser,
    GuestVM,
    configure_vm_network,
    copy_ovmf_vars,
    create_overlay_disk,
    prepare_raw_image,
    start_peer_bg,
    stop_peer_bg,
    wait_peer_http_ready,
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


def rpc_tokens(router: GuestVM, network_id: str) -> tuple[str, int]:
    rows = json.loads(guest(router, "ubus call luci.easytier-manager list '{}'"))["instances"]
    row = next(r for r in rows if r["id"] == network_id)
    return row["generation"], int(row["revision"])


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


EXPECTED_RPC_METHODS = {
    "list": set(),
    "get_source": {"id"},
    "validate": {"id", "source", "rpc_port", "expected_generation", "expected_revision"},
    "create": {"id", "label", "rpc_port", "source"},
    "apply": {"id", "source", "label", "expected_generation", "expected_revision"},
    "set_enabled": {"id", "enabled", "expected_generation", "expected_revision"},
    "set_label": {"id", "label", "expected_generation", "expected_revision"},
    "restore": {"id", "expected_generation", "expected_revision"},
    "preview_restore": {"id", "expected_generation", "expected_revision"},
    "restart": {"id", "expected_generation", "expected_revision"},
    "delete": {"id", "expected_generation", "expected_revision"},
    "diagnose": {"id"},
    "peer_summary": set(),
    "stun": set(),
}
EXPECTED_READ_METHODS = {"list", "diagnose", "peer_summary", "stun"}
EXPECTED_WRITE_METHODS = set(EXPECTED_RPC_METHODS) - EXPECTED_READ_METHODS
REMOVED_RPC_METHODS = {"save_draft", "import_legacy", "delete_last_good", "start_instance", "stop_instance"}


def parse_ubus_methods(raw: str):
    methods = {}
    for line in raw.splitlines():
        match = re.match(r'^\s*"([a-z_]+)"\s*:\s*\{(.*)\}\s*$', line)
        if match:
            methods[match.group(1)] = set(re.findall(r'"([^"]+)"\s*:', match.group(2)))
    return methods


def runtime_smoke_snapshot(router: GuestVM, expect_empty: bool):
    raw_methods = guest(router, "ubus -v list luci.easytier-manager")
    methods = parse_ubus_methods(raw_methods)
    first_raw = guest(router, "ubus call luci.easytier-manager list '{}'")
    second_raw = guest(router, "ubus call luci.easytier-manager list '{}'")
    first = json.loads(first_raw)
    second = json.loads(second_raw)
    acl = json.loads(guest(router, "cat /usr/share/rpcd/acl.d/luci-app-easytier-manager.json"))["luci-app-easytier-manager"]
    acl_read = set(acl["read"]["ubus"]["luci.easytier-manager"])
    acl_write = set(acl["write"]["ubus"]["luci.easytier-manager"])
    log_errors = guest(router, "logread 2>/dev/null | grep -Ei 'easytier-manager|undeclared variable|Reference error' | tail -n 30 || true")
    return {
        "methods": sorted(methods),
        "signatures": {name: sorted(args) for name, args in sorted(methods.items())},
        "methods_exact": methods == EXPECTED_RPC_METHODS,
        "acl_read": sorted(acl_read),
        "acl_write": sorted(acl_write),
        "acl_exact": acl_read == EXPECTED_READ_METHODS and acl_write == EXPECTED_WRITE_METHODS,
        "deleted_absent": not (set(methods) & REMOVED_RPC_METHODS) and
                          not (acl_read & REMOVED_RPC_METHODS) and not (acl_write & REMOVED_RPC_METHODS),
        "list_shape": isinstance(first, dict) and isinstance(first.get("instances"), list) and
                      isinstance(second, dict) and isinstance(second.get("instances"), list),
        "list_repeat_equal": first == second,
        "list_empty": first.get("instances") == [],
        "expect_empty": expect_empty,
        "list_rpc_errors": "undeclared variable" in log_errors or "Reference error" in log_errors,
        "raw_methods": probes.strip_ansi(raw_methods),
    }


def smoke_passed(snapshot: dict) -> bool:
    return (snapshot["methods_exact"] and snapshot["acl_exact"] and snapshot["deleted_absent"] and
            snapshot["list_shape"] and snapshot["list_repeat_equal"] and
            (not snapshot["expect_empty"] or snapshot["list_empty"]) and not snapshot["list_rpc_errors"])


def wait_for_manager_ready(router: GuestVM, timeout: int = 30):
    deadline = time.monotonic() + timeout
    last = None
    while time.monotonic() < deadline:
        try:
            last = runtime_smoke_snapshot(router, False)
            if smoke_passed(last) and last["methods"]:
                return last
        except Exception as error:
            last = {"error": str(error)[:400]}
        time.sleep(1)
    raise RuntimeError(f"manager RPC did not become ready after restart/reboot: {last}")


def ping_probe(vm: GuestVM, target: str, device: str, count: int, expect_success: bool, timeout: int = 30):
    route = guest(vm, f"ip route get {shlex.quote(target)}", timeout=15)
    route_ok = probes.route_uses_device(route, device)
    command = f"""rm -f /tmp/etm-ping-probe.log
if ping -I {shlex.quote(device)} -c {count} -W 2 {shlex.quote(target)} >/tmp/etm-ping-probe.log 2>&1; then rc=0; else rc=$?; fi
cat /tmp/etm-ping-probe.log
echo ping_rc=$rc
"""
    output = guest(vm, command, timeout=timeout)
    rc = probes.parse_ping_rc(output)
    ping_ok, detail = probes.ping_outcome(output, rc, count, expect_success)
    return {
        "ok": route_ok and ping_ok,
        "route_ok": route_ok,
        "route": probes.strip_ansi(route).strip(),
        "device": device,
        "ping_ok": ping_ok,
        "ping_rc": rc,
        "summary": probes.parse_ping(output),
        "detail": detail,
        "output": probes.strip_ansi(output)[-400:],
    }


def _recover_probe_console(vm: GuestVM) -> bool:
    recover = getattr(vm, "recover_console", None)
    if not callable(recover):
        return False
    try:
        return bool(recover())
    except Exception:
        return False


def _probe_guest_command(vm: GuestVM, command: str, timeout: int, phase: str):
    """Run one guest probe without converting a serial/executor timeout into success."""
    try:
        result = vm.cmd(command, timeout=timeout)
        return result, None
    except (pexpect.TIMEOUT, TimeoutError):
        resynchronized = _recover_probe_console(vm)
        return None, {
            "reason": "executor_timeout", "phase": phase,
            "timeout_seconds": timeout, "console_resynchronized": resynchronized,
        }
    except pexpect.EOF:
        resynchronized = _recover_probe_console(vm)
        return None, {
            "reason": "executor_eof", "phase": phase,
            "console_resynchronized": resynchronized,
        }
    except Exception as error:
        return None, {
            "reason": "executor_error", "phase": phase,
            "error_type": type(error).__name__,
            "console_resynchronized": _recover_probe_console(vm),
        }


def wait_route_ping(vm: GuestVM, target: str, device: str, timeout: int = 30):
    """Wait within one finite deadline for one exact ICMP/TUN probe to succeed.

    The guest loop is bounded by elapsed wall-clock time (not a fixed iteration
    count), and the host deadline and serial timeout have separate, finite
    failure outcomes. A timeout, routing error, executor failure or missing
    exit code is always a structured failure; it is never accepted as success.
    """
    started = time.monotonic()
    budget = max(1, int(timeout))
    deadline = started + budget
    route_timeout = max(1, min(15, int(deadline - time.monotonic())))
    route_cmd = f"ip route get {shlex.quote(target)}"
    route_res, route_failure = _probe_guest_command(vm, route_cmd, route_timeout, "route")
    if route_failure is not None:
        route_failure["elapsed_seconds"] = round(time.monotonic() - started, 3)
        return {
            "ok": False, "route_ok": False, "route": "", "device": device,
            "ping_ok": False, "ping_rc": None, "summary": None,
            "detail": route_failure, "output": "", "attempts": 0,
            "deadline_reached": False,
            "elapsed_seconds": route_failure["elapsed_seconds"],
        }
    route_plain = probes.strip_ansi(route_res.get("output", "")).strip()
    if route_res.get("rc") != 0:
        return {
            "ok": False, "route_ok": False, "route": route_plain, "device": device,
            "ping_ok": False, "ping_rc": None, "summary": None,
            "detail": {"reason": "route_command_failed", "route_rc": route_res.get("rc"),
                       "phase": "route"},
            "output": route_plain[-400:], "attempts": 0, "deadline_reached": False,
            "elapsed_seconds": round(time.monotonic() - started, 3),
        }
    route_ok = probes.route_uses_device(route_res.get("output", ""), device)
    if not route_ok:
        return {
            "ok": False, "route_ok": False, "route": route_plain,
            "device": device, "ping_ok": False, "ping_rc": None, "summary": None,
            "detail": {"reason": "route_device_mismatch"}, "output": "",
            "attempts": 0, "deadline_reached": False,
            "elapsed_seconds": round(time.monotonic() - started, 3),
        }
    remaining = max(1, int(deadline - time.monotonic()))
    command = f"""deadline=$(( $(date +%s) + {remaining} ))
attempts=0
timed_out=0
rc=1
while :; do
  attempts=$((attempts + 1))
  if ping -I {shlex.quote(device)} -c 1 -W 2 {shlex.quote(target)} >/tmp/etm-ping-probe.log 2>&1; then rc=0; else rc=$?; fi
  if [ "$rc" = 0 ]; then break; fi
  now=$(date +%s)
  if [ "$now" -ge "$deadline" ]; then timed_out=1; break; fi
  sleep 1
done
if [ "$rc" -ne 0 ] && [ "$(date +%s)" -ge "$deadline" ]; then timed_out=1; fi
cat /tmp/etm-ping-probe.log
echo ping_rc=$rc
echo ping_attempts=$attempts
echo ping_deadline_reached=$timed_out
"""
    guest_timeout = remaining + 10
    ping_res, ping_failure = _probe_guest_command(vm, command, guest_timeout, "ping")
    if ping_failure is not None:
        ping_failure["elapsed_seconds"] = round(time.monotonic() - started, 3)
        return {
            "ok": False, "route_ok": route_ok, "route": route_plain,
            "device": device, "ping_ok": False, "ping_rc": None, "summary": None,
            "detail": ping_failure, "output": "", "attempts": None,
            "deadline_reached": False,
            "elapsed_seconds": ping_failure["elapsed_seconds"],
        }
    output = ping_res.get("output", "")
    attempts_match = re.search(r"ping_attempts=([0-9]+)", probes.strip_ansi(output))
    attempts = int(attempts_match.group(1)) if attempts_match else None
    deadline_reached = re.search(r"ping_deadline_reached=1(?:\s|$)", probes.strip_ansi(output)) is not None
    rc = probes.parse_ping_rc(output)
    summary = probes.parse_ping(output)
    elapsed = round(time.monotonic() - started, 3)
    if ping_res.get("rc") != 0:
        return {
            "ok": False, "route_ok": route_ok, "route": route_plain,
            "device": device, "ping_ok": False, "ping_rc": rc, "summary": summary,
            "detail": {"reason": "ping_command_failed", "guest_rc": ping_res.get("rc"),
                       "phase": "ping"},
            "output": probes.strip_ansi(output)[-400:], "attempts": attempts,
            "deadline_reached": deadline_reached, "elapsed_seconds": elapsed,
        }
    ping_ok, detail = probes.ping_outcome(output, rc, 1, True)
    if not ping_ok and deadline_reached:
        outcome_reason = detail.get("reason")
        detail = {"reason": "probe_deadline_exceeded",
                  "outcome_reason": outcome_reason,
                  "rc": detail.get("rc"), "summary": detail.get("summary")}
    return {
        "ok": route_ok and ping_ok,
        "route_ok": route_ok,
        "route": route_plain,
        "device": device,
        "ping_ok": ping_ok,
        "ping_rc": rc,
        "summary": summary,
        "detail": detail,
        "output": probes.strip_ansi(output)[-400:],
        "attempts": attempts,
        "deadline_reached": deadline_reached,
        "elapsed_seconds": elapsed,
    }

def make_managed_source(network_id: str, hostname: str, name: str, secret: str, ipv4: str,
                        device: str, listen_port: int, rpc_port: int, peer_uris: list[str],
                        padding_comments: int = 0):
    def q(value: str):
        return json.dumps(value)
    peers = "".join(f"\n[[peer]]\nuri = {q(uri)}\n" for uri in peer_uris)
    padding = ""
    if padding_comments:
        padding = ("\n# " + ("x" * 180)) * padding_comments + "\n"
    return (
        "# EasyTier network config; change ACL defaults intentionally before enabling.\n"
        f"instance_name = {q(network_id)}\nhostname = {q(hostname)}\n"
        f"ipv4 = {q(ipv4)}\ndhcp = false\n"
        f"listeners = [{q(f'tcp://0.0.0.0:{listen_port}')}, {q(f'udp://0.0.0.0:{listen_port}')}]\n\n"
        f"[network_identity]\nnetwork_name = {q(name)}\nnetwork_secret = {q(secret)}\n\n"
        f"{peers}\n[secure_mode]\nenabled = true\n\n[flags]\nprivate_mode = true\nenable_ipv6 = false\nenable_encryption = true\n"
        f"dev_name = {q(device)}\naccept_dns = false\ndisable_upnp = true\n"
        "enable_kcp_proxy = false\nenable_quic_proxy = false\ndisable_kcp_input = true\ndisable_quic_input = true\n\n"
        "[[acl.acl_v1.chains]]\nname = \"inbound-default-deny\"\nchain_type = 1\nenabled = true\ndefault_action = 2\n\n"
        "[[acl.acl_v1.chains]]\nname = \"outbound-default-deny\"\nchain_type = 2\nenabled = true\ndefault_action = 2\n\n"
        "[[acl.acl_v1.chains]]\nname = \"forward-default-deny\"\nchain_type = 3\nenabled = true\ndefault_action = 2\n"
        + padding
    )


def decode_rpc_http_response(text: str):
    parsed = json.loads(text)
    if isinstance(parsed, dict) and isinstance(parsed.get("result"), list) and len(parsed["result"]) >= 2:
        payload = parsed["result"][1]
        if isinstance(payload, dict):
            return payload
    if isinstance(parsed, list):
        if len(parsed) >= 2 and isinstance(parsed[1], dict):
            return parsed[1]
        for item in parsed:
            if isinstance(item, dict) and isinstance(item.get("result"), list) and len(item["result"]) >= 2:
                payload = item["result"][1]
                if isinstance(payload, dict):
                    return payload
    return parsed


def _walk_json_values(value):
    if isinstance(value, dict):
        yield value
        for item in value.values():
            yield from _walk_json_values(item)
    elif isinstance(value, list):
        for item in value:
            yield from _walk_json_values(item)


def decode_rpc_request_body(body: str):
    """Parse a LuCI ubus HTTP request body or return enough safe facts to verify it."""
    try:
        parsed = json.loads(body)
    except Exception:
        return {"parsed": False, "bodyLength": len(body or ""), "body": (body or "")[:1000],
                "strings": [], "dicts": []}
    strings = []
    dicts = []

    def walk(value):
        if isinstance(value, dict):
            dicts.append(value)
            for item in value.values():
                walk(item)
        elif isinstance(value, list):
            for item in value:
                walk(item)
        elif isinstance(value, str):
            strings.append(value)
    walk(parsed)
    return {"parsed": True, "body": (body or "")[:1600], "strings": strings, "dicts": dicts}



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
        "[secure_mode]",
        "enabled = true",
        "",
        "[flags]",
        "private_mode = true",
        "enable_ipv6 = false",
        "enable_encryption = true",
        f'dev_name = "{device}"',
        "accept_dns = false",
        "disable_upnp = true",
        "enable_kcp_proxy = false",
        "enable_quic_proxy = false",
        "disable_kcp_input = true",
        "disable_quic_input = true",
        "",
    ])


def browser_unauth_check(browser: AdminBrowser):
    raw = browser.code("""async page => {
  const errors = [];
  page.on('pageerror', error => errors.push(error.message));
  await page.goto('http://192.168.5.1/cgi-bin/luci/admin/vpn/easytier-manager', {waitUntil:'networkidle'});
  return JSON.stringify({
    url:page.url(),
    passwordFields:await page.locator('input[name="luci_password"]').count(),
    usernameFields:await page.locator('input[name="luci_username"]').count(),
    managerRoot:await page.locator('#etm-root').count(),
    managerRows:await page.locator('#etm-overview-table tbody tr').count(),
    errors
  });
}""", "manager-unauth.js", timeout=45)
    return json_result(raw)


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
  await page.locator('#etm-overview-table, .etm-empty-card, #etm-new-join').first().waitFor({{timeout:20000}});
  return JSON.stringify({{url:page.url(),heading:await page.locator('h2').first().innerText(),errors}});
}}
""", "manager-login.js", timeout=60)
    return json_result(raw)


def browser_create(browser: AdminBrowser, values: dict):
    script = f"""
async page => {{
  const pageErrors = [];
  page.on('pageerror', error => pageErrors.push(error.message));
  await page.locator('#etm-new-join').click();
  await page.waitForFunction(() => document.body.classList.contains('modal-overlay-active') &&
    document.querySelector('#modal_overlay .modal #etm-create-id'), null, {{timeout:15000}});
  await page.locator('#modal_overlay .modal .etm-adv-details summary').click();
  await page.waitForFunction(() => document.querySelector('#modal_overlay .modal .etm-adv-details')?.open === true, null, {{timeout:10000}});
  await page.locator('#etm-create-id').fill({json.dumps(values['id'])});
  await page.locator('#etm-create-label').fill({json.dumps(values['label'])});
  await page.locator('#etm-create-name').fill({json.dumps(values['name'])});
  await page.locator('#etm-create-secret').fill({json.dumps(values['secret'])});
  await page.locator('#etm-create-ipv4').fill({json.dumps(values['address'])});
  await page.locator('#etm-create-device').fill({json.dumps(values['device'])});
  await page.locator('#etm-create-port').fill({json.dumps(str(values['rpc_port']))});
  await page.locator('#etm-create-listen-port').fill({json.dumps(str(values['listen_port']))});
  await page.locator('#etm-create-peer').fill({json.dumps(values.get('peer',''))});
  await page.locator('#etm-status').evaluate(el => {{ el.textContent = ''; el.classList.remove('alert-message-error'); }});
  await page.locator('#etm-create').click();
  await page.waitForFunction(() => {{
    const open = document.body.classList.contains('modal-overlay-active');
    const statusError = !!document.querySelector('#etm-status')?.classList.contains('alert-message-error');
    const inline = Array.from(document.querySelectorAll('#modal_overlay .modal .etm-banner-error'))
      .some(node => !node.hidden && getComputedStyle(node).display !== 'none' && node.textContent.trim().length > 0);
    return !open || statusError || inline;
  }}, null, {{timeout:30000}});
  await page.waitForFunction(() => {{
    const open = document.body.classList.contains('modal-overlay-active');
    const statusError = !!document.querySelector('#etm-status')?.classList.contains('alert-message-error');
    const ae = document.activeElement;
    return open || statusError || (ae && ae.id === 'etm-new-join');
  }}, null, {{timeout:5000}}).catch(() => {{}});
  const overlayOpen = await page.evaluate(() => document.body.classList.contains('modal-overlay-active'));
  const statusError = await page.locator('#etm-status').evaluate(el => el.classList.contains('alert-message-error')).catch(() => false);
  const inlineError = await page.locator('#modal_overlay .modal .etm-banner-error:not([hidden])').first().innerText().catch(() => '');
  const failed = overlayOpen && (statusError || inlineError.trim().length > 0);
  const status = await page.locator('#etm-status').innerText().catch(() => '');
  let selected = false;
  for (let attempt = 0; attempt < 40 && !failed; attempt++) {{
    selected = await page.locator('#etm-overview-table tbody tr').evaluateAll((nodes, id) =>
      nodes.some(node => node.textContent && node.textContent.includes(id)), {json.dumps(values['id'])});
    if (selected || overlayOpen) break;
    await page.waitForTimeout(150);
  }}
  const form = await page.locator('#etm-create-id').inputValue().catch(() => '');
  const focusId = await page.evaluate(() => document.activeElement?.id || '');
  const modalText = await page.locator('#modal_overlay .modal').innerText().catch(() => '');
  const overviewText = await page.locator('#etm-overview-table, .etm-empty-card').first().innerText().catch(() => '');
  return JSON.stringify({{status, failed, selected, formId:form, inlineError, overlayOpen, statusError,
    persistentModalCount:await page.locator('.modal').count(), focusId, pageErrors,
    modalText:modalText.slice(0,600), overviewText:overviewText.slice(0,500),
    url:page.url(),
    sourceVisible:await page.locator('#etm-toml-source').isVisible().catch(() => false)}});
}}
"""
    result = json_result(browser.code(script, f"create-{values['id']}.js", timeout=90))
    # Normalize to the v1-shaped dict the main flow expects.
    result["picker"] = {"selected": values["id"] if result.get("selected") else ""}
    result["form"] = {"id": result.get("formId", "")}
    return result


def browser_disable_stun(browser: AdminBrowser, id: str):
    raw = browser.code(f"""async page => {{
  await page.locator('[data-edit="{id}"]').click();
  await page.locator('#etm-tab-toml').click();
  await page.locator('#etm-toml-source').waitFor({{timeout:30000}});
  const editor = page.locator('#etm-toml-source');
  const source = await editor.inputValue();
  if (!source.includes('stun_servers = []')) {{
    await editor.fill('stun_servers = []\\nstun_servers_v6 = []\\n' + source);
    await page.locator('#etm-editor-save').click();
    await page.waitForFunction(() => !document.querySelector('#etm-editor-save'), null, {{timeout:30000}});
  }} else {{
    await page.locator('#etm-back-overview').click();
  }}
  return JSON.stringify({{status:(await page.locator('#etm-status').innerText().catch(() => ''))}});
}}""", "disable-stun.js", timeout=60)
    return json_result(raw)


def browser_modal_contract_tests(browser: AdminBrowser):
    raw = browser.code("""async page => {
  const results = {};
  results.initialNullLeaves = await page.locator('#etm-root').evaluate(root =>
    Array.from(root.querySelectorAll('*')).filter(el => !el.children.length && el.textContent.trim() === 'null').length);
  results.initialNullText = (await page.locator('#etm-root').innerText()).includes('null');
  await page.locator('#etm-new-join').click();
  await page.waitForFunction(() => document.body.classList.contains('modal-overlay-active') &&
    document.querySelector('#modal_overlay .modal #etm-create-id'), null, {timeout:15000});
  await page.evaluate(() => { window.__etmOriginalModal = document.querySelector('#modal_overlay .modal'); });
  const modal = page.locator('#modal_overlay .modal');
  results.openOverlay = await page.evaluate(() => document.body.classList.contains('modal-overlay-active'));
  results.persistentOnOpen = await page.locator('.modal').count();
  results.dialogRole = await modal.getAttribute('role');
  results.ariaModal = await modal.getAttribute('aria-modal');
  results.modeDescCount = await modal.locator('.etm-mode-desc').count();
  results.modeDescDisplay = await modal.locator('.etm-mode-desc').evaluateAll(nodes => nodes.map(n => getComputedStyle(n).display));
  results.modeDescWidths = await modal.locator('.etm-mode-desc').evaluateAll(nodes => nodes.map(n => Math.round(n.getBoundingClientRect().width)));
  const firstRow = modal.locator('.etm-form-grid-row').first();
  results.formRowColumns = await firstRow.evaluate(el => getComputedStyle(el).gridTemplateColumns);
  results.formRowCount = await modal.locator('.etm-form-grid-row').count();
  results.bodyPadding = await modal.locator('.etm-modal-body-inner').evaluate(el => getComputedStyle(el).padding);
  results.footerButtons = await modal.locator('.etm-modal-footer button').count();
  results.detailsPresent = await modal.locator('.etm-adv-details').count();
  results.initialBanner = await modal.locator('.etm-banner-error').evaluate(el => ({
    hidden: el.hidden, display: getComputedStyle(el).display, text: el.textContent.trim()
  }));
  results.initialNullModalLeaves = await modal.evaluate(root =>
    Array.from(root.querySelectorAll('*')).filter(el => !el.children.length && el.textContent.trim() === 'null').length);
  results.focusInsideOnOpen = await page.evaluate(() => !!document.activeElement?.closest?.('#modal_overlay .modal'));
  const focusableCount = await modal.locator('input:not([disabled]), select:not([disabled]), textarea:not([disabled]), button:not([disabled])').count();
  if (focusableCount > 0) {
    await modal.locator('input:not([disabled]), select:not([disabled]), textarea:not([disabled]), button:not([disabled])').last().focus();
    await page.keyboard.press('Tab');
    results.tabWrapsInside = await page.evaluate(() => !!document.activeElement?.closest?.('#modal_overlay .modal'));
  }
  await page.locator('#etm-create-label').fill('Transport probe');
  await page.locator('#etm-create-id').fill('transport_probe');
  await page.locator('#etm-create-name').fill('accept-transport');
  await page.locator('#etm-create-secret').fill('transport-secret-123');
  await page.locator('#etm-create-ipv4').fill('10.154.0.1/24');
  await modal.locator('.etm-adv-details summary').click();
  await page.waitForFunction(() => document.querySelector('#modal_overlay .modal .etm-adv-details')?.open === true, null, {timeout:10000});
  results.detailsOpen = await modal.locator('.etm-adv-details').evaluate(el => el.open);
  await page.locator('#etm-create-device').fill('et_transport');
  await page.locator('#etm-create-port').fill('15992');
  await page.locator('#etm-create-listen-port').fill('11080');
  await page.locator('#etm-create-peer').fill('');
  let aborted = 0;
  const handler = async route => {
    const body = route.request().postData() || '';
    if (body.includes('validate') && body.includes('transport_probe')) {
      aborted++;
      await route.abort('failed');
    } else {
      await route.continue();
    }
  };
  await page.route('**/*', handler);
  await page.locator('#etm-create-validate').click();
  await page.waitForFunction(() => {
    const box = document.querySelector('#modal_overlay .modal .etm-banner-error');
    return box && !box.hidden && getComputedStyle(box).display !== 'none' && box.textContent.trim().length > 0;
  }, null, {timeout:15000});
  results.transportBanner = await modal.locator('.etm-banner-error').evaluate(el => ({
    hidden: el.hidden, display: getComputedStyle(el).display, role: el.getAttribute('role'), text: el.textContent.trim(),
    className: el.className
  }));
  results.transportStatus = {
    error: await page.locator('#etm-status').evaluate(el => el.classList.contains('alert-message-error')).catch(() => false),
    text: await page.locator('#etm-status').innerText().catch(() => '')
  };
  results.buttonsEnabled = !(await page.locator('#etm-create-validate').isDisabled()) && !(await page.locator('#etm-create').isDisabled());
  results.retained = {
    label: await page.locator('#etm-create-label').inputValue(),
    id: await page.locator('#etm-create-id').inputValue(),
    name: await page.locator('#etm-create-name').inputValue(),
    secret: await page.locator('#etm-create-secret').inputValue(),
    ipv4: await page.locator('#etm-create-ipv4').inputValue(),
    device: await page.locator('#etm-create-device').inputValue(),
    rpcPort: await page.locator('#etm-create-port').inputValue(),
    listenPort: await page.locator('#etm-create-listen-port').inputValue()
  };
  results.modalStillOpen = await page.evaluate(() => document.body.classList.contains('modal-overlay-active'));
  results.aborted = aborted;
  await page.unroute('**/*', handler).catch(() => {});
  await page.keyboard.press('Escape');
  await page.waitForFunction(() => !document.body.classList.contains('modal-overlay-active'), null, {timeout:15000});
  await page.waitForFunction(() => document.activeElement?.id === 'etm-new-join', null, {timeout:5000}).catch(() => {});
  results.afterEscape = {
    overlayOpen: await page.evaluate(() => document.body.classList.contains('modal-overlay-active')),
    sameNode: await page.evaluate(() => document.querySelector('#modal_overlay .modal') === window.__etmOriginalModal),
    modalCount: await page.locator('.modal').count(),
    modalChildren: await modal.evaluate(el => el.children.length),
    focusId: await page.evaluate(() => document.activeElement?.id || '')
  };
  const cycles = [];
  for (let i = 0; i < 3; i++) {
    await page.locator('#etm-new-join').click();
    await page.waitForFunction(() => document.body.classList.contains('modal-overlay-active'), null, {timeout:15000});
    await page.waitForFunction(() => document.querySelector('#modal_overlay .modal #etm-create-id'), null, {timeout:15000});
    const emptySecret = (await page.locator('#etm-create-secret').inputValue()) === '';
    const bannerHidden = await modal.locator('.etm-banner-error').evaluate(el =>
      el.hidden && getComputedStyle(el).display === 'none' && el.textContent.trim() === '');
    if (i === 0) {
      await page.locator('#modal_overlay .modal .etm-modal-footer button').first().click();
    } else {
      await page.keyboard.press('Escape');
    }
    await page.waitForFunction(() => !document.body.classList.contains('modal-overlay-active'), null, {timeout:15000});
    await page.waitForFunction(() => document.activeElement?.id === 'etm-new-join', null, {timeout:5000}).catch(() => {});
    cycles.push({
      emptySecret, bannerHidden,
      sameNode: await page.evaluate(() => document.querySelector('#modal_overlay .modal') === window.__etmOriginalModal),
      focusId: await page.evaluate(() => document.activeElement?.id || '')
    });
  }
  await page.locator('#etm-refresh').click();
  await page.waitForTimeout(500);
  await page.locator('#etm-new-join').click();
  await page.waitForFunction(() => document.body.classList.contains('modal-overlay-active'), null, {timeout:15000});
  await page.keyboard.press('Escape');
  await page.waitForFunction(() => !document.body.classList.contains('modal-overlay-active'), null, {timeout:15000});
  await page.waitForFunction(() => document.activeElement?.id === 'etm-new-join', null, {timeout:5000}).catch(() => {});
  results.cycles = cycles;
  results.afterRefreshFocusId = await page.evaluate(() => document.activeElement?.id || '');
  return JSON.stringify(results);
}""", "modal-contract-tests.js", timeout=70)
    return json_result(raw)


def browser_notification_recovery_test(browser: AdminBrowser):
    raw = browser.code("""async page => {
  const results = {};
  let aborted = 0;
  const handler = async route => {
    const body = route.request().postData() || '';
    if (body.includes('list') && body.includes('luci.easytier-manager')) {
      aborted++;
      await route.abort('failed');
    } else {
      await route.continue();
    }
  };
  const inspectNotices = () => page.evaluate(() => {
    const items = Array.from(document.querySelectorAll('.alert-message'))
      .filter(node => !node.closest('#etm-root'))
      .map(node => ({
        role: node.getAttribute('role') || '',
        isError: node.classList.contains('error'),
        isSuccess: node.classList.contains('success'),
        text: (node.innerText || '').trim(),
        visible: node.offsetParent !== null
      }));
    return {
      total: items.length,
      errorNotices: items.filter(n => n.isError),
      successNotices: items.filter(n => n.isSuccess),
      alertRoleNotices: items.filter(n => n.role === 'alert')
    };
  });
  results.initial = await inspectNotices();
  await page.route('**/*', handler);
  await page.locator('#etm-status').evaluate(el => { el.textContent = ''; el.classList.remove('alert-message-error'); });
  await page.locator('#etm-refresh').click();
  await page.waitForFunction(() => document.querySelector('#etm-status')?.classList.contains('alert-message-error'), null, {timeout:15000});
  await page.waitForTimeout(200);
  results.firstError = {
    notices: await inspectNotices(),
    status: await page.locator('#etm-status').innerText().catch(() => ''),
    statusError: await page.locator('#etm-status').evaluate(el => el.classList.contains('alert-message-error')).catch(() => false),
    aborted
  };
  await page.locator('#etm-refresh').click();
  for (let i = 0; i < 40 && aborted < 2; i++) await page.waitForTimeout(100);
  await page.waitForTimeout(250);
  results.secondError = {
    notices: await inspectNotices(),
    status: await page.locator('#etm-status').innerText().catch(() => ''),
    statusError: await page.locator('#etm-status').evaluate(el => el.classList.contains('alert-message-error')).catch(() => false),
    aborted
  };
  for (let cycle = 0; cycle < 3; cycle++) {
    await page.locator('#etm-new-join').click();
    await page.waitForFunction(() => document.body.classList.contains('modal-overlay-active'), null, {timeout:10000});
    await page.keyboard.press('Escape');
    await page.waitForFunction(() => !document.body.classList.contains('modal-overlay-active'), null, {timeout:10000});
  }
  results.afterModalCycles = { notices: await inspectNotices(), aborted };
  await page.waitForTimeout(11000);
  results.afterPollInterval = {
    notices: await inspectNotices(),
    statusError: await page.locator('#etm-status').evaluate(el => el.classList.contains('alert-message-error')).catch(() => false),
    status: await page.locator('#etm-status').innerText().catch(() => ''),
    aborted
  };
  await page.unroute('**/*', handler).catch(() => {});
  await page.locator('#etm-refresh').click();
  await page.waitForFunction(() => {
    const status = document.querySelector('#etm-status');
    return status && !status.classList.contains('alert-message-error') && status.textContent.trim().length > 0;
  }, null, {timeout:20000});
  await page.waitForTimeout(250);
  results.afterRecovery = {
    notices: await inspectNotices(),
    status: await page.locator('#etm-status').innerText().catch(() => ''),
    statusError: await page.locator('#etm-status').evaluate(el => el.classList.contains('alert-message-error')).catch(() => false),
    bannerErrors: await page.locator('#etm-root .etm-banner-error').count()
  };
  let laterAborted = 0;
  const laterHandler = async route => {
    const body = route.request().postData() || '';
    if (body.includes('list') && body.includes('luci.easytier-manager')) {
      laterAborted++;
      await route.abort('failed');
    } else {
      await route.continue();
    }
  };
  await page.route('**/*', laterHandler);
  await page.locator('#etm-refresh').click();
  await page.waitForFunction(() => document.querySelector('#etm-status')?.classList.contains('alert-message-error'), null, {timeout:15000});
  await page.waitForTimeout(200);
  results.afterNewError = {
    notices: await inspectNotices(),
    status: await page.locator('#etm-status').innerText().catch(() => ''),
    statusError: await page.locator('#etm-status').evaluate(el => el.classList.contains('alert-message-error')).catch(() => false),
    aborted: laterAborted
  };
  await page.unroute('**/*', laterHandler).catch(() => {});
  await page.locator('#etm-privacy-toggle').click();
  await page.waitForTimeout(200);
  results.afterPrivacyOn = {
    notices: await inspectNotices(),
    privacyBanners: await page.locator('#etm-root .etm-banner-privacy').count(),
    status: await page.locator('#etm-status').innerText().catch(() => ''),
    statusError: await page.locator('#etm-status').evaluate(el => el.classList.contains('alert-message-error')).catch(() => false)
  };
  await page.locator('#etm-privacy-toggle').click();
  await page.waitForTimeout(300);
  results.afterPrivacyOff = {
    notices: await inspectNotices(),
    privacyBanners: await page.locator('#etm-root .etm-banner-privacy').count(),
    statusError: await page.locator('#etm-status').evaluate(el => el.classList.contains('alert-message-error')).catch(() => false)
  };
  return JSON.stringify(results);
}""", "notification-recovery.js", timeout=60)
    return json_result(raw)


def browser_delete_network(browser: AdminBrowser, network_id: str, reload_first: bool = False):
    raw = browser.code(f"""async page => {{
  if ({'true' if reload_first else 'false'}) {{
    // A failed save keeps a dirty editor open. Leave it through the product's
    // own discard confirmation so the beforeunload guard is cleared before reload.
    if (await page.locator('#etm-back-overview').count()) {{
      await page.locator('#etm-back-overview').click();
      await page.waitForFunction(() => !document.querySelector('#etm-back-overview') ||
        document.querySelector('#etm-confirm-ok'), null, {{timeout:15000}});
      if (await page.locator('#etm-confirm-ok').count()) {{
        await page.locator('#etm-confirm-ok').click();
        await page.waitForFunction(() => !document.querySelector('#etm-back-overview') &&
          !document.body.classList.contains('modal-overlay-active'), null, {{timeout:15000}});
      }}
    }}
    await page.goto('http://192.168.5.1/cgi-bin/luci/admin/vpn/easytier-manager', {{waitUntil:'networkidle'}});
    await page.locator('#etm-overview-table, .etm-empty-card').first().waitFor({{timeout:20000}});
  }}
  await page.locator('[data-menu="{network_id}"]').waitFor({{timeout:15000}});
  await page.locator('[data-menu="{network_id}"]').click();
  await page.locator('.etm-dropdown-menu button').last().click();
  await page.waitForFunction(() => document.body.classList.contains('modal-overlay-active') &&
    document.querySelector('#etm-confirm-ok'), null, {{timeout:15000}});
  await page.locator('#etm-status').evaluate(el => {{ el.textContent = ''; el.classList.remove('alert-message-error'); }});
  await page.locator('#etm-confirm-ok').click();
  await page.waitForFunction(() => !document.body.classList.contains('modal-overlay-active'), null, {{timeout:15000}});
  let failed = false;
  let rowGone = false;
  for (let attempt = 0; attempt < 120; attempt++) {{
    failed = await page.locator('#etm-status').evaluate(el => el.classList.contains('alert-message-error')).catch(() => false);
    rowGone = (await page.locator('[data-edit="{network_id}"]').count()) === 0 &&
      (await page.locator('[data-menu="{network_id}"]').count()) === 0;
    if (failed || rowGone) break;
    await page.waitForTimeout(250);
  }}
  await page.waitForTimeout(200);
  return JSON.stringify({{
    failed, completed: !failed && rowGone, rowGone,
    status: await page.locator('#etm-status').innerText().catch(() => ''),
    persistentModalCount: await page.locator('.modal').count(),
    overlayOpen: await page.evaluate(() => document.body.classList.contains('modal-overlay-active')),
    focusId: await page.evaluate(() => document.activeElement?.id || '')
  }});
}}""", f"delete-{network_id}.js", timeout=70)
    return json_result(raw)


def browser_menu_confirm(browser: AdminBrowser, network_id: str, menu_text: str):
    raw = browser.code(f"""async page => {{
  await page.locator('[data-menu="{network_id}"]').click();
  const item = page.locator('.etm-dropdown-menu button').filter({{hasText: {json.dumps(menu_text)}}});
  await item.first().click();
  await page.waitForFunction(() => document.body.classList.contains('modal-overlay-active') &&
    document.querySelector('#modal_overlay .modal .etm-confirm-body') &&
    document.querySelector('#etm-confirm-ok'), null, {{timeout:15000}});
  const confirmation = await page.locator('#modal_overlay .modal .etm-confirm-body').innerText().catch(() => '');
  await page.locator('#etm-status').evaluate(el => {{ el.textContent = ''; el.classList.remove('alert-message-error'); }});
  await page.locator('#etm-confirm-ok').click();
  await page.waitForFunction(() => !document.body.classList.contains('modal-overlay-active'), null, {{timeout:15000}});
  await page.waitForFunction(() => document.querySelector('#etm-status')?.textContent?.trim().length > 0, null, {{timeout:60000}});
  await page.waitForFunction((id) => document.activeElement?.getAttribute?.('data-menu') === id, {json.dumps(network_id)}, {{timeout:5000}}).catch(() => {{}});
  await page.waitForTimeout(150);
  return JSON.stringify({{
    status:(await page.locator('#etm-status').innerText().catch(() => '')),
    confirmation,
    failed:await page.locator('#etm-status').evaluate(el => el.classList.contains('alert-message-error')).catch(() => false),
    persistentModalCount:await page.locator('.modal').count(),
    overlayOpen:await page.evaluate(() => document.body.classList.contains('modal-overlay-active')),
    activeElementId:await page.evaluate(() => document.activeElement?.id || ''),
    activeElementMenu:await page.evaluate(() => document.activeElement?.getAttribute?.('data-menu') || '')
  }});
}}""", f"menu-{network_id}.js", timeout=80)
    return json_result(raw)


def browser_apply(browser: AdminBrowser, enabled: bool = True):
    raw = browser.code(f"""
async page => {{
  // v2 has no start-after-apply toggle: enabled intent lives in UCI. When the
  // caller asks for an enabled apply on a still-disabled network, enable via
  // the overview row first; the editor save then keeps that intent.
  const saveBtn = page.locator('#etm-editor-save');
  await saveBtn.waitFor({{timeout:15000}});
  const wasEnabledLabel = (await saveBtn.innerText()).includes('Save and apply');
  await page.locator('#etm-status').evaluate(el => {{ el.textContent = ''; el.classList.remove('alert-message-error'); }});
  await saveBtn.click();
  let completed = false;
  let failed = false;
  try {{
    await page.waitForFunction(() => !document.querySelector('#etm-editor-save') ||
      document.querySelector('#etm-status')?.classList.contains('alert-message-error'), null, {{timeout:60000}});
    completed = true;
    failed = await page.locator('#etm-status').evaluate(el => el.classList.contains('alert-message-error')).catch(() => false);
  }} catch (e) {{}}
  const source = await page.locator('#etm-toml-source').inputValue().catch(() => '');
  return JSON.stringify({{status:await page.locator('#etm-status').innerText().catch(() => ''), failed, completed,
    source: source.slice(0,80), wasEnabledLabel}});
}}
""", "apply.js", timeout=80)
    return json_result(raw)


def browser_enable_network(browser: AdminBrowser, network_id: str):
    raw = browser.code(f"""async page => {{
  const captured = [];
  const waiters = [];
  const onResponse = response => {{
    const request = response.request();
    const body = request.postData() || '';
    if (body.includes('set_enabled') && body.includes({json.dumps(network_id)})) {{
      waiters.push(response.text().then(text => captured.push({{
        url:request.url(), method:request.method(), status:response.status(), body, responseText:text
      }})).catch(() => {{}}));
    }}
  }};
  page.on('response', onResponse);
  await page.locator('#etm-status').evaluate(el => {{ el.textContent = ''; el.classList.remove('alert-message-error'); }});
  await page.locator('[data-enable="{network_id}"]').click();
  let failed = false;
  let completed = false;
  for (let attempt = 0; attempt < 120; attempt++) {{
    failed = await page.locator('#etm-status').evaluate(el => el.classList.contains('alert-message-error')).catch(() => false);
    const disabled = await page.locator('[data-disable="{network_id}"]').count();
    const statusText = await page.locator('#etm-status').innerText().catch(() => '');
    if (failed) break;
    if (disabled && statusText.trim().length > 0) {{ completed = true; break; }}
    await page.waitForTimeout(250);
  }}
  await page.waitForTimeout(150);
  await Promise.all(waiters);
  page.off('response', onResponse);
  return JSON.stringify({{
    completed, failed,
    status: await page.locator('#etm-status').innerText().catch(() => ''),
    requestCaptured: captured,
    activeElementId: await page.evaluate(() => document.activeElement?.id || '')
  }});
}}""", f"enable-{network_id}.js", timeout=70)
    return json_result(raw)



def browser_network_cell_geometry(browser: AdminBrowser):
    js = r"""async page => {
  const widths = [390, 768, 1440];
  const results = {};
  const url = 'http://192.168.5.1/cgi-bin/luci/admin/vpn/easytier-manager';
  for (const width of widths) {
    await page.setViewportSize({width, height: width === 390 ? 844 : 900});
    await page.goto(url, {waitUntil:'networkidle'});
    await page.locator('#etm-overview-table').waitFor({timeout:20000});
    await page.waitForTimeout(150);
    results[width] = await page.evaluate(() => {
      const table = document.querySelector('#etm-overview-table');
      const scroll = table ? table.closest('.etm-table-wrap, .etm-diag-table-scroll') : null;
      const rect = el => {
        if (!el) return null;
        const b = el.getBoundingClientRect();
        return {left:b.left, right:b.right, top:b.top, bottom:b.bottom, width:b.width, height:b.height};
      };
      const within = (child, parent) => !!child && !!parent &&
        child.left >= parent.left - 1 && child.right <= parent.right + 1 &&
        child.top >= parent.top - 1 && child.bottom <= parent.bottom + 1;
      const visible = el => {
        if (!el) return false;
        const cs = getComputedStyle(el);
        const b = el.getBoundingClientRect();
        return cs.display !== 'none' && cs.visibility !== 'hidden' &&
          parseFloat(cs.opacity || '1') > 0 && b.width > 0 && b.height > 0;
      };
      const clips = el => {
        if (!el) return true;
        const cs = getComputedStyle(el);
        return cs.overflowX === 'hidden' || cs.overflowX === 'clip' ||
          cs.overflowY === 'hidden' || cs.overflowY === 'clip';
      };
      const tableR = rect(table);
      const scrollR = rect(scroll);
      const rows = Array.from(document.querySelectorAll('#etm-overview-table tbody tr')).map(tr => {
        const td = tr.querySelector('td.etm-col-network');
        if (!td) return null;
        const cell = td.querySelector('.etm-net-cell');
        const name = td.querySelector('.etm-net-name');
        const meta = td.querySelector('.etm-net-meta');
        const tdR = rect(td), cellR = rect(cell), nameR = rect(name), metaR = rect(meta);
        const metaText = meta ? meta.innerText.trim() : '';
        const nameText = name ? name.innerText.trim() : '';
        return {
          id: metaText.split(/\s/)[0] || '',
          nameText, metaText,
          hasId: /^[a-z][a-z0-9_]{0,23}$/.test(metaText.split(/\s/)[0] || ''),
          hasRevision: /· r[0-9]+\b/.test(metaText),
          hasPort: /· RPC [0-9]{4,5}$/.test(metaText),
          tdClientWidth: td.clientWidth,
          tdScrollWidth: td.scrollWidth,
          tdScrollLE: td.scrollWidth <= td.clientWidth + 1,
          cellScrollLE: !!cell && cell.scrollWidth <= cell.clientWidth + 1,
          nameScrollLE: !!name && name.scrollWidth <= name.clientWidth + 1,
          metaScrollLE: !!meta && meta.scrollWidth <= meta.clientWidth + 1,
          cellWithinTd: within(cellR, tdR),
          nameWithinTd: within(nameR, tdR),
          metaWithinTd: within(metaR, tdR),
          tdWithinTable: within(tdR, tableR),
          contentWithinScroll: within(nameR, scrollR) && within(metaR, scrollR),
          nameVisible: visible(name),
          metaVisible: visible(meta),
          tdNotHidden: !clips(td),
          cellNotHidden: !clips(cell),
          nameNotHidden: !clips(name),
          metaNotHidden: !clips(meta)
        };
      }).filter(Boolean);
      return {
        viewportWidth: window.innerWidth,
        docWidth: document.documentElement.scrollWidth,
        docFits: document.documentElement.scrollWidth <= window.innerWidth + 1,
        tableClientWidth: table ? table.clientWidth : 0,
        tableScrollWidth: table ? table.scrollWidth : 0,
        tableFits: !!table && table.scrollWidth <= table.clientWidth + 1,
        scrollClientWidth: scroll ? scroll.clientWidth : 0,
        scrollScrollWidth: scroll ? scroll.scrollWidth : 0,
        scrollFits: !!scroll && scroll.scrollWidth <= scroll.clientWidth + 1,
        rows
      };
    });
  }
  await page.setViewportSize({width:1280, height:900});
  await page.goto(url, {waitUntil:'networkidle'});
  await page.locator('#etm-overview-table').waitFor({timeout:20000});
  return JSON.stringify(results);
}"""
    return json_result(browser.code(js, "network-cell-geometry.js", timeout=70))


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
  await page.locator('[data-edit="net_a"]').click();
  const sourceRequest = await Promise.race([sourceDelay.requestSeen, page.waitForTimeout(8000).then(() => { throw new Error('source RPC was not intercepted: ' + JSON.stringify(sourceDelay.seen)); })]);
  // Switch away: back to overview is unavailable pre-load; toggle privacy instead (bumps epoch).
  await page.locator('#etm-privacy-toggle').click();
  sourceDelay.release();
  await page.waitForTimeout(500);
  const lateSourceDiscarded = await page.locator('#etm-toml-source').count() === 0;
  await sourceDelay.remove();
  await page.locator('#etm-privacy-toggle').click();

  const privacyDelay = await delayRpc('get_source', 'net_a');
  await page.locator('[data-edit="net_a"]').click();
  await Promise.race([privacyDelay.requestSeen, page.waitForTimeout(8000).then(() => { throw new Error('privacy source RPC was not intercepted: ' + JSON.stringify(privacyDelay.seen)); })]);
  await page.locator('#etm-privacy-toggle').click();
  await page.waitForTimeout(300);
  privacyDelay.release();
  await page.waitForTimeout(500);
  const privacySourceDiscarded = await page.locator('#etm-toml-source').count() === 0;
  await privacyDelay.remove();
  await page.locator('#etm-privacy-toggle').click();
  await page.waitForTimeout(500);

  const diagnosisDelay = await delayRpc('diagnose', 'net_a');
  await page.locator('[data-diag="net_a"]').click();
  await Promise.race([diagnosisDelay.requestSeen, page.waitForTimeout(8000).then(() => { throw new Error('diagnosis RPC was not intercepted: ' + JSON.stringify(diagnosisDelay.seen)); })]);
  // Close any modal surface via Escape-equivalent privacy toggle cycle is disruptive;
  // instead wait for the delayed response and check copy uses the privacy projection.
  diagnosisDelay.release();
  await page.waitForTimeout(800);
  await page.evaluate(() => Object.defineProperty(navigator, 'clipboard', {configurable:true, value:{writeText:async value => { window.etmCopiedStatus = value; }}}));
  const copyBtn = page.locator('#etm-copy-diag');
  if (await copyBtn.count()) await copyBtn.click();
  else await page.locator('#etm-copy-status').click();
  await page.waitForFunction(() => typeof window.etmCopiedStatus === 'string', null, {timeout:5000}).catch(() => {});
  const copiedText = await page.evaluate(() => window.etmCopiedStatus || '');
  let staleDiagnosisDiscarded = true;
  try { const copied = JSON.parse(copiedText); staleDiagnosisDiscarded = !('source' in copied) && !('network_secret' in copied); } catch (e) {}
  await diagnosisDelay.remove();
  const closeBtn = page.locator('#modal_overlay .modal .etm-modal-footer button').last();
  if (await closeBtn.count()) await closeBtn.click().catch(() => {});
  await page.waitForFunction(() => !document.body.classList.contains('modal-overlay-active'), null, {timeout:10000}).catch(() => {});

  await page.locator('[data-edit="net_b"]').click();
  await page.locator('#etm-editor-save').waitFor({timeout:10000});
  const applyDelay = await delayRpc('apply', 'net_b');
  await page.locator('#etm-editor-save').click();
  await Promise.race([applyDelay.requestSeen, page.waitForTimeout(8000).then(() => { throw new Error('apply RPC was not intercepted: ' + JSON.stringify(applyDelay.seen)); })]);
  const controlsLocked = await page.locator('#etm-editor-save').isDisabled();
  await page.locator('#etm-editor-save').dispatchEvent('click');
  await page.waitForTimeout(250);
  applyDelay.release();
  await page.waitForFunction(() => !document.querySelector('#etm-editor-save'), null, {timeout:60000}).catch(() => {});
  const applyCalls = applyDelay.count;
  await applyDelay.remove();
  return JSON.stringify({lateSourceDiscarded, privacySourceDiscarded, staleDiagnosisDiscarded, controlsLocked,
    applyCalls, intercepted:sourceRequest.includes('net_a')});
}"""
    return json_result(browser.code(script, "async-regressions.js", timeout=100))



def _f2_js(template: str, **values) -> str:
    for key, value in values.items():
        template = template.replace("__" + key + "__", json.dumps(value))
    return template


def browser_f2_start_stale_editor(browser: AdminBrowser, network_id: str, old_secret: str, comment: str):
    js = _f2_js(r"""async page => {
  await page.locator('[data-edit=__ID__]').click();
  await page.locator('#etm-tab-toml').click();
  const ta = page.locator('#etm-toml-source');
  await ta.waitFor({timeout:30000});
  const original = await ta.inputValue();
  await ta.fill(original + '\n' + __COMMENT__ + '\n');
  return JSON.stringify({
    loaded: original.length > 0,
    hasOldSecret: original.includes(__SECRET__),
    hasLocalEdit: (await ta.inputValue()).includes(__COMMENT__),
    header: (await page.locator('.etm-workspace-title strong').innerText()).trim()
  });
}""", ID=network_id, COMMENT=comment, SECRET=old_secret)
    return json_result(browser.code(js, f"f2-start-{network_id}.js", timeout=60))


def browser_f2_click_save_conflict(browser: AdminBrowser, expected_phrase: str, local_comment: str):
    js = _f2_js(r"""async page => {
  await page.locator('#etm-editor-save').click();
  await page.waitForFunction(({phrase}) => {
    const panel = document.querySelector('.etm-conflict-panel');
    const banners = Array.from(document.querySelectorAll('.etm-banner-error')).map(n => n.textContent).join(' ');
    const status = document.querySelector('#etm-status');
    return !!panel && panel.textContent.includes('Reload latest') &&
      (banners.includes(phrase) || panel.textContent.includes(phrase) ||
       (status && status.textContent.includes(phrase)));
  }, {phrase: __PHRASE__}, {timeout:60000}).catch(() => {});
  await page.waitForFunction(() => {
    const save = document.querySelector('#etm-editor-save');
    return save && !save.disabled;
  }, null, {timeout:30000}).catch(() => {});
  await page.waitForTimeout(200);
  const panel = page.locator('.etm-conflict-panel');
  return JSON.stringify({
    conflictPanel: await panel.isVisible().catch(() => false),
    panelText: await panel.innerText().catch(() => ''),
    bannerText: await page.locator('.etm-banner-error').first().innerText().catch(() => ''),
    status: await page.locator('#etm-status').innerText().catch(() => ''),
    statusError: await page.locator('#etm-status').evaluate(el => el.classList.contains('alert-message-error')).catch(() => false),
    editorOpen: await page.locator('#etm-editor-save').count() > 0,
    saveEnabled: !(await page.locator('#etm-editor-save').isDisabled().catch(() => true)),
    sourceStillLocal: (await page.locator('#etm-toml-source').inputValue().catch(() => '')).includes(__COMMENT__)
  });
}""", PHRASE=expected_phrase, COMMENT=local_comment)
    return json_result(browser.code(js, "f2-save-conflict.js", timeout=70))


def browser_f2_append_local_edit(browser: AdminBrowser, comment: str):
    js = _f2_js(r"""async page => {
  await page.locator('#etm-tab-toml').click();
  const ta = page.locator('#etm-toml-source');
  await ta.waitFor({timeout:30000});
  await ta.fill((await ta.inputValue()) + '\n' + __COMMENT__ + '\n');
  return JSON.stringify({localEditApplied: (await ta.inputValue()).includes(__COMMENT__)});
}""", COMMENT=comment)
    return json_result(browser.code(js, "f2-append-edit.js", timeout=30))


def browser_f2_reload_list_failure_and_cancel(browser: AdminBrowser):
    js = r"""async page => {
  const matcher = '**/*';
  let aborted = 0;
  const handler = async route => {
    const body = route.request().postData() || '';
    if (aborted === 0 && body.includes('luci.easytier-manager') &&
        body.includes('list') && !body.includes('get_source')) {
      aborted += 1;
      await route.abort('failed');
      return;
    }
    await route.continue();
  };
  await page.route(matcher, handler);
  const reloadBtn = page.locator('.etm-conflict-panel button').filter({hasText:'Reload latest'}).first();
  await reloadBtn.click();
  await page.waitForFunction(() => document.body.classList.contains('modal-overlay-active') &&
    !!document.querySelector('#etm-confirm-ok'), null, {timeout:15000});
  await page.locator('#etm-confirm-ok').click();
  await page.waitForFunction(() => {
    const panel = document.querySelector('.etm-conflict-panel');
    const buttons = panel ? Array.from(panel.querySelectorAll('button')) : [];
    const reload = buttons.find(b => b.textContent.includes('Reload latest'));
    const status = document.querySelector('#etm-status');
    const banner = document.querySelector('.etm-banner-error');
    return !!panel && !!reload && !reload.disabled &&
      ((status && status.classList.contains('alert-message-error')) || !!banner);
  }, null, {timeout:30000}).catch(() => {});
  await page.waitForTimeout(200);
  const failure = {
    panelVisible: await page.locator('.etm-conflict-panel').isVisible().catch(() => false),
    reloadEnabled: !(await page.locator('.etm-conflict-panel button').filter({hasText:'Reload latest'}).first().isDisabled().catch(() => true)),
    statusError: await page.locator('#etm-status').evaluate(el => el.classList.contains('alert-message-error')).catch(() => false),
    status: await page.locator('#etm-status').innerText().catch(() => ''),
    banner: await page.locator('.etm-banner-error').first().innerText().catch(() => ''),
    sourceStillLocal: (await page.locator('#etm-toml-source').inputValue().catch(() => '')).includes('# stale local edit')
  };
  await page.unroute(matcher, handler);
  await reloadBtn.click();
  await page.waitForFunction(() => document.body.classList.contains('modal-overlay-active') &&
    !!document.querySelector('#etm-confirm-ok'), null, {timeout:15000});
  await page.locator('#etm-confirm-cancel').click();
  await page.waitForFunction(() => !document.body.classList.contains('modal-overlay-active'), null, {timeout:15000});
  await page.waitForTimeout(200);
  const cancel = {
    overwriteModalClosed: !(await page.evaluate(() => document.body.classList.contains('modal-overlay-active'))),
    editorStillOpen: await page.locator('#etm-editor-save').count() > 0,
    conflictPanelVisible: await page.locator('.etm-conflict-panel').isVisible().catch(() => false),
    sourceStillLocal: (await page.locator('#etm-toml-source').inputValue().catch(() => '')).includes('# stale local edit')
  };
  return JSON.stringify({abortedListRequests: aborted, failure, cancel});
}"""
    return json_result(browser.code(js, "f2-reload-failure-cancel.js", timeout=70))


def browser_f2_reload_after_concurrent_change(browser: AdminBrowser):
    js = r"""async page => {
  const matcher = '**/*';
  let held = 0;
  const handler = async route => {
    const body = route.request().postData() || '';
    if (body.includes('get_source') && body.includes('list')) {
      // get_source request may carry only the method and id; match method alone.
    }
    if (body.includes('get_source')) {
      held += 1;
      await new Promise(resolve => setTimeout(resolve, 8000));
    }
    await route.continue();
  };
  const rpcMethods = [];
  const onRequest = request => {
    const body = request.postData() || '';
    if (!body.includes('luci.easytier-manager')) return;
    let parsed;
    try { parsed = JSON.parse(body); } catch (e) { return; }
    const calls = Array.isArray(parsed) ? parsed : [parsed];
    for (const call of calls) {
      const params = call && Array.isArray(call.params) ? call.params : [];
      for (let i = 0; i + 1 < params.length; i++) {
        if (params[i] === 'luci.easytier-manager' && typeof params[i + 1] === 'string' &&
            !rpcMethods.includes(params[i + 1])) rpcMethods.push(params[i + 1]);
      }
    }
  };
  page.on('request', onRequest);
  await page.route(matcher, handler);
  await page.locator('.etm-conflict-panel button').filter({hasText:'Reload latest'}).first().click();
  await page.waitForFunction(() => document.body.classList.contains('modal-overlay-active') &&
    !!document.querySelector('#etm-confirm-ok'), null, {timeout:15000});
  await page.locator('#etm-confirm-ok').click();
  await page.waitForFunction(() => {
    const panel = document.querySelector('.etm-conflict-panel');
    const buttons = panel ? Array.from(panel.querySelectorAll('button')) : [];
    const reload = buttons.find(b => b.textContent.includes('Reload latest'));
    const banners = Array.from(document.querySelectorAll('.etm-banner-error')).map(n => n.textContent).join(' ');
    return !!panel && !!reload && !reload.disabled && banners.includes('changed again');
  }, null, {timeout:35000}).catch(() => {});
  await page.waitForTimeout(200);
  await page.unroute(matcher, handler);
  page.off('request', onRequest);
  const result = {
    heldGetSourceRequests: held,
    conflictPanelVisible: await page.locator('.etm-conflict-panel').isVisible().catch(() => false),
    bannerText: await page.locator('.etm-banner-error').first().innerText().catch(() => ''),
    reloadEnabled: !(await page.locator('.etm-conflict-panel button').filter({hasText:'Reload latest'}).first().isDisabled().catch(() => true)),
    rpcMethods,
    sourceStillLocal: (await page.locator('#etm-toml-source').inputValue().catch(() => '')).includes('# stale local edit'),
    sourceHasReplacement: (await page.locator('#etm-toml-source').inputValue().catch(() => '')).includes('accept-f2-new')
  };
  return JSON.stringify(result);
}"""
    return json_result(browser.code(js, "f2-reload-third-change.js", timeout=85))


def browser_f2_reload_success(browser: AdminBrowser, network_id: str, expected_label: str,
                              expected_secret: str, stale_comment: str):
    js = _f2_js(r"""async page => {
  const rpcMethods = [];
  const onRequest = request => {
    const body = request.postData() || '';
    if (!body.includes('luci.easytier-manager')) return;
    let parsed;
    try { parsed = JSON.parse(body); } catch (e) { return; }
    const calls = Array.isArray(parsed) ? parsed : [parsed];
    for (const call of calls) {
      const params = call && Array.isArray(call.params) ? call.params : [];
      for (let i = 0; i + 1 < params.length; i++) {
        if (params[i] === 'luci.easytier-manager' && typeof params[i + 1] === 'string' &&
            !rpcMethods.includes(params[i + 1])) rpcMethods.push(params[i + 1]);
      }
    }
  };
  page.on('request', onRequest);
  await page.locator('.etm-conflict-panel button').filter({hasText:'Reload latest'}).first().click();
  await page.waitForFunction(() => document.body.classList.contains('modal-overlay-active') &&
    !!document.querySelector('#etm-confirm-ok'), null, {timeout:15000});
  await page.locator('#etm-confirm-ok').click();
  await page.waitForFunction(({label, secret, id}) => {
    const ta = document.querySelector('#etm-toml-source');
    const title = document.querySelector('.etm-workspace-title strong');
    const meta = document.querySelector('.etm-workspace-title span.etm-muted');
    return !document.querySelector('.etm-conflict-panel') && !!ta && ta.value.includes(secret) &&
      !!title && title.textContent.includes(label) && !!meta && meta.textContent.includes(id);
  }, {label: __LABEL__, secret: __SECRET__, id: __ID__}, {timeout:60000}).catch(() => {});
  await page.waitForFunction(() => {
    const save = document.querySelector('#etm-editor-save');
    return save && !save.disabled;
  }, null, {timeout:30000}).catch(() => {});
  await page.waitForTimeout(200);
  page.off('request', onRequest);
  const value = await page.locator('#etm-toml-source').inputValue().catch(() => '');
  const result = {
    conflictGone: await page.locator('.etm-conflict-panel').count() === 0,
    sourceHasNewSecret: value.includes(__SECRET__),
    sourceHasStaleComment: value.includes(__STALE__),
    sourceLength: value.length,
    headerLabel: (await page.locator('.etm-workspace-title strong').innerText().catch(() => '')).trim(),
    headerMeta: (await page.locator('.etm-workspace-title span.etm-muted').innerText().catch(() => '')).trim(),
    bannerErrors: await page.locator('.etm-banner-error').count(),
    status: await page.locator('#etm-status').innerText().catch(() => ''),
    statusError: await page.locator('#etm-status').evaluate(el => el.classList.contains('alert-message-error')).catch(() => false),
    rpcMethods
  };
  return JSON.stringify(result);
}""", LABEL=expected_label, SECRET=expected_secret, ID=network_id, STALE=stale_comment)
    return json_result(browser.code(js, "f2-reload-success.js", timeout=80))


def browser_f2_back_and_delete(browser: AdminBrowser, network_id: str, expected_label: str):
    js = _f2_js(r"""async page => {
  await page.locator('#etm-back-overview').click();
  await page.waitForFunction(({id, label}) => {
    const edit = document.querySelector('[data-edit="' + id + '"]');
    const row = edit ? edit.closest('tr') : null;
    return !document.querySelector('#etm-back-overview') && !!row &&
      row.textContent.includes(label) && !document.body.classList.contains('modal-overlay-active');
  }, {id: __ID__, label: __LABEL__}, {timeout:15000}).catch(() => {});
  await page.waitForTimeout(200);
  const row = page.locator('tr').filter({has: page.locator('[data-edit="' + __ID__ + '"]')}).first();
  const rowText = await row.innerText().catch(() => '');
  const metadata = await row.locator('.etm-net-meta').innerText().catch(() => '');
  await page.locator('[data-menu="' + __ID__ + '"]').click();
  await page.locator('.etm-dropdown-menu button').filter({hasText:'Delete'}).last().click();
  await page.waitForFunction(() => document.body.classList.contains('modal-overlay-active') &&
    !!document.querySelector('#etm-confirm-ok'), null, {timeout:15000});
  await page.locator('#etm-status').evaluate(el => { el.textContent = ''; el.classList.remove('alert-message-error'); });
  await page.locator('#etm-confirm-ok').click();
  await page.waitForFunction(() => !document.body.classList.contains('modal-overlay-active'), null, {timeout:15000});
  let failed = false;
  let rowGone = false;
  for (let attempt = 0; attempt < 120; attempt++) {
    failed = await page.locator('#etm-status').evaluate(el => el.classList.contains('alert-message-error')).catch(() => false);
    rowGone = (await page.locator('[data-edit="' + __ID__ + '"]').count()) === 0 &&
      (await page.locator('[data-menu="' + __ID__ + '"]').count()) === 0;
    if (failed || rowGone) break;
    await page.waitForTimeout(250);
  }
  await page.waitForTimeout(200);
  return JSON.stringify({
    rowText, metadata,
    deleteCompleted: !failed && rowGone,
    deleteFailed: failed,
    deleteRowGone: rowGone,
    deleteStatus: await page.locator('#etm-status').innerText().catch(() => ''),
    persistentModalCount: await page.locator('.modal').count(),
    overlayOpen: await page.evaluate(() => document.body.classList.contains('modal-overlay-active')),
    backButtonPresent: await page.locator('#etm-back-overview').count() > 0
  });
}""", ID=network_id, LABEL=expected_label)
    return json_result(browser.code(js, f"f2-back-delete-{network_id}.js", timeout=80))


def browser_chain_action(browser: AdminBrowser, id: str, index: int, action: int):
    raw = browser.code(f"""async page => {{
  await page.locator('[data-edit="{id}"]').click();
  await page.locator('#etm-tab-acl').waitFor({{timeout:15000}});
  await page.locator('#etm-tab-acl').click();
  const selects = page.locator('.etm-acl-card select');
  for (const chain of await selects.all()) await chain.selectOption({json.dumps(str(action))});
  const chainCount = await selects.count();
  const actions = await selects.evaluateAll(nodes => nodes.map(node => node.value));
  await page.locator('#etm-tab-toml').click();
  const source = await page.locator('#etm-toml-source').inputValue();
  return JSON.stringify({{chainCount, actions,
    sourceActions:[...source.matchAll(/^default_action\\s*=\\s*(\\d+)/gm)].map(match => match[1])}});
}}""", f"acl-{id}-{action}.js", timeout=30)
    return json_result(raw)


def resource_sample(router: GuestVM, count: int, load: bool):
    for id in ("net_b", "net_c", "net_d"):
        enabled = id == "net_b" if count == 2 else id in ("net_b", "net_c", "net_d") if count == 4 else False
        if count == 1 or count == 2 or count == 4:
            _gen, _rev = rpc_tokens(router, id)
            reply = json.loads(guest(router, "ubus call luci.easytier-manager set_enabled " + shlex.quote(json.dumps({"id":id,"enabled":enabled,"expected_generation":_gen,"expected_revision":_rev})), timeout=60))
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
    ping_route = guest(router, "ip route get 10.144.0.2", timeout=15)
    ping_route_ok = probes.route_uses_device(ping_route, "et_net_a")
    if load:
        guest(router, "rm -f /tmp/easytier-resource-ping.log /tmp/easytier-resource-ping.rc")
        ping_pid = guest(router, "(ping -I et_net_a -q -c 4 -W 2 10.144.0.2 >/tmp/easytier-resource-ping.log 2>&1; echo $? >/tmp/easytier-resource-ping.rc) & echo $!").strip().splitlines()[-1]
    time.sleep(6 if load else 5)
    end = snapshot()
    ping = guest(router, "cat /tmp/easytier-resource-ping.log 2>/dev/null || true") if load else ""
    rc_text = ""
    for _ in range(10):
        if not load:
            break
        rc_text = guest(router, "cat /tmp/easytier-resource-ping.rc 2>/dev/null || true").strip()
        if rc_text.isdigit() and probes.parse_ping(ping) is not None:
            break
        time.sleep(1)
        ping = guest(router, "cat /tmp/easytier-resource-ping.log 2>/dev/null || true")
    ping_rc = int(rc_text) if rc_text.isdigit() else None
    ping_ok, ping_detail = (False, {"reason": "not_run"})
    if load:
        ping_ok, ping_detail = probes.ping_outcome(ping, ping_rc, 4, True)
        ping_ok = ping_ok and ping_route_ok
    summary = probes.parse_ping(ping) if load else None
    loss = "not-run"
    if summary is not None:
        loss = f"{summary['loss_percent']:g}% packet loss"
    return {"instances_expected":count,"load":"light-ping" if load else "idle", "start":start,"end":end,
            "cpu_ticks_over_5s":end["cpu_ticks"] - start["cpu_ticks"],
            "ping_loss":loss,
            "ping_ok":ping_ok if load else None,
            "ping_rc":ping_rc,
            "ping_route_ok":ping_route_ok,
            "ping_route":probes.strip_ansi(ping_route).strip(),
            "ping_detail":ping_detail,
            "ping_pid":ping_pid,"ping_output":probes.strip_ansi(ping)[-500:] if load else ""}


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
    secret_f2_old = "synthetic-only-f2-old-" + secrets.token_hex(12)
    secret_f2_new = "synthetic-only-f2-new-" + secrets.token_hex(12)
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
        checker_unavailable = json.loads(guest(router, "/usr/bin/easytier-manager-tomlcheck --inspect-active net_missing || true"))
        record("TOML checker returns stable structured configuration errors",
               checker_unavailable.get("ok") is False and
               checker_unavailable.get("code") == "config_unavailable" and
               isinstance(checker_unavailable.get("error"), str) and
               isinstance(checker_unavailable.get("details"), dict), checker_unavailable)
        firewall_before = guest(router, "uci export firewall")

        wait_for_manager_ready(router, timeout=60)
        boot_smoke = runtime_smoke_snapshot(router, True)
        record("fresh target boot registers the manager RPC object with exact signatures and empty repeatable list",
               smoke_passed(boot_smoke), boot_smoke)
        guest(router, "/etc/init.d/rpcd restart")
        time.sleep(1)
        restarted_smoke = wait_for_manager_ready(router)
        restarted_smoke["expect_empty"] = True
        restarted_smoke["list_empty"] = restarted_smoke.get("list_empty", False)
        restarted_snapshot = runtime_smoke_snapshot(router, True)
        record("rpcd restart reloads all manager methods without runtime errors",
               smoke_passed(restarted_smoke) and smoke_passed(restarted_snapshot),
               {"ready": restarted_smoke, "snapshot": restarted_snapshot})
        router.reboot(wait_lan=True, timeout=300)
        cold_smoke = wait_for_manager_ready(router)
        cold_snapshot = runtime_smoke_snapshot(router, True)
        record("cold reboot preserves manager object registration and repeatable empty list",
               smoke_passed(cold_snapshot), {"ready": cold_smoke, "snapshot": cold_snapshot})
        pd8_probe = guest(router, """set -eu
mkdir -p /etc/easytier-manager/pending/recovery_probe
printf 'not-json\\n' > /etc/easytier-manager/pending/recovery_probe/transaction.json
chmod 0600 /etc/easytier-manager/pending/recovery_probe/transaction.json
set +e
/etc/init.d/easytier-manager start >/tmp/etm-init-start.out 2>&1
init_rc=$?
/etc/init.d/easytier-manager status >/tmp/etm-init-status.out 2>&1
status_rc=$?
set -e
printf 'init_rc=%s\\n' "$init_rc"
printf 'status_rc=%s\\n' "$status_rc"
printf 'status='; cat /tmp/etm-init-status.out
if test -f /var/run/easytier-manager/start-failure; then
  printf 'failure=%s\\n' "$(cat /var/run/easytier-manager/start-failure)"
  printf 'failure_mode=%s\\n' "$(ls -ld /var/run/easytier-manager/start-failure | awk '{print substr($1,2) ":" $3 ":" $4}')"
else
  echo failure-marker-missing
fi
printf 'failure_dir_mode=%s\\n' "$(ls -ld /var/run/easytier-manager | awk '{print substr($1,2) ":" $3 ":" $4}')"
if test -f /etc/easytier-manager/pending/recovery_probe/transaction.json; then echo pending-retained; else echo pending-lost; fi
rm -rf /etc/easytier-manager/pending/recovery_probe
set +e
/etc/init.d/easytier-manager start >/tmp/etm-init-recover.out 2>&1
recovered_rc=$?
/etc/init.d/easytier-manager status >/tmp/etm-init-status-recovered.out 2>&1
recovered_status_rc=$?
set -e
printf 'recovered_rc=%s\\n' "$recovered_rc"
printf 'recovered_status_rc=%s\\n' "$recovered_status_rc"
printf 'recovered_status='; cat /tmp/etm-init-status-recovered.out
if test ! -e /var/run/easytier-manager/start-failure; then echo marker-cleared; else echo marker-stale; fi
rm -f /tmp/etm-init-start.out /tmp/etm-init-status.out /tmp/etm-init-recover.out /tmp/etm-init-status-recovered.out
""")
        pd8_fields = dict(re.findall(r"^(init_rc|status_rc|status|failure|failure_mode|failure_dir_mode|recovered_rc|recovered_status_rc|recovered_status)=([^\n]*)$",
                                     pd8_probe, re.M))
        record("init and rc.common return nonzero on recovery failure, retain pending record, expose degraded status, and recover",
               pd8_fields.get("init_rc") not in (None, "0") and
               pd8_fields.get("status_rc") not in (None, "0") and
               pd8_fields.get("status", "").strip() == "degraded: recovery_failed" and
               pd8_fields.get("failure") == "recovery_failed" and
               pd8_fields.get("failure_mode") == "rw-------:root:root" and
               pd8_fields.get("failure_dir_mode") == "rwx------:root:root" and
               "pending-retained" in pd8_probe and "pending-lost" not in pd8_probe and
               pd8_fields.get("recovered_rc") == "0" and
               pd8_fields.get("recovered_status_rc") == "0" and
               "degraded" not in pd8_fields.get("recovered_status", "") and
               "marker-cleared" in pd8_probe and "marker-stale" not in pd8_probe,
               {"fields": pd8_fields, "probe": pd8_probe})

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
        unauth = browser_unauth_check(browser)
        record("unauthenticated manager route requires real LuCI session and exposes no manager data",
               unauth["passwordFields"] >= 1 and unauth["usernameFields"] >= 1 and
               unauth["managerRoot"] == 0 and unauth["managerRows"] == 0 and not unauth["errors"],
               unauth)
        login = browser_login(browser, password)
        record("authenticated real LuCI manager route loads without browser errors",
               "admin/vpn/easytier-manager" in login["url"] and "EasyTier" in login["heading"] and not login["errors"], login)
        guest(router, "uci set luci.main.lang='en' && uci commit luci")
        browser.code("""async page => {
  await page.goto('http://192.168.5.1/cgi-bin/luci/admin/vpn/easytier-manager', {waitUntil:'networkidle'});
}""", "global-language-en.js", timeout=25)
        english = json_result(browser.code("""async page => {
  const menu = page.locator('a[href*="easytier-manager"]').first();
  return JSON.stringify({heading:(await page.locator('h2').first().textContent()).trim(),menu:(await menu.textContent())?.trim(),privacy:(await page.locator('#etm-privacy-toggle').textContent())?.trim()});
}""", "global-language-check-en.js", timeout=25))
        invalid_en = json_result(browser.code("""async page => {
  await page.locator('#etm-new-join').click();
  await page.locator('#etm-create-id').fill('Invalid ID');
  await page.locator('#etm-create').click();
  await page.waitForFunction(() => document.querySelector('#etm-create-id-error')?.textContent, null, {timeout:15000});
  const field = page.locator('#etm-create-id');
  return JSON.stringify({
    error:await page.locator('#etm-create-id-error').innerText(),
    ariaInvalid:await field.getAttribute('aria-invalid'),
    fieldErrorVisible:await page.locator('#etm-create-id-error').isVisible(),
    modalOpen:await page.evaluate(() => document.body.classList.contains('modal-overlay-active'))
  });
}""", "rpc-error-en.js", timeout=25))
        guest(router, "uci set luci.main.lang='zh-cn' && uci commit luci")
        browser.code("""async page => {
  await page.goto('http://192.168.5.1/cgi-bin/luci/admin/vpn/easytier-manager', {waitUntil:'networkidle'});
}""", "global-language-zh.js", timeout=25)
        chinese = json_result(browser.code("""async page => {
  const menu = page.locator('a[href*="easytier-manager"]').first();
  return JSON.stringify({heading:(await page.locator('h2').first().textContent()).trim(),menu:(await menu.textContent())?.trim(),privacy:(await page.locator('#etm-privacy-toggle').textContent())?.trim()});
}""", "global-language-check-zh.js", timeout=25))
        invalid_zh = json_result(browser.code("""async page => {
  await page.locator('#etm-new-join').click();
  await page.locator('#etm-create-id').fill('Invalid ID');
  await page.locator('#etm-create').click();
  await page.waitForFunction(() => document.querySelector('#etm-create-id-error')?.textContent, null, {timeout:15000});
  const field = page.locator('#etm-create-id');
  const result = {
    error:await page.locator('#etm-create-id-error').innerText(),
    ariaInvalid:await field.getAttribute('aria-invalid'),
    fieldErrorVisible:await page.locator('#etm-create-id-error').isVisible(),
    modalOpen:await page.evaluate(() => document.body.classList.contains('modal-overlay-active'))
  };
  await page.keyboard.press('Escape');
  await page.waitForFunction(() => !document.body.classList.contains('modal-overlay-active'), null, {timeout:15000});
  return JSON.stringify(result);
}""", "rpc-error-zh.js", timeout=25))
        record("real browser local validation exposes stable field and ARIA error state in English and Chinese",
               invalid_en.get("ariaInvalid") == "true" and invalid_en.get("fieldErrorVisible") is True and
               bool(invalid_en.get("error", "").strip()) and invalid_en.get("modalOpen") is True and
               invalid_zh.get("ariaInvalid") == "true" and invalid_zh.get("fieldErrorVisible") is True and
               bool(invalid_zh.get("error", "").strip()) and invalid_zh.get("modalOpen") is True,
               {"english": invalid_en, "chinese": invalid_zh})
        languages = {"english": english, "english_error": invalid_en.get("error"),
                     "chinese": chinese, "chinese_error": invalid_zh.get("error")}
        record("translation test verifies exact English/Chinese menu, page, privacy, and validation strings",
               english.get("heading") == "EasyTier multi-network manager" and
               english.get("menu") == "EasyTier multi-network manager" and (english.get("privacy") or "").startswith("Privacy mode") and
               invalid_en.get("error") == "Local ID must match ^[a-z][a-z0-9_]{0,23}$." and
               chinese.get("heading") == "EasyTier 多网络管理器" and
               chinese.get("menu") == "EasyTier 多网络管理器" and (chinese.get("privacy") or "").startswith("隐私模式") and
               invalid_zh.get("error") == "本地 ID 须以小写字母开头，仅含小写字母、数字和下划线（最多 24 位）。", languages)
        translation = guest(router, "find /usr/lib/lua/luci/i18n -maxdepth 1 -type f -name 'easytier-manager.zh-cn.lmo' -print").strip()
        record("Chinese EasyTier manager translation is installed", bool(translation), translation)
        guest(router, f"mv {shlex.quote(translation)} /tmp/easytier-manager.zh-cn.lmo.acceptance-disabled")
        fallback_browser = AdminBrowser("easytier-manager-fallback-" + secrets.token_hex(4))
        fallback_browser.open("http://192.168.5.1/cgi-bin/luci/")
        fallback_login = browser_login(fallback_browser, password)
        fallback = json_result(fallback_browser.code("""async page => {
  const menu = page.locator('a[href*="easytier-manager"]').first();
  await page.locator('#etm-new-join').click();
  await page.locator('#etm-create-id').fill('Invalid ID');
  await page.locator('#etm-create').click();
  await page.waitForFunction(() => document.querySelector('#etm-create-id-error')?.textContent, null, {timeout:15000});
  return JSON.stringify({heading:(await page.locator('h2').first().textContent()).trim(),menu:(await menu.textContent())?.trim(),
    privacy:(await page.locator('#etm-privacy-toggle').textContent())?.trim(),error:await page.locator('#etm-create-id-error').innerText()});
}""", "missing-translation-fallback.js", timeout=30))
        fallback_browser.close()
        record("missing app translations fall back to exact English while LuCI remains in Chinese",
               "admin/vpn/easytier-manager" in fallback_login["url"] and not fallback_login["errors"] and
               fallback.get("heading") == "EasyTier multi-network manager" and
               fallback.get("menu") == "EasyTier multi-network manager" and
               (fallback.get("privacy") or "").startswith("Privacy mode") and
               fallback.get("error") == "Local ID must match ^[a-z][a-z0-9_]{0,23}$.", fallback)
        guest(router, f"mv /tmp/easytier-manager.zh-cn.lmo.acceptance-disabled {shlex.quote(translation)}")
        guest(router, "uci set luci.main.lang='en' && uci commit luci")
        browser.code("""async page => {
  await page.goto('http://192.168.5.1/cgi-bin/luci/admin/vpn/easytier-manager', {waitUntil:'networkidle'});
  await page.locator('#etm-overview-table, .etm-empty-card, #etm-new-join').first().waitFor({timeout:20000});
}""", "restore-english.js", timeout=30)
        assets = guest(router, """wget -q -O /dev/null http://127.0.0.1/luci-static/resources/view/easytier-manager/overview.js && echo view
wget -q -O /dev/null http://127.0.0.1/luci-static/resources/easytier-manager/toml-patch.js && echo editor
""")
        record("LuCI view and bundled TOML editor are served offline", "view" in assets and "editor" in assets)

        rpc_invalid = json.loads(guest(router, "ubus call luci.easytier-manager create '{\"id\":\"\",\"label\":\"\",\"rpc_port\":15990,\"source\":\"\"}'"))
        rpc_invalid_toml = json.loads(guest(router, "ubus call luci.easytier-manager create '{\"id\":\"rpc_probe_invalid\",\"label\":\"RPC probe\",\"rpc_port\":15990,\"source\":\"x\"}'"))
        record("manager RPC returns stable structured validation errors for invalid ID and invalid TOML",
               rpc_invalid.get("ok") is False and
               rpc_invalid.get("code") == "invalid_instance_id" and
               rpc_invalid.get("error") == "The network ID is invalid." and
               isinstance(rpc_invalid.get("details"), dict) and
               rpc_invalid_toml.get("ok") is False and
               rpc_invalid_toml.get("code") == "invalid_toml" and
               isinstance(rpc_invalid_toml.get("error"), str) and
               isinstance(rpc_invalid_toml.get("details"), dict),
               {"invalid_id": rpc_invalid, "invalid_toml": rpc_invalid_toml})
        probe_source = make_managed_source("rpc_probe", "openwrt", "accept-rpc-probe", secret_c,
                                           "10.153.0.1/24", "et_rpc_probe", 11090, 15990, [])
        router.put_file("/tmp/rpc-probe-create.json", json.dumps({
            "id": "rpc_probe", "label": "RPC probe", "rpc_port": 15990, "source": probe_source}))
        rpc_probe = json.loads(guest(router, "ubus call luci.easytier-manager create \"$(cat /tmp/rpc-probe-create.json)\""))
        probe_list_created = json.loads(guest(router, "ubus call luci.easytier-manager list '{}'"))["instances"]
        probe_created_row = next((row for row in probe_list_created if row["id"] == "rpc_probe"), {})
        probe_files_created = guest(router, """test -s /etc/easytier-manager/active/rpc_probe.toml && test -s /etc/easytier-manager/last_good/rpc_probe.toml && echo files-created
test ! -e /var/run/easytier-manager-operation.lock && echo lock-released""")
        probe_delete_gen, probe_delete_rev = rpc_tokens(router, "rpc_probe")
        rpc_probe_deleted = json.loads(guest(router, "ubus call luci.easytier-manager delete " +
            shlex.quote(json.dumps({"id": "rpc_probe", "expected_generation": probe_delete_gen,
                                    "expected_revision": probe_delete_rev}))))
        probe_list_after = json.loads(guest(router, "ubus call luci.easytier-manager list '{}'"))["instances"]
        probe_cleanup = guest(router, """test ! -e /etc/easytier-manager/active/rpc_probe.toml && test ! -e /etc/easytier-manager/last_good/rpc_probe.toml &&
test ! -e /var/run/easytier-manager-operation.lock && test ! -e /etc/easytier-manager/pending/rpc_probe && ! uci -q get easytier_manager.rpc_probe >/dev/null && echo probe-cleaned""")
        record("typed manager RPC creates and deletes a synthetic probe with files and lock checks",
               rpc_probe.get("ok") is True and rpc_probe.get("enabled") is False and
               re.fullmatch(r"[0-9a-f]{16}", rpc_probe.get("generation", "")) is not None and
               rpc_probe.get("revision") == 1 and probe_created_row.get("id") == "rpc_probe" and
               probe_created_row.get("enabled") is False and "files-created" in probe_files_created and
               "lock-released" in probe_files_created and rpc_probe_deleted.get("ok") is True and
               not any(row["id"] == "rpc_probe" for row in probe_list_after) and
               "probe-cleaned" in probe_cleanup,
               {"create": rpc_probe, "created_row": probe_created_row, "delete": rpc_probe_deleted,
                "files": probe_files_created, "cleanup": probe_cleanup})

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

        space_source = make_managed_source("space_probe", "openwrt", "accept-space", secret_c,
                                           "10.152.0.1/24", "et_net_space", 11070, 15991, [],
                                           padding_comments=24)
        router.put_file("/tmp/space-validate.json", json.dumps({"id": "space_probe", "source": space_source, "rpc_port": 15991}))
        router.put_file("/tmp/space-create.json", json.dumps({
            "id": "space_probe", "label": "Space probe", "rpc_port": 15991, "source": space_source}))
        storage_failure = guest(router, """set -eu
validate=$(ubus call luci.easytier-manager validate "$(cat /tmp/space-validate.json)")
printf 'validated-start\\n%s\\nvalidated-end\\n' "$validate"
mount -t tmpfs -o size=4096,mode=0700 tmpfs /etc/easytier-manager/active
trap 'umount /etc/easytier-manager/active' EXIT
reply=$(ubus call luci.easytier-manager create "$(cat /tmp/space-create.json)")
umount /etc/easytier-manager/active
trap - EXIT
printf 'reply-start\\n%s\\nreply-end\\n' "$reply"
if uci -q get easytier_manager.space_probe >/dev/null; then echo section-present; else echo section-absent; fi
test ! -e /etc/easytier-manager/active/space_probe.toml && echo no-partial-active
test ! -e /etc/easytier-manager/last_good/space_probe.toml && echo no-partial-good
test ! -e /etc/easytier-manager/pending/space_probe && echo no-pending
test ! -e /var/run/easytier-manager-operation.lock && echo lock-released
test -d /etc/easytier-manager/active && test "$(ls -ld /etc/easytier-manager/active | awk '{print substr($1,2) ":" $3 ":" $4}')" = 'rwx------:root:root' && echo active-dir-healthy
""")
        storage_validate = marked_json(storage_failure, "validated-start", "validated-end")
        storage_reply = marked_json(storage_failure, "reply-start", "reply-end")
        record("validated TOML creation fails at target active write stage and rolls back without partial state",
               storage_validate.get("ok") is True and storage_reply.get("ok") is False and
               storage_reply.get("code") == "create_failed" and
               storage_reply.get("details", {}).get("rollback_completed") is True and
               isinstance(storage_reply.get("error"), str) and
               "section-absent" in storage_failure and "section-present" not in storage_failure and
               all(marker in storage_failure for marker in
                   ("no-partial-active", "no-partial-good", "no-pending", "lock-released", "active-dir-healthy")),
               {"validate": storage_validate, "reply": storage_reply,
                "rollback_markers": [line for line in storage_failure.splitlines() if line in
                                     ("section-absent", "no-partial-active", "no-partial-good", "no-pending",
                                      "lock-released", "active-dir-healthy")]})
        guest(router, "rm -f /tmp/space-validate.json /tmp/space-create.json /tmp/rpc-probe-create.json")

        modal_tests = browser_modal_contract_tests(browser)
        modal_cycles = modal_tests.get("cycles", [])
        modal_passed = (
            modal_tests.get("initialNullLeaves") == 0 and modal_tests.get("initialNullText") is False and
            modal_tests.get("initialNullModalLeaves") == 0 and
            modal_tests.get("openOverlay") is True and modal_tests.get("persistentOnOpen") == 1 and
            modal_tests.get("dialogRole") == "dialog" and modal_tests.get("ariaModal") == "true" and
            modal_tests.get("modeDescCount") == 3 and modal_tests.get("modeDescDisplay") == ["block", "block", "block"] and
            all(width > 40 for width in modal_tests.get("modeDescWidths", [])) and
            modal_tests.get("formRowCount", 0) >= 7 and
            len((modal_tests.get("formRowColumns") or "none").split()) >= 2 and
            modal_tests.get("formRowColumns") not in ("none", "") and
            float((modal_tests.get("bodyPadding") or "0px").split()[0].removesuffix("px")) >= 10 and
            modal_tests.get("footerButtons") == 3 and modal_tests.get("detailsPresent") == 1 and
            modal_tests.get("detailsOpen") is True and
            modal_tests.get("initialBanner", {}).get("hidden") is True and
            modal_tests.get("initialBanner", {}).get("display") == "none" and
            modal_tests.get("initialBanner", {}).get("text") == "" and
            modal_tests.get("focusInsideOnOpen") is True and modal_tests.get("tabWrapsInside") is True and
            modal_tests.get("transportBanner", {}).get("hidden") is False and
            modal_tests.get("transportBanner", {}).get("display") != "none" and
            modal_tests.get("transportBanner", {}).get("role") == "alert" and
            bool(modal_tests.get("transportBanner", {}).get("text", "").strip()) and
            "etm-banner-error" in modal_tests.get("transportBanner", {}).get("className", "") and
            modal_tests.get("transportStatus", {}).get("error") is True and
            modal_tests.get("buttonsEnabled") is True and
            modal_tests.get("retained") == {
                "label": "Transport probe", "id": "transport_probe", "name": "accept-transport",
                "secret": "transport-secret-123", "ipv4": "10.154.0.1/24", "device": "et_transport",
                "rpcPort": "15992", "listenPort": "11080"} and
            modal_tests.get("modalStillOpen") is True and modal_tests.get("aborted") == 1 and
            modal_tests.get("afterEscape", {}).get("overlayOpen") is False and
            modal_tests.get("afterEscape", {}).get("sameNode") is True and
            modal_tests.get("afterEscape", {}).get("modalCount") == 1 and
            modal_tests.get("afterEscape", {}).get("modalChildren") == 0 and
            modal_tests.get("afterEscape", {}).get("focusId") == "etm-new-join" and
            len(modal_cycles) == 3 and all(
                cycle.get("emptySecret") is True and cycle.get("bannerHidden") is True and
                cycle.get("sameNode") is True and cycle.get("focusId") == "etm-new-join"
                for cycle in modal_cycles) and
            modal_tests.get("afterRefreshFocusId") == "etm-new-join"
        )
        record("real browser modal layout, transport feedback, persistent node, focus restoration and safe reopen",
               modal_passed, modal_tests)

        notification_tests = browser_notification_recovery_test(browser)
        first_errors = notification_tests.get("firstError", {}).get("notices", {}).get("errorNotices", [])
        second_errors = notification_tests.get("secondError", {}).get("notices", {}).get("errorNotices", [])
        modal_errors = notification_tests.get("afterModalCycles", {}).get("notices", {}).get("errorNotices", [])
        poll_notices = notification_tests.get("afterPollInterval", {}).get("notices", {})
        poll_errors = poll_notices.get("errorNotices", [])
        recovery_notices = notification_tests.get("afterRecovery", {}).get("notices", {})
        new_notices = notification_tests.get("afterNewError", {}).get("notices", {})
        new_errors = new_notices.get("errorNotices", [])
        priv_on_notices = notification_tests.get("afterPrivacyOn", {}).get("notices", {})
        priv_off_notices = notification_tests.get("afterPrivacyOff", {}).get("notices", {})
        notification_passed = (
            len(first_errors) == 1 and
            first_errors[0].get("role") == "alert" and
            first_errors[0].get("visible") is True and
            bool(first_errors[0].get("text")) and
            len(notification_tests.get("firstError", {}).get("notices", {}).get("alertRoleNotices", [])) == 1 and
            notification_tests.get("firstError", {}).get("aborted", 0) >= 1 and
            notification_tests.get("firstError", {}).get("statusError") is True and
            notification_tests.get("secondError", {}).get("aborted", 0) >= 2 and
            len(second_errors) == 1 and
            second_errors[0].get("text") == first_errors[0].get("text") and
            len(modal_errors) == 1 and
            len(poll_errors) == 1 and
            poll_errors[0].get("role") == "alert" and
            poll_errors[0].get("visible") is True and
            poll_errors[0].get("text") == first_errors[0].get("text") and
            len(poll_notices.get("alertRoleNotices", [])) == 1 and
            notification_tests.get("afterPollInterval", {}).get("statusError") is True and
            len(recovery_notices.get("errorNotices", [])) == 0 and
            len(recovery_notices.get("alertRoleNotices", [])) == 0 and
            len(recovery_notices.get("successNotices", [])) == 1 and
            recovery_notices["successNotices"][0].get("role") == "presentation" and
            notification_tests.get("afterRecovery", {}).get("statusError") is False and
            bool(notification_tests.get("afterRecovery", {}).get("status", "").strip()) and
            notification_tests.get("afterRecovery", {}).get("bannerErrors") == 0 and
            len(new_errors) == 1 and
            new_errors[0].get("role") == "alert" and
            new_errors[0].get("visible") is True and
            len(new_notices.get("alertRoleNotices", [])) == 1 and
            notification_tests.get("afterNewError", {}).get("statusError") is True and
            notification_tests.get("afterNewError", {}).get("aborted", 0) >= 1 and
            len(priv_on_notices.get("errorNotices", [])) == 0 and
            len(priv_on_notices.get("successNotices", [])) == 0 and
            len(priv_on_notices.get("alertRoleNotices", [])) == 0 and
            notification_tests.get("afterPrivacyOn", {}).get("privacyBanners") == 1 and
            notification_tests.get("afterPrivacyOn", {}).get("status", "") == "" and
            notification_tests.get("afterPrivacyOn", {}).get("statusError") is False and
            notification_tests.get("afterPrivacyOff", {}).get("privacyBanners") == 0 and
            len(priv_off_notices.get("errorNotices", [])) == 0
        )
        record("real browser dedupes polling failures, survives modal cycles, and clears error notices after recovery",
               notification_passed, notification_tests)

        a_created = browser_create(browser, {"id":"net_a","label":"Synthetic A","name":"accept-a","secret":secret_a,
            "address":"10.144.0.1/24","device":"et_net_a","rpc_port":15901,"listen_port":11010,
            "peer":"tcp://198.51.100.20:11010\nudp://198.51.100.20:11010"})
        record("browser creates A as a disabled network",
               a_created["selected"] and not a_created["failed"] and a_created.get("overlayOpen") is False and
               a_created.get("persistentModalCount") == 1 and a_created.get("focusId") == "etm-new-join" and
               not a_created.get("inlineError") and not a_created.get("pageErrors"), a_created)
        initial_good = guest(router, "cmp -s /etc/easytier-manager/active/net_a.toml /etc/easytier-manager/last_good/net_a.toml && echo first-create-copy")
        record("create initializes last_good equal to active",
               "first-create-copy" in initial_good,
               {"last_good_matches_active": "first-create-copy" in initial_good})
        a_created["stun"] = browser_disable_stun(browser, "net_a")
        a_acl = browser_chain_action(browser, "net_a", 0, 1)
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
        a_acl_after = guest(router, "grep '^default_action' /etc/easytier-manager/active/net_a.toml")
        record("browser saves A ACL and STUN changes through the editor and updates last_good",
               applied_a["completed"] and not applied_a["failed"] and
               a_acl.get("chainCount") == 3 and all(v == "1" for v in a_acl.get("actions", [])) and
               a_acl.get("sourceActions") == ["1", "1", "1"] and
               [line for line in a_acl_after.splitlines() if line] == ["default_action = 1"] * 3 and
               guest(router, "grep -Fq 'stun_servers = []' /etc/easytier-manager/last_good/net_a.toml && echo good-prev") == "good-prev",
               {"apply":applied_a, "acl":a_acl, "active_acl":a_acl_after})
        _gen_a, _rev_a = rpc_tokens(router, "net_a")
        _src_a = guest(router, "cat /etc/easytier-manager/active/net_a.toml")
        valid_a = json.loads(guest(router, "ubus call luci.easytier-manager validate " + shlex.quote(json.dumps({"id":"net_a","source":_src_a,"rpc_port":15901,"expected_generation":_gen_a,"expected_revision":_rev_a})), timeout=30))
        if valid_a.get("ok") is not True:
            valid_a["core_check"] = guest(router, "/usr/bin/easytier-core --check-config -c /etc/easytier-manager/active/net_a.toml 2>&1; echo core_rc=$?")
            valid_a["manager_check"] = guest(router, "/usr/bin/easytier-manager-tomlcheck --check-file /etc/easytier-manager/active/net_a.toml 2>&1; echo manager_rc=$?")
            valid_a["active"] = guest(router, "cat /etc/easytier-manager/active/net_a.toml")
        record("backend accepts the browser-generated A configuration with Core", valid_a.get("ok") is True, valid_a)
        _gen_a2, _rev_a2 = rpc_tokens(router, "net_a")
        enabled_a = json.loads(guest(router, "ubus call luci.easytier-manager set_enabled " + shlex.quote(json.dumps({"id":"net_a","enabled":True,"expected_generation":_gen_a2,"expected_revision":_rev_a2})), timeout=60))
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
cp /etc/easytier-manager/active/net_a.toml /etc/easytier-manager/active/net_a.toml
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
        ping_a = ping_probe(router, "10.144.0.2", "et_net_a", 3, True)
        record("A reaches its synthetic peer over the exact EasyTier device", ping_a["ok"], ping_a)

        b_created = browser_create(browser, {"id":"net_b","label":"Synthetic B with a deliberately long display label","name":"accept-b","secret":secret_b,
            "address":"10.145.0.1/24","device":"et_net_b","rpc_port":15902,"listen_port":11020,
            "peer":"tcp://198.51.100.20:11020\nudp://198.51.100.20:11020"})
        b_created["stun"] = browser_disable_stun(browser, "net_b")
        b_rows = json.loads(guest(router, "ubus call luci.easytier-manager list '{}'"))["instances"]
        record("browser creates B using independent RPC and listener ports",
               not b_created["failed"] and b_created["selected"] and
               any(row["id"] == "net_b" and row["rpc_port"] == 15902 for row in b_rows),
               {"browser": b_created, "backend": b_rows})
        geometry = browser_network_cell_geometry(browser)
        geometry_rows = [row for width in ("390", "768", "1440") for row in geometry.get(width, {}).get("rows", [])]
        geometry_ok = (
            all(geometry.get(width, {}).get("viewportWidth") == int(width) for width in ("390", "768", "1440")) and
            all(geometry.get(width, {}).get("docFits") and geometry.get(width, {}).get("tableFits") and
                geometry.get(width, {}).get("scrollFits") for width in ("390", "768", "1440")) and
            len(geometry_rows) == 6 and
            {row.get("id") for row in geometry_rows} == {"net_a", "net_b"} and
            any("deliberately long" in row.get("nameText", "") for row in geometry_rows) and
            all(row.get("hasId") and row.get("hasRevision") and row.get("hasPort") and
                row.get("tdScrollLE") and row.get("cellScrollLE") and row.get("nameScrollLE") and
                row.get("metaScrollLE") and row.get("cellWithinTd") and row.get("nameWithinTd") and
                row.get("metaWithinTd") and row.get("tdWithinTable") and row.get("contentWithinScroll") and
                row.get("nameVisible") and row.get("metaVisible") and
                row.get("tdNotHidden") and row.get("cellNotHidden") and row.get("nameNotHidden") and
                row.get("metaNotHidden") for row in geometry_rows))
        record("real browser overview Network cell geometry and metadata stay visible at 390, 768 and 1440",
               geometry_ok, geometry)
        async_cases = browser_async_regressions(browser)
        record("real browser discards cross-network and privacy-mode late responses",
               async_cases["lateSourceDiscarded"] and async_cases["privacySourceDiscarded"] and
               async_cases["staleDiagnosisDiscarded"] and async_cases["intercepted"], async_cases)
        record("real browser serializes apply while a request is pending",
               async_cases["controlsLocked"] and async_cases["applyCalls"] == 1, async_cases)

        # F2 regression: two authenticated admins, same-ID delete/recreate, stale editor
        # conflict, list failure retry, cancel, a third concurrent change during reload,
        # revision conflict, synced row, and immediate overview delete without Refresh.
        f2_id = "net_recreated"
        f2_old_label = "Old F2 label"
        f2_new_label = "Recreated F2"
        f2_third_label = "Third concurrent label"
        f2_final_label = "Final F2 label"
        f2_local_comment = "# stale local edit"
        f2_second_comment = "# second stale local edit"
        other_tokens_before = {nid: rpc_tokens(router, nid) for nid in ("net_a", "net_b")}
        other_hashes_before = guest(router, "sha256sum /etc/easytier-manager/active/net_a.toml /etc/easytier-manager/active/net_b.toml /etc/easytier-manager/last_good/net_a.toml /etc/easytier-manager/last_good/net_b.toml")
        f2_old_created = browser_create(browser, {
            "id": f2_id, "label": f2_old_label, "name": "accept-f2-old",
            "secret": secret_f2_old, "address": "10.163.0.1/24", "device": "et_f2_old",
            "rpc_port": 15941, "listen_port": 11061, "peer": ""})
        f2_open = browser_f2_start_stale_editor(browser, f2_id, secret_f2_old, f2_local_comment)
        f2_admin2 = AdminBrowser("easytier-manager-f2-admin2-" + secrets.token_hex(4))
        f2_admin2.open("http://192.168.5.1/cgi-bin/luci/")
        f2_login2 = browser_login(f2_admin2, password)
        f2_delete_old = browser_delete_network(f2_admin2, f2_id)
        f2_new_created = browser_create(f2_admin2, {
            "id": f2_id, "label": f2_new_label, "name": "accept-f2-new",
            "secret": secret_f2_new, "address": "10.164.0.1/24", "device": "et_f2_new",
            "rpc_port": 15942, "listen_port": 11062, "peer": ""})
        f2_admin2.close()
        f2_gen_before, f2_rev_before = rpc_tokens(router, f2_id)
        f2_active_hash_before = guest(router, "sha256sum /etc/easytier-manager/active/net_recreated.toml | awk '{print $1}'").strip()
        f2_save1 = browser_f2_click_save_conflict(browser, "deleted and recreated", "# stale local edit")
        f2_gen_after_save, f2_rev_after_save = rpc_tokens(router, f2_id)
        f2_active_hash_after_save = guest(router, "sha256sum /etc/easytier-manager/active/net_recreated.toml | awk '{print $1}'").strip()
        f2_save1_text = " ".join((f2_save1.get("panelText", ""), f2_save1.get("bannerText", ""), f2_save1.get("status", "")))
        f2_save1_ok = (
            f2_old_created.get("selected") and not f2_old_created.get("failed") and
            f2_open.get("loaded") and f2_open.get("hasOldSecret") and f2_open.get("hasLocalEdit") and
            "admin/vpn/easytier-manager" in f2_login2.get("url", "") and not f2_login2.get("errors") and
            f2_delete_old.get("completed") and not f2_delete_old.get("failed") and
            f2_new_created.get("selected") and not f2_new_created.get("failed") and
            re.fullmatch(r"[0-9a-f]{16}", f2_gen_before or "") is not None and f2_rev_before == 1 and
            f2_save1.get("conflictPanel") is True and f2_save1.get("editorOpen") is True and
            f2_save1.get("saveEnabled") is True and f2_save1.get("sourceStillLocal") is True and
            "deleted and recreated" in f2_save1_text.lower() and
            f2_gen_after_save == f2_gen_before and f2_rev_after_save == f2_rev_before and
            f2_active_hash_after_save == f2_active_hash_before)
        record("real dual-admin same-ID delete/recreate rejects stale editor save without mutating the new network",
               f2_save1_ok, {"open": f2_open, "deleteOld": f2_delete_old, "newCreate": f2_new_created,
                             "saveConflict": f2_save1, "newGenerationKept": f2_gen_after_save == f2_gen_before,
                             "newRevisionKept": f2_rev_after_save == f2_rev_before,
                             "activeFileKept": f2_active_hash_after_save == f2_active_hash_before})

        f2_list_fail = browser_f2_reload_list_failure_and_cancel(browser)
        third_payload = {"id": f2_id, "label": f2_third_label,
                         "expected_generation": f2_gen_before, "expected_revision": f2_rev_before}
        third_cmd = "ubus call luci.easytier-manager set_label " + shlex.quote(json.dumps(third_payload))
        third_launcher = f"""cat > /tmp/f2-third-change.sh <<'EOF'
#!/bin/sh
sleep 4
{third_cmd} > /tmp/f2-third-change.json 2>&1
EOF
chmod 0755 /tmp/f2-third-change.sh
rm -f /tmp/f2-third-change.json /tmp/f2-third-change.pid
start-stop-daemon -S -b -m -p /tmp/f2-third-change.pid -x /bin/sh -- /tmp/f2-third-change.sh
"""
        guest(router, third_launcher)
        f2_third = browser_f2_reload_after_concurrent_change(browser)
        third_raw = guest(router, "for n in $(seq 1 40); do test -s /tmp/f2-third-change.json && break; sleep 0.25; done; cat /tmp/f2-third-change.json 2>/dev/null || true")
        try:
            third_reply = json.loads(third_raw)
        except Exception:
            third_reply = {}
        f2_gen_third, f2_rev_third = rpc_tokens(router, f2_id)
        f2_active_hash_third = guest(router, "sha256sum /etc/easytier-manager/active/net_recreated.toml | awk '{print $1}'").strip()
        f2_reload_third = browser_f2_reload_success(browser, f2_id, f2_third_label, secret_f2_new, "# stale local edit")
        f2_append = browser_f2_append_local_edit(browser, f2_second_comment)
        final_payload = {"id": f2_id, "label": f2_final_label,
                         "expected_generation": f2_gen_before, "expected_revision": f2_rev_third}
        f2_final_rpc = json.loads(guest(router, "ubus call luci.easytier-manager set_label " + shlex.quote(json.dumps(final_payload)), timeout=30))
        f2_gen_final, f2_rev_final = rpc_tokens(router, f2_id)
        f2_active_hash_final = guest(router, "sha256sum /etc/easytier-manager/active/net_recreated.toml | awk '{print $1}'").strip()
        f2_save2 = browser_f2_click_save_conflict(browser, "modified by another administrator", "# second stale local edit")
        f2_gen_after_save2, f2_rev_after_save2 = rpc_tokens(router, f2_id)
        f2_active_hash_after_save2 = guest(router, "sha256sum /etc/easytier-manager/active/net_recreated.toml | awk '{print $1}'").strip()
        f2_save2_text = " ".join((f2_save2.get("panelText", ""), f2_save2.get("bannerText", ""), f2_save2.get("status", "")))
        f2_reload_final = browser_f2_reload_success(browser, f2_id, f2_final_label, secret_f2_new, "# second stale local edit")
        f2_reload_final["delete"] = browser_f2_back_and_delete(browser, f2_id, f2_final_label)
        f2_rows_after = json.loads(guest(router, "ubus call luci.easytier-manager list '{}'"))["instances"]
        f2_absent = not any(row["id"] == f2_id for row in f2_rows_after)
        f2_files_absent = guest(router, """test ! -e /etc/easytier-manager/active/net_recreated.toml &&
test ! -e /etc/easytier-manager/last_good/net_recreated.toml && ! uci -q get easytier_manager.net_recreated >/dev/null &&
test ! -e /etc/easytier-manager/pending/net_recreated && echo f2-clean""")
        other_tokens_after = {nid: rpc_tokens(router, nid) for nid in ("net_a", "net_b")}
        other_hashes_after = guest(router, "sha256sum /etc/easytier-manager/active/net_a.toml /etc/easytier-manager/active/net_b.toml /etc/easytier-manager/last_good/net_a.toml /etc/easytier-manager/last_good/net_b.toml")
        read_only_methods = {"list", "get_source"}
        third_methods = set(f2_third.get("rpcMethods", []))
        reload_third_methods = set(f2_reload_third.get("rpcMethods", []))
        reload_final_methods = set(f2_reload_final.get("rpcMethods", []))
        f2_recovery_ok = (
            f2_list_fail.get("abortedListRequests") == 1 and
            f2_list_fail.get("failure", {}).get("panelVisible") is True and
            f2_list_fail.get("failure", {}).get("reloadEnabled") is True and
            f2_list_fail.get("failure", {}).get("statusError") is True and
            f2_list_fail.get("failure", {}).get("sourceStillLocal") is True and
            bool(f2_list_fail.get("failure", {}).get("status", "").strip() or f2_list_fail.get("failure", {}).get("banner", "").strip()) and
            f2_list_fail.get("cancel", {}).get("overwriteModalClosed") is True and
            f2_list_fail.get("cancel", {}).get("editorStillOpen") is True and
            f2_list_fail.get("cancel", {}).get("conflictPanelVisible") is True and
            f2_list_fail.get("cancel", {}).get("sourceStillLocal") is True and
            f2_third.get("heldGetSourceRequests") == 1 and
            f2_third.get("conflictPanelVisible") is True and
            "changed again" in f2_third.get("bannerText", "") and
            f2_third.get("reloadEnabled") is True and
            third_methods <= read_only_methods and
            f2_third.get("sourceStillLocal") is True and f2_third.get("sourceHasReplacement") is False and
            third_reply.get("ok") is True and third_reply.get("label") == f2_third_label and
            third_reply.get("revision") == f2_rev_before + 1 and
            f2_rev_third == f2_rev_before + 1 and
            f2_active_hash_third == f2_active_hash_before and
            f2_reload_third.get("conflictGone") is True and
            f2_reload_third.get("sourceHasNewSecret") is True and
            f2_reload_third.get("sourceHasStaleComment") is False and
            f2_reload_third.get("headerLabel") == f2_third_label and
            ("r" + str(f2_rev_third)) in f2_reload_third.get("headerMeta", "") and
            f2_reload_third.get("bannerErrors") == 0 and f2_reload_third.get("statusError") is False and
            reload_third_methods <= read_only_methods and
            f2_append.get("localEditApplied") is True and
            f2_final_rpc.get("ok") is True and f2_final_rpc.get("revision") == f2_rev_third + 1 and
            f2_rev_final == f2_rev_third + 1 and
            f2_active_hash_final == f2_active_hash_before and
            f2_save2.get("conflictPanel") is True and f2_save2.get("sourceStillLocal") is True and
            f2_save2.get("saveEnabled") is True and
            "modified by another administrator" in f2_save2_text.lower() and
            f2_gen_after_save2 == f2_gen_before and f2_rev_after_save2 == f2_rev_final and
            f2_active_hash_after_save2 == f2_active_hash_before and
            f2_reload_final.get("conflictGone") is True and
            f2_reload_final.get("sourceHasNewSecret") is True and
            f2_reload_final.get("sourceHasStaleComment") is False and
            f2_reload_final.get("headerLabel") == f2_final_label and
            ("r" + str(f2_rev_final)) in f2_reload_final.get("headerMeta", "") and
            reload_final_methods <= read_only_methods and
            f2_reload_final.get("delete", {}).get("deleteCompleted") is True and
            f2_reload_final.get("delete", {}).get("deleteFailed") is False and
            f2_reload_final.get("delete", {}).get("deleteRowGone") is True and
            f2_reload_final.get("delete", {}).get("backButtonPresent") is False and
            f2_final_label in f2_reload_final.get("delete", {}).get("rowText", "") and
            "15942" in f2_reload_final.get("delete", {}).get("metadata", "") and
            f2_absent and "f2-clean" in f2_files_absent and
            other_tokens_after == other_tokens_before and other_hashes_after == other_hashes_before)
        record("real browser reload-latest failure retry, cancel, concurrent change, revision conflict and immediate overview delete succeed",
               f2_recovery_ok,
               {"listFailureCancel": f2_list_fail, "thirdChange": f2_third, "thirdReplyOk": third_reply.get("ok"),
                "thirdRevision": third_reply.get("revision"), "reloadThird": f2_reload_third,
                "revisionConflictSave": f2_save2, "reloadFinal": f2_reload_final,
                "backendAbsent": f2_absent, "filesClean": f2_files_absent,
                "otherNetworksUnchanged": other_tokens_after == other_tokens_before and other_hashes_after == other_hashes_before})

        b_acl_source = browser_chain_action(browser, "net_b", 0, 1)
        b_acl_apply = browser_apply(browser, True)
        _gen_b0, _rev_b0 = rpc_tokens(router, "net_b")
        b_config_before = guest(router, "sha256sum /etc/easytier-manager/active/net_b.toml /etc/easytier-manager/last_good/net_b.toml")
        applied_b = browser_enable_network(browser, "net_b")
        b_config_after = guest(router, "sha256sum /etc/easytier-manager/active/net_b.toml /etc/easytier-manager/last_good/net_b.toml")
        b_active_actions = guest(router, "grep '^default_action' /etc/easytier-manager/active/net_b.toml")
        b_capture = applied_b.get("requestCaptured", [])
        enable_request = {}
        enable_response = {}
        enable_request_info = decode_rpc_request_body(b_capture[0]["body"]) if b_capture else {}
        enable_request_args = next((item for item in enable_request_info.get("dicts", [])
                                    if item.get("id") == "net_b" and "enabled" in item), {})
        try:
            enable_response = decode_rpc_http_response(b_capture[0]["responseText"]) if b_capture else {}
        except Exception:
            enable_response = {}
        enable_request = {
            "url": b_capture[0]["url"] if b_capture else "",
            "method": b_capture[0]["method"] if b_capture else "",
            "status": b_capture[0]["status"] if b_capture else 0,
            "methodPresent": "set_enabled" in enable_request_info.get("strings", []),
            "objectPresent": "luci.easytier-manager" in enable_request_info.get("strings", []),
            "args": enable_request_args,
        }
        backend_b_rows = json.loads(guest(router, "ubus call luci.easytier-manager list '{}'"))["instances"]
        backend_b_row = next((row for row in backend_b_rows if row["id"] == "net_b"), {})
        status_b = json.loads(guest(router, "ubus call service list '{\"name\":\"easytier-manager\"}'"))['easytier-manager']['instances']
        a_pid = status_b.get('net_a', {}).get('pid')
        b_pid = status_b.get('net_b', {}).get('pid')
        ping_b = ping_probe(router, "10.145.0.2", "et_net_b", 3, True)
        enable_request_ok = (
            len(b_capture) == 1 and enable_request["status"] == 200 and
            enable_request["methodPresent"] and enable_request["objectPresent"] and
            enable_request_args.get("id") == "net_b" and enable_request_args.get("enabled") is True and
            enable_request_args.get("expected_generation") == _gen_b0 and
            int(enable_request_args.get("expected_revision", -1)) == _rev_b0)
        enable_response_ok = (
            isinstance(enable_response, dict) and enable_response.get("ok") is True and
            enable_response.get("id") == "net_b" and enable_response.get("changed") is True and
            enable_response.get("enabled") is True and
            int(enable_response.get("revision", -1)) == _rev_b0 + 1 and
            isinstance(enable_response.get("pid"), int) and enable_response.get("pid", 0) > 1)
        record("browser applies ACL and enables B with verified request, response, PID, token, config and traffic",
               not b_acl_apply["failed"] and b_acl_apply["completed"] and
               b_acl_source["actions"] == ["1"] * 3 and b_acl_source["sourceActions"] == ["1"] * 3 and
               applied_b["completed"] and not applied_b["failed"] and enable_request_ok and enable_response_ok and
               backend_b_row.get("enabled") is True and backend_b_row.get("running") is True and
               backend_b_row.get("local_ready") is True and backend_b_row.get("generation") == _gen_b0 and
               backend_b_row.get("revision") == _rev_b0 + 1 and backend_b_row.get("pid") == enable_response.get("pid") and
               b_pid == enable_response.get("pid") and bool(a_pid) and bool(b_pid) and
               b_config_before == b_config_after and
               [line for line in b_active_actions.splitlines() if line] == ["default_action = 1"] * 3 and
               ping_b["ok"],
               {"browser_enable": {k:v for k,v in applied_b.items() if k != "requestCaptured"},
                "request": enable_request, "response": enable_response,
                "backend_row": backend_b_row, "a_pid": a_pid, "b_pid": b_pid,
                "config_unchanged_during_enable": b_config_before == b_config_after,
                "active_actions": [line.strip() for line in b_active_actions.splitlines() if line],
                "traffic": ping_b})
        record("B reaches its synthetic peer while A remains managed", ping_b["ok"] and bool(a_pid) and bool(b_pid), ping_b)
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
        denied_ping = ping_probe(router, "10.144.0.2", "et_net_a", 2, False)
        denied_acl = guest(router, "grep '^default_action' /etc/easytier-manager/active/net_a.toml")
        record("A's inbound default-deny ACL blocks synthetic peer traffic", acl_deny_apply["completed"] and
               not acl_deny_apply["failed"] and denied_ping["ok"] and
               acl_deny_source["actions"] == ["2"] * 3 and
               acl_deny_source["sourceActions"] == ["2"] * 3 and
               [line for line in denied_acl.splitlines() if line] == ["default_action = 2"] * 3,
               {"apply":acl_deny_apply["status"],"ping":denied_ping,"form_chains":acl_deny_source["chainCount"],
                "actions":acl_deny_source["actions"],"source_actions":acl_deny_source["sourceActions"]})
        acl_allow_source = browser_chain_action(browser, "net_a", 0, 1)
        acl_allow_apply = browser_apply(browser, True)
        allowed_ping = wait_route_ping(router, "10.144.0.2", "et_net_a", timeout=30)
        allowed_acl = guest(router, "grep '^default_action' /etc/easytier-manager/active/net_a.toml")
        record("A ACL allow restores the permitted peer path", acl_allow_apply["completed"] and
               not acl_allow_apply["failed"] and allowed_ping["ok"] and
               acl_allow_source["actions"] == ["1"] * 3 and
               acl_allow_source["sourceActions"] == ["1"] * 3 and
               [line for line in allowed_acl.splitlines() if line] == ["default_action = 1"] * 3,
               {"apply":acl_allow_apply["status"],"ping":allowed_ping,"form_chains":acl_allow_source["chainCount"],
                "actions":acl_allow_source["actions"],"source_actions":acl_allow_source["sourceActions"],
                "active_actions":[line.strip() for line in allowed_acl.splitlines() if line]})
        a_pid = json.loads(guest(router, "ubus call service list '{\"name\":\"easytier-manager\"}'"))['easytier-manager']['instances']['net_a']['pid']

        cross_route = guest(peer, "ip route replace 10.145.0.99/32 dev et_peer_a && ip route get 10.145.0.99")
        router_b_route = guest(router, "ip route get 10.145.0.99; cat /proc/sys/net/ipv4/ip_forward")
        cross_route_plain = probes.strip_ansi(cross_route)
        router_b_route_plain = probes.strip_ansi(router_b_route)
        tx_before = guest(router, "ip -s link show dev et_net_b | awk '/TX:/ {getline; print $2; exit}'").strip()
        cross_network = ping_probe(peer, "10.145.0.99", "et_peer_a", 2, False)
        time.sleep(1)
        tx_after = guest(router, "ip -s link show dev et_net_b | awk '/TX:/ {getline; print $2; exit}'").strip()
        lan_route_result = common.run_in_peer_root("ordinary", ["ip", "route", "get", "10.144.0.2"], timeout=10)
        lan_route_plain = probes.strip_ansi(lan_route_result.stdout + lan_route_result.stderr)
        lan_route_ok = probes.route_uses_device(lan_route_plain, "eth0")
        lan_result = common.run_in_peer_root("ordinary", ["ping", "-c", "2", "-W", "1", "10.144.0.2"], timeout=10)
        lan_ping_output = lan_result.stdout + lan_result.stderr
        lan_ping_ok, lan_ping_detail = probes.ping_outcome(lan_ping_output, lan_result.returncode, 2, False)
        wan_positive = ping_probe(router, "198.51.100.20", "eth1", 1, True)
        guest(router, """nft add table inet etm_lab
nft 'add chain inet etm_lab output { type filter hook output priority -20; policy accept; }'
ip route replace 203.0.113.250/32 via 198.51.100.20 dev eth1
nft 'add rule inet etm_lab output oifname "eth1" ip daddr 203.0.113.250 icmp type echo-request counter drop'
""")
        wan_blocked = ping_probe(router, "203.0.113.250", "eth1", 2, False)
        nft_chain = guest(router, "nft list chain inet etm_lab output")
        time.sleep(1)
        lan_capture_path = WORK / "logs/router-lan-icmp.capture"
        wan_capture_path = WORK / "logs/router-wan-icmp.capture"
        lan_capture = lan_capture_path.read_text(errors="replace") if lan_capture_path.exists() else ""
        wan_capture = wan_capture_path.read_text(errors="replace") if wan_capture_path.exists() else ""
        record("forwarding from A into B is denied by separate native firewall zones", "dev et_peer_a" in cross_route_plain and
               "dev et_net_b" in router_b_route_plain and "10.145.0.99" in router_b_route_plain and
               cross_network["ok"] and tx_before == tx_after,
               {"peer_route":cross_route_plain,"router_route":router_b_route_plain,"result":cross_network,
                "b_tun_tx_packets_before":tx_before,"b_tun_tx_packets_after":tx_after})
        record("ordinary LAN client cannot forward into EasyTier A", lan_route_ok and lan_ping_ok and
               "10.144.0.2" in lan_capture and "192.168.5.92" in lan_capture,
               {"route":lan_route_plain,"ping_rc":lan_result.returncode,"ping":probes.strip_ansi(lan_ping_output)[-250:],
                "ping_outcome":lan_ping_detail,"capture":lan_capture[-1600:]})
        wan_counter = re.search(r"counter packets ([0-9]+)", nft_chain)
        # A locally generated packet dropped by the OUTPUT nft rule can surface as
        # an immediate ping sendto EPERM instead of a timeout summary; the nft
        # counter and absent destination packet independently confirm the block.
        wan_blocked_confirmed = (wan_blocked["route_ok"] is True and wan_blocked["ping_ok"] is False and
                                 ("missing_parseable_summary" in str(wan_blocked.get("detail", {}).get("reason")) or
                                  "100% packet loss" in wan_blocked.get("output", "") or
                                  "Operation not permitted" in wan_blocked.get("output", "")))
        record("local WAN capture sees only synthetic control and confirms blocked RFC 5737 traffic",
               wan_positive["ok"] and wan_blocked_confirmed and
               wan_counter is not None and int(wan_counter.group(1)) >= 1 and
               "198.51.100.10" in wan_capture and "198.51.100.20" in wan_capture and "203.0.113.250" not in wan_capture,
               {"control":wan_positive,"blocked":wan_blocked,"nft_chain":nft_chain[-500:],"capture":wan_capture[-1600:]})

        # Keep A probes running for the full B transaction so the checks overlap the restart window.
        guest(peer, """rm -f /tmp/a-during-b.log /tmp/a-during-b.stop
cat >/tmp/a-during-b.sh <<'EOF'
while [ ! -e /tmp/a-during-b.stop ]; do
  started=$(date +%s)
  route="$(ip route get 10.144.0.1 2>/dev/null)"
  case " $route " in *" dev et_peer_a "*) route_ok=1;; *) route_ok=0;; esac
  if ping -I et_peer_a -q -c 1 -W 2 10.144.0.1 >/tmp/a-during-b-last.log 2>&1; then rc=0; else rc=$?; fi
  loss=$(grep -o '[0-9][0-9]*% packet loss' /tmp/a-during-b-last.log | tail -n 1)
  printf '%s %s %s %s\\n' "$started" "$rc" "$route_ok" "$loss" >>/tmp/a-during-b.log
  sleep 1
done
EOF
chmod 0700 /tmp/a-during-b.sh
/tmp/a-during-b.sh >/dev/null 2>&1 </dev/null &
echo $! >/tmp/a-during-b.pid
""")
        time.sleep(2)
        ping_window_start = int(guest(peer, "date +%s").strip().splitlines()[-1])
        _gen_b_before_edit, _rev_b_before_edit = rpc_tokens(router, "net_b")
        edit_b = json_result(browser.code("""async page => {
  const captured = [];
  const waiters = [];
  const onResponse = response => {
    const request = response.request();
    const body = request.postData() || '';
    if (body.includes('apply') && body.includes('net_b')) {
      waiters.push(response.text().then(text => captured.push({
        url:request.url(), method:request.method(), status:response.status(), body, responseText:text
      })).catch(() => {}));
    }
  };
  page.on('response', onResponse);
  await page.locator('[data-edit="net_b"]').click();
  await page.locator('#etm-editor-save').waitFor({timeout:30000});
  await page.locator('#etm-tab-general').click();
  const policy = page.locator('#etm-edit-secret-mode');
  const replacement = page.locator('#etm-edit-new-secret');
  for (const mode of ['keep', 'replace', 'clear', 'keep']) {
    await policy.selectOption(mode);
    await replacement.waitFor({state:'attached'});
    if (await replacement.isVisible() !== (mode === 'replace'))
      throw new Error('Unexpected replacement secret field visibility in ' + mode + ' mode');
  }
  await page.locator('#etm-edit-hostname').fill('accept-b-updated');
  await page.locator('#etm-edit-hostname').dispatchEvent('change');
  await page.locator('#etm-tab-toml').click();
  const sourceAfterEdit = await page.locator('#etm-toml-source').inputValue();
  await page.locator('#etm-status').evaluate(el => { el.textContent = ''; el.classList.remove('alert-message-error'); });
  await page.locator('#etm-editor-save').click();
  await page.waitForFunction(() => !document.querySelector('#etm-editor-save') ||
    document.querySelector('#etm-status')?.classList.contains('alert-message-error'), null, {timeout:60000});
  await page.waitForTimeout(150);
  await Promise.all(waiters);
  page.off('response', onResponse);
  return JSON.stringify({status:(await page.locator('#etm-status').innerText().catch(() => '')),
    failed:await page.locator('#etm-status').evaluate(el => el.classList.contains('alert-message-error')).catch(() => false),
    patched:sourceAfterEdit.includes('hostname = "accept-b-updated"'),
    requestCaptured:captured});
}""", "edit-b.js", timeout=80))
        ping_window_end = int(guest(peer, "date +%s").strip().splitlines()[-1])
        ping_finish = guest(peer, "touch /tmp/a-during-b.stop; for n in $(seq 1 10); do kill -0 \"$(cat /tmp/a-during-b.pid)\" 2>/dev/null || break; sleep 1; done; cat /tmp/a-during-b.log", timeout=20)
        after_b = json.loads(guest(router, "ubus call service list '{\"name\":\"easytier-manager\"}'"))['easytier-manager']['instances']
        after_a_pid = after_b.get('net_a', {}).get('pid')
        after_b_pid = after_b.get('net_b', {}).get('pid')
        manager_log_b = guest(router, "logread | grep -Ei 'rpcd|procd|easytier-manager' | tail -n 60")
        tun_b_after = guest(router, "ip tuntap show dev et_net_b 2>&1; ip -o -4 addr show dev et_net_b 2>&1")
        parsed_probes = []
        for line in ping_finish.splitlines():
            record_probe = probes.parse_shell_probe_record(line)
            if record_probe is not None and ping_window_start <= record_probe["start"] <= ping_window_end:
                parsed_probes.append(record_probe)
        all_a_probes_succeeded = (
            bool(parsed_probes) and
            all(item.get("route_ok") is True and item["rc"] == 0 and item["loss_percent"] == 0.0
                for item in parsed_probes))
        edit_capture = edit_b.get("requestCaptured", [])
        edit_request_info = decode_rpc_request_body(edit_capture[0]["body"]) if edit_capture else {}
        edit_request_args = next((item for item in edit_request_info.get("dicts", [])
                                  if item.get("id") == "net_b" and "source" in item), {})
        edit_source = edit_request_args.get("source", "")
        edit_request_summary = {
            "url": edit_capture[0]["url"] if edit_capture else "",
            "method": edit_capture[0]["method"] if edit_capture else "",
            "status": edit_capture[0]["status"] if edit_capture else 0,
            "methodPresent": "apply" in edit_request_info.get("strings", []),
            "objectPresent": "luci.easytier-manager" in edit_request_info.get("strings", []),
            "id": edit_request_args.get("id"),
            "label": edit_request_args.get("label"),
            "expected_generation": edit_request_args.get("expected_generation"),
            "expected_revision": edit_request_args.get("expected_revision"),
            "sourceLength": len(edit_source),
            "sourceHasUpdatedHostname": 'hostname = "accept-b-updated"' in edit_source,
        }
        edit_response = {}
        try:
            edit_response = decode_rpc_http_response(edit_capture[0]["responseText"]) if edit_capture else {}
        except Exception:
            edit_response = {}
        edit_request_ok = (
            len(edit_capture) == 1 and edit_request_summary["status"] == 200 and
            edit_request_summary["methodPresent"] and edit_request_summary["objectPresent"] and
            edit_request_summary["id"] == "net_b" and
            edit_request_summary["expected_generation"] == _gen_b_before_edit and
            int(edit_request_summary["expected_revision"] or -1) == _rev_b_before_edit and
            edit_request_summary["sourceHasUpdatedHostname"])
        edit_response_ok = (
            isinstance(edit_response, dict) and edit_response.get("ok") is True and
            edit_response.get("id") == "net_b" and edit_response.get("enabled") is True and
            edit_response.get("unchanged") is False and
            int(edit_response.get("revision", -1)) == _rev_b_before_edit + 1 and
            edit_response.get("pid") == after_b_pid and after_b_pid != b_pid)
        record("B Apply replaces only B while A PID and live traffic remain stable",
               not edit_b["failed"] and edit_b.get("patched") is True and
               edit_request_ok and edit_response_ok and
               after_a_pid == a_pid and after_b_pid != b_pid and all_a_probes_succeeded,
               {"apply":edit_b["status"],"request":edit_request_summary,"response":edit_response,
                "instances":after_b,"manager_log":manager_log_b,"tun_before":tun_b_before,"tun_after":tun_b_after,
                "a_pid_stable":after_a_pid == a_pid,
                "b_pid_changed":after_b_pid != b_pid,"ping_window":[ping_window_start,ping_window_end],
                "successful_a_samples_during_apply":parsed_probes,
                "continuous_a_ping_log":ping_finish})

        _gen_b_r, _rev_b_r = rpc_tokens(router, "net_b")
        invalid_restore = guest(router, """set -eu
cp /etc/easytier-manager/active/net_b.toml /etc/easytier-manager/recovery-before-invalid-restore-active.toml
cp /etc/easytier-manager/last_good/net_b.toml /etc/easytier-manager/recovery-before-invalid-restore-good.toml
chmod 0600 /etc/easytier-manager/recovery-before-invalid-restore-*.toml
printf '\\ninvalid = [\\n' >> /etc/easytier-manager/last_good/net_b.toml
""" + "reply=$(ubus call luci.easytier-manager restore " + shlex.quote(json.dumps({"id":"net_b","expected_generation":_gen_b_r,"expected_revision":_rev_b_r})) + ")\n" + """mv /etc/easytier-manager/recovery-before-invalid-restore-good.toml /etc/easytier-manager/last_good/net_b.toml
printf 'invalid-restore-reply-start\\n%s\\ninvalid-restore-reply-end\\n' "$reply"
if cmp -s /etc/easytier-manager/active/net_b.toml /etc/easytier-manager/recovery-before-invalid-restore-active.toml; then echo active-unchanged; else echo active-changed; fi
rm -f /etc/easytier-manager/recovery-before-invalid-restore-active.toml
""")
        invalid_restore_json = marked_json(invalid_restore, "invalid-restore-reply-start", "invalid-restore-reply-end")
        record("invalid last-good restore reports validation failure and preserves active",
               invalid_restore_json.get("ok") is False and
               invalid_restore_json.get("code") == "restore_validation_failed" and
               invalid_restore_json.get("details", {}).get("cause") == "invalid_toml" and
               invalid_restore_json.get("details", {}).get("rollback_completed") is True and
               "active-unchanged" in invalid_restore,
               {"reply":invalid_restore_json,"active_unchanged":"active-unchanged" in invalid_restore})
        guest(router, """set -eu
cp /etc/easytier-manager/last_good/net_b.toml /etc/easytier-manager/recovery-before-ui-invalid-restore.toml
chmod 0600 /etc/easytier-manager/recovery-before-ui-invalid-restore.toml
printf '\\ninvalid = [\\n' >> /etc/easytier-manager/last_good/net_b.toml
""")
        ui_invalid_restore = browser_menu_confirm(browser, "net_b", "Restore last good")
        guest(router, "mv /etc/easytier-manager/recovery-before-ui-invalid-restore.toml /etc/easytier-manager/last_good/net_b.toml")
        record("browser keeps the localized restore error after refreshing status",
               ui_invalid_restore["failed"] and
               any(message in ui_invalid_restore["status"] for message in (
                   "The last known good configuration could not be validated.",
                   "上一可用配置无法校验。")),
               ui_invalid_restore)

        # The prior active version is the last-good recovery target.
        restore = browser_menu_confirm(browser, "net_b", "Restore last good")
        old_b = guest(router, "sed -n '/^hostname =/p' /etc/easytier-manager/active/net_b.toml || true")
        record("B restore swaps active and last_good back to the previous known-good config",
               not restore["failed"] and old_b.strip() == 'hostname = "openwrt"' and
               {"restore": restore["status"], "active_hostname": old_b.strip()})
        second_restore = browser_menu_confirm(browser, "net_b", "Restore last good")
        toggled_b = guest(router, "sed -n '/^hostname =/p' /etc/easytier-manager/active/net_b.toml || true")
        record("restore confirmation explains the active/last_good swap and the next restore reverses it",
               not second_restore["failed"] and toggled_b.strip() == 'hostname = "accept-b-updated"' and
               ("swaps the current and previous saved configurations" in second_restore["confirmation"] or
                "交换当前配置与上一可用配置" in second_restore["confirmation"]),
               {"status":second_restore["status"],"confirmation":second_restore["confirmation"],
                "active_hostname":toggled_b.strip()})

        # 2.0.4 RPC checks: peer_summary, preview_restore, restart (preserving revision), and flat rpcd FD count.
        ps_raw = guest(router, "ubus call luci.easytier-manager peer_summary '{}'", timeout=20)
        ps = json.loads(ps_raw)
        ps_a = (ps.get("summaries") or {}).get("net_a") or {}
        ps_keys_ok = set(ps_a.keys()) == {"peer_count", "p2p_count", "relay_count", "best_lat_ms", "max_loss_rate"}
        record("2.0.4 peer_summary returns minimal privacy-safe counters for running peers",
               ps.get("ok") is True and ps_keys_ok and ps_a.get("peer_count", 0) >= 1 and
               "10.144.0." not in ps_raw and secret_a not in ps_raw and "openwrt" not in ps_raw and
               (ps_a.get("max_loss_rate") is None or 0 <= ps_a["max_loss_rate"] <= 100),
               {"summary_a": ps_a})
        list_before_204 = json.loads(guest(router, "ubus call luci.easytier-manager list '{}'"))["instances"]
        row_b_204 = next(row for row in list_before_204 if row["id"] == "net_b")
        pr_raw = guest(router, "ubus call luci.easytier-manager preview_restore " + shlex.quote(json.dumps({
            "id": "net_b",
            "expected_generation": row_b_204["generation"],
            "expected_revision": row_b_204["revision"],
        })), timeout=20)
        pr = json.loads(pr_raw)
        record("2.0.4 preview_restore returns secret-free structural diff",
               pr.get("ok") is True and pr.get("raw_changed") is True and pr.get("secret_changed") is False and
               (pr.get("active") or {}).get("hostname") == "accept-b-updated" and
               (pr.get("last_good") or {}).get("hostname") == "openwrt" and
               secret_b not in pr_raw and "network_secret" not in pr_raw,
               pr)
        restart_b_raw = guest(router, "ubus call luci.easytier-manager restart " + shlex.quote(json.dumps({
            "id": "net_b",
            "expected_generation": row_b_204["generation"],
            "expected_revision": row_b_204["revision"],
        })), timeout=40)
        restart_b = json.loads(restart_b_raw)
        list_after_restart = json.loads(guest(router, "ubus call luci.easytier-manager list '{}'"))["instances"]
        row_b_after = next(row for row in list_after_restart if row["id"] == "net_b")
        record("2.0.4 restart restarts enabled instance without bumping revision",
               restart_b.get("ok") is True and restart_b.get("revision") == row_b_204["revision"] and
               row_b_after.get("revision") == row_b_204["revision"] and
               row_b_after.get("running") is True and row_b_after.get("local_ready") is True and
               isinstance(restart_b.get("pid"), int) and restart_b["pid"] > 1,
               {"before_rev": row_b_204["revision"], "after_rev": row_b_after.get("revision"), "restart": restart_b})
        fd_probe = guest(router, """set -e
rpcd_pid="$(pidof rpcd | awk '{print $1}')"
fd_count() { ls -1 "/proc/$rpcd_pid/fd" | wc -l; }
ubus call luci.easytier-manager list '{}' >/dev/null
ubus call luci.easytier-manager peer_summary '{}' >/dev/null
ubus call luci.easytier-manager diagnose '{"id":"net_a"}' >/dev/null
fd_before="$(fd_count)"
for _ in 1 2 3 4 5; do
  ubus call luci.easytier-manager list '{}' >/dev/null
  ubus call luci.easytier-manager peer_summary '{}' >/dev/null
  ubus call luci.easytier-manager diagnose '{"id":"net_a"}' >/dev/null
done
fd_after="$(fd_count)"
echo "before=$fd_before after=$fd_after"
""", timeout=60)
        fd_match = re.search(r"before=(\d+)\s+after=(\d+)", fd_probe)
        fd_before = int(fd_match.group(1)) if fd_match else -1
        fd_after = int(fd_match.group(2)) if fd_match else -1
        record("2.0.4 rpcd FD count stays flat across repeated list, peer_summary, and async diagnose cycles",
               fd_before > 0 and fd_after <= fd_before + 2,
               {"fd_before": fd_before, "fd_after": fd_after, "raw": fd_probe.strip()})

        c_created = browser_create(browser, {"id":"net_c","label":"Synthetic C","name":"accept-c","secret":secret_c,
            "address":"10.146.0.1/24","device":"et_net_c","rpc_port":15903,"listen_port":11030,"peer":""})
        c_created["stun"] = browser_disable_stun(browser, "net_c")
        record("browser creates independent C without proxy or peer settings",
               not c_created["failed"] and c_created["selected"], c_created)
        browser.code("async page => { await page.locator('[data-enable=\"net_c\"]').click(); await page.waitForFunction(() => !document.querySelector('#etm-status')?.classList.contains('alert-message-error') && document.querySelector('[data-disable=\"net_c\"]'), null, {timeout:60000}); }", timeout=80)
        c_enabled_rows = json.loads(guest(router, "ubus call luci.easytier-manager list '{}'"))["instances"]
        c_enabled_row = next((row for row in c_enabled_rows if row["id"] == "net_c"), {})
        record("overview Enable starts no-peer C", c_enabled_row.get("enabled") is True and c_enabled_row.get("running") is True and c_enabled_row.get("local_ready") is True, c_enabled_row)
        for action, expected in (("disable", False), ("enable", True)):
            if expected:
                browser.code(f"""async page => {{
  await page.locator('[data-enable="net_c"]').click();
  await page.waitForFunction(() => document.querySelector('[data-disable="net_c"]'), null, {{timeout:60000}});
}}""", timeout=80)
            else:
                browser.code("""async page => {
  await page.locator('[data-disable="net_c"]').click();
  await page.waitForFunction(() => document.querySelector('#etm-confirm-ok'), null, {timeout:15000});
  await page.locator('#etm-confirm-ok').click();
  await page.waitForFunction(() => document.querySelector('[data-enable="net_c"]'), null, {timeout:60000});
}""", timeout=80)
            states = json.loads(guest(router, "ubus call service list '{\"name\":\"easytier-manager\"}'"))['easytier-manager']['instances']
            state = states.get("net_c", {})
            record("C " + ("enable" if expected else "disable") + " is isolated to C",
                   bool(state.get("running")) is expected,
                   {"ui":json_result(browser.code("async page => JSON.stringify({text: await page.locator('#etm-status').innerText()})", "c-status.js", timeout=20)).get("text"),
                    "running":state.get("running")})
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
            "address":"10.147.0.1/24","device":"et_net_d","rpc_port":15904,"listen_port":11031,"peer":""})
        path_listener = json_result(browser.code("""async page => {
  await page.locator('[data-edit="net_d"]').click();
  await page.locator('#etm-tab-toml').click();
  await page.locator('#etm-toml-source').waitFor({timeout:30000});
  const editor = page.locator('#etm-toml-source');
  const source = await editor.inputValue();
  await editor.fill(source.replace('tcp://0.0.0.0:11031', 'ws://0.0.0.0:11020/')
    .replace('udp://0.0.0.0:11031', 'wss://0.0.0.0:11020/path'));
  await page.locator('#etm-status').evaluate(el => { el.textContent = 'pending'; });
  await page.locator('#etm-editor-save').click();
  const status = page.locator('#etm-status');
  let failed = false;
  for (let attempt = 0; attempt < 60; attempt++) {
    failed = await status.evaluate(el => el.classList.contains('alert-message-error'));
    if (failed || (await page.locator('#etm-editor-save').count()) === 0) break;
    await page.waitForTimeout(250);
  }
  return JSON.stringify({saved:!failed, failed,
    status:await status.innerText().catch(() => ''),
    errorClass:await status.evaluate(el => el.classList.contains('alert-message-error')).catch(() => false),
    websocketPath:(await editor.inputValue().catch(() => '')).includes('ws://0.0.0.0:11020/') || source.replace('tcp://0.0.0.0:11031', 'ws://0.0.0.0:11020/').includes('ws://0.0.0.0:11020/')});
}""", "listener-path-edit.js", timeout=25))
        _gen_d, _rev_d = rpc_tokens(router, "net_d")
        _src_d = guest(router, "cat /etc/easytier-manager/active/net_d.toml")
        _dup_src = _src_d.replace("tcp://0.0.0.0:11031", "ws://0.0.0.0:11020/").replace("udp://0.0.0.0:11031", "wss://0.0.0.0:11020/path")
        duplicate_rpc = json.loads(guest(router, "ubus call luci.easytier-manager validate " + shlex.quote(json.dumps({"id":"net_d","source":_dup_src,"rpc_port":15904,"expected_generation":_gen_d,"expected_revision":_rev_d})), timeout=30))
        active_after_dup = guest(router, "cat /etc/easytier-manager/active/net_d.toml")
        path_listener["active_unchanged"] = (active_after_dup == _src_d)
        record("server rejects duplicate EasyTier listener port on apply and validate without changing active",
               not dup["failed"] and dup["selected"] and
               path_listener["websocketPath"] and path_listener["errorClass"] is True and
               bool(path_listener["status"].strip()) and path_listener["failed"] is True and
               path_listener["saved"] is False and path_listener.get("active_unchanged") is True and
               duplicate_rpc.get("code") == "listener_port_conflict" and bool(duplicate_rpc.get("error")) and
               isinstance(duplicate_rpc.get("details"), dict),
               {"create":dup,"path_listener":path_listener,"rpc":duplicate_rpc})
        deleted_dup = browser_delete_network(browser, "net_d", reload_first=True)
        record("browser deletes rejected duplicate-listener network D from the reloaded overview",
               deleted_dup["completed"] and not deleted_dup["failed"] and
               deleted_dup["overlayOpen"] is False and deleted_dup["persistentModalCount"] == 1 and
               deleted_dup["focusId"] == "etm-refresh", deleted_dup)

        guest(router, "ip tuntap add dev et_foreign mode tun user root && ip link set dev et_foreign alias acceptance-foreign && ip addr add 10.149.0.1/24 dev et_foreign && ip link set dev et_foreign up")
        foreign_before = guest(router, "ip tuntap show dev et_foreign; ip -o -4 addr show dev et_foreign; ip -o link show dev et_foreign")
        f_created = browser_create(browser, {"id":"net_f","label":"Synthetic foreign TUN","name":"accept-f","secret":secret_c,
            "address":"10.150.0.1/24","device":"et_foreign","rpc_port":15906,"listen_port":11050,"peer":""})
        f_created["stun"] = browser_disable_stun(browser, "net_f")
        _gen_f, _rev_f = rpc_tokens(router, "net_f")
        f_enable = json.loads(guest(router, "ubus call luci.easytier-manager set_enabled " + shlex.quote(json.dumps({"id":"net_f","enabled":True,"expected_generation":_gen_f,"expected_revision":_rev_f})), timeout=60))
        record("manager refuses to start an instance on an unowned persistent TUN", f_enable.get("ok") is False,
               {"create":f_created["status"],"enable":f_enable})
        deleted_foreign = browser_delete_network(browser, "net_f")
        record("browser deletes rejected foreign-TUN network F",
               deleted_foreign["completed"] and not deleted_foreign["failed"],
               deleted_foreign)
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
        _gen_e, _rev_e = rpc_tokens(router, "net_e")
        e_enable = json.loads(guest(router, "ubus call luci.easytier-manager set_enabled " + shlex.quote(json.dumps({"id":"net_e","enabled":True,"expected_generation":_gen_e,"expected_revision":_rev_e})), timeout=60))
        record("tokened Enable starts E before deletion", e_enable.get("ok") is True, e_enable)
        # The RPC enable advanced the backend revision; reload the overview so the
        # browser delete uses the fresh revision rather than exercising stale UI state.
        deleted_e = browser_delete_network(browser, "net_e", reload_first=True)
        record("browser deletes enabled network E through confirm dialog",
               deleted_e["completed"] and not deleted_e["failed"], deleted_e)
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
  await page.locator('[data-diag="net_a"]').click();
  await page.waitForFunction(() => document.querySelectorAll('.modal .etm-diag-sections .etm-diag-section').length >= 10, null, {timeout:60000});
  const status = await page.locator('.modal').innerText();
  await page.keyboard.press('Escape');
  await page.waitForFunction(() => !document.body.classList.contains('modal-overlay-active'), null, {timeout:15000});
  return JSON.stringify({status, closed:true});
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
        localized_diag = (
            all(label in diag_status for label in ("Local instance & interface", "Readiness", "Traffic & metrics")) or
            all(label in diag_status for label in ("本地实例与接口", "就绪状态", "流量与指标"))
        )
        record("browser diagnostics are rendered with global LuCI translations",
               localized_diag, diag_status[:3000])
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

        # Keep live diagnostic and source data in the page, then verify privacy clears both state and DOM.
        privacy = json_result(browser.code("""async page => {
  await page.evaluate(() => Object.defineProperty(navigator, 'clipboard', {configurable:true, value:{writeText:async value => { window.etmCopiedStatus = value; }}}));
  await page.locator('[data-diag="net_a"]').click();
  await page.waitForFunction(() => document.querySelectorAll('.modal .etm-diag-sections .etm-diag-section').length >= 10, null, {timeout:60000});
  await page.locator('#etm-copy-diag').click();
  await page.waitForFunction(() => typeof window.etmCopiedStatus === 'string', null, {timeout:5000});
  const diagCopy = JSON.parse(await page.evaluate(() => window.etmCopiedStatus));
  await page.evaluate(() => { window.etmCopiedStatus = undefined; });
  await page.keyboard.press('Escape').catch(() => {});
  await page.waitForFunction(() => !document.body.classList.contains('modal-overlay-active'), null, {timeout:15000}).catch(() => {});
  await page.locator('#etm-privacy-toggle').click();
  await page.waitForFunction(() => document.querySelector('#etm-privacy-toggle')?.getAttribute('aria-pressed') === 'true', null, {timeout:15000});
  await page.locator('#etm-copy-status').click();
  await page.waitForFunction(() => typeof window.etmCopiedStatus === 'string', null, {timeout:5000});
  const copied = JSON.parse(await page.evaluate(() => window.etmCopiedStatus));
  const bodyText = await page.locator('body').innerText();
  return JSON.stringify({
    editorGone:await page.locator('#etm-toml-source').count()===0,
    diagModalGone:!(await page.locator('.modal .etm-diag-sections').count()),
    textareasCleared:await page.locator('textarea').evaluateAll(nodes => nodes.every(el => el.value === '')),
    secretInBody:bodyText.includes('synthetic-'),
    addressInBody:bodyText.includes('10.144.0.1'),
    diagCopyHasSource:'source' in diagCopy || 'network_secret' in diagCopy,
    privacyCopyDiagNull:copied.diagnostic_error_queries==null ? false : true,
    secretInCopy:JSON.stringify(copied).includes('synthetic-'),
    addressInCopy:JSON.stringify(copied).includes('10.144.0.1'),
    privacyFlag:copied.privacy_mode===true,
    hiddenRefs:await page.locator('[data-edit^="p"]').count() >= 0
  });
}""", "privacy.js", timeout=60))
        record("privacy mode clears editor, diagnostics and copied secrets using safe projections",
               privacy["editorGone"] and privacy["diagModalGone"] and privacy["textareasCleared"] and
               not privacy["secretInBody"] and not privacy["addressInBody"] and
               not privacy["diagCopyHasSource"] and privacy["privacyFlag"] and
               not privacy["secretInCopy"] and not privacy["addressInCopy"], privacy)
        browser.code("""async page => {
  await page.locator('#etm-privacy-toggle').click();
  await page.waitForFunction(() => document.querySelector('#etm-privacy-toggle')?.getAttribute('aria-pressed') === 'false', null, {timeout:15000});
}""", "leave-privacy-mode.js", timeout=25)

        d_created = browser_create(browser, {"id":"net_d","label":"Synthetic D","name":"accept-d","secret":secret_c,
            "address":"10.151.0.1/24","device":"et_net_d","rpc_port":15904,"listen_port":11060,"peer":""})
        d_created["stun"] = browser_disable_stun(browser, "net_d")
        _gen_d2, _rev_d2 = rpc_tokens(router, "net_d")
        d_enable = json.loads(guest(router, "ubus call luci.easytier-manager set_enabled " + shlex.quote(json.dumps({"id":"net_d","enabled":True,"expected_generation":_gen_d2,"expected_revision":_rev_d2})), timeout=60))
        record("browser creates a fourth isolated network for resource sampling", d_enable.get("ok") is True and
               not d_created["failed"],
               {"create":d_created["status"],"enable":d_enable})

        _gen_c_u, _rev_c_u = rpc_tokens(router, "net_c")
        guest(router, """set -eu
mkdir -p /etc/easytier-manager/pending/net_c
cp /etc/easytier-manager/active/net_c.toml /etc/easytier-manager/recovery-reference-net_c.toml
cp /etc/easytier-manager/last_good/net_c.toml /etc/easytier-manager/recovery-reference-good-net_c.toml
chmod 0600 /etc/easytier-manager/recovery-reference-net_c.toml /etc/easytier-manager/recovery-reference-good-net_c.toml
cp /etc/easytier-manager/recovery-reference-net_c.toml /etc/easytier-manager/pending/net_c/active.toml
cp /etc/easytier-manager/recovery-reference-good-net_c.toml /etc/easytier-manager/pending/net_c/last_good.toml
touch /etc/easytier-manager/pending/net_c/had_active /etc/easytier-manager/pending/net_c/had_last_good
chmod 0600 /etc/easytier-manager/pending/net_c/active.toml /etc/easytier-manager/pending/net_c/last_good.toml
printf '{"id":"net_c","files":["active","last_good"],"had_section":true,"display_name":"Synthetic C","enabled":true,"rpc_port":15903,"generation":"__GEN__","revision":__REV__}\\n' > /etc/easytier-manager/pending/net_c/transaction.json
chmod 0600 /etc/easytier-manager/pending/net_c/transaction.json
printf 'interrupted candidate\\n' > /etc/easytier-manager/active/net_c.toml
printf 'interrupted candidate good\\n' > /etc/easytier-manager/last_good/net_c.toml
chmod 0600 /etc/easytier-manager/active/net_c.toml /etc/easytier-manager/last_good/net_c.toml
uci set easytier_manager.net_c.enabled=0
uci set easytier_manager.net_c.revision=999
uci commit easytier_manager
sync
""".replace("__GEN__", _gen_c_u).replace("__REV__", str(_rev_c_u)))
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
if cmp -s /etc/easytier-manager/last_good/net_c.toml /etc/easytier-manager/recovery-reference-good-net_c.toml; then echo good-restored-exact; else echo good-restore-mismatch; fi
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
        recovered_rev = json.loads(guest(router, "ubus call luci.easytier-manager list '{}'"))["instances"]
        recovered_rev = next((row for row in recovered_rev if row["id"] == "net_c"), {}).get("revision")
        record("unclean power loss restores active and last_good before starting C",
               "active-restored-exact" in recovery and "good-restored-exact" in recovery and recovered_rev == _rev_c_u and
               "pending-absent" in recovery and "enabled=1" in recovery and
               "tun-persistent" in recovery and "tun-owned" in recovery and
               recovered_c.get("running") is True and recovered_c.get("local_ready") is True,
               {"recovery":recovery,"manager_state":recovered_c})
        guest(router, "rm -f /etc/easytier-manager/recovery-reference-net_c.toml /etc/easytier-manager/recovery-reference-good-net_c.toml")

        guest(router, """set -eu
mkdir -p /etc/easytier-manager/pending/net_c
cp /etc/easytier-manager/active/net_c.toml /etc/easytier-manager/recovery-reference-committed-net_c.toml
cp /etc/easytier-manager/recovery-reference-committed-net_c.toml /etc/easytier-manager/pending/net_c/active.toml
touch /etc/easytier-manager/pending/net_c/had_active
chmod 0600 /etc/easytier-manager/pending/net_c/active.toml /etc/easytier-manager/recovery-reference-committed-net_c.toml
generation=$(uci -q get easytier_manager.net_c.generation)
printf '{"id":"net_c","files":["active","last_good"],"had_section":true,"display_name":"Synthetic C","enabled":true,"rpc_port":15903,"generation":"%s","revision":12345}\\n' "$generation" > /etc/easytier-manager/pending/net_c/transaction.json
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
cp /etc/easytier-manager/last_good/net_c.toml /etc/easytier-manager/orphan-cleanup-good-net_c.toml
printf 'stale active backup that must not be replayed\\n' > /etc/easytier-manager/pending/net_c/active.toml
touch /etc/easytier-manager/pending/net_c/had_active /etc/easytier-manager/pending/net_c/committed
chmod 0600 /etc/easytier-manager/pending/net_c/*
""")
        orphan_rpc = json.loads(guest(router,
            "ubus call luci.easytier-manager set_label '{\"id\":\"missing_orphan_probe\",\"label\":\"probe\"}'"))
        orphan_cleanup = guest(router, """set -eu
if test ! -e /etc/easytier-manager/pending/net_c; then echo orphan-pending-cleaned; else echo orphan-pending-present; fi
if cmp -s /etc/easytier-manager/active/net_c.toml /etc/easytier-manager/orphan-cleanup-active-net_c.toml; then echo active-not-replayed; else echo active-replayed; fi
if cmp -s /etc/easytier-manager/last_good/net_c.toml /etc/easytier-manager/orphan-cleanup-good-net_c.toml; then echo good-preserved; else echo good-changed; fi
rm -f /etc/easytier-manager/orphan-cleanup-active-net_c.toml /etc/easytier-manager/orphan-cleanup-good-net_c.toml
""")
        orphan_after_rows = json.loads(guest(router, "ubus call luci.easytier-manager list '{}'"))["instances"]
        orphan_after_c = next(row for row in orphan_after_rows if row["id"] == "net_c")
        record("transaction-free pending remnants are cleaned without replay or restarting live C",
               all(marker in orphan_cleanup for marker in
                   ("orphan-pending-cleaned", "active-not-replayed", "good-preserved")) and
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
                              (item["load"] == "idle" or
                               (item.get("ping_ok") is True and item.get("ping_route_ok") is True))
                              for item in measurements)
        record("candidate Core memory and CPU are measured idle and under light load at 1/2/4 instances",
               resources_valid, measurements)

        firewall_after = guest(router, "uci export firewall")
        record("manager does not alter native firewall configuration", firewall_after == firewall_before)
        backup = guest(router, "sysupgrade -b /tmp/easytier-manager-backup.tar.gz && tar -tzf /tmp/easytier-manager-backup.tar.gz | sort")
        backup_expected = ["etc/config/easytier_manager"]
        for directory in ("active", "last_good"):
            backup_expected.extend(f"etc/easytier-manager/{directory}/net_{x}.toml" for x in "abc")
        backup_expected.extend(f"etc/easytier-manager/devices/et_net_{x}" for x in "abcd")
        missing_backup_paths = [path for path in backup_expected if path not in backup.splitlines()]
        record("sysupgrade backup includes UCI, active, last_good recovery copies, and device ownership",
               not missing_backup_paths, {"missing":missing_backup_paths,"archive_paths":backup.splitlines()})

        before_restore_c = json.loads(guest(router, "ubus call luci.easytier-manager list '{}'"))["instances"]
        before_restore_c = next(row for row in before_restore_c if row["id"] == "net_c")
        guest(router, "uci set easytier_manager.net_c.display_name='Changed after backup' && uci commit easytier_manager && rm -f /etc/easytier-manager/active/net_c.toml")
        guest(router, "sysupgrade -r /tmp/easytier-manager-backup.tar.gz")
        restored = json.loads(guest(router, "ubus call luci.easytier-manager list '{}'"))
        restored_c = next(row for row in restored["instances"] if row["id"] == "net_c")
        restored_mode = guest(router, "ls -l /etc/easytier-manager/active/net_c.toml | awk '{print substr($1,2) \" : \" $3 \" : \" $4}'")
        restored_active = guest(router, "test -s /etc/easytier-manager/active/net_c.toml && echo active-restored")
        record("sysupgrade restore recovers dynamic UCI and root-only active config",
               restored_c["label"] == "Synthetic C" and restored_mode.strip() == "rw------- : root : root" and
               restored_c.get("enabled") is True and restored_c.get("running") is True and
               restored_c.get("local_ready") is True and "active-restored" in restored_active and
               restored_c.get("generation") == before_restore_c.get("generation") and
               restored_c.get("revision") == before_restore_c.get("revision"),
               {"restored":restored_c,"mode":restored_mode.strip(),"active":restored_active,
                "previous_generation":before_restore_c.get("generation"),
                "previous_revision":before_restore_c.get("revision")})

        expected_img_size = common.CANDIDATE_IMG_GZ.stat().st_size
        http_log = WORK / "logs/firmware-http.log"
        image_server = start_peer_bg("admin", [sys.executable, "-m", "http.server", "8080", "--bind", "192.168.5.91",
            "--directory", str(common.CANDIDATE_IMG_GZ.parent)], http_log)
        image_url = "http://192.168.5.91:8080/" + common.CANDIDATE_IMG_GZ.name
        wait_peer_http_ready("admin", image_server, image_url, expected_size=expected_img_size, timeout=10.0)
        dl_res = router.cmd(
            "rm -f /tmp/easytier-candidate.img.gz /tmp/etm-wget.err; "
            f"wget -q --tries=1 --timeout=20 -O /tmp/easytier-candidate.img.gz {shlex.quote(image_url)} 2>/tmp/etm-wget.err; "
            "rc=$?; "
            "if [ \"$rc\" -ne 0 ]; then "
            "echo \"wget_rc=$rc\"; cat /tmp/etm-wget.err; "
            "echo '---route---'; ip -4 route get 192.168.5.91 2>&1 || true; "
            "echo '---df---'; df -k /tmp 2>&1 || true; "
            "rm -f /tmp/etm-wget.err; exit $rc; fi; "
            "rm -f /tmp/etm-wget.err; "
            "sz=$(wc -c < /tmp/easytier-candidate.img.gz); "
            f"test -s /tmp/easytier-candidate.img.gz && test \"$sz\" -eq {expected_img_size} || "
            f"{{ echo \"size_mismatch got=$sz expected={expected_img_size}\"; exit 1; }}",
            timeout=90,
        )
        if dl_res["rc"] != 0:
            srv_rc = image_server.poll()
            srv_log = http_log.read_text(errors="replace")[-1000:] if http_log.is_file() else ""
            raise RuntimeError(
                f"candidate image download failed (rc={dl_res['rc']}, server_poll={srv_rc}): "
                f"{dl_res['output'][:800]}\n---firmware-http.log---\n{srv_log}"
            )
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
        ping_after_upgrade = ping_probe(router, "10.144.0.2", "et_net_a", 3, True, timeout=30)
        ping_b_after_upgrade = ping_probe(router, "10.145.0.2", "et_net_b", 3, True, timeout=30)
        post_upgrade_smoke = runtime_smoke_snapshot(router, False)
        record("real same-version sysupgrade cold-boots enabled instances and preserves RPC registration and A/B traffic",
               expected_reboot_ids.issubset(reboot_ids) and
               all(running_rows[id].get("local_ready") is True for id in expected_reboot_ids) and
               smoke_passed(post_upgrade_smoke) and
               ping_after_upgrade["ok"] and ping_b_after_upgrade["ok"],
               {"running_ids":sorted(reboot_ids),"local_ready":{id:running_rows[id].get("local_ready") for id in expected_reboot_ids if id in running_rows},
                "rpc_smoke":post_upgrade_smoke,
                "a_ping":ping_after_upgrade,
                "b_ping":ping_b_after_upgrade})

        result = {"suite":"easytier-manager-final-image","checks":checks,
                  "summary":{"passed":sum(row["result"]=="PASS" for row in checks),"failed":sum(row["result"]!="PASS" for row in checks),"complete":True}}
        (WORK / "results/implementation.json").write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n")
        print(json.dumps(result["summary"], ensure_ascii=False), flush=True)
    finally:
        if browser:
            browser.close()
        stop_peer_bg(image_server)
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
