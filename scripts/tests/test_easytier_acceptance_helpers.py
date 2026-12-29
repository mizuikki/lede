"""Regression tests for strict EasyTier probe parsing and manager static contracts."""

from __future__ import annotations

import importlib.util
import os
from pathlib import Path
import re
import sys
import unittest

import pexpect


ROOT = Path(__file__).resolve().parents[2]
HELPER_SPEC = importlib.util.spec_from_file_location(
    "easytier_probes", ROOT / "scripts/tests/integration/easytier-manager/probes.py",
)
probes = importlib.util.module_from_spec(HELPER_SPEC)
HELPER_SPEC.loader.exec_module(probes)

INTEGRATION_DIR = ROOT / "scripts/tests/integration/easytier-manager"
if str(INTEGRATION_DIR) not in sys.path:
    sys.path.insert(0, str(INTEGRATION_DIR))
os.environ.setdefault("EASYTIER_ACCEPT_WORK", "/tmp/etm-acceptance-unit")
ACCEPT_SPEC = importlib.util.spec_from_file_location(
    "easytier_accept_helpers_under_test", INTEGRATION_DIR / "accept.py")
accept_helpers = importlib.util.module_from_spec(ACCEPT_SPEC)
ACCEPT_SPEC.loader.exec_module(accept_helpers)


class StrictPingParsingTests(unittest.TestCase):
    def test_exact_zero_loss_requires_exit_zero_and_full_receipt(self):
        output = "3 packets transmitted, 3 packets received, 0% packet loss, time 2000ms\nping_rc=0\n"
        self.assertEqual(probes.parse_ping(output), {"transmitted": 3, "received": 3, "loss_percent": 0.0})
        self.assertEqual(probes.parse_ping_rc(output), 0)
        ok, detail = probes.ping_outcome(output, 0, 3, True)
        self.assertTrue(ok, detail)
        ok, detail = probes.ping_outcome(output, 1, 3, True)
        self.assertFalse(ok, detail)
        self.assertEqual(detail["reason"], "expected_exact_success")

    def test_hundred_percent_loss_is_not_matched_as_zero(self):
        output = "3 packets transmitted, 0 packets received, 100% packet loss\nping_rc=1\n"
        self.assertEqual(probes.parse_ping(output), {"transmitted": 3, "received": 0, "loss_percent": 100.0})
        ok, detail = probes.ping_outcome(output, 1, 3, False)
        self.assertTrue(ok, detail)
        ok, detail = probes.ping_outcome(output, 0, 3, False)
        self.assertFalse(ok, detail)
        ok, detail = probes.ping_outcome(output, 5, 3, True)
        self.assertFalse(ok, detail)

    def test_partial_loss_fails_both_positive_and_negative_expectations(self):
        output = "4 packets transmitted, 3 packets received, 25% packet loss\n"
        summary = probes.parse_ping(output)
        self.assertEqual(summary["loss_percent"], 25.0)
        ok, _ = probes.ping_outcome(output, 0, 4, True)
        self.assertFalse(ok)
        ok, _ = probes.ping_outcome(output, 1, 4, False)
        self.assertFalse(ok)

    def test_wrong_transmit_count_and_missing_summary_fail(self):
        output = "2 packets transmitted, 2 packets received, 0% packet loss\n"
        ok, detail = probes.ping_outcome(output, 0, 3, True)
        self.assertFalse(ok)
        self.assertEqual(detail["reason"], "transmitted_count_mismatch")
        ok, detail = probes.ping_outcome("ping: bad address\n", 1, 1, False)
        self.assertFalse(ok)
        self.assertEqual(detail["reason"], "missing_parseable_summary")

    def test_route_device_check_rejects_wrong_egress_and_ansi_noise(self):
        route = "\x1b[36m10.144.0.2\x1b[0m dev \x1b[1met_net_a\x1b[0m src 10.144.0.1 uid 0\n"
        self.assertTrue(probes.route_uses_device(route, "et_net_a"))
        self.assertFalse(probes.route_uses_device(route, "eth1"))
        self.assertFalse(probes.route_uses_device("10.144.0.2 via 198.51.100.20 dev eth1 src 198.51.100.10", "et_net_a"))
        self.assertFalse(probes.route_uses_device("unreachable 10.144.0.2", "et_net_a"))

    def test_probe_loop_line_requires_exit_code_and_exact_zero(self):
        self.assertEqual(probes.parse_shell_probe_record("100 0 0% packet loss"),
                         {"start": 100, "rc": 0, "loss_percent": 0.0})
        line = probes.parse_shell_probe_record("100 1 100% packet loss")
        self.assertEqual(line["loss_percent"], 100.0)
        self.assertFalse(line["rc"] == 0 and line["loss_percent"] == 0.0)
        routed = probes.parse_shell_probe_record("100 0 1 0% packet loss")
        self.assertEqual(routed, {"start": 100, "rc": 0, "loss_percent": 0.0, "route_ok": True})
        wrong_egress = probes.parse_shell_probe_record("100 0 0 0% packet loss")
        self.assertFalse(wrong_egress["route_ok"])
        self.assertIsNone(probes.parse_shell_probe_record("100 0 timeout"))


class RoutePingBudgetTests(unittest.TestCase):
    """F5 regression: bounded wait deadlines and distinct failure classifications."""

    class FakeVM:
        def __init__(self, responses):
            self.responses = list(responses)
            self.commands = []
            self.recoveries = 0

        def cmd(self, command, timeout=90):
            self.commands.append((command, timeout))
            item = self.responses.pop(0)
            if isinstance(item, BaseException):
                raise item
            return item

        def recover_console(self):
            self.recoveries += 1
            return True

    ROUTE_OK = {"rc": 0, "output": "10.144.0.2 dev et_net_a src 10.144.0.1 uid 0"}
    PING_OK = {"rc": 0, "output": (
        "1 packets transmitted, 1 packets received, 0% packet loss\n"
        "ping_rc=0\nping_attempts=3\nping_deadline_reached=0\n")}
    PING_LOSS = {"rc": 0, "output": (
        "1 packets transmitted, 0 packets received, 100% packet loss\n"
        "ping_rc=1\nping_attempts=5\nping_deadline_reached=1\n")}

    def test_success_after_early_failures_uses_elapsed_deadline_and_exact_counts(self):
        vm = self.FakeVM([self.ROUTE_OK, self.PING_OK])
        result = accept_helpers.wait_route_ping(vm, "10.144.0.2", "et_net_a", timeout=9)
        self.assertTrue(result["ok"], result)
        self.assertEqual(result["attempts"], 3)
        self.assertEqual(result["ping_rc"], 0)
        self.assertEqual(result["summary"], {"transmitted": 1, "received": 1, "loss_percent": 0.0})
        ping_command, guest_timeout = vm.commands[1]
        self.assertIn("date +%s", ping_command)
        self.assertNotIn("seq 1", ping_command)
        self.assertIn("ping -I et_net_a -c 1 -W 2 10.144.0.2", ping_command)
        self.assertGreaterEqual(guest_timeout, 10)

    def test_all_unreachable_returns_structured_deadline_failure_not_success(self):
        vm = self.FakeVM([self.ROUTE_OK, self.PING_LOSS])
        result = accept_helpers.wait_route_ping(vm, "10.144.0.2", "et_net_a", timeout=4)
        self.assertFalse(result["ok"])
        self.assertTrue(result["route_ok"])
        self.assertFalse(result["ping_ok"])
        self.assertTrue(result["deadline_reached"])
        self.assertEqual(result["ping_rc"], 1)
        self.assertEqual(result["summary"], {"transmitted": 1, "received": 0, "loss_percent": 100.0})
        self.assertEqual(result["detail"]["reason"], "probe_deadline_exceeded")
        self.assertEqual(result["detail"]["outcome_reason"], "expected_exact_success")
        self.assertLess(result["elapsed_seconds"], 10)

    def test_route_device_mismatch_and_route_command_error_are_distinct_and_do_not_ping(self):
        wrong = self.FakeVM([{"rc": 0, "output": "10.144.0.2 via 198.51.100.20 dev eth1 src 198.51.100.10"}])
        result = accept_helpers.wait_route_ping(wrong, "10.144.0.2", "et_net_a", timeout=3)
        self.assertFalse(result["ok"])
        self.assertEqual(result["detail"]["reason"], "route_device_mismatch")
        self.assertEqual(len(wrong.commands), 1)
        failed = self.FakeVM([{"rc": 2, "output": "RTNETLINK answers: Network is unreachable"}])
        result = accept_helpers.wait_route_ping(failed, "10.144.0.2", "et_net_a", timeout=3)
        self.assertFalse(result["ok"])
        self.assertEqual(result["detail"]["reason"], "route_command_failed")
        self.assertEqual(result["detail"]["route_rc"], 2)
        self.assertEqual(len(failed.commands), 1)

    def test_executor_timeout_resynchronizes_and_next_probe_succeeds(self):
        vm = self.FakeVM([self.ROUTE_OK, pexpect.TIMEOUT("serial timeout"),
                          self.ROUTE_OK, self.PING_OK])
        first = accept_helpers.wait_route_ping(vm, "10.144.0.2", "et_net_a", timeout=2)
        self.assertFalse(first["ok"])
        self.assertFalse(first["ping_ok"])
        self.assertEqual(first["detail"]["reason"], "executor_timeout")
        self.assertEqual(first["detail"]["phase"], "ping")
        self.assertTrue(first["detail"]["console_resynchronized"])
        self.assertEqual(vm.recoveries, 1)
        second = accept_helpers.wait_route_ping(vm, "10.144.0.2", "et_net_a", timeout=3)
        self.assertTrue(second["ok"], second)
        self.assertEqual(vm.recoveries, 1)

    def test_route_executor_timeout_and_command_failure_are_structured(self):
        vm = self.FakeVM([pexpect.TIMEOUT("route serial timeout")])
        result = accept_helpers.wait_route_ping(vm, "10.144.0.2", "et_net_a", timeout=2)
        self.assertFalse(result["ok"])
        self.assertEqual(result["detail"]["reason"], "executor_timeout")
        self.assertEqual(result["detail"]["phase"], "route")
        self.assertTrue(result["detail"]["console_resynchronized"])
        failed = self.FakeVM([self.ROUTE_OK, {"rc": 2, "output": "sh: syntax error"}, self.ROUTE_OK, self.PING_OK])
        result = accept_helpers.wait_route_ping(failed, "10.144.0.2", "et_net_a", timeout=2)
        self.assertFalse(result["ok"])
        self.assertEqual(result["detail"]["reason"], "ping_command_failed")
        next_result = accept_helpers.wait_route_ping(failed, "10.144.0.2", "et_net_a", timeout=2)
        self.assertTrue(next_result["ok"])

    def test_serial_console_recovery_sends_ctrl_c_without_signalling_qemu(self):
        common = (INTEGRATION_DIR / "common.py").read_text(encoding="utf-8")
        method = common[common.index("def _send_serial_intr"):common.index("def recover_console")]
        self.assertIn("termios.tcgetattr(self.q.child_fd)", method)
        self.assertIn("~termios.ISIG", method)
        self.assertIn("self.q.sendintr()", method)
        self.assertIn("termios.tcsetattr(self.q.child_fd, termios.TCSANOW, attrs)", method)
        recovery = common[common.index("def recover_console"):common.index("def poweroff")]
        self.assertIn("self._send_serial_intr()", recovery)
        self.assertNotIn("self.q.sendintr()", recovery)

    def test_missing_exit_code_is_not_accepted(self):
        vm = self.FakeVM([self.ROUTE_OK, {"rc": 0, "output": "1 packets transmitted, 1 packets received, 0% packet loss\n"}])
        result = accept_helpers.wait_route_ping(vm, "10.144.0.2", "et_net_a", timeout=2)
        self.assertFalse(result["ok"])
        self.assertFalse(result["ping_ok"])
        self.assertEqual(result["detail"]["reason"], "missing_exit_code")



class ManagerRegressionContracts(unittest.TestCase):
    BACKEND = ROOT / "package/easytier-manager/files/usr/share/rpcd/ucode/luci.easytier-manager"
    APP = ROOT / "package/luci-app-easytier-manager/htdocs/luci-static/resources/view/easytier-manager/overview.js"
    CSS = ROOT / "package/luci-app-easytier-manager/htdocs/luci-static/resources/easytier-manager/overview.css"
    INIT = ROOT / "package/easytier-manager/files/etc/init.d/easytier-manager"
    ACCEPT = ROOT / "scripts/tests/integration/easytier-manager/accept.py"

    def test_backend_never_uses_undeclared_undefined_and_caches_valid_core_version(self):
        backend = self.backend_text()
        self.assertIsNone(re.search(r"\bundefined\b", backend))
        self.assertIn("let core_version_cache = null;", backend)
        self.assertIn("let core_version_cache_loaded = false;", backend)
        fn = backend[backend.index("function core_version()"):backend.index("function random_token")]
        self.assertIn("let version = core_version_uncached();", fn)
        self.assertIn("if (version == null) return null;", fn)
        self.assertIn("core_version_cache_loaded = true;", fn)
        self.assertNotIn("=== undefined", fn)

    def test_backend_top_level_functions_are_defined_before_references(self):
        # Target ucode resolves lexical function names when the caller is
        # compiled; a function declared textually later is a runtime reference
        # error even though syntax compilation succeeds.
        lines = self.backend_text().splitlines()
        definitions = []
        index = 0
        while index < len(lines):
            match = re.match(r"^function ([A-Za-z0-9_]+)\s*\(", lines[index])
            if not match:
                index += 1
                continue
            name = match.group(1)
            end = index + 1
            while end < len(lines) and lines[end] != "}":
                end += 1
            definitions.append((name, index, "\n".join(lines[index:end + 1])))
            index = end + 1
        order = {name: position for position, (name, _, _) in enumerate(definitions)}
        forward = []
        for name, start, body in definitions:
            for other in set(re.findall(r"\b([A-Za-z_][A-Za-z0-9_]*)\b", body)):
                if other != name and other in order and order[other] > order[name]:
                    forward.append((name, start + 1, other, definitions[order[other]][1] + 1))
        self.assertEqual(forward, [])
        self.assertLess(self.backend_text().index("function core_version_uncached("),
                        self.backend_text().index("function core_version()"))

    def test_backend_methods_exact_and_deleted_methods_absent(self):
        backend = self.backend_text()
        expected = {"list", "get_source", "validate", "create", "apply", "set_enabled",
                    "set_label", "restore", "restart", "preview_restore", "delete",
                    "diagnose", "peer_summary", "stun"}
        methods = set(re.findall(r"^\t([a-z_]+): \{$", backend, re.M))
        self.assertEqual(methods, expected)
        for removed in ("save_draft", "import_legacy", "enable"):
            self.assertNotIn(removed, methods)

    def test_ui_children_do_not_emit_null_literals(self):
        app = self.app_text()
        for bad in (
            "state.coreVersion ? E('span'", "writeAllowed ? E('button'",
            "writeAllowed ? E('div'", "opts.required ? E('span'",
            "hasExtra ? E('span'", "session.peerMode === 'list' ? E('button'",
        ):
            self.assertNotIn(bad, app)
        for helper in ("titleNodes", "toolbarNodes", "emptyChildren", "labelChildren", "rowChildren", "headerChildren"):
            self.assertIn(helper, app)

    def test_modal_layout_classes_align_and_hidden_banners_are_not_rendered(self):
        app, css = self.app_text(), self.css_text()
        self.assertIn("class: 'etm-adv-details'", app)
        self.assertNotIn("'etm-advanced'", app)
        self.assertIn("class: 'etm-mode-desc'", app)
        for cls in ("etm-form-grid-row", "etm-modal-body-inner", "etm-mode-desc", "etm-adv-details",
                    "etm-confirm-body", "etm-diag-modal", "etm-diag-sections", "etm-editor-wrap",
                    "etm-icon", "etm-live-status", "etm-kv-val", "etm-overview-wrap", "etm-peer-bulk",
                    "etm-peer-uri", "etm-stun-modal", "etm-modal-footer"):
            self.assertIn("." + cls, css)
        self.assertRegex(css, r"\.etm-banner\[hidden\][^{]*\{[^}]*display:\s*none\s*!important")
        grid = css[css.index("\n.etm-form-grid-row {"):]
        self.assertIn("display: grid;", grid[:300])
        body = css[css.index(".etm-modal-body-inner {"):]
        self.assertIn("padding: 16px 18px;", body[:200])

    def test_create_modal_reports_transport_errors_and_recovers_busy_state(self):
        app = self.app_text()
        catch = app[app.index("async function submitCreate"):app.index("// ---- Editor ----")]
        self.assertIn("_('The request could not be completed.')", catch)
        self.assertIn("els.errors.rpcBox.textContent = message;", catch)
        self.assertIn("c.busy = false;", catch)
        self.assertIn("els.saveBtn.disabled = false;", catch)
        self.assertNotIn("if (e && e.rpcFailure && els.errors.rpcBox)", catch)

    def test_polling_stays_registered_and_notifications_dedupe_with_recovery(self):
        app = self.app_text()
        poll = app[app.index("function updatePolling()"):app.index("async function onCopyStatus")]
        self.assertNotIn("poll.remove(pollTick)", poll)
        self.assertIn("poll.add(pollTick, 10)", poll)
        self.assertIn("state.errorNotice", app)
        self.assertIn("clearStaleErrorNotice", app)
        self.assertIn("function notify(", app)
        refresh = app[app.index("async function refreshList"):app.index("function pollTick")]
        self.assertIn("applyListResult(result);", refresh)
        accept_list = app[app.index("function applyListResult("):app.index("async function onSetEnabled")]
        self.assertIn("clearStaleErrorNotice();", accept_list)

    def test_modal_focus_restores_after_rerender_and_footer_is_removed(self):
        app = self.app_text()
        self.assertIn("function focusLocator", app)
        self.assertIn("function applyPendingFocus", app)
        self.assertIn("pendingFocusTarget", app)
        self.assertIn("applyPendingFocus(false);", app)
        self.assertIn("handleSave: null,", app)
        self.assertIn("handleSaveApply: null,", app)
        self.assertIn("handleReset: null,", app)
        self.assertNotIn("handleSave() {}", app)

    def test_init_exposes_recovery_failure_without_framework_changes(self):
        init = self.init_text()
        self.assertIn("failure_file=/var/run/easytier-manager/start-failure", init)
        self.assertIn("record_start_failure recovery_failed", init)
        self.assertIn("service_started() {", init)
        self.assertIn("status_service() {", init)
        self.assertIn("[ ! -e \"$failure_file\" ]", init)
        self.assertIn("degraded: %s", init)
        self.assertIn("load_boot_network", init)
        self.assertIn("record_start_failure network_start_failed", init)

    def test_release_versions_are_coordinated_at_2_0_4(self):
        manager = (ROOT / "package/easytier-manager/Makefile").read_text()
        luci = (ROOT / "package/luci-app-easytier-manager/Makefile").read_text()
        self.assertIn("PKG_VERSION:=2.0.4", manager)
        self.assertIn("PKG_VERSION:=2.0.4", luci)
        self.assertIn("PKG_PO_VERSION:=2.0.4", luci)
        for rel in ("po/templates/easytier-manager.pot", "po/zh_Hans/easytier-manager.po"):
            text = (ROOT / "package/luci-app-easytier-manager" / rel).read_text()
            self.assertIn("Project-Id-Version: luci-app-easytier-manager 2.0.4", text)

    def test_template_and_make_template_share_hardened_v2_7_2_defaults(self):
        template = (ROOT / "package/easytier-manager/files/usr/share/easytier-manager/template.toml").read_text()
        app = self.APP.read_text()
        start = app.index("function makeTemplate(")
        end = app.index("function openCreateModal(", start)
        make_template = app[start:end]
        for expected in (
            "[secure_mode]",
            "enabled = true",
            "enable_kcp_proxy = false",
            "enable_quic_proxy = false",
            "disable_kcp_input = true",
            "disable_quic_input = true",
        ):
            self.assertIn(expected, template, f"template.toml missing {expected!r}")
            self.assertIn(expected, make_template, f"makeTemplate() missing {expected!r}")
        for passwall_flag in ("socket_mark = 255", "proxy_forward_by_system = true"):
            self.assertIn(f"# {passwall_flag}", template)
            self.assertIn(passwall_flag, make_template)

    def test_nonblocking_stun_contract_and_reason_mapping(self):
        backend = self.BACKEND.read_text()
        app = self.APP.read_text()
        self.assertIn("import * as uloop from 'uloop';", backend)
        self.assertIn("const stun_timeout_seconds = 12;", backend)
        self.assertIn("const stun_max_waiters = 16;", backend)
        self.assertIn("request.defer()", backend)
        self.assertIn("fs.pipe()", backend)
        self.assertIn("uloop.process('/usr/bin/timeout'", backend)
        self.assertIn("uloop.timer(stun_watchdog_ms", backend)
        self.assertIn("stun: call('stun', [], { nobatch: true })", app)
        for reason in ("timeout", "exec_failed", "empty_output", "invalid_json", "probe_busy"):
            self.assertIn(f"stun_failure('{reason}'", backend)
            self.assertIn(f"{reason}:", app)

    def test_mode_cards_update_in_place_with_decoupled_focus_styles(self):
        app = self.APP.read_text()
        css = self.CSS.read_text()
        self.assertIn("id: 'etm-mode-join'", app)
        self.assertIn("id: 'etm-mode-create'", app)
        self.assertIn("id: 'etm-create-gen-secret'", app)
        self.assertIn("function setMode(nextMode)", app)
        self.assertNotIn("function rebuild()", app)
        self.assertIn("genSecret.hidden = isJoin;", app)
        self.assertIn(".etm-mode-grid .etm-mode-card.selected", css)
        self.assertIn(".etm-mode-grid .etm-mode-card:focus-visible", css)
        self.assertIn("var(--etm-accent)", css)

    def test_native_driver_has_no_known_false_positive_assertions(self):
        accept = self.accept_text()
        self.assertNotIn("!document.querySelector('.modal')", accept)
        self.assertNotIn('"0% packet loss" in ping', accept)
        self.assertNotIn('"Local ID" in invalid_zh', accept)
        self.assertNotIn('applied_b = {"completed": True', accept)
        self.assertIn("import probes", accept)
        self.assertIn("ping_probe(router", accept)
        self.assertIn("probes.parse_shell_probe_record", accept)
        self.assertIn("modal-overlay-active", accept)
        self.assertIn("deadline=$(( $(date +%s)", accept)
        self.assertIn("executor_timeout", accept)
        self.assertIn("console_resynchronized", accept)
        self.assertIn("probe_deadline_exceeded", accept)
        wait = accept[accept.index("def wait_route_ping("):accept.index("def make_managed_source(")]
        self.assertNotIn("seq 1", wait)
        self.assertNotIn("if [ \"$rc\" = 0 ] && true", wait)
        self.assertIn("storage_failure", accept)

    def test_network_cell_wraps_content_and_css_shrinks_without_clipping(self):
        app, css = self.app_text(), self.css_text()
        self.assertIn("const netContent = proj.hidden ? [", app)
        self.assertIn("class: 'etm-col-network'", app)
        self.assertIn("E('div', { class: 'etm-net-cell' }, netContent)", app)
        self.assertIn(".etm-col-network {", css)
        base = css[css.index(".etm-col-network {"):css.index(".etm-diag-table-scroll {")]
        self.assertIn("min-width: 0;", base)
        self.assertIn("max-width: 100%;", base)
        mobile = css[css.index("@media (max-width: 768px)"):css.index("@media (max-width: 640px)")]
        self.assertIn("td.etm-col-network > .etm-net-cell", mobile)
        self.assertIn("flex: 1 1 0;", mobile)
        self.assertIn("td.etm-col-network .etm-net-name", mobile)
        self.assertIn("overflow-wrap: anywhere;", css)
        self.assertIn("white-space: normal;", base)
        self.assertIn("white-space: normal;", mobile)
        self.assertNotRegex(mobile, r"td\.etm-col-network[^}]*overflow:\s*hidden")
        self.assertNotRegex(mobile, r"td\.etm-col-network[^}]*font-size:\s*(?:[0-9]|1[01])px")

    def test_ui_v2_0_1_fixes_contracts(self):
        app, css, backend = self.app_text(), self.css_text(), self.backend_text()
        # UI-01: floating menu mounted outside table overflow with top-layer popover & stale row checks
        self.assertIn("document.body.appendChild(menuEl);", app)
        self.assertIn("menuEl.setAttribute('popover', 'manual');", app)
        self.assertIn("positionFloatingMenu", app)
        self.assertIn("capturedGen", app)
        self.assertIn("capturedRev", app)
        self.assertIn(".etm-floating-menu", css)
        # UI-02: strict repeated string public_ip allowlist via native ucode iptoarr/arrtoip + IPv4/IPv6 separation
        self.assertIn("sanitize_public_ips", backend)
        self.assertIn("iptoarr(item)", backend)
        self.assertIn("arrtoip(bytes)", backend)
        self.assertIn('index(item, "\\x00") >= 0', backend)
        self.assertNotIn("valid_ipv4_literal", backend)
        self.assertNotIn("valid_ipv6_literal", backend)
        self.assertIn("classifyPublicIps", app)
        self.assertIn("public_ipv4", app)
        self.assertIn("public_ipv6", app)
        self.assertIn("JSON.stringify(projectStun(", app)
        # UI-03: observed mapped port range (no port delta)
        self.assertIn("formatMappedPortRange", app)
        self.assertIn("Observed mapped port range", app)
        self.assertNotIn("port delta", app.lower())
        # UI-04: screen-reader-only status region; privacy toggle does not duplicate toast
        self.assertIn("etm-sr-only", app)
        self.assertIn(".etm-sr-only", css)
        # UI-05: vertical kv layout
        kv_item = css[css.index(".etm-kv-item {"):css.index(".etm-kv-key {")]
        self.assertIn("flex-direction: column;", kv_item)
        # UI-07: independent idTouched and deviceTouched + auto-suggestion
        self.assertIn("deviceTouched", app)
        self.assertIn("suggestDeviceName", app)
        self.assertIn("etm-create-device-reset", app)
        # UI-08: adaptive traffic + explicit RPC port label
        self.assertIn("formatByteCount", app)
        self.assertIn("RPC %s", app)
        # UI-09: NAT localization helper
        self.assertIn("natTypeLabel", app)
        self.assertIn("PortRestricted", app)
        self.assertIn("SymmetricEasyInc", app)
        # UI-11: boundary pinned via flex column + dynamic minHeight, preserving open state
        self.assertIn("boundaryOpen", app)
        self.assertIn("updateBoundaryLayout", app)
        self.assertIn("margin-top: auto;", css)
        self.assertNotIn("100vh", css)

    def test_reload_latest_syncs_list_row_tokens_before_allowing_actions(self):
        app = self.app_text()
        reload = app[app.index("function confirmReloadLatest("):app.index("function confirmCopyToml(")]
        self.assertIn("await rpcApi.list()", reload)
        self.assertIn("freshRow.generation", reload)
        self.assertIn("freshRow.revision", reload)
        self.assertIn("sourceResult.generation !== freshRow.generation", reload)
        self.assertIn("sourceResult.revision !== freshRow.revision", reload)
        self.assertIn("const stale = () => epoch !== state.viewEpoch || state.privacy || state.editor !== session;", reload)
        self.assertIn("state.reloadingLatest = false;", reload)
        self.assertIn("applyListResult(listResult)", reload)
        self.assertIn("markStaleRow(id)", reload)
        self.assertNotIn("rpcApi.remove", reload)
        self.assertNotIn("rpcApi.delete", reload)
        self.assertNotIn("rpcApi.apply", reload)
        self.assertIn("function rowIsFresh(row)", app)
        self.assertIn("function requireFreshRow(row)", app)
        delete = app[app.index("function confirmDelete("):app.index("function makeTemplate(")]
        self.assertIn("requireFreshRow(row)", delete)
        refresh = app[app.index("async function refreshList("):app.index("function pollTick(")]
        self.assertIn("applyListResult(result);", refresh)
        self.assertIn("markAllRowsStale();", refresh)
        self.assertIn("browser_f2_reload_list_failure_and_cancel", app := self.accept_text())
        self.assertIn("browser_f2_reload_after_concurrent_change", app)
        self.assertIn("browser_f2_reload_success", app)
        self.assertIn("browser_f2_back_and_delete", app)
        self.assertIn("span.etm-muted", app)
        self.assertIn("params[i] === 'luci.easytier-manager' && typeof params[i + 1] === 'string'", app)
        self.assertNotIn("for (const method of ['list','get_source','validate','create'", app)
        self.assertIn("real dual-admin same-ID delete/recreate rejects stale editor save", app)
        self.assertIn("real browser reload-latest failure retry, cancel, concurrent change, revision conflict and immediate overview delete succeed", app)
        self.assertIn("browser_network_cell_geometry", app)
        self.assertIn("real browser overview Network cell geometry and metadata stay visible at 390, 768 and 1440", app)

    def backend_text(self):
        return self.BACKEND.read_text(encoding="utf-8")

    def app_text(self):
        return self.APP.read_text(encoding="utf-8")

    def css_text(self):
        return self.CSS.read_text(encoding="utf-8")

    def init_text(self):
        return self.INIT.read_text(encoding="utf-8")

    def accept_text(self):
        return self.ACCEPT.read_text(encoding="utf-8")


    def test_create_validation_uses_typed_optional_token_placeholders(self):
        text = self.APP.read_text()
        self.assertIn("rpcApi.validate(c.id, source, Number(c.rpcPort), '', 0)", text)
        self.assertNotIn("rpcApi.validate(c.id, source, Number(c.rpcPort), null, null)", text)
    def test_boolean_dom_attributes_omit_false_values_for_luci_element_helper(self):
        app = self.app_text()
        self.assertIn("disabled: (state.validating || state.applying || state.reloadingLatest) || undefined", app)
        self.assertIn("disabled: !row.has_last_good || stale || undefined", app)
        self.assertIn("disabled: idx === 0 || undefined", app)
        self.assertIn("disabled: (!data ||", app)
        self.assertIn("hidden: session.secretPolicy === 'replace' ? undefined : true", app)
        self.assertIn("checked: chain.enabled === true || undefined", app)
        self.assertNotIn("hidden: !", app)
        self.assertNotIn("disabled: state.validating || state.applying,", app)
        self.assertNotIn("disabled: !row.has_last_good,", app)

    def test_readiness_and_stop_waits_use_integer_sleep_available_on_target_busybox(self):
        backend = self.backend_text()
        self.assertNotIn("/bin/sleep 0.25", backend)
        self.assertIn("fs.popen('/bin/sleep 1', 'r')", backend)


if __name__ == "__main__":
    unittest.main()
