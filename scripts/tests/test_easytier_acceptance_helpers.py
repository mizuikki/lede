"""Regression tests for strict EasyTier probe parsing and manager static contracts."""

from __future__ import annotations

import importlib.util
from pathlib import Path
import re
import unittest


ROOT = Path(__file__).resolve().parents[2]
HELPER_SPEC = importlib.util.spec_from_file_location(
    "easytier_probes", ROOT / "scripts/tests/integration/easytier-manager/probes.py",
)
probes = importlib.util.module_from_spec(HELPER_SPEC)
HELPER_SPEC.loader.exec_module(probes)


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
                    "set_label", "restore", "delete", "diagnose", "stun"}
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
        grid = css[css.index(".etm-form-grid-row {"):]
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
        self.assertIn("clearStaleErrorNotice();", refresh)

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

    def test_release_versions_are_coordinated_at_2_0_0(self):
        manager = (ROOT / "package/easytier-manager/Makefile").read_text()
        luci = (ROOT / "package/luci-app-easytier-manager/Makefile").read_text()
        self.assertIn("PKG_VERSION:=2.0.0", manager)
        self.assertIn("PKG_VERSION:=2.0.0", luci)
        self.assertIn("PKG_PO_VERSION:=2.0.0", luci)
        for rel in ("po/templates/easytier-manager.pot", "po/zh_Hans/easytier-manager.po"):
            text = (ROOT / "package/luci-app-easytier-manager" / rel).read_text()
            self.assertIn("Project-Id-Version: luci-app-easytier-manager 2.0.0", text)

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
        self.assertIn("storage_failure", accept)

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
        self.assertIn("disabled: (state.validating || state.applying) || undefined", app)
        self.assertIn("disabled: !row.has_last_good || undefined", app)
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
