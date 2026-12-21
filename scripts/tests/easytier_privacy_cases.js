const fs = require('node:fs');

const app = process.argv[2];
if (!app) throw new Error('pass the installed manager view path');
const source = fs.readFileSync(app, 'utf8');
const backendPath = app.replace(/package\/luci-app-easytier-manager.*/, 'package/easytier-manager/files/usr/share/rpcd/ucode/luci.easytier-manager');
const backend = fs.readFileSync(backendPath, 'utf8');

const cases = [
  ['list RPC returns display fields without source text', source.includes("call('list')") && !backend.slice(backend.indexOf('\tlist: {'), backend.indexOf('\tget_source: {')).includes('source:')],
  ['diagnostics allow identity without the network secret', backend.includes('listener_owned: identity?.listener_owned') && !backend.slice(backend.indexOf('\tdiagnose: {'), backend.indexOf('\timport_legacy: {')).includes('network_secret')],
  ['network secret input is masked', source.includes("E('input', { type: 'password', autocomplete: 'new-password'")],
  ['source editor is hidden before explicit load', source.includes("E('textarea', { id: 'etm-source'") && source.includes('hidden: true') && source.includes('source.hidden = false;')],
  ['source is fetched only from explicit load handler', source.includes("loadButton.onclick = () => loadSource(activeId())")],
  ['page exit warns on unsaved changes', source.includes("if (dirty) { event.preventDefault(); event.returnValue = ''; }")],
  ['pagehide clears active browser source', source.includes("window.addEventListener('pagehide'") && source.includes('source.value = \'\';')],
  ['privacy status maps IDs, labels, IPs and device names to hidden values', source.includes("id: _('Hidden'), label: _('Hidden')") && source.includes('local_ready: row.local_ready, has_draft: row.has_draft') && source.includes('row.ipv4')],
  ['privacy diagnostic copy omits process and listener identifiers', source.includes('function publicDiagnosis()') && source.includes('listener_owned: currentDiagnosis.listener_owned')],
  ['privacy mode clears loaded source', source.includes("if (privacy) { finishEditing(); createSecret.value = ''; }")],
  ['copy payload passes through privacy transforms', source.includes('JSON.stringify({ networks: publicRows(), diagnosis: publicDiagnosis() }, null, 2)')],
  ['copy operation cannot read the source editor', source.includes('navigator.clipboard?.writeText) await navigator.clipboard.writeText(text)') && source.includes('fallback.value = text') && !source.includes('writeText(source.value)')],
  ['config is not placed in browser localStorage', !source.includes('localStorage')],
  ['manual clipboard fallback uses only status text', source.includes('fallback.value = text') && !source.includes('fallback.value = source.value')],
  ['privacy toggle is a first-class page control', source.includes("privacyButton.onclick = async () =>") && source.includes('await refresh(activeId());')],
];

for (let i = 0; i < cases.length; i++) {
  if (!cases[i][1]) throw new Error(`privacy case P${i + 1} failed: ${cases[i][0]}`);
  process.stdout.write(`PASS P${i + 1}\n`);
}
