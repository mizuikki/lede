"""Privacy and authenticated source-access regressions for the v2 LuCI manager."""

from pathlib import Path
import json
import subprocess
import unittest


ROOT = Path(__file__).resolve().parents[2]
APP = ROOT / "package/luci-app-easytier-manager/htdocs/luci-static/resources/view/easytier-manager/overview.js"
BACKEND = ROOT / "package/easytier-manager/files/usr/share/rpcd/ucode/luci.easytier-manager"
ACL = ROOT / "package/easytier-manager/files/usr/share/rpcd/acl.d/luci-app-easytier-manager.json"


class EasyTierPrivacyTests(unittest.TestCase):
    def test_acl_read_write_partition_matches_v2_contract(self):
        acl = json.loads(ACL.read_text(encoding="utf-8"))
        entry = acl["luci-app-easytier-manager"]
        read_methods = entry["read"]["ubus"]["luci.easytier-manager"]
        write_methods = entry["write"]["ubus"]["luci.easytier-manager"]
        self.assertEqual(sorted(read_methods), ["diagnose", "list", "peer_summary", "stun"])
        self.assertEqual(
            sorted(write_methods),
            ["apply", "create", "delete", "get_source", "preview_restore", "restart", "restore", "set_enabled", "set_label", "validate"],
        )
        self.assertNotIn("save_draft", write_methods)
        self.assertNotIn("import_legacy", write_methods)

    def test_source_read_is_write_acl_only_and_not_part_of_status(self):
        backend = BACKEND.read_text(encoding="utf-8")
        app = APP.read_text(encoding="utf-8")
        listing = backend[backend.index("\tlist: {"):backend.index("\tget_source: {")]
        diagnosis = backend[backend.index("\tdiagnose: {"):backend.index("\tstun: {")]
        self.assertNotIn("source:", listing)
        self.assertNotIn("network_secret", listing)
        self.assertNotIn("network_secret", diagnosis)
        self.assertIn("listener_owned", diagnosis)
        self.assertIn("connector list", diagnosis)
        self.assertIn("mapped-listener list", diagnosis)
        self.assertIn("acl stats", diagnosis)
        self.assertIn("public_vpn_portal", backend)
        self.assertIn("peer_center", diagnosis)
        self.assertIn("vpn-portal", diagnosis)
        self.assertNotIn("node.config", diagnosis)
        self.assertIn("127.0.0.1:' + identity.rpc_port", backend)
        self.assertIn("stun: call('stun', [], { nobatch: true })", app)
        self.assertNotIn("console.log", app)
        self.assertNotIn("localStorage", app)
        self.assertNotIn("sessionStorage", app)
        self.assertNotIn("save_draft", backend)
        self.assertNotIn("import_legacy", backend)
        self.assertNotIn("save_draft", app)
        self.assertNotIn("import_legacy", app)
        self.assertNotIn("draft_revision", backend)
        self.assertNotIn("active_revision", backend)
        self.assertNotIn("startAfterApply", app)

    def test_privacy_projections_hide_sensitive_fields(self):
        app = APP.read_text(encoding="utf-8")
        self.assertIn("projectOverviewRow", app)
        self.assertIn("projectDiagnosis", app)
        self.assertIn("projectStatus", app)
        self.assertIn("projectStun", app)
        self.assertIn("privacy_mode: true", app)
        # Copy paths must use projections, never the raw diagnosis object.
        self.assertIn("JSON.stringify(projectDiagnosis(", app)
        self.assertIn("JSON.stringify(projectStatus()", app)
        self.assertNotIn("JSON.stringify(currentDiagnosis", app)
        self.assertNotIn("JSON.stringify(state.diag)", app)
        # Privacy-mode DOM references use opaque p<index> tokens.
        self.assertIn("'p' + idx", app)

    def test_creation_separates_loopback_rpc_and_listener_ports(self):
        app = APP.read_text(encoding="utf-8")
        backend = BACKEND.read_text(encoding="utf-8")
        self.assertIn("_('Listener port')", app)
        self.assertIn("id: 'etm-create-listen-port'", app)
        self.assertIn("'tcp://0.0.0.0:' + values.listenPort", app)
        self.assertIn("let p = 15901", app)
        self.assertIn("listener_ports", (ROOT / "package/easytier-manager/src/tomlcheck.c").read_text(encoding="utf-8"))
        self.assertIn("candidate.listener_ports", backend)

    def test_stun_is_global_without_instance_port(self):
        backend = BACKEND.read_text(encoding="utf-8")
        stun_helper = backend[backend.index("function start_stun_probe"):backend.index("function safe_diagnostic")]
        stun = backend[backend.index("\tstun: {"):]
        self.assertIn("args: {}", stun)
        self.assertIn("start_stun_probe(request)", stun)
        self.assertIn("const stun_timeout_seconds = 12;", backend)
        self.assertIn("'/usr/bin/easytier-cli', '-o', 'json', 'stun'", stun_helper)
        self.assertIn("uloop.process('/usr/bin/timeout'", stun_helper)
        self.assertNotIn("identity.rpc_port", stun_helper)
        self.assertNotIn("identity.rpc_port", stun)

    def test_core_cli_vpn_portal_null_sentinel_is_not_rendered(self):
        backend = BACKEND.read_text(encoding="utf-8")
        portal = backend[backend.index("function public_vpn_portal"):backend.index("function public_stun")]
        self.assertIn("let result = { vpn_type: null, connected_clients: null };", portal)
        self.assertIn("value.vpn_type != 'null'", portal)
        self.assertIn(
            "if (type(value.vpn_type) == 'string' && length(value.vpn_type) <= 32 && value.vpn_type != 'null')",
            portal,
        )
        diagnose = backend[backend.index("\tdiagnose: {"):backend.index("\tstun: {")]
        self.assertIn("return public_vpn_portal(raw);", diagnose)
        self.assertNotIn("cleaned.vpn_type != null || cleaned.connected_clients != null", diagnose)

    def test_audit_fixes_backend_contracts(self):
        backend = BACKEND.read_text(encoding="utf-8")
        app = APP.read_text(encoding="utf-8")
        css = (ROOT / "package/luci-app-easytier-manager/htdocs/luci-static/resources/easytier-manager/overview.css").read_text(encoding="utf-8")
        recover = (ROOT / "package/easytier-manager/files/usr/share/easytier-manager/recover.uc").read_text(encoding="utf-8")
        # A: parent+tmp mkdir verified separately
        self.assertIn("fs.lstat(tmp_parent)", backend)
        self.assertIn("fs.mkdir(tmp_parent, 448)", backend)
        self.assertIn("fs.mkdir(tmp_dir, 448)", backend)
        # B: validate RPC never touches heartbeat; locked callers do
        self.assertIn("validate_source(args.id, args.source, port, false)", backend)
        validate_fn = backend[backend.index("function validate_source"):backend.index("function parse_port")]
        self.assertIn("if (locked) touch_heartbeat();", validate_fn)
        self.assertEqual(validate_fn.count("touch_heartbeat"), validate_fn.count("if (locked) touch_heartbeat"))
        # C: per-query failure capture with deterministic fallbacks
        self.assertIn("diag_push_error(diagnostic_errors, 'node')", backend)
        self.assertIn("v == null", backend)
        self.assertIn("{ vpn_type: null, connected_clients: null }", backend)
        self.assertIn("{ global: {} }", backend)
        self.assertIn("const diag_timeout_seconds = 2;", backend)
        self.assertIn("run_cli_batch(tasks", backend)
        self.assertIn("uloop.process('/usr/bin/timeout'", backend)
        self.assertIn("fs.mkstemp(tmp_dir + '/cli-XXXXXX')", backend)
        peer_summary_fn = backend[backend.index("\tpeer_summary: {"):backend.index("\tstun: {")]
        self.assertIn("args: {}", peer_summary_fn)
        self.assertIn("start_peer_summary_probe(request)", peer_summary_fn)
        summary_helper = backend[backend.index("function summarize_peers"):backend.index("function start_peer_summary_probe")]
        for forbidden in ("hostname", "ipv4", "peer_id", "network_secret"):
            self.assertNotIn(forbidden, summary_helper)
        restart_fn = backend[backend.index("\trestart: {"):backend.index("\tpreview_restore: {")]
        self.assertIn("invalid_enabled_state", restart_fn)
        self.assertNotIn("atomic_write", restart_fn)
        self.assertNotIn("tokens.revision + 1", restart_fn)
        preview_fn = backend[backend.index("\tpreview_restore: {"):backend.index("\tdelete: {")]
        self.assertIn("--diff-files", preview_fn)
        self.assertNotIn("network_secret", preview_fn)
        # D: real CIDR overlap both sides, no Math.max prefix bug
        self.assertIn("ipv4_cidrs_overlap", backend)
        self.assertIn("ipv4CidrsOverlap", app)
        self.assertNotIn("Math.max(prefix, otherPrefix)", app)
        self.assertNotIn("split(metadata.ipv4, '/')[0] == split(candidate.ipv4, '/')[0]", backend)
        # E: get_source invalid id first
        getsrc = backend[backend.index("\tget_source: {"):backend.index("\tvalidate: {")]
        self.assertLess(getsrc.index("invalid_instance_id"), getsrc.index("network_not_found"))
        # F: record_enabled normalization everywhere
        self.assertIn("function record_enabled", backend)
        self.assertIn("function record_enabled", recover)
        self.assertNotIn("record.enabled ? '1' : '0'", backend)
        self.assertNotIn("record.enabled ? '1' : '0'", recover)
        self.assertNotIn("if (record.enabled)", backend)
        # G: dead ensure_running removed; restore writes last_good when active missing
        self.assertNotIn("function ensure_running", backend)
        self.assertIn("previous_active = source", backend)
        # H/I: TOML shell markup + fullscreen dialog, no orphan wrap
        self.assertIn("etm-toml-shell", app)
        self.assertNotIn("etm-toml-wrap", app)
        self.assertNotIn("etm-toml-wrap", css)
        self.assertIn("etm-toml-backdrop", app)
        self.assertIn("etm-toml-backdrop", css)
        self.assertIn("role: 'dialog'", app)
        self.assertIn("'aria-modal': 'true'", app)
        self.assertIn("applyFullscreenIsolation", app)
        self.assertIn("fullscreenSaved", app)
        # J: single global modal key handler, cancel callbacks, outside-focus pullback
        self.assertEqual(app.count("document.addEventListener('keydown', modalKeydownHandler"), 1)
        self.assertIn("cancelActiveModal", app)
        self.assertIn("modalCancel", app)
        self.assertIn("outside", app)
        # K: truthful editor badge from list row
        self.assertIn("readiness_code: row.readiness_code", app)
        self.assertIn("editorBadgeText", app)
        self.assertNotIn("session.enabled ? _('Running · Local ready')", app)
        # L: clear policy does not patch session.source on select change
        self.assertNotIn("delete d.network_identity.network_secret; });\n\t\t\t\t\t} catch", app)
        self.assertIn("session.secretPolicy = secretMode.value;", app)
        # M: resample captured privacy, overlay scroll, focus restore, no tautology
        self.assertNotIn("state.privacy !== state.privacy", app)
        self.assertIn("privacyAtStart", app)
        self.assertIn("#modal_overlay", app)
        # N: privacy keeps controls disabled; unavailable rows gated
        self.assertIn("writeAllowed", app)
        self.assertIn("isUnavailableRow", app)
        self.assertIn("row.revision >= 1", app)
        # O: hideIndicator on teardown, epoch bump on clean leave, blocked during applying
        self.assertIn("ui.hideIndicator('etm-unsaved')", app)
        self.assertIn("if (state.applying || state.validating || state.reloadingLatest) return;", app)
        # P: initial/manual refresh error state distinct from background poll
        self.assertIn("listError", app)
        self.assertIn("Could not load network status.", app)
        self.assertIn("await refreshList(false, { silent: true });", app)
        # Q: local parse before RPC, native ul tablist, no duplicate initTabGroup, click refocus
        self.assertIn("parseSourceLine", app)
        self.assertIn("blockOnParseError", app)
        self.assertIn("E('ul', { class: 'cbi-tabmenu etm-tabbar'", app)
        self.assertNotIn("ui.tabs.initTabGroup", app)
        self.assertIn("Editor sections", app)

    def test_second_audit_fixes(self):
        backend = BACKEND.read_text(encoding="utf-8")
        app = APP.read_text(encoding="utf-8")
        recover = (ROOT / "package/easytier-manager/files/usr/share/easytier-manager/recover.uc").read_text(encoding="utf-8")
        # 1: modal DOM cleared on every close; cancel semantics on Close/privacy
        self.assertIn("function clearModalDom", app)
        self.assertIn("dlg.replaceChildren()", app)
        self.assertIn("closeActiveModalWithCancel", app)
        self.assertIn("if (state.modalOpen) closeActiveModalWithCancel();", app)
        diag_close = app[app.index("const closeBtn = E('button'"):app.index("const closeBtn = E('button'") + 300]
        self.assertIn("closeActiveModalWithCancel", diag_close)
        # 2: separate per-op tokens; list polling cannot cancel editor/diag
        for tok in ("listSeq", "editorSeq", "diagSeq", "stunSeq", "editorLoading"):
            self.assertIn(tok, app)
        self.assertIn("++state.listSeq", app)
        self.assertIn("++state.editorSeq", app)
        self.assertIn("++state.diagSeq", app)
        self.assertNotIn("++state.requestSeq", app)
        self.assertIn("showDiagModal(row, null, null, triggerEl, { loading: true })", app)
        # 3: fullscreen tracked restore only; reapply after render; textarea focus
        self.assertIn("fullscreenTracked", app)
        self.assertIn("function fsRecord", app)
        self.assertIn("if (session.fullscreen) {\n\t\t\t\tapplyFullscreenIsolation(true);", app)
        self.assertIn("if (ta) ta.focus();", app)
        self.assertNotIn("editorEl.querySelectorAll('[inert], [aria-hidden=\"true\"]')", app)
        # 4: no auto-generate on submit; secret required both modes
        submit = app[app.index("async function submitCreate"):app.index("openModal(_('Create or join EasyTier network')")]
        self.assertNotIn("getRandomValues", submit)
        self.assertNotIn("c.mode !== 'join' || (c.secret", submit)
        validate_local = app[app.index("function validateLocal()"):app.index("async function submitCreate")]
        self.assertIn("c.secret && c.secret.trim().length > 0", validate_local)
        # 5: copy TOML uses effective source
        copy_fn = app[app.index("function confirmCopyToml"):app.index("// ---- Diagnostics ----")]
        self.assertIn("effectiveSourceForSave(session)", copy_fn)
        self.assertNotIn("copyText(session.source)", copy_fn)
        # 6: clear disabled without identity; local validation entry
        self.assertIn("hasIdentity", app)
        self.assertIn("validateEditorLocally", app)
        self.assertIn("session.fieldErrors.newSecret", app)
        # 7: unavailable in privacy; empty create disabled; silent startup
        badge = app[app.index("function statusBadge"):app.index("function formatTraffic")]
        self.assertIn("if (isUnavailableRow(row))", badge)
        self.assertNotIn("!proj.hidden && isUnavailableRow", badge)
        self.assertIn("Create new hidden network", app)
        self.assertIn("{ silent: true }", app)
        # 8: ordering - apply last_good before start; restore last_good before UCI; disable stop before UCI; delete cleanup before unlink/UCI
        apply_fn = backend[backend.index("\tapply: {"):backend.index("\tset_enabled: {")]
        self.assertLess(apply_fn.index("path_for(good_dir, args.id), previous_good"), apply_fn.index("service_action(args.id, 'start_one')"))
        restore_fn = backend[backend.index("\trestore: {"):backend.index("\tdelete: {")]
        self.assertLess(restore_fn.index("path_for(good_dir, args.id), previous_active"), restore_fn.index("uci.set(cfg, args.id, 'revision'"))
        seten = backend[backend.index("\tset_enabled: {"):backend.index("\tset_label: {")]
        disable_part = seten[seten.index("else {"):]
        self.assertLess(disable_part.index("stop_instance"), disable_part.index("'enabled', '0'"))
        delete_fn = backend[backend.index("\tdelete: {"):backend.index("\tdiagnose: {")]
        self.assertLess(delete_fn.index("cleanup_owned_tuns(args.id, null, uci)"), delete_fn.index("uci.delete(cfg, args.id)"))
        self.assertLess(delete_fn.index("cleanup_owned_tuns(args.id, null, uci)"), delete_fn.index("remove_file(path)"))
        self.assertIn("touch_heartbeat();\n\tlet directory = pending_dir", backend)
        diag_fn = backend[backend.index("\tdiagnose: {"):backend.index("\tpeer_summary: {")]
        self.assertIn("final_readiness_code = 'process_changed_during_readiness_check'", diag_fn)
        self.assertIn("fatal = true;", recover)
        self.assertIn("sync_filesystem()", recover)
        self.assertEqual(recover.count("fs.popen('/bin/sync'"), 1)  # only inside sync_filesystem()

    def test_third_audit_fixes(self):
        app = (ROOT / "package/luci-app-easytier-manager/htdocs/luci-static/resources/view/easytier-manager/overview.js").read_text(encoding="utf-8")
        css = (ROOT / "package/luci-app-easytier-manager/htdocs/luci-static/resources/easytier-manager/overview.css").read_text(encoding="utf-8")
        # 1: clearModalDom never removes .modal node / overlay children
        fn = app[app.index("function clearModalDom"):app.index("function closeModal")]
        self.assertIn("dlg.replaceChildren()", fn)
        self.assertNotIn("overlay.replaceChildren", fn)
        self.assertNotIn("querySelector('#modal_overlay').replaceChildren", fn)
        # 2: editor teardown releases isolation; token-aware editorLoading clearing
        clear = app[app.index("function clearEditorSession"):app.index("function parseEditorDoc")]
        self.assertIn("applyFullscreenIsolation(false)", clear)
        self.assertIn("if (seq === state.editorSeq) state.editorLoading = false;", app)
        # 3: inline field errors rendered + describedby; notices outside replace wrapper; create secret required
        self.assertIn("function applyFieldErrors", app)
        self.assertIn("aria-describedby", app)
        self.assertIn("#etm-edit-secret-policy-error", app)
        self.assertIn("#etm-peers-error", app)
        gen = app[app.index("function renderGeneralTab"):app.index("function focusId")]
        self.assertNotIn("newSecretWrap.appendChild(E('p', { class: 'etm-muted' }, _('No [network_identity]", gen)
        self.assertNotIn("newSecretWrap.appendChild(E('p', { class: 'etm-muted' }, _('Saving will remove", gen)
        self.assertIn("secretPolicyNote", gen)
        self.assertIn("{ required: true, errorId: 'etm-create-secret-error' }", app)
        self.assertIn("routeToFirstError", app)
        self.assertIn("etm-banner-success", app)
        # 4: diag pidChanged never stored / no stale sections; loading only without error
        od = app[app.index("async function openDiagnostics"):app.index("function showDiagModal")]
        self.assertIn("state.diag = (data && data._pidChanged) ? null : data;", od)
        self.assertNotIn("state.diag = data;\n\t\t\t\thandles2", od)
        self.assertIn("(opts && opts.loading && !shownError)", app)
        self.assertIn("current._pidChanged", app)
        # 5: fullscreen busy rerender restores textarea focus/selection
        self.assertIn("fsPreserve", app)
        # 7: scoped tab button styling, dead canW removed
        self.assertIn('.etm-tabbar button[role="tab"]', css)
        self.assertIn(".etm-banner-success", css)
        self.assertNotIn("const canW = canWrite();", app)
        # 6: docs recovery paragraph matches fatal startup
        doc = (ROOT / "doc/easytier-manager.md").read_text(encoding="utf-8")
        self.assertIn("recover.uc` exits nonzero", doc)
        self.assertIn("does not match the pending directory", doc)

    def test_fourth_audit_polish(self):
        app = (ROOT / "package/luci-app-easytier-manager/htdocs/luci-static/resources/view/easytier-manager/overview.js").read_text(encoding="utf-8")
        css = (ROOT / "package/luci-app-easytier-manager/htdocs/luci-static/resources/easytier-manager/overview.css").read_text(encoding="utf-8")
        # 1: no stray quote; balanced double quotes; tab rule intact; braces balanced
        self.assertNotIn('\n".etm-tabbar', css)
        stripped = css.replace('\\"', "")
        self.assertEqual(stripped.count('"') % 2, 0)
        self.assertIn(".etm-tabbar { list-style: none;", css)
        self.assertEqual(css.count("{"), css.count("}"))
        # 2: input handlers clear visible inline error immediately
        self.assertIn("setFieldError(labelInput, slot, null)", app)
        self.assertIn("setFieldError(newSecretInput, wrap.querySelector('#etm-edit-new-secret-error'), null)", app)
        # 3: every invalid peer incl empty marked + describedby
        self.assertIn("const peerInvalid = !validUri(uri);", app)
        self.assertIn("input.setAttribute('aria-describedby', peerErrId)", app)
        self.assertIn("id: peerErrId, role: 'alert'", app)
        self.assertNotIn("if (uri && !validUri(uri)) { input.setAttribute('aria-invalid'", app)
        # 4: accurate no-data wording + disabled fallback focus to textarea
        self.assertIn("state.listLoaded ? _('Could not refresh network status. Previous data is still displayed.') : _('Could not load network status.')", app)
        self.assertIn("if (!target || target.disabled) target = ta2;", app)

    def test_public_rows_unwraps_nested_url_and_drops_empty_rows(self):
        backend = BACKEND.read_text(encoding="utf-8")
        public_rows_fn = backend[backend.index("function public_rows("):backend.index("function public_listeners(")]
        self.assertIn("key == 'url' && type(item) == 'object' && type(item.url) == 'string'", public_rows_fn)
        self.assertIn("item = item.url;", public_rows_fn)
        self.assertIn("if (length(keys(result)) > 0)", public_rows_fn)
        self.assertIn("!match(item, /[@?#]/)", public_rows_fn)
        self.assertIn("length(item) <= 512", public_rows_fn)

        rootfs = ROOT / "build_dir/target-x86_64_musl/root-x86"
        loader = rootfs / "lib/ld-musl-x86_64.so.1"
        ucode_bin = rootfs / "usr/bin/ucode"
        if not (loader.exists() and ucode_bin.exists()):
            self.skipTest("target musl ucode runtime is not available")

        long_url = "tcp://198.51.100.10:11010/" + ("a" * 512)
        connectors_input = [
            {"url": {"url": "udp://198.51.100.10:11010"}},
            {"url": "tcp://198.51.100.10:11010", "status": "CONNECTED"},
            {"url": {"url": "tcp://198.51.100.10:11010"}, "status": "Connected"},
            {"url": {"url": "tcp://user:secret@198.51.100.10:11010"}},
            {"url": {"url": "https://198.51.100.10:11010?token=secret"}},
            {"url": {"url": "https://198.51.100.10:11010#frag"}},
            {"url": {"url": "tcp://user:secret@198.51.100.10:11010"}, "status": "FAILED"},
            {"url": {"url": long_url}},
            {"url": {"url": 123}},
            {"url": {}},
            {"url": {"url": "udp://198.51.100.11:11010"}, "status": {"url": "should-not-unwrap"}},
            {},
        ]
        listeners_input = [
            {"url": {"url": "tcp://198.51.100.10:11010"}, "port": 11010, "protocol": "tcp"},
            {"url": "udp://198.51.100.10:11011", "port": 11011, "protocol": "udp", "status": "ACTIVE"},
            {"url": {"url": "tcp://user:secret@198.51.100.10:11012"}},
        ]
        script = (
            '"use strict";\n'
            + public_rows_fn
            + "\nlet out = {\n"
            + f"  connectors: public_rows({json.dumps(connectors_input)}, [ 'url', 'status' ]),\n"
            + f"  mapped_listeners: public_rows({json.dumps(listeners_input)}, [ 'url', 'port', 'protocol', 'status' ])\n"
            + "};\n"
            + "print(sprintf('%J', out));\n"
        )
        proc = subprocess.run(
            [
                str(loader),
                "--library-path",
                f"{rootfs / 'lib'}:{rootfs / 'usr/lib'}",
                str(ucode_bin),
                "-e",
                script,
            ],
            check=True,
            capture_output=True,
            text=True,
        )
        result = json.loads(proc.stdout)
        self.assertEqual(
            result["connectors"],
            [
                {"url": "udp://198.51.100.10:11010"},
                {"url": "tcp://198.51.100.10:11010", "status": "CONNECTED"},
                {"url": "tcp://198.51.100.10:11010", "status": "Connected"},
                {"status": "FAILED"},
                {"url": "udp://198.51.100.11:11010"},
            ],
        )
        self.assertEqual(
            result["mapped_listeners"],
            [
                {"url": "tcp://198.51.100.10:11010", "port": 11010, "protocol": "tcp"},
                {"url": "udp://198.51.100.10:11011", "port": 11011, "protocol": "udp", "status": "ACTIVE"},
            ],
        )


if __name__ == "__main__":
    unittest.main()
