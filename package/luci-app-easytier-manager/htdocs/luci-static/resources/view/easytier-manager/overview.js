'use strict';
'require view';
'require rpc';
'require ui';
'require poll';

const ICONS = {
	check: '<svg aria-hidden="true" width="14" height="14" viewBox="0 0 24 24" fill="currentColor"><path d="M9 16.17 4.83 12l-1.42 1.41L9 19 21 7l-1.41-1.41z"/></svg>',
	warn: '<svg aria-hidden="true" width="14" height="14" viewBox="0 0 24 24" fill="currentColor"><path d="M1 21h22L12 2 1 21zm12-3h-2v-2h2v2zm0-4h-2v-4h2v4z"/></svg>',
	error: '<svg aria-hidden="true" width="14" height="14" viewBox="0 0 24 24" fill="currentColor"><path d="M12 2C6.48 2 2 6.48 2 12s4.48 10 10 10 10-4.48 10-10S17.52 2 12 2zm1 15h-2v-2h2v2zm0-4h-2V7h2v6z"/></svg>',
	stop: '<svg aria-hidden="true" width="14" height="14" viewBox="0 0 24 24" fill="currentColor"><path d="M6 19h4V5H6v14zm8-14v14h4V5h-4z"/></svg>'
};
function iconNode(name) {
	const holder = E('span', { 'aria-hidden': 'true', class: 'etm-icon' });
	holder.innerHTML = ICONS[name] || '';
	return holder;
}

function call(name, params, options) {
	return rpc.declare(Object.assign({ object: 'luci.easytier-manager', method: name, params: params || [] }, options || {}));
}

return view.extend({
	async render() {
		const TOML = await import('/luci-static/resources/easytier-manager/toml-patch.js');
		const rpcApi = {
			list: call('list'),
			stun: call('stun', [], { nobatch: true }),
			getSource: call('get_source', [ 'id' ]),
			create: call('create', [ 'id', 'label', 'rpc_port', 'source' ]),
			validate: call('validate', [ 'id', 'source', 'rpc_port', 'expected_generation', 'expected_revision' ]),
			apply: call('apply', [ 'id', 'source', 'label', 'expected_generation', 'expected_revision' ]),
			setEnabled: call('set_enabled', [ 'id', 'enabled', 'expected_generation', 'expected_revision' ]),
			setLabel: call('set_label', [ 'id', 'label', 'expected_generation', 'expected_revision' ]),
			restore: call('restore', [ 'id', 'expected_generation', 'expected_revision' ]),
			previewRestore: call('preview_restore', [ 'id', 'expected_generation', 'expected_revision' ]),
			restart: call('restart', [ 'id', 'expected_generation', 'expected_revision' ]),
			remove: call('delete', [ 'id', 'expected_generation', 'expected_revision' ]),
			peerSummary: call('peer_summary', [], { nobatch: true }),
			diagnose: call('diagnose', [ 'id' ], { nobatch: true })
		};
		const canWriteServer = L.hasViewPermission() === true;
		const state = {
			privacy: false,
			readonly: !canWriteServer,
			viewEpoch: 0,
			requestSeq: 0,
			networks: [],
			peerSummaries: {},
			peerSummarySeq: 0,
			coreVersion: null,
			editor: null,
			busy: false,
			validating: false,
			applying: false,
			reloadingLatest: false,
			staleIds: {},
			modalOpen: false,
			listLoaded: false,
			listError: null,
			listLoading: false,
			modalCancel: null,
			modalKind: null,
			modalTrigger: null,
			listSeq: 0,
			editorSeq: 0,
			diagSeq: 0,
			stunSeq: 0,
			editorLoading: false,
			focusTrigger: null,
			focusFallback: null,
			focusLocator: null,
			pendingFocus: null,
			errorNotice: null,
			diag: null,
			stunResult: null,
			openMenuId: null,
			openMenuState: null,
			boundaryOpen: false,
			navLinks: { network: false, firewall: false }
		};
		const rootEl = E('div', { class: 'etm-root', id: 'etm-root' });
		rootEl.append(E('link', { rel: 'stylesheet', href: L.resource('easytier-manager/overview.css') }));

		const errorMessages = {
			active_config_invalid: _('The active configuration could not be validated.'),
			active_config_missing: _('No active configuration exists. Create or apply a network configuration first.'),
			active_config_write_failed: _('Could not write the active configuration.'),
			config_delete_failed: _('Could not delete the configuration files. Network recovery was attempted.'),
			config_unavailable: _('The configuration file is unavailable or exceeds the size limit.'),
			core_config_rejected: _('EasyTier Core rejected the configuration.'),
			create_failed: _('Could not create the network.'),
			diagnostic_query_failed: _('A diagnostic query failed.'),
			display_name_save_failed: _('Could not save the display name.'),
			generation_failed: _('Could not create a version token for this network.'),
			generation_mismatch: _('This network was deleted and recreated by another administrator.'),
			invalid_config: _('The configuration violates manager policy.'),
			invalid_display_name: _('The display name is invalid.'),
			invalid_enabled_state: _('The network or enabled state is invalid.'),
			invalid_generation: _('The expected generation is invalid.'),
			invalid_instance_id: _('The network ID is invalid.'),
			invalid_network_metadata: _('The network ID or display name is invalid.'),
			invalid_operation: _('The requested operation is invalid.'),
			invalid_revision: _('The expected revision is invalid.'),
			invalid_rpc_port: _('The local RPC port must be between 1024 and 65535.'),
			invalid_source: _('The configuration source is invalid or exceeds the 64 KiB limit.'),
			invalid_toml: _('The TOML document is not valid.'),
			last_good_missing: _('The last known good configuration does not exist.'),
			last_good_write_failed: _('Could not update the last known good configuration.'),
			listener_port_conflict: _('An EasyTier listener port is already used by another network.'),
			lock_release_failed: _('The management lock could not be released. Check the network diagnostics before retrying.'),
			manager_busy: _('Another EasyTier management operation is in progress.'),
			network_exists: _('A network with this ID already exists.'),
			network_metadata_delete_failed: _('Could not delete the network metadata.'),
			network_metadata_write_failed: _('Could not save the network metadata.'),
			network_not_found: _('The network does not exist.'),
			operation_failed: _('The management operation failed.'),
			recovery_failed: _('An interrupted configuration transaction could not be recovered. Its recovery record was kept; restart the manager service.'),
			restore_failed: _('The previous configuration could not be restored.'),
			restore_validation_failed: _('The last known good configuration could not be validated.'),
			revision_conflict: _('This network was modified by another administrator.'),
			rpc_port_conflict: _('The RPC port is already used by another network.'),
			runtime_not_ready: _('The network did not become ready.'),
			runtime_start_failed: _('The network could not be started.'),
			runtime_stop_failed: _('The network could not be stopped.'),
			state_write_failed: _('Could not save the network state.'),
			stun_failed: _('The global STUN probe timed out or the current network is unreachable.'),
			tmp_staging_failed: _('The temporary validation file could not be prepared.'),
			transaction_cleanup_failed: _('The configuration changed, but its recovery record could not be removed.'),
			transaction_commit_failed: _('The operation could not be finalized.'),
			transaction_write_failed: _('Could not persist the recovery record.'),
			tun_cleanup_failed: _('Could not clean up the manager-owned TUN.'),
			tun_device_conflict: _('The TUN device name is already used by another network.'),
			tun_ipv4_conflict: _('The TUN IPv4 address is already used by another network.'),
			validation_failed: _('The configuration could not be validated.'),
			validator_unavailable: _('The configuration validator could not complete the request.')
		};

		function readinessText(code) {
			const messages = {
				active_config_unavailable: _('The active configuration is unavailable.'),
				core_or_rpc_not_ready: _('The Core process or its owned RPC listener is not ready.'),
				core_process_mismatch: _('The Core process identity could not be confirmed.'),
				core_process_not_confirmed: _('The Core process identity could not be confirmed.'),
				network_disabled: _('The network is disabled.'),
				process_changed_during_readiness_check: _('The Core process changed during the readiness check.'),
				process_start_time_missing: _('The Core process start time is unavailable.'),
				process_start_time_unavailable: _('The Core process start time is unavailable.'),
				process_state_changed: _('The Core process state changed during the check.'),
				ready: _('The network is ready.'),
				readiness_unconfirmed: _('The network readiness could not be confirmed.'),
				rpc_listener_not_owned: _('The Core process does not own its RPC listener.'),
				runtime_not_ready: _('The network did not become ready.'),
				tun_ipv4_not_ready: _('The TUN IPv4 address is not ready.')
			};
			return Object.prototype.hasOwnProperty.call(messages, code) ? messages[code] : _('The network readiness could not be confirmed.');
		}

		function errorText(result) {
			if (result && result._uiMessage) return result._uiMessage;
			const code = result && result.code ? result.code : '';
			const message = Object.prototype.hasOwnProperty.call(errorMessages, code) ?
				errorMessages[code] : _('The operation failed. No further information is available.');
			const details = (result && result.details) || {};
			if (code === 'stun_failed' && typeof details.reason === 'string') {
				const reasonMessages = {
					timeout: Number.isInteger(details.timeout_seconds) ?
						_('The global STUN probe timed out after %d seconds. This does not mean your EasyTier tunnels are offline; retry shortly.').replace('%d', '' + details.timeout_seconds) :
						_('The global STUN probe timed out. This does not mean your EasyTier tunnels are offline; retry shortly.'),
					exec_failed: _('The global STUN probe command failed to run. Local EasyTier tunnels may still be healthy.'),
					empty_output: _('The global STUN probe returned no output. Local EasyTier tunnels may still be healthy.'),
					invalid_json: _('The global STUN probe returned an unreadable response. Local EasyTier tunnels may still be healthy.'),
					probe_busy: _('Another global STUN probe is already running. Wait for it to finish and retry.')
				};
				if (Object.prototype.hasOwnProperty.call(reasonMessages, details.reason))
					return reasonMessages[details.reason];
			}
			let extra = '';
			if (Number.isInteger(details.current_revision))
				extra += ' ' + _('Current revision') + ': ' + details.current_revision + '.';
			if (details.rollback_completed === true)
				extra += ' ' + _('The previous state was restored.');
			else if (details.rollback_completed === false)
				extra += ' ' + _('Automatic recovery is incomplete.');
			if (details.readiness_code)
				extra += ' ' + readinessText(details.readiness_code);
			if (details.line && code === 'invalid_toml')
				extra += ' ' + _('TOML syntax error on line %d.').replace('%d', '' + details.line);
			return message + extra;
		}

		function assertResult(result) {
			if (!result || result.ok !== true) throw { rpcFailure: result };
			return result;
		}

		function canWrite() {
			return !state.privacy && !state.readonly;
		}

		function writeGuard() {
			if (state.privacy || state.readonly) return false;
			return true;
		}

		const statusEl = E('div', { id: 'etm-status', class: 'etm-live-status etm-sr-only', role: 'status', 'aria-live': 'polite', 'aria-atomic': 'true' });

		function removeErrorNotice() {
			if (state.errorNotice && state.errorNotice.node && document.contains(state.errorNotice.node))
				state.errorNotice.node.remove();
			state.errorNotice = null;
		}

		function removeTransientNotice() {
			if (state.transientNotice && document.contains(state.transientNotice))
				state.transientNotice.remove();
			state.transientNotice = null;
		}

		function clearStaleErrorNotice() {
			if (state.errorNotice) removeErrorNotice();
			if (statusEl.classList.contains('alert-message-error')) {
				statusEl.classList.remove('alert-message-error');
				statusEl.textContent = '';
			}
		}

		function announceStatus(text, isError) {
			statusEl.classList.toggle('alert-message-error', !!isError);
			// Screen readers get error alerts via the notification's role="alert"; avoid duplicate announcements.
			statusEl.setAttribute('aria-live', isError ? 'off' : 'polite');
			statusEl.textContent = text || '';
		}

		function notify(title, text, kind) {
			const errorKind = kind === 'error';
			const key = (title || '') + '\n' + (text || '');
			if (errorKind) {
				if (state.errorNotice && state.errorNotice.key === key &&
					state.errorNotice.node && document.contains(state.errorNotice.node))
					return;
				removeErrorNotice();
			}
			else {
				removeErrorNotice();
				removeTransientNotice();
			}
			// Keep #etm-status screen-reader-only; visible toast is the single visual alert.
			announceStatus(text, errorKind);
			try {
				const node = (!errorKind && typeof ui.addTimeLimitedNotification === 'function') ?
					ui.addTimeLimitedNotification(title, E('p', {}, text), 5000, kind || 'info') :
					ui.addNotification(title, E('p', {}, text), kind || 'info');
				if (node) {
					if (errorKind) {
						node.setAttribute('role', 'alert');
						state.errorNotice = { key: key, node: node };
					}
					else {
						node.setAttribute('role', 'presentation');
						state.transientNotice = node;
					}
				}
			} catch (e) {}
		}

		function notifySuccess(text) { notify(_('Success'), text, 'success'); }
		function notifyErrorResult(result) {
			if (result && result._uiMessage) { notify(_('Error'), result._uiMessage, 'error'); return; }
			notify(_('Error'), errorText(result), 'error');
		}
		function notifyTransportError() {
			notify(_('Error'), _('The request could not be completed.'), 'error');
		}
		function reportCaught(error) {
			if (error && error.rpcFailure) notifyErrorResult(error.rpcFailure);
			else if (error && error._uiMessage) notify(_('Error'), error._uiMessage, 'error');
			else notifyTransportError();
		}

		function projectOverviewRow(row) {
			if (state.privacy) {
				return {
					hidden: true,
					enabled: !!row.enabled,
					running: !!row.running,
					local_ready: !!row.local_ready,
					readiness_code: row.readiness_code || null,
					has_last_good: !!row.has_last_good
				};
			}
			return {
				hidden: false,
				id: row.id,
				label: row.label,
				enabled: !!row.enabled,
				running: !!row.running,
				local_ready: !!row.local_ready,
				readiness_code: row.readiness_code || null,
				has_last_good: !!row.has_last_good,
				revision: row.revision,
				generation: row.generation,
				rpc_port: row.rpc_port,
				dev_name: row.dev_name,
				ipv4: row.ipv4,
				listener_ports: row.listener_ports || [],
				traffic: row.traffic || {},
				peer_summary: state.peerSummaries[row.id] || null,
				core_version: row.core_version
			};
		}

		function projectDiagnosis(diag) {
			if (!diag) return null;
			if (state.privacy) {
				return {
					privacy_mode: true,
					readiness: { code: diag.readiness ? diag.readiness.code : null },
					enabled: !!diag.enabled,
					running: !!diag.running,
					local_ready: !!diag.local_ready,
					listener_owned: !!diag.listener_owned,
					core_version: diag.core_version || null,
					diagnostic_errors: (diag.diagnostic_errors || []).map(e => ({
						code: e.code, details: { query: e.details ? e.details.query : '' }
					}))
				};
			}
			return {
				privacy_mode: false,
				readiness: { code: diag.readiness ? diag.readiness.code : null },
				enabled: !!diag.enabled,
				running: !!diag.running,
				local_ready: !!diag.local_ready,
				pid: diag.pid,
				starttime: diag.starttime,
				rpc_port: diag.rpc_port,
				core_version: diag.core_version,
				revision: diag.revision,
				generation: diag.generation,
				listener_owned: !!diag.listener_owned,
				dev_name: diag.dev_name,
				ipv4: diag.ipv4,
				traffic: diag.traffic,
				node: diag.node,
				peers: diag.peers,
				routes: diag.routes,
				connectors: diag.connectors,
				mapped_listeners: diag.mapped_listeners,
				peer_center: diag.peer_center,
				vpn_portal: diag.vpn_portal,
				proxy: diag.proxy,
				acl_stats: diag.acl_stats,
				stats: diag.stats,
				diagnostic_errors: diag.diagnostic_errors || []
			};
		}

		function projectStatus() {
			if (state.privacy) {
				return {
					privacy_mode: true,
					instances: state.networks.map(row => ({
						enabled: !!row.enabled,
						running: !!row.running,
						local_ready: !!row.local_ready,
						readiness_code: row.readiness_code || null
					})),
					diagnostic_error_queries: state.diag ? (state.diag.diagnostic_errors || []).map(e => e.details ? e.details.query : e.code) : []
				};
			}
			return {
				privacy_mode: false,
				instances: state.networks.map(row => projectOverviewRow(row)),
				diagnostic_error_queries: state.diag ? (state.diag.diagnostic_errors || []).map(e => e.details ? e.details.query : e.code) : []
			};
		}

		function isValidIpv4Literal(value) {
			if (typeof value !== 'string' || value.length < 7 || value.length > 15) return false;
			const parts = value.split('.');
			if (parts.length !== 4) return false;
			for (let i = 0; i < 4; i++) {
				if (!/^(0|[1-9][0-9]{0,2})$/.test(parts[i])) return false;
				const n = Number(parts[i]);
				if (n < 0 || n > 255) return false;
			}
			return true;
		}

		function isValidIpv6Literal(value) {
			if (typeof value !== 'string' || value.length < 2 || value.length > 45) return false;
			if (!/^[0-9a-fA-F:.]+$/.test(value) || value.indexOf(':') < 0) return false;
			const halves = value.split('::');
			if (halves.length > 2) return false;
			const left = halves[0].length > 0 ? halves[0].split(':') : [];
			const right = (halves.length === 2 && halves[1].length > 0) ? halves[1].split(':') : [];
			let count = 0;
			for (let i = 0; i < left.length; i++) {
				if (!/^[0-9a-fA-F]{1,4}$/.test(left[i])) return false;
				count++;
			}
			for (let i = 0; i < right.length; i++) {
				if (i === right.length - 1 && right[i].indexOf('.') >= 0) {
					if (!isValidIpv4Literal(right[i])) return false;
					count += 2;
				}
				else {
					if (!/^[0-9a-fA-F]{1,4}$/.test(right[i])) return false;
					count++;
				}
			}
			if (halves.length === 1) {
				if (left.length > 0 && left[left.length - 1].indexOf('.') >= 0) return false;
				return count === 8;
			}
			return count < 8;
		}

		function classifyPublicIps(raw) {
			const items = Array.isArray(raw) ? raw : (typeof raw === 'string' ? [raw] : []);
			const seen = new Set();
			const ipv4 = [];
			const ipv6 = [];
			items.forEach(item => {
				if (typeof item !== 'string') return;
				const trimmed = item.trim();
				if (!trimmed || trimmed !== item || seen.has(trimmed)) return;
				if (ipv4.length + ipv6.length >= 16) return;
				if (isValidIpv4Literal(trimmed)) {
					seen.add(trimmed);
					ipv4.push(trimmed);
				}
				else if (isValidIpv6Literal(trimmed)) {
					seen.add(trimmed);
					ipv6.push(trimmed);
				}
			});
			return { ipv4: ipv4, ipv6: ipv6, all: ipv4.concat(ipv6) };
		}

		function sanitizeStunPort(value) {
			return (typeof value === 'number' && Number.isInteger(value) && value >= 0 && value <= 65535) ? value : null;
		}

		function formatMappedPortRange(minPort, maxPort) {
			const min = sanitizeStunPort(minPort);
			const max = sanitizeStunPort(maxPort);
			// EasyTier v2.7.2 returns max_port=u16::MAX (65535) when no mapped response was received.
			if ((min == null || min === 0) && max === 65535) return _('Unavailable');
			const minValid = min != null && min > 0;
			const maxValid = max != null && max > 0;
			if (minValid && maxValid) {
				if (min > max) return _('Unavailable');
				return min === max ? ('' + min) : (min + '–' + max);
			}
			if (minValid) return '' + min;
			if (maxValid) return '' + max;
			return _('Unavailable');
		}

		function natTypeLabel(value) {
			if (value == null || value === '') return _('Unavailable');
			const byNum = {
				0: 'Unknown',
				1: 'OpenInternet',
				2: 'NoPAT',
				3: 'FullCone',
				4: 'Restricted',
				5: 'PortRestricted',
				6: 'Symmetric',
				7: 'SymUdpFirewall',
				8: 'SymmetricEasyInc',
				9: 'SymmetricEasyDec'
			};
			const raw = (typeof value === 'number' && Number.isInteger(value) && Object.prototype.hasOwnProperty.call(byNum, value)) ?
				byNum[value] : (typeof value === 'string' ? value.trim() : '');
			if (!raw) return _('Unavailable');
			const labels = {
				Unknown: _('Unknown NAT type'),
				OpenInternet: _('Open Internet'),
				NoPAT: _('Public IP, no PAT'),
				NoPat: _('Public IP, no PAT'),
				FullCone: _('Full cone NAT'),
				Restricted: _('Address-restricted cone NAT'),
				PortRestricted: _('Port-restricted cone NAT'),
				Symmetric: _('Symmetric NAT'),
				SymUdpFirewall: _('Symmetric UDP firewall'),
				SymmetricEasyInc: _('Symmetric NAT (incremental ports)'),
				SymmetricEasyDec: _('Symmetric NAT (decremental ports)')
			};
			return Object.prototype.hasOwnProperty.call(labels, raw) ? labels[raw] : raw;
		}

		function projectStun(result) {
			if (!result) return null;
			const minPort = sanitizeStunPort(result.min_port);
			const maxPort = sanitizeStunPort(result.max_port);
			if (state.privacy) {
				return {
					privacy_mode: true,
					udp_nat_type: result.udp_nat_type != null ? result.udp_nat_type : null,
					tcp_nat_type: result.tcp_nat_type != null ? result.tcp_nat_type : null,
					min_port: minPort,
					max_port: maxPort
				};
			}
			const classified = classifyPublicIps(result.public_ip);
			return {
				privacy_mode: false,
				udp_nat_type: result.udp_nat_type != null ? result.udp_nat_type : null,
				tcp_nat_type: result.tcp_nat_type != null ? result.tcp_nat_type : null,
				public_ip: classified.all,
				public_ipv4: classified.ipv4,
				public_ipv6: classified.ipv6,
				min_port: minPort,
				max_port: maxPort
			};
		}

		function tomlString(value) {
			return '"' + ('' + value).replace(/\\/g, '\\\\').replace(/"/g, '\\"')
				.replace(/\r/g, '\\r').replace(/\n/g, '\\n') + '"';
		}

		function utf8Bytes(text) {
			try { return new TextEncoder().encode(text).length; }
			catch (e) { return new Blob([text]).size; }
		}

		function slugifyId(name) {
			const slug = ('' + name).toLowerCase().replace(/[^a-z0-9_]+/g, '_').replace(/^[^a-z]+/, '').replace(/_+$/, '').slice(0, 24);
			return slug && /^[a-z]/.test(slug) ? slug : 'net';
		}

		function suggestUniqueId(label, networks) {
			const trimmed = ('' + (label || '')).trim();
			if (!trimmed) return '';
			const base = slugifyId(trimmed);
			const used = new Set((networks || []).map(n => n && n.id).filter(Boolean));
			if (!used.has(base)) return base;
			for (let i = 2; i < 1000; i++) {
				const suffix = '_' + i;
				const candidate = base.slice(0, 24 - suffix.length).replace(/_+$/, '') + suffix;
				if (/^[a-z][a-z0-9_]{0,23}$/.test(candidate) && !used.has(candidate)) return candidate;
			}
			return base;
		}

		function suggestDeviceName(id, networks) {
			const cleaned = ('' + (id || '')).toLowerCase().replace(/[^a-z0-9_]+/g, '_').replace(/^_+/, '').replace(/_+$/, '') || 'net';
			const prefix = 'et_';
			const maxBase = 15 - prefix.length;
			const used = new Set((networks || []).map(n => n && n.dev_name).filter(Boolean));
			const initial = prefix + cleaned.slice(0, maxBase);
			if (initial.length <= 15 && !used.has(initial)) return initial;
			for (let i = 2; i < 1000; i++) {
				const suffix = '_' + i;
				const allow = maxBase - suffix.length;
				const base = cleaned.slice(0, Math.max(1, allow)).replace(/_+$/, '') || 'n';
				const candidate = prefix + base + suffix;
				if (candidate.length <= 15 && !used.has(candidate)) return candidate;
			}
			return initial.slice(0, 15);
		}

		function nextFreeRpcPort() {
			const used = new Set(state.networks.map(n => Number(n.rpc_port)));
			for (let p = 15901; p < 16000; p++) if (!used.has(p)) return p;
			return 15901;
		}

		function nextFreeListenPort() {
			const used = new Set();
			state.networks.forEach(n => (n.listener_ports || []).forEach(p => used.add(p)));
			for (let p = 11010; p < 11100; p += 10) if (!used.has(p)) return p;
			return 11010;
		}

		function nextFreeSubnet() {
			const used = new Set(state.networks.map(n => {
				const m = ('' + (n.ipv4 || '')).match(/^10\.250\.(\d+)\./);
				return m ? Number(m[1]) : -1;
			}).filter(v => v >= 0));
			for (let i = 0; i < 250; i++) if (!used.has(i)) return '10.250.' + i + '.1/24';
			return '10.250.0.1/24';
		}

		function validIPv4Prefix(value) {
			const m = ('' + value).trim().match(/^(\d{1,3})\.(\d{1,3})\.(\d{1,3})\.(\d{1,3})(?:\/(\d{1,2}))?$/);
			if (!m) return false;
			let nonZero = false;
			for (let i = 1; i <= 4; i++) {
				const n = Number(m[i]);
				if (n < 0 || n > 255) return false;
				if (n > 0) nonZero = true;
			}
			if (!nonZero) return false;
			if (m[5] == null) return true;
			const p = Number(m[5]);
			return p >= 1 && p <= 32;
		}

		function ipv4ToUint(value) {
			const parts = ('' + value).split('.');
			if (parts.length !== 4 || !parts.every(x => /^\d{1,3}$/.test(x))) return null;
			const nums = parts.map(Number);
			if (nums.some(n => n < 0 || n > 255)) return null;
			return ((nums[0] * 256 + nums[1]) * 256 + nums[2]) * 256 + nums[3];
		}

		function ipv4Range(value) {
			const bits = ('' + value).split('/');
			const addr = ipv4ToUint(bits[0]);
			if (addr == null) return null;
			const prefix = bits.length > 1 ? Number(bits[1]) : 32;
			if (!Number.isInteger(prefix) || prefix < 0 || prefix > 32) return null;
			let size = 1;
			for (let i = prefix; i < 32; i++) size *= 2;
			const start = addr - (addr % size);
			return { start: start, end: start + size - 1 };
		}

		function ipv4CidrsOverlap(a, b) {
			const ra = ipv4Range(a), rb = ipv4Range(b);
			if (!ra || !rb) return false;
			return ra.start <= rb.end && rb.start <= ra.end;
		}

		function isUnavailableRow(row) {
			return !row || !row.generation || !(row.revision >= 1);
		}

		function validUri(value) {
			const v = ('' + value).trim();
			if (!v || /[\s\x00-\x1f\x7f]/.test(v)) return false;
			if (/^\d+$/.test(v)) { const n = Number(v); return n >= 1 && n <= 65535; }
			if (/^wg:\d+$/.test(v)) { const n = Number(v.slice(3)); return n >= 1 && n <= 65535; }
			const m = v.match(/^[a-zA-Z][a-zA-Z0-9+.-]*:\/\/(.+)$/);
			if (!m) return false;
			const authority = m[1].split(/[/?#]/)[0];
			if (!authority) return false;
			if (authority[0] === '[') {
				const close = authority.indexOf(']');
				if (close < 0) return false;
				if (close === authority.length - 1) return true;
				if (authority[close + 1] !== ':') return false;
				const port = authority.slice(close + 2);
				return /^\d+$/.test(port) && Number(port) >= 1 && Number(port) <= 65535;
			}
			const colon = authority.lastIndexOf(':');
			if (colon >= 0) {
				const port = authority.slice(colon + 1);
				return /^\d+$/.test(port) && Number(port) >= 1 && Number(port) <= 65535;
			}
			return true;
		}

		async function copyText(text) {
			if (navigator.clipboard && navigator.clipboard.writeText) {
				await navigator.clipboard.writeText(text);
				return;
			}
			const fallback = E('textarea', { readonly: true, style: 'position:fixed;left:-9999px;top:0;' });
			fallback.value = text;
			document.body.appendChild(fallback);
			fallback.select();
			let copied = false;
			try { copied = document.execCommand('copy'); } catch (e) {}
			fallback.remove();
			if (!copied) throw { _uiMessage: _('Could not copy to clipboard. Check browser clipboard permissions.') };
		}

		function cssEscape(value) {
			if (window.CSS && typeof window.CSS.escape === 'function') return window.CSS.escape('' + value);
			return ('' + value).replace(/["\\]/g, '\\$&');
		}

		function focusLocator(el) {
			if (!el || !el.getAttribute) return null;
			if (el.id) return '#' + cssEscape(el.id);
			for (const name of ['data-edit', 'data-disable', 'data-enable', 'data-menu', 'data-diag']) {
				const value = el.getAttribute(name);
				if (value != null && value !== '') return '[' + name + '="' + cssEscape(value) + '"]';
			}
			return null;
		}

		function saveFocus(el, fallbackEl) {
			state.focusTrigger = el || null;
			state.focusFallback = fallbackEl || null;
			state.focusLocator = focusLocator(el || null);
		}

		function pendingFocusTarget(p) {
			if (p.trigger && p.trigger.isConnected && !p.trigger.disabled) return p.trigger;
			if (p.locator) {
				const node = rootEl.querySelector(p.locator) || document.querySelector(p.locator);
				if (node && !node.disabled) return node;
			}
			if (typeof p.fallback === 'function') {
				const node = p.fallback();
				if (node && node.isConnected && !node.disabled) return node;
			}
			if (p.fallback && p.fallback.isConnected && !p.fallback.disabled) return p.fallback;
			if (rootEl && rootEl.isConnected) {
				const fallbackNode = rootEl.querySelector('#etm-refresh');
				if (fallbackNode && !fallbackNode.disabled) return fallbackNode;
			}
			return null;
		}

		function applyPendingFocus(force) {
			const p = state.pendingFocus;
			if (!p) return false;
			const active = document.activeElement;
			if (!force && active && active !== document.body && active !== p.lastTarget) {
				state.pendingFocus = null;
				return false;
			}
			const target = pendingFocusTarget(p);
			if (target) {
				if (active !== target) target.focus();
				p.lastTarget = target;
				return true;
			}
			if (Date.now() - p.at > 1500) state.pendingFocus = null;
			return false;
		}

		function restoreFocus() {
			const trigger = state.focusTrigger;
			const fallback = state.focusFallback;
			const locator = state.focusLocator;
			state.focusTrigger = null;
			state.focusFallback = null;
			state.focusLocator = null;
			state.pendingFocus = { trigger: trigger, fallback: fallback, locator: locator, at: Date.now(), lastTarget: null };
			requestAnimationFrame(() => { applyPendingFocus(true); });
			window.setTimeout(() => { if (state.pendingFocus) applyPendingFocus(false); }, 80);
		}

		function focusablesIn(container) {
			if (!container) return [];
			const sel = 'a[href], button:not([disabled]), input:not([disabled]):not([type="hidden"]), select:not([disabled]), textarea:not([disabled]), [tabindex]:not([tabindex="-1"])';
			return Array.from(container.querySelectorAll(sel)).filter(el => el.offsetParent !== null || el === document.activeElement);
		}

		let modalKeydownRegistered = false;

		function ensureModalKeyHandler() {
			if (modalKeydownRegistered) return;
			modalKeydownRegistered = true;
			document.addEventListener('keydown', modalKeydownHandler, true);
		}

		function activeTrapRoot() {
			if (state.editor && state.editor.fullscreen) return editorEl.querySelector('.etm-toml-fullscreen');
			if (state.modalOpen) return document.querySelector('#modal_overlay .modal, .modal');
			return null;
		}

		function modalKeydownHandler(ev) {
			if (ev.key === 'Escape') {
				if (state.editor && state.editor.fullscreen) {
					ev.preventDefault(); ev.stopPropagation();
					toggleTomlFullscreen(state.editor, false, document.activeElement);
					return;
				}
				if (state.modalOpen) {
					ev.preventDefault(); ev.stopPropagation();
					cancelActiveModal();
					return;
				}
				if (state.openMenuId) { closeFloatingMenu(true); return; }
				return;
			}
			if (ev.key !== 'Tab') return;
			// TOML textarea unmodified Tab inserts spaces (handled on textarea); do not cycle here.
			if (!ev.shiftKey && document.activeElement && document.activeElement.id === 'etm-toml-source' && document.activeElement.selectionStart === document.activeElement.selectionEnd) return;
			// Otherwise: trap cycling. Outside focus is pulled back into dialog.
			const root = activeTrapRoot();
			if (!root) return;
			if (ev.defaultPrevented) return;
			const items = focusablesIn(root);
			if (!items.length) return;
			const first = items[0], last = items[items.length - 1];
			const active = document.activeElement;
			const outside = !root.contains(active) || active === root;
			if (outside) {
				ev.preventDefault();
				(ev.shiftKey ? last : first).focus();
				return;
			}
			if (ev.shiftKey && active === first) { ev.preventDefault(); last.focus(); }
			else if (!ev.shiftKey && active === last) { ev.preventDefault(); first.focus(); }
		}

		function cancelActiveModal() {
			const cb = state.modalCancel;
			state.modalCancel = null;
			state.modalKind = null;
			if (cb) { cb(); return; }
			closeModal(true);
		}

		function openModal(title, children, sizeClass, triggerEl, opts) {
			opts = opts || {};
			saveFocus(triggerEl || document.activeElement, opts.fallbackFocus || null);
			state.modalTrigger = triggerEl || document.activeElement;
			state.modalCancel = (opts && opts.onCancel) || null;
			state.modalKind = (opts && opts.kind) || null;
			state.modalOpen = true;
			closeFloatingMenu(false);
			ensureModalKeyHandler();
			const dlg = ui.showModal(title, children, sizeClass || 'etm-modal-md');
			dlg.setAttribute('role', 'dialog');
			dlg.setAttribute('aria-modal', 'true');
			if (!dlg.id) dlg.id = 'etm-modal-title';
			const heading = dlg.querySelector('h4, h3, h2');
			if (heading) { if (!heading.id) heading.id = 'etm-modal-title-heading'; dlg.setAttribute('aria-labelledby', heading.id); }
			if (!dlg.hasAttribute('tabindex')) dlg.setAttribute('tabindex', '-1');
			requestAnimationFrame(() => {
				const target = dlg.querySelector('input:not([disabled]), select:not([disabled]), textarea:not([disabled]), button:not([disabled])');
				if (target) target.focus(); else dlg.focus();
			});
			updatePolling();
			return dlg;
		}

		function clearModalDom() {
			// LuCI hideModal() only hides the overlay; children (incl. secret inputs) persist.
			// CRITICAL: ui.showModal() reuses modalDiv.firstElementChild (.modal); never remove it.
			try {
				const dlg = document.querySelector('#modal_overlay .modal, .modal');
				if (dlg) dlg.replaceChildren();
			} catch (e) {}
		}

		function closeModal(restore) {
			state.modalOpen = false;
			state.modalCancel = null;
			state.modalKind = null;
			clearModalDom();
			try { ui.hideModal(); } catch (e) {}
			if (restore !== false) restoreFocus();
			updatePolling();
		}

		function closeActiveModalWithCancel() {
			const cb = state.modalCancel;
			state.modalCancel = null;
			state.modalKind = null;
			if (cb) { cb(); return; }
			closeModal(true);
		}

		function clearNotifications() {
			document.querySelectorAll('.alert-message').forEach(node => {
				if (!node.closest('#etm-root')) node.remove();
			});
			state.errorNotice = null;
			state.transientNotice = null;
		}

		const overviewEl = E('div', { class: 'etm-overview-wrap' });
		const editorEl = E('div', { class: 'etm-editor-wrap', hidden: true });

		function formatPeerSummary(summary) {
			if (!summary || typeof summary !== 'object') return { text: '', title: null };
			const total = Number(summary.peer_count);
			if (!Number.isFinite(total) || total < 0) return { text: '', title: null };
			const p2p = Number(summary.p2p_count) || 0;
			const relay = Number(summary.relay_count) || 0;
			let text;
			if (total === 0) {
				text = _('0 peers');
			}
			else if (p2p > 0 && relay > 0) {
				text = p2p + '/' + total + ' ' + _('P2P') + ' · ' + relay + ' ' + _('Relay');
			}
			else if (p2p > 0) {
				text = p2p + '/' + total + ' ' + _('P2P');
			}
			else if (relay > 0) {
				text = relay + ' ' + _('Relay');
			}
			else {
				text = total + ' ' + _('peers');
			}
			if (total > 0 && summary.best_lat_ms != null && Number.isFinite(Number(summary.best_lat_ms))) {
				text += ' · ' + Number(summary.best_lat_ms).toFixed(1) + ' ms';
			}
			let title = null;
			if (summary.max_loss_rate != null && Number.isFinite(Number(summary.max_loss_rate))) {
				title = _('Max packet loss: %s%').replace('%s', Number(summary.max_loss_rate).toFixed(1));
			}
			return { text: text, title: title };
		}

		function statusBadge(row) {
			const proj = projectOverviewRow(row);
			let text, cls, sub;
			if (!proj.enabled) {
				text = _('Stopped'); cls = 'etm-badge-stopped'; sub = _('Disabled by setting');
			}
			else if (proj.running && proj.local_ready) {
				text = _('Running · Local ready'); cls = 'etm-badge-ready'; sub = _('Local process and TUN ready only');
			}
			else if (!proj.running) {
				text = _('Enabled · Not running'); cls = 'etm-badge-warn'; sub = proj.readiness_code ? readinessText(proj.readiness_code) : _('Enabled · Not running');
			}
			else {
				text = _('Enabled · Not ready'); cls = 'etm-badge-warn'; sub = proj.readiness_code ? readinessText(proj.readiness_code) : _('Enabled · Not ready');
			}
			if (isUnavailableRow(row)) {
				text = _('Unavailable'); cls = 'etm-badge-error'; sub = _('Unavailable');
			}
			const children = [
				E('span', { class: 'etm-badge ' + cls }, [iconNode(cls === 'etm-badge-ready' ? 'check' : cls === 'etm-badge-error' ? 'error' : cls === 'etm-badge-stopped' ? 'stop' : 'warn'), E('span', {}, text)]),
				E('span', { class: 'etm-muted' }, sub)
			];
			if (!isUnavailableRow(row) && proj.enabled && proj.running && proj.local_ready) {
				if (state.privacy) {
					children.push(E('span', { class: 'etm-peer-summary etm-muted' }, _('Hidden')));
				}
				else {
					const ps = formatPeerSummary(state.peerSummaries[row.id]);
					children.push(E('span', {
						class: 'etm-peer-summary etm-mono etm-muted',
						'data-peer-summary': row.id,
						title: ps.title || undefined,
						hidden: ps.text ? undefined : true
					}, ps.text));
				}
			}
			return E('div', { class: 'etm-status-cell' }, children);
		}

		function formatByteCount(value) {
			if (value == null || value === '') return null;
			let num;
			try {
				if (typeof value === 'bigint') num = value;
				else if (/^\d+$/.test('' + value)) num = BigInt('' + value);
				else {
					const parsed = Number(value);
					if (!Number.isFinite(parsed) || parsed < 0) return null;
					num = BigInt(Math.floor(parsed));
				}
			} catch (e) {
				return null;
			}
			const units = ['B', 'KiB', 'MiB', 'GiB', 'TiB', 'PiB'];
			let unitIdx = 0;
			let scaled = num;
			const base = BigInt(1024);
			while (scaled >= base && unitIdx < units.length - 1) {
				unitIdx++;
				scaled = num / (base ** BigInt(unitIdx));
			}
			if (unitIdx === 0) return { text: num.toString() + ' B', raw: num.toString() };
			const divisor = base ** BigInt(unitIdx);
			const whole = num / divisor;
			const rem = num % divisor;
			const tenth = (rem * BigInt(10)) / divisor;
			const display = whole >= BigInt(100) ? whole.toString() : (whole.toString() + '.' + tenth.toString());
			return { text: display + ' ' + units[unitIdx], raw: num.toString() };
		}

		function formatTraffic(row) {
			if (state.privacy) return { text: _('Hidden'), title: null };
			const t = row.traffic || {};
			const rx = formatByteCount(t.rx_bytes != null ? t.rx_bytes : 0);
			const tx = formatByteCount(t.tx_bytes != null ? t.tx_bytes : 0);
			if (!rx && !tx) return { text: _('Unavailable'), title: null };
			const rxText = rx ? rx.text : _('Unavailable');
			const txText = tx ? tx.text : _('Unavailable');
			const rawParts = [];
			if (rx) rawParts.push(_('RX') + ': ' + rx.raw + ' B');
			if (tx) rawParts.push(_('TX') + ': ' + tx.raw + ' B');
			return { text: rxText + ' / ' + txText, title: rawParts.length ? rawParts.join(' · ') : null };
		}

		function renderBoundaryNote() {
			const detailChildren = [
				E('p', { class: 'etm-boundary-text' }, _('EasyTier Manager only creates and maintains each enabled network\'s persistent TUN device and Core process. It never modifies OpenWrt network interfaces, firewall zones, routing policy, or Passwall configuration.')),
				E('p', { class: 'etm-boundary-text' }, _('To bind a TUN device to an unmanaged interface, assign a firewall zone, or configure policy routing, update those settings manually in LuCI.'))
			];
			const linkNodes = [];
			if (state.navLinks.network) linkNodes.push(E('a', { class: 'etm-boundary-link', href: L.url('admin/network/network') }, _('Open Network → Interfaces')));
			if (state.navLinks.firewall) linkNodes.push(E('a', { class: 'etm-boundary-link', href: L.url('admin/network/firewall') }, _('Open Network → Firewall')));
			if (linkNodes.length) detailChildren.push(E('div', { class: 'etm-boundary-links' }, linkNodes));

			const boundary = E('details', { class: 'etm-boundary', open: state.boundaryOpen ? true : undefined }, [
				E('summary', { class: 'etm-boundary-summary' }, [
					E('span', { class: 'etm-disclosure-caret', 'aria-hidden': 'true' }),
					E('span', {}, _('Network interface & firewall notes'))
				]),
				E('div', { class: 'etm-boundary-body' }, detailChildren)
			]);
			boundary.addEventListener('toggle', () => {
				state.boundaryOpen = !!boundary.open;
				scheduleBoundaryLayout();
			});
			return E('div', { class: 'etm-boundary-wrap' }, boundary);
		}

		let boundaryRaf = 0;
		function updateBoundaryLayout() {
			if (!overviewEl || overviewEl.hidden || !overviewEl.isConnected || state.editor) {
				if (overviewEl) overviewEl.style.minHeight = '';
				return;
			}
			// Reset first so we measure true document flow without feedback loops.
			overviewEl.style.minHeight = '';
			const rect = overviewEl.getBoundingClientRect();
			const docTop = rect.top + window.scrollY;
			const footer = document.querySelector('footer');
			let footerHeight = 0;
			if (footer && !overviewEl.contains(footer)) {
				const fStyle = window.getComputedStyle(footer);
				if (fStyle.display !== 'none' && fStyle.visibility !== 'hidden') {
					const fRect = footer.getBoundingClientRect();
					// Do not add resolved margin-top: auto (used by bootstrap to pin footer),
					// or ancestor padding that already separates #view from footer.
					if (fRect.height > 0)
						footerHeight = fRect.height + (parseFloat(fStyle.marginBottom) || 0);
				}
			}
			let ancestorBottomSpace = 0;
			let cur = overviewEl.parentElement;
			while (cur && cur !== document.documentElement) {
				const st = window.getComputedStyle(cur);
				ancestorBottomSpace += (parseFloat(st.paddingBottom) || 0) + (parseFloat(st.marginBottom) || 0) + (parseFloat(st.borderBottomWidth) || 0);
				cur = cur.parentElement;
			}
			// Also reserve exact gap if design theme keeps footer inside container with extra padding.
			const available = Math.floor(window.innerHeight - docTop - footerHeight - ancestorBottomSpace);
			if (available > 0) overviewEl.style.minHeight = available + 'px';
		}

		function scheduleBoundaryLayout() {
			if (boundaryRaf) cancelAnimationFrame(boundaryRaf);
			boundaryRaf = requestAnimationFrame(() => {
				boundaryRaf = 0;
				updateBoundaryLayout();
			});
		}

		function closeFloatingMenu(restoreBtnFocus) {
			const menuState = state.openMenuState;
			state.openMenuId = null;
			state.openMenuState = null;
			if (!menuState) return;
			try {
				if (menuState.menuEl && typeof menuState.menuEl.hidePopover === 'function' && menuState.menuEl.matches(':popover-open'))
					menuState.menuEl.hidePopover();
			} catch (e) {}
			if (menuState.menuEl && menuState.menuEl.parentNode) menuState.menuEl.remove();
			const liveBtn = rootEl.querySelector('[data-menu="' + cssEscape(menuState.ref) + '"]');
			if (liveBtn) liveBtn.setAttribute('aria-expanded', 'false');
			if (restoreBtnFocus) {
				const target = (liveBtn && !liveBtn.disabled) ? liveBtn :
					(menuState.triggerEl && menuState.triggerEl.isConnected && !menuState.triggerEl.disabled ? menuState.triggerEl : null);
				if (target) target.focus();
			}
		}

		function positionFloatingMenu(triggerBtn, menuEl) {
			if (!triggerBtn || !menuEl || !triggerBtn.isConnected) return;
			const rect = triggerBtn.getBoundingClientRect();
			const vw = document.documentElement.clientWidth || window.innerWidth;
			const vh = document.documentElement.clientHeight || window.innerHeight;
			const margin = 8;
			const gap = 4;
			menuEl.style.visibility = 'hidden';
			menuEl.style.left = '0px';
			menuEl.style.top = '0px';
			menuEl.style.maxHeight = Math.max(96, vh - margin * 2) + 'px';
			const mRect = menuEl.getBoundingClientRect();
			const width = mRect.width || 200;
			const height = mRect.height || 88;
			let left = rect.right - width;
			if (left < margin) left = rect.left;
			if (left + width > vw - margin) left = vw - width - margin;
			if (left < margin) left = margin;
			const spaceBelow = vh - rect.bottom - gap - margin;
			const spaceAbove = rect.top - gap - margin;
			let top;
			if (height <= spaceBelow || spaceBelow >= spaceAbove)
				top = Math.min(rect.bottom + gap, vh - height - margin);
			else
				top = Math.max(margin, rect.top - gap - height);
			menuEl.style.left = Math.round(left) + 'px';
			menuEl.style.top = Math.round(top) + 'px';
			menuEl.style.visibility = '';
		}

		function generateRandomSecretHex() {
			const bytes = crypto.getRandomValues(new Uint8Array(32));
			return Array.from(bytes).map(b => b.toString(16).padStart(2, '0')).join('');
		}

		function extractListenerPorts(listeners) {
			if (!Array.isArray(listeners)) return [];
			const ports = [];
			listeners.forEach(item => {
				const v = ('' + item).trim();
				let p = null;
				if (/^\d+$/.test(v)) p = Number(v);
				else if (/^wg:\d+$/.test(v)) p = Number(v.slice(3));
				else {
					const m = v.match(/^[a-zA-Z][a-zA-Z0-9+.-]*:\/\/(.+)$/);
					if (m) {
						const auth = m[1].split(/[/?#]/)[0];
						if (auth[0] === '[') {
							const close = auth.indexOf(']');
							if (close >= 0 && auth[close + 1] === ':') p = Number(auth.slice(close + 2));
						} else {
							const colon = auth.lastIndexOf(':');
							if (colon >= 0) p = Number(auth.slice(colon + 1));
						}
					}
				}
				if (Number.isInteger(p) && p >= 1 && p <= 65535 && !ports.includes(p)) ports.push(p);
			});
			return ports;
		}

		function openFloatingMenu(row, ref, triggerBtn, focusFirst) {
			const prevId = state.openMenuId;
			closeFloatingMenu(false);
			if (prevId === row.id) {
				if (triggerBtn && !triggerBtn.disabled) triggerBtn.focus();
				return;
			}
			if (state.privacy || state.readonly || state.staleIds[row.id] === true || isUnavailableRow(row)) return;
			const capturedId = row.id;
			const capturedGen = row.generation;
			const capturedRev = row.revision;
			const menuId = 'etm-menu-' + ref;
			const resolveFreshRow = () => {
				const live = slugRow(capturedId);
				if (!live || live.generation !== capturedGen || live.revision !== capturedRev ||
					state.privacy || state.readonly || state.staleIds[capturedId] === true) {
					closeFloatingMenu(false);
					notify(_('Error'), _('The network list is out of date. Refresh network status before trying again.'), 'error');
					return null;
				}
				return live;
			};
			const stale = state.staleIds[row.id] === true;
			const restartItem = E('button', {
				type: 'button',
				class: 'etm-dropdown-item',
				role: 'menuitem',
				disabled: !row.enabled || stale || state.privacy || undefined,
				click: () => {
					const fresh = resolveFreshRow();
					if (!fresh) return;
					closeFloatingMenu(false);
					const anchor = rootEl.querySelector('[data-menu="' + cssEscape(ref) + '"]') || triggerBtn;
					confirmRestart(fresh, anchor);
				}
			}, _('Restart'));
			const restoreItem = E('button', {
				type: 'button',
				class: 'etm-dropdown-item',
				role: 'menuitem',
				disabled: !row.has_last_good || stale || undefined,
				click: () => {
					const fresh = resolveFreshRow();
					if (!fresh) return;
					closeFloatingMenu(false);
					const anchor = rootEl.querySelector('[data-menu="' + cssEscape(ref) + '"]') || triggerBtn;
					confirmRestore(fresh, anchor);
				}
			}, _('Restore last good'));
			const deleteItem = E('button', {
				type: 'button',
				class: 'etm-dropdown-item etm-dropdown-item-danger',
				role: 'menuitem',
				click: () => {
					const fresh = resolveFreshRow();
					if (!fresh) return;
					closeFloatingMenu(false);
					const anchor = rootEl.querySelector('[data-menu="' + cssEscape(ref) + '"]') || triggerBtn;
					confirmDelete(fresh, anchor);
				}
			}, _('Delete'));
			const menuEl = E('div', {
				id: menuId,
				class: 'etm-dropdown-menu etm-floating-menu',
				role: 'menu',
				'aria-label': _('More actions'),
				'data-etm-menu-for': ref
			}, [restartItem, restoreItem, deleteItem]);
			menuEl.addEventListener('keydown', ev => {
				const items = Array.from(menuEl.querySelectorAll('button[role="menuitem"]:not([disabled])'));
				if (!items.length) return;
				const idx = items.indexOf(document.activeElement);
				if (ev.key === 'ArrowDown') {
					ev.preventDefault();
					items[(idx + 1) % items.length].focus();
				}
				else if (ev.key === 'ArrowUp') {
					ev.preventDefault();
					items[(idx - 1 + items.length) % items.length].focus();
				}
				else if (ev.key === 'Home') {
					ev.preventDefault();
					items[0].focus();
				}
				else if (ev.key === 'End') {
					ev.preventDefault();
					items[items.length - 1].focus();
				}
				else if (ev.key === 'Escape') {
					ev.preventDefault();
					ev.stopPropagation();
					closeFloatingMenu(true);
				}
				else if (ev.key === 'Tab') {
					closeFloatingMenu(false);
				}
			});
			const supportsPopover = typeof menuEl.showPopover === 'function';
			if (supportsPopover) {
				menuEl.setAttribute('popover', 'manual');
			}
			document.body.appendChild(menuEl);
			if (supportsPopover) {
				try { menuEl.showPopover(); } catch (e) {}
			}
			positionFloatingMenu(triggerBtn, menuEl);
			triggerBtn.setAttribute('aria-expanded', 'true');
			triggerBtn.setAttribute('aria-controls', menuId);
			state.openMenuId = capturedId;
			state.openMenuState = {
				id: capturedId,
				ref: ref,
				generation: capturedGen,
				revision: capturedRev,
				menuEl: menuEl,
				triggerEl: triggerBtn
			};
			if (focusFirst !== false) {
				const first = menuEl.querySelector('button[role="menuitem"]:not([disabled])');
				if (first) first.focus();
			}
		}

		function syncOpenMenuAfterRender() {
			const ms = state.openMenuState;
			if (!ms) return;
			const liveRow = slugRow(ms.id);
			const liveBtn = rootEl.querySelector('[data-menu="' + cssEscape(ms.ref) + '"]');
			if (!liveRow || !liveBtn || liveBtn.disabled || state.privacy || state.readonly ||
				state.editor || state.modalOpen || state.staleIds[ms.id] === true ||
				liveRow.generation !== ms.generation || liveRow.revision !== ms.revision) {
				closeFloatingMenu(false);
				return;
			}
			ms.triggerEl = liveBtn;
			liveBtn.setAttribute('aria-expanded', 'true');
			liveBtn.setAttribute('aria-controls', ms.menuEl.id);
			positionFloatingMenu(liveBtn, ms.menuEl);
		}

		function renderOverview() {
			overviewEl.replaceChildren();
			if (state.editor) {
				closeFloatingMenu(false);
				overviewEl.hidden = true;
				overviewEl.style.minHeight = '';
				editorEl.hidden = false;
				return;
			}
			overviewEl.hidden = false;
			editorEl.hidden = true;
			const writeAllowed = !state.readonly;
			const titleNodes = [ E('h2', { class: 'etm-page-title' }, _('EasyTier multi-network manager')) ];
			if (state.coreVersion) titleNodes.push(E('span', { class: 'etm-version-pill' }, state.coreVersion));
			const toolbarNodes = [];
			if (writeAllowed) toolbarNodes.push(E('button', { class: 'btn cbi-button cbi-button-add important', id: 'etm-new-join', disabled: state.privacy || undefined, 'aria-disabled': state.privacy ? 'true' : undefined, click: ev => { if (state.privacy) return; openCreateModal('join', ev.currentTarget); } }, _('New / Join network')));
			toolbarNodes.push(
				E('button', { class: 'btn cbi-button', id: 'etm-refresh', click: () => refreshList(false) }, _('Refresh')),
				E('button', { class: 'btn cbi-button', id: 'etm-stun-btn', click: ev => openStunModal(ev.currentTarget) }, _('Global STUN probe')),
				E('button', { class: 'btn cbi-button', id: 'etm-copy-status', click: onCopyStatus }, _('Copy status')),
				E('button', { class: 'btn cbi-button', id: 'etm-privacy-toggle', 'aria-pressed': state.privacy ? 'true' : 'false', click: ev => setPrivacy(!state.privacy, ev.currentTarget) },
					state.privacy ? _('Privacy mode: On') : _('Privacy mode: Off'))
			);
			const header = E('div', { class: 'etm-page-header' }, [
				E('div', { class: 'etm-title-group' }, titleNodes),
				E('div', { class: 'etm-toolbar' }, toolbarNodes)
			]);
			overviewEl.appendChild(header);
			if (state.readonly)
				overviewEl.appendChild(E('div', { class: 'etm-banner etm-banner-readonly', role: 'status' }, _('Read-only access: changes and secret access are disabled.')));
			if (state.privacy)
				overviewEl.appendChild(E('div', { class: 'etm-banner etm-banner-privacy', role: 'status' }, _('Privacy mode is on: names, IDs, addresses, devices, ports, traffic and diagnostics are hidden, and edits are disabled.')));

			if (state.listError) {
				overviewEl.appendChild(E('div', { class: 'etm-banner etm-banner-error', role: 'alert' }, [
					E('div', { class: 'etm-banner-body' }, [
						E('strong', {}, state.listLoaded ? _('Could not refresh network status. Previous data is still displayed.') : _('Could not load network status.')),
						E('p', {}, state.listError.message)
					]),
					E('button', { class: 'btn cbi-button', click: () => refreshList(false) }, _('Retry'))
				]));
			}
			if (!state.listLoaded && state.listLoading) {
				overviewEl.appendChild(E('div', { class: 'etm-empty-card' }, E('p', {}, _('Loading network status...'))));
			}
			else if (!state.listLoaded && state.listError) {
				/* Initial error banner above already explains the failure. */
			}
			else if (!state.networks.length) {
				const emptyChildren = [
					E('strong', { class: 'etm-empty-title' }, _('No EasyTier networks configured')),
					E('p', {}, _('Each network runs in its own isolated EasyTier Core process. New networks are saved disabled, with all ACL chains set to deny by default. Review ACL and firewall rules before enabling.'))
				];
				if (writeAllowed) emptyChildren.push(E('div', { class: 'etm-footer-actions' }, [
					E('button', { class: 'btn cbi-button cbi-button-add important', id: 'etm-empty-join', disabled: state.privacy || undefined, 'aria-disabled': state.privacy ? 'true' : undefined, 'aria-label': state.privacy ? _('Join hidden network') : undefined, click: ev => { if (state.privacy) return; openCreateModal('join', ev.currentTarget); } }, _('Join existing network')),
					E('button', { class: 'btn cbi-button', id: 'etm-empty-create', disabled: state.privacy || undefined, 'aria-disabled': state.privacy ? 'true' : undefined, 'aria-label': state.privacy ? _('Create new hidden network') : undefined, click: ev => { if (state.privacy) return; openCreateModal('create', ev.currentTarget); } }, _('Create new identity'))
				]));
				overviewEl.appendChild(E('div', { class: 'etm-empty-card' }, emptyChildren));
			}
			else {
				const thead = E('thead', {}, E('tr', {}, [
					E('th', { scope: 'col', class: 'etm-col-network' }, _('Network')),
					E('th', { scope: 'col' }, _('Status')),
					E('th', { scope: 'col' }, _('TUN / IPv4')),
					E('th', { scope: 'col' }, _('Traffic (RX / TX)')),
					E('th', { scope: 'col', class: 'etm-col-actions' }, _('Actions'))
				]));
				const tbody = E('tbody');
				state.networks.forEach((row, idx) => {
					const proj = projectOverviewRow(row);
					const ref = state.privacy ? ('p' + idx) : row.id;
					const netContent = proj.hidden ? [
						E('div', { class: 'etm-net-name' }, _('Hidden')),
						E('div', { class: 'etm-net-meta' }, _('Hidden'))
					] : [
						E('div', { class: 'etm-net-name' }, proj.label || proj.id),
						E('div', { class: 'etm-net-meta' }, proj.id + ' · r' + (proj.revision != null ? proj.revision : '?') + ' · ' + _('RPC %s').replace('%s', proj.rpc_port != null ? '' + proj.rpc_port : '?'))
					];
					const netCell = E('td', { 'data-title': _('Network'), class: 'etm-col-network' }, E('div', { class: 'etm-net-cell' }, netContent));
					const tunCell = proj.hidden ? E('td', { 'data-title': _('TUN / IPv4') }, _('Hidden')) :
						E('td', { 'data-title': _('TUN / IPv4') }, E('div', { class: 'etm-tun-cell' }, [
							E('div', { class: 'etm-mono' }, proj.dev_name || _('Unavailable')),
							E('div', { class: 'etm-mono etm-muted' }, proj.ipv4 || _('Unavailable'))
						]));
					const trafficInfo = formatTraffic(row);
					const trafficCell = E('td', { 'data-title': _('Traffic (RX / TX)') },
						E('span', { class: 'etm-mono etm-traffic-val', title: trafficInfo.title || undefined }, trafficInfo.text));
					const actionsCell = E('td', { 'data-title': _('Actions'), class: 'etm-col-actions' });
					const btns = E('div', { class: 'etm-row-actions', 'data-row-ref': ref });
					const unavailable = isUnavailableRow(row);
					const stale = state.staleIds[row.id] === true;
					const writeDisabled = state.privacy || unavailable || stale;
					if (writeAllowed && !unavailable) {
						btns.appendChild(E('button', { class: 'btn cbi-button', 'data-edit': ref, disabled: writeDisabled || undefined, 'aria-disabled': writeDisabled ? 'true' : undefined, 'aria-label': state.privacy ? _('Edit hidden network') : undefined, click: ev => { if (writeGuard()) openEditor(row.id, ev.currentTarget); } }, _('Edit')));
						if (row.enabled)
							btns.appendChild(E('button', { class: 'btn cbi-button', 'data-disable': ref, disabled: writeDisabled || undefined, 'aria-disabled': writeDisabled ? 'true' : undefined, 'aria-label': state.privacy ? _('Disable hidden network') : undefined, click: ev => { if (writeGuard()) confirmDisable(row, ev.currentTarget); } }, _('Disable')));
						else
							btns.appendChild(E('button', { class: 'btn cbi-button', 'data-enable': ref, disabled: writeDisabled || undefined, 'aria-disabled': writeDisabled ? 'true' : undefined, 'aria-label': state.privacy ? _('Enable hidden network') : undefined, click: ev => { if (writeGuard()) onSetEnabled(row, true, ev.currentTarget); } }, _('Enable')));
					}
					btns.appendChild(E('button', { class: 'btn cbi-button', 'data-diag': ref, click: ev => openDiagnostics(row.id, ev.currentTarget) }, _('Diagnose')));
					if (writeAllowed && !unavailable) {
						const menuWrap = E('span', { class: 'etm-menu-wrap' });
						const moreBtn = E('button', {
							type: 'button',
							class: 'btn cbi-button etm-more-btn',
							'data-menu': ref,
							'aria-haspopup': 'menu',
							'aria-expanded': state.openMenuId === row.id ? 'true' : 'false',
							disabled: state.privacy || stale || undefined,
							'aria-disabled': (state.privacy || stale) ? 'true' : undefined,
							'aria-label': state.privacy ? _('More actions for hidden network') : _('More actions for %s').replace('%s', row.label || row.id),
							click: ev => { if (!state.privacy && !stale && writeGuard()) openFloatingMenu(row, ref, ev.currentTarget, true); }
						}, [
							E('span', {}, _('More')),
							E('span', { class: 'etm-caret', 'aria-hidden': 'true' })
						]);
						moreBtn.addEventListener('keydown', ev => {
							if (ev.key === 'ArrowDown' && !state.privacy && !stale && writeGuard()) {
								ev.preventDefault();
								if (state.openMenuId !== row.id) openFloatingMenu(row, ref, ev.currentTarget, true);
								else if (state.openMenuState && state.openMenuState.menuEl) {
									const first = state.openMenuState.menuEl.querySelector('button[role="menuitem"]:not([disabled])');
									if (first) first.focus();
								}
							}
						});
						menuWrap.appendChild(moreBtn);
						btns.appendChild(menuWrap);
					}
					actionsCell.appendChild(btns);
					const tr = E('tr', {}, [
						netCell,
						E('td', { 'data-title': _('Status') }, statusBadge(row)),
						tunCell,
						trafficCell,
						actionsCell
					]);
					tbody.appendChild(tr);
				});
				const table = E('table', { class: 'table etm-overview-table etm-responsive-table', id: 'etm-overview-table' }, [thead, tbody]);
				overviewEl.appendChild(E('div', { class: 'etm-table-wrap' }, table));
			}
			overviewEl.appendChild(renderBoundaryNote());
			syncOpenMenuAfterRender();
			scheduleBoundaryLayout();
			if (state.pendingFocus && document.activeElement === document.body) applyPendingFocus(false);
		}

		const onDocumentClick = ev => {
			if (!state.openMenuState) return;
			const target = ev.target;
			if (target && (target.closest('.etm-floating-menu') || target.closest('.etm-menu-wrap'))) return;
			closeFloatingMenu(false);
		};
		const onScroll = () => {
			if (state.openMenuState && state.openMenuState.triggerEl && state.openMenuState.menuEl) {
				const rect = state.openMenuState.triggerEl.getBoundingClientRect();
				if (rect.width === 0 && rect.height === 0) closeFloatingMenu(false);
				else positionFloatingMenu(state.openMenuState.triggerEl, state.openMenuState.menuEl);
			}
		};
		const onViewportResize = () => {
			onScroll();
			scheduleBoundaryLayout();
		};
		document.addEventListener('click', onDocumentClick);
		window.addEventListener('resize', onViewportResize);
		window.addEventListener('scroll', onScroll, true);

		function bumpEpoch() { state.viewEpoch++; state.requestSeq++; }

		async function refreshList(quiet, opts) {
			if (state.editor || state.modalOpen || state.editorLoading) return false;
			const epoch = state.viewEpoch;
			const seq = ++state.listSeq;
			const manual = !quiet;
			state.listLoading = true;
			let result;
			try { result = await rpcApi.list(); }
			catch (e) {
				state.listLoading = false;
				if (seq !== state.listSeq || epoch !== state.viewEpoch) return false;
				if (state.listLoaded) markAllRowsStale();
				if (manual || !state.listLoaded) {
					state.listError = { message: errorText(e && e.rpcFailure ? e.rpcFailure : null) };
					renderOverview();
					notify(_('Error'), state.listLoaded ? _('Could not refresh network status. Previous data is still displayed.') : _('Could not load network status.'), 'error');
				}
				return false;
			}
			state.listLoading = false;
			if (seq !== state.listSeq || epoch !== state.viewEpoch || state.editor || state.modalOpen) return false;
			if (!result || result.ok === false) {
				if (state.listLoaded) markAllRowsStale();
				if (manual || !state.listLoaded) {
					state.listError = { message: errorText(result) };
					renderOverview();
				}
				return false;
			}
			applyListResult(result);
			renderOverview();
			if (!state.privacy && state.networks.some(n => n && n.enabled && n.running && n.local_ready)) {
				refreshPeerSummary(epoch);
			}
			if (!quiet && !(opts && opts.silent)) notifySuccess(_('Network status refreshed.'));
			return true;
		}

		function updatePeerSummaryDom() {
			if (state.privacy || state.editor || state.modalOpen) return;
			rootEl.querySelectorAll('[data-peer-summary]').forEach(el => {
				const id = el.getAttribute('data-peer-summary');
				const ps = formatPeerSummary(state.peerSummaries[id]);
				el.textContent = ps.text;
				if (ps.title) el.setAttribute('title', ps.title);
				else el.removeAttribute('title');
				el.hidden = !ps.text;
			});
		}

		async function refreshPeerSummary(epoch) {
			if (state.privacy || state.editor || state.modalOpen) return;
			const seq = ++state.peerSummarySeq;
			let result;
			try { result = await rpcApi.peerSummary(); }
			catch (e) { return; }
			if (seq !== state.peerSummarySeq || epoch !== state.viewEpoch || state.privacy || state.editor || state.modalOpen) return;
			if (!result || result.ok !== true || !result.summaries || typeof result.summaries !== 'object') return;
			state.peerSummaries = result.summaries;
			updatePeerSummaryDom();
		}

		function pollTick() {
			if (state.editor || state.modalOpen || state.editorLoading || document.hidden || state.busy) return;
			refreshList(true);
		}
		let pollRegistered = false;
		function updatePolling() {
			// Keep a single poll registration for the view lifetime; pollTick itself skips
			// while a modal or editor is active. Removing and re-adding restarts LuCI's
			// poll queue, which synchronously refreshes and replaces focus targets.
			if (!pollRegistered && !state.editor && !state.modalOpen) {
				poll.add(pollTick, 10);
				pollRegistered = true;
			}
		}

		async function onCopyStatus() {
			try {
				await copyText(JSON.stringify(projectStatus(), null, 2));
				notifySuccess(_('Privacy-safe status summary copied to clipboard.'));
			} catch (e) { reportCaught(e); }
			if (!state.editor) renderOverview();
		}

		function setPrivacy(next, triggerEl) {
			if (next === state.privacy) return;
			bumpEpoch();
			state.privacy = next;
			closeFloatingMenu(false);
			if (next) {
				if (state.editor) clearEditorSession();
				state.diag = null;
				state.stunResult = null;
				state.peerSummaries = {};
				state.peerSummarySeq++;
				if (state.modalOpen) closeActiveModalWithCancel();
				clearModalDom();
				clearNotifications();
				announceStatus('', false);
				renderOverview();
			}
			else {
				clearNotifications();
				announceStatus(_('Privacy mode is off.'), false);
				renderOverview();
				refreshList(true);
			}
			updatePolling();
			requestAnimationFrame(() => {
				const btn = rootEl.querySelector('#etm-privacy-toggle');
				if (btn) btn.focus();
			});
		}

		function slugRow(id) { return state.networks.find(n => n.id === id); }

		function markStaleRow(id) { if (id) state.staleIds[id] = true; }
		function markAllRowsStale() {
			state.networks.forEach(n => { if (n && n.id) state.staleIds[n.id] = true; });
		}
		function rowIsFresh(row) {
			if (!row || !row.id || state.staleIds[row.id] === true) return false;
			if (!row.generation || !(row.revision >= 1)) return false;
			const current = slugRow(row.id);
			return !!(current && current.generation === row.generation && current.revision === row.revision);
		}
		function requireFreshRow(row) {
			if (rowIsFresh(row)) return true;
			notify(_('Error'), _('The network list is out of date. Refresh network status before trying again.'), 'error');
			return false;
		}
		function applyListResult(result) {
			state.listLoaded = true;
			state.listError = null;
			clearStaleErrorNotice();
			state.networks = (result && result.instances) || [];
			state.staleIds = {};
			const first = state.networks.find(n => n.core_version);
			if (first) state.coreVersion = first.core_version;
		}

		async function onSetEnabled(row, enabled, triggerEl) {
			if (!writeGuard()) return;
			if (!requireFreshRow(row)) return;
			if (state.busy) return;
			state.busy = true;
			const epoch = state.viewEpoch;
			try {
				const result = assertResult(await rpcApi.setEnabled(row.id, enabled, row.generation, row.revision));
				if (epoch !== state.viewEpoch) return;
				notifySuccess(enabled ? _('Network enabled.') : _('Network disabled.'));
				await refreshList(true);
			} catch (e) {
				if (epoch === state.viewEpoch) {
					if (e && e.rpcFailure && (e.rpcFailure.code === 'revision_conflict' || e.rpcFailure.code === 'generation_mismatch')) {
						markStaleRow(row.id);
						reportCaught(e);
						await refreshList(true);
					} else reportCaught(e);
				}
			}
			finally { state.busy = false; }
		}

		function confirmModal(opts) {
			if (!opts.privacySafe && state.privacy) return;
			const body = E('div', { class: 'etm-confirm-body' }, [
				E('p', {}, opts.bodyText),
				E('div', { class: 'etm-footer-actions' }, [
					E('button', { class: 'btn cbi-button', id: 'etm-confirm-cancel', click: ev => { closeActiveModalWithCancel(); } }, _('Cancel')),
					E('button', { class: 'btn cbi-button ' + (opts.danger ? 'cbi-button-negative' : 'cbi-button-action important'), id: 'etm-confirm-ok', click: async ev => {
						if (writeGuard() === false && opts.requireWrite) { closeModal(true); return; }
						ev.currentTarget.disabled = true;
						closeModal(false);
						try { await opts.onConfirm(); }
						finally { restoreFocus(); }
					} }, opts.confirmLabel)
				])
			]);
			openModal(opts.title, body, 'etm-modal-md', opts.triggerEl, {
				kind: 'confirm',
				fallbackFocus: () => rootEl.querySelector('#etm-refresh'),
				onCancel: () => { closeModal(true); if (opts.onCancel) opts.onCancel(); }
			});
		}

		function confirmDisable(row, triggerEl) {
			if (!writeGuard()) return;
			if (!requireFreshRow(row)) return;
			const label = state.privacy ? _('Hidden') : (row.label || row.id);
			confirmModal({
				title: _('Disable network'),
				bodyText: _('Disabling "%s" stops this instance, clears its TUN IPv4 address, and brings the interface down. Saved configuration and the TUN device are kept. OpenWrt network interfaces, firewall zones, and Passwall are not modified.').replace('%s', label),
				confirmLabel: _('Disable network'),
				danger: true,
				requireWrite: true,
				triggerEl: triggerEl,
				onConfirm: async () => {
					const epoch = state.viewEpoch;
					if (state.busy) return;
					state.busy = true;
					try {
						assertResult(await rpcApi.setEnabled(row.id, false, row.generation, row.revision));
						if (epoch !== state.viewEpoch) return;
						notifySuccess(_('Network disabled.'));
						await refreshList(true);
					} catch (e) {
						if (epoch === state.viewEpoch) {
							if (e && e.rpcFailure && (e.rpcFailure.code === 'revision_conflict' || e.rpcFailure.code === 'generation_mismatch')) {
								markStaleRow(row.id);
								reportCaught(e);
								await refreshList(true);
							} else reportCaught(e);
						}
					}
					finally { state.busy = false; }
				}
			});
		}

		function confirmRestart(row, triggerEl) {
			if (!writeGuard()) return;
			if (!requireFreshRow(row)) return;
			const label = state.privacy ? _('Hidden') : (row.label || row.id);
			const fallback = () => rootEl.querySelector('[data-menu="' + cssEscape(row.id) + '"]');
			confirmModal({
				title: _('Restart network'),
				bodyText: _('Restarting "%s" stops and restarts only this EasyTier Core process without modifying the saved configuration or incrementing the revision. OpenWrt network interfaces, firewall zones, and Passwall are not modified.').replace('%s', label),
				confirmLabel: _('Restart'),
				requireWrite: true,
				triggerEl: triggerEl,
				onConfirm: async () => {
					const epoch = state.viewEpoch;
					if (state.busy) return;
					state.busy = true;
					try {
						assertResult(await rpcApi.restart(row.id, row.generation, row.revision));
						if (epoch !== state.viewEpoch) return;
						notifySuccess(_('Network restarted.'));
						await refreshList(true);
					} catch (e) {
						if (epoch === state.viewEpoch) {
							if (e && e.rpcFailure && (e.rpcFailure.code === 'revision_conflict' || e.rpcFailure.code === 'generation_mismatch')) {
								markStaleRow(row.id);
								reportCaught(e);
								await refreshList(true);
							} else reportCaught(e);
						}
					}
					finally { state.busy = false; }
				},
				onCancel: () => requestAnimationFrame(() => { const b = fallback(); if (b) b.focus(); })
			});
		}

		function confirmRestore(row, triggerEl) {
			if (!writeGuard()) return;
			if (!requireFreshRow(row)) return;
			const label = state.privacy ? _('Hidden') : (row.label || row.id);
			const fallback = () => rootEl.querySelector('[data-menu="' + cssEscape(row.id) + '"]');
			const previewHost = E('div', { class: 'etm-restore-preview' }, [
				E('p', { class: 'etm-muted' }, _('Loading configuration comparison...'))
			]);
			const confirmBtn = E('button', {
				class: 'btn cbi-button cbi-button-action important',
				id: 'etm-confirm-ok',
				click: async ev => {
					if (writeGuard() === false) { closeModal(true); return; }
					ev.currentTarget.disabled = true;
					closeModal(false);
					const epoch = ++state.viewEpoch;
					state.diag = null;
					if (state.busy) { restoreFocus(); return; }
					state.busy = true;
					try {
						assertResult(await rpcApi.restore(row.id, row.generation, row.revision));
						if (epoch !== state.viewEpoch) return;
						notifySuccess(_('Previous configuration restored.'));
						await refreshList(true);
					} catch (e) {
						if (epoch === state.viewEpoch) {
							if (e && e.rpcFailure && (e.rpcFailure.code === 'revision_conflict' || e.rpcFailure.code === 'generation_mismatch')) {
								markStaleRow(row.id);
								reportCaught(e);
								await refreshList(true);
							} else reportCaught(e);
						}
					}
					finally { state.busy = false; restoreFocus(); }
				}
			}, _('Restore last good'));
			const body = E('div', { class: 'etm-confirm-body' }, [
				E('p', {}, _('Restoring "%s" swaps the current and previous saved configurations (restoring again swaps them back) and increments the revision. If this network is enabled, only this instance will restart. OpenWrt network interfaces, firewall zones, and Passwall are not modified.').replace('%s', label)),
				previewHost,
				E('div', { class: 'etm-footer-actions' }, [
					E('button', { class: 'btn cbi-button', id: 'etm-confirm-cancel', click: () => { closeActiveModalWithCancel(); } }, _('Cancel')),
					confirmBtn
				])
			]);
			const epochAtOpen = state.viewEpoch;
			openModal(_('Restore previous configuration'), body, 'etm-modal-lg', triggerEl, {
				kind: 'confirm',
				fallbackFocus: () => rootEl.querySelector('#etm-refresh'),
				onCancel: () => { closeModal(true); requestAnimationFrame(() => { const b = fallback(); if (b) b.focus(); }); }
			});
			(async () => {
				let preview = null;
				try {
					preview = assertResult(await rpcApi.previewRestore(row.id, row.generation, row.revision));
				} catch (e) {
					if (epochAtOpen !== state.viewEpoch || state.privacy || !state.modalOpen || !previewHost.isConnected) return;
					const code = e && e.rpcFailure ? e.rpcFailure.code : '';
					if (code === 'last_good_missing' || code === 'revision_conflict' || code === 'generation_mismatch') {
						confirmBtn.disabled = true;
					}
					previewHost.replaceChildren(E('div', { class: 'etm-banner etm-banner-error', role: 'alert' },
						(e && e.rpcFailure) ? errorText(e.rpcFailure) : _('Could not load the restore preview.')));
					return;
				}
				if (epochAtOpen !== state.viewEpoch || state.privacy || !state.modalOpen || !previewHost.isConnected) return;
				const active = preview.active || {};
				const lastGood = preview.last_good || {};
				const fmtPorts = list => (Array.isArray(list) && list.length) ? list.join(', ') : '—';
				const fmtBool = v => v ? _('Enabled') : _('Disabled');
				const fmtAcl = side => ((side.acl_chain_count != null ? side.acl_chain_count : 0) + ' / ' + (side.acl_rule_count != null ? side.acl_rule_count : 0));
				const rows = [
					[_('TUN device'), active.dev_name || '—', lastGood.dev_name || '—'],
					[_('TUN IPv4 address'), active.ipv4 || '—', lastGood.ipv4 || '—'],
					[_('Hostname'), active.hostname || '—', lastGood.hostname || '—'],
					[_('Listener ports'), fmtPorts(active.listener_ports), fmtPorts(lastGood.listener_ports)],
					[_('Peer count'), '' + (active.peer_count != null ? active.peer_count : 0), '' + (lastGood.peer_count != null ? lastGood.peer_count : 0)],
					[_('Secure mode'), fmtBool(active.secure_mode), fmtBool(lastGood.secure_mode)],
					[_('ACL chains / rules'), fmtAcl(active), fmtAcl(lastGood)]
				];
				const thead = E('thead', {}, E('tr', {}, [
					E('th', { scope: 'col' }, _('Setting')),
					E('th', { scope: 'col' }, _('Current (active)')),
					E('th', { scope: 'col' }, _('Last known good'))
				]));
				const tbody = E('tbody');
				rows.forEach(([k, aVal, bVal]) => {
					const changed = aVal !== bVal;
					tbody.appendChild(E('tr', { class: changed ? 'etm-diff-changed' : undefined }, [
						E('td', { 'data-title': _('Setting') }, k),
						E('td', { 'data-title': _('Current (active)'), class: 'etm-mono' }, aVal),
						E('td', { 'data-title': _('Last known good'), class: 'etm-mono' }, bVal)
					]));
				});
				tbody.appendChild(E('tr', { class: preview.secret_changed ? 'etm-diff-changed' : undefined }, [
					E('td', { 'data-title': _('Setting') }, _('Network secret')),
					E('td', { 'data-title': _('Current (active)'), colspan: '2' }, E('span', { class: 'etm-badge ' + (preview.secret_changed ? 'etm-badge-warn' : 'etm-badge-stopped') }, preview.secret_changed ? _('Changed') : _('Unchanged')))
				]));
				const activeUris = Array.isArray(active.peer_uris) ? active.peer_uris : [];
				const lastGoodUris = Array.isArray(lastGood.peer_uris) ? lastGood.peer_uris : [];
				const activeSet = new Set(activeUris);
				const lastGoodSet = new Set(lastGoodUris);
				const added = lastGoodUris.filter(u => !activeSet.has(u));
				const removed = activeUris.filter(u => !lastGoodSet.has(u));
				const nodes = [];
				if (preview.raw_changed === false) {
					nodes.push(E('p', { class: 'etm-muted' }, _('No differences detected between the active and last known good configurations.')));
				}
				nodes.push(E('div', { class: 'etm-diag-table-scroll' }, E('table', { class: 'table etm-diag-table etm-diag-table--diff etm-responsive-table' }, [thead, tbody])));
				if (added.length) {
					nodes.push(E('div', { class: 'etm-diff-peers' }, [
						E('div', { class: 'etm-diff-peers-title' }, _('Added peers (after restore)')),
						E('div', { class: 'etm-diff-peer-list' }, added.map(u => E('span', { class: 'etm-badge etm-badge-ready etm-mono' }, '+ ' + u)))
					]));
				}
				if (removed.length) {
					nodes.push(E('div', { class: 'etm-diff-peers' }, [
						E('div', { class: 'etm-diff-peers-title' }, _('Removed peers (after restore)')),
						E('div', { class: 'etm-diff-peer-list' }, removed.map(u => E('span', { class: 'etm-badge etm-badge-error etm-mono' }, '− ' + u)))
					]));
				}
				previewHost.replaceChildren(...nodes);
			})();
		}

		function confirmDelete(row, triggerEl) {
			if (!writeGuard()) return;
			if (!requireFreshRow(row)) return;
			const label = state.privacy ? _('Hidden') : (row.label || row.id);
			const idText = state.privacy ? _('Hidden') : row.id;
			const fallback = () => rootEl.querySelector('[data-menu="' + cssEscape(row.id) + '"]');
			confirmModal({
				title: _('Delete network permanently'),
				bodyText: _('This action cannot be undone. Deleting "%s" (%s) stops the instance and removes its TUN device and saved configuration. Existing sysupgrade backups may still contain old network secrets. OpenWrt network interfaces and firewall zones are not modified automatically.').replace('%s', label).replace('%s', idText),
				confirmLabel: _('Delete permanently'),
				danger: true,
				requireWrite: true,
				triggerEl: triggerEl,
				onConfirm: async () => {
					const epoch = ++state.viewEpoch;
					state.diag = null;
					if (state.editor && state.editor.id === row.id) clearEditorSession();
					if (state.busy) return;
					state.busy = true;
					try {
						assertResult(await rpcApi.remove(row.id, row.generation, row.revision));
						if (epoch !== state.viewEpoch) return;
						notifySuccess(_('Network permanently deleted. Separate sysupgrade backups may still retain old secrets.'));
						await refreshList(true);
					} catch (e) {
						if (epoch === state.viewEpoch) {
							if (e && e.rpcFailure && (e.rpcFailure.code === 'revision_conflict' || e.rpcFailure.code === 'generation_mismatch')) {
								markStaleRow(row.id);
								reportCaught(e);
								await refreshList(true);
							} else reportCaught(e);
						}
					}
					finally { state.busy = false; }
				},
				onCancel: () => requestAnimationFrame(() => { const b = fallback(); if (b) b.focus(); })
			});
		}

		function makeTemplate(values) {
			const peers = values.peer.trim().split(/\n+/).map(s => s.trim()).filter(Boolean)
				.map(uri => '[[peer]]\nuri = ' + tomlString(uri) + '\n').join('\n');
			const passwallFlags = values.passwallCompat ?
				'socket_mark = 255\nproxy_forward_by_system = true\n' : '';
			return '# EasyTier network config; change ACL defaults intentionally before enabling.\n' +
				'instance_name = ' + tomlString(values.id) + '\nhostname = "openwrt"\n' +
				'ipv4 = ' + tomlString(values.ipv4) + '\ndhcp = false\n' +
				'listeners = [' + tomlString('tcp://0.0.0.0:' + values.listenPort) + ', ' + tomlString('udp://0.0.0.0:' + values.listenPort) + ']\n\n' +
				'[network_identity]\nnetwork_name = ' + tomlString(values.name) + '\nnetwork_secret = ' + tomlString(values.secret) + '\n\n' +
				peers + '\n[secure_mode]\nenabled = true\n\n' +
				'[flags]\nprivate_mode = true\nenable_ipv6 = false\nenable_encryption = true\n' +
				'dev_name = ' + tomlString(values.device) + '\naccept_dns = false\ndisable_upnp = true\n' +
				'enable_kcp_proxy = false\nenable_quic_proxy = false\ndisable_kcp_input = true\ndisable_quic_input = true\n' +
				passwallFlags + '\n' +
				'[[acl.acl_v1.chains]]\nname = "inbound-default-deny"\nchain_type = 1\nenabled = true\ndefault_action = 2\n\n' +
				'[[acl.acl_v1.chains]]\nname = "outbound-default-deny"\nchain_type = 2\nenabled = true\ndefault_action = 2\n\n' +
				'[[acl.acl_v1.chains]]\nname = "forward-default-deny"\nchain_type = 3\nenabled = true\ndefault_action = 2\n';
		}

		function fieldRow(labelText, control, opts) {
			opts = opts || {};
			const id = control.id || '';
			const labelChildren = [labelText];
			if (opts.required) labelChildren.push(E('span', { class: 'etm-required-star', 'aria-hidden': 'true' }, ' *'));
			const labelEl = E('label', { for: id || undefined, class: 'etm-form-label' }, labelChildren);
			if (opts.required) control.setAttribute('aria-required', 'true');
			if (opts.help) control.setAttribute('aria-describedby', (id ? id + '-help' : undefined));
			if (opts.inputClass) control.classList.add(opts.inputClass);
			const wrap = E('div', { class: 'etm-field-wrap' }, [control]);
			if (opts.help) {
				const helpId = id ? id + '-help' : '';
				wrap.appendChild(E('div', { class: 'etm-field-help', id: helpId || undefined }, opts.help));
			}
			if (opts.errorId) {
				wrap.appendChild(E('div', { class: 'etm-field-error', id: opts.errorId, role: 'alert', hidden: true }));
				if (id) control.setAttribute('aria-describedby', ((control.getAttribute('aria-describedby') || '') + ' ' + opts.errorId).trim());
			}
			return E('div', { class: 'etm-form-grid-row' }, [labelEl, wrap]);
		}

		function setFieldError(input, errorEl, message) {
			if (message) {
				input.setAttribute('aria-invalid', 'true');
				if (errorEl) { errorEl.textContent = message; errorEl.hidden = false; }
				input.classList.add('cbi-input-invalid');
			}
			else {
				input.removeAttribute('aria-invalid');
				if (errorEl) { errorEl.textContent = ''; errorEl.hidden = true; }
				input.classList.remove('cbi-input-invalid');
			}
		}

		function openCreateModal(mode, triggerEl) {
			if (!writeGuard()) return;
			const c = {
				mode: mode || 'join',
				label: '', labelTouched: false, id: '', idTouched: false,
				name: '', secret: '', secretVisible: false,
				ipv4: nextFreeSubnet(), peersText: '',
				device: '', deviceTouched: false,
				advOpen: false,
				passwallCompat: false,
				rpcPort: '' + nextFreeRpcPort(), listenPort: '' + nextFreeListenPort(),
				importSource: '',
				importParsed: null,
				importParseLine: null,
				busy: false
			};
			c.device = suggestDeviceName('net', state.networks);
			const els = {};
			function build() {
				els.label = E('input', { id: 'etm-create-label', class: 'cbi-input-text', type: 'text', maxlength: '60', autocomplete: 'off', placeholder: _('e.g. Personal network') });
				els.id = E('input', { id: 'etm-create-id', class: 'cbi-input-text etm-input-md', type: 'text', maxlength: '24', autocomplete: 'off', placeholder: _('e.g. personal') });
				els.name = E('input', { id: 'etm-create-name', class: 'cbi-input-text', type: 'text', maxlength: '128', autocomplete: 'off' });
				els.secret = E('input', { id: 'etm-create-secret', class: 'cbi-input-text', type: c.secretVisible ? 'text' : 'password', autocomplete: 'new-password', maxlength: '1024' });
				els.ipv4 = E('input', { id: 'etm-create-ipv4', class: 'cbi-input-text etm-input-md etm-mono-input', type: 'text', autocomplete: 'off' });
				els.peers = E('textarea', { id: 'etm-create-peer', class: 'cbi-input-textarea etm-peer-input', rows: '4', spellcheck: 'false', placeholder: _('tcp://198.51.100.10:11010') });
				els.device = E('input', { id: 'etm-create-device', class: 'cbi-input-text etm-input-md etm-mono-input', type: 'text', maxlength: '15', autocomplete: 'off' });
				els.rpc = E('input', { id: 'etm-create-port', class: 'cbi-input-text etm-input-sm etm-mono-input', type: 'text', inputmode: 'numeric', autocomplete: 'off' });
				els.listen = E('input', { id: 'etm-create-listen-port', class: 'cbi-input-text etm-input-sm etm-mono-input', type: 'text', inputmode: 'numeric', autocomplete: 'off' });
				els.passwallCompat = E('input', { id: 'etm-create-passwall-compat', type: 'checkbox', checked: c.passwallCompat || undefined });
				els.importFile = E('input', { id: 'etm-create-import-file', class: 'etm-file-input', type: 'file', accept: '.toml,text/plain' });
				els.importToml = E('textarea', { id: 'etm-create-import-toml', class: 'cbi-input-textarea etm-toml-editor etm-import-textarea', rows: '10', spellcheck: 'false', placeholder: _('Paste your EasyTier TOML configuration here...') });
				els.importRpc = E('input', { id: 'etm-create-import-port', class: 'cbi-input-text etm-input-sm etm-mono-input', type: 'text', inputmode: 'numeric', autocomplete: 'off' });
				els.importStatus = E('div', { id: 'etm-create-import-status', class: 'etm-import-status', role: 'status', hidden: true });
				els.label.value = c.label; els.id.value = c.id; els.name.value = c.name; els.secret.value = c.secret;
				els.ipv4.value = c.ipv4; els.peers.value = c.peersText; els.device.value = c.device;
				els.rpc.value = c.rpcPort; els.listen.value = c.listenPort;
				els.importToml.value = c.importSource; els.importRpc.value = c.rpcPort;
				const showSecret = E('button', { class: 'btn cbi-button', type: 'button', click: ev => {
					c.secretVisible = !c.secretVisible;
					els.secret.type = c.secretVisible ? 'text' : 'password';
					ev.currentTarget.textContent = c.secretVisible ? _('Hide') : _('Show');
				} }, c.secretVisible ? _('Hide') : _('Show'));
				const genSecret = E('button', { class: 'btn cbi-button', id: 'etm-create-gen-secret', type: 'button', hidden: c.mode !== 'create' ? true : undefined, click: () => {
					try {
						c.secret = generateRandomSecretHex();
						els.secret.value = c.secret;
					} catch (e) { notify(_('Error'), _('Could not generate a random secret in this browser.'), 'error'); }
				} }, _('Generate random secret'));
				const resetDeviceBtn = E('button', {
					class: 'btn cbi-button etm-inline-reset',
					id: 'etm-create-device-reset',
					type: 'button',
					hidden: c.deviceTouched ? undefined : true,
					click: () => {
						c.deviceTouched = false;
						c.device = suggestDeviceName(c.id.trim() || 'net', state.networks);
						els.device.value = c.device;
						resetDeviceBtn.hidden = true;
						if (els.errors && els.errors.device) setFieldError(els.device, els.errors.device, null);
					}
				}, _('Use suggested'));
				const syncAutoDevice = () => {
					if (c.deviceTouched) return;
					c.device = suggestDeviceName(c.id.trim() || 'net', state.networks);
					els.device.value = c.device;
				};
				els.label.addEventListener('input', () => {
					c.labelTouched = true;
					c.label = els.label.value;
					if (!c.idTouched) {
						c.id = suggestUniqueId(c.label, state.networks);
						els.id.value = c.id;
					}
					syncAutoDevice();
				});
				els.id.addEventListener('input', () => {
					c.idTouched = true;
					c.id = els.id.value;
					syncAutoDevice();
				});
				els.name.addEventListener('input', () => { c.name = els.name.value; });
				els.secret.addEventListener('input', () => { c.secret = els.secret.value; });
				els.ipv4.addEventListener('input', () => { c.ipv4 = els.ipv4.value; });
				els.peers.addEventListener('input', () => { c.peersText = els.peers.value; });
				els.device.addEventListener('input', () => {
					c.deviceTouched = true;
					c.device = els.device.value;
					resetDeviceBtn.hidden = false;
				});
				els.rpc.addEventListener('input', () => { c.rpcPort = els.rpc.value; els.importRpc.value = c.rpcPort; });
				els.importRpc.addEventListener('input', () => { c.rpcPort = els.importRpc.value; els.rpc.value = c.rpcPort; });
				els.listen.addEventListener('input', () => { c.listenPort = els.listen.value; });
				els.passwallCompat.addEventListener('change', () => { c.passwallCompat = !!els.passwallCompat.checked; });

				function analyzeImportedToml(raw) {
					c.importSource = raw;
					c.importParsed = null;
					c.importParseLine = null;
					const statusNode = els.importStatus;
					if (!raw || !raw.trim()) {
						statusNode.hidden = true;
						statusNode.textContent = '';
						statusNode.className = 'etm-import-status';
						return;
					}
					if (utf8Bytes(raw) > 65536) {
						statusNode.hidden = false;
						statusNode.className = 'etm-import-status etm-field-error';
						statusNode.textContent = _('File exceeds the 65,536-byte UTF-8 limit.');
						return;
					}
					let doc;
					try {
						doc = TOML.parse(raw, { integersAsBigInt: 'asNeeded' });
					} catch (e) {
						const line = (e && Number.isInteger(e.line) && e.line > 0) ? e.line : null;
						c.importParseLine = line || 0;
						// Never expose e.message (may embed secret line contents).
						statusNode.hidden = false;
						statusNode.className = 'etm-import-status etm-field-error';
						statusNode.textContent = line ? _('TOML syntax error on line %d.').replace('%d', '' + line) : _('The TOML document is not valid.');
						return;
					}
					const instName = typeof doc.instance_name === 'string' ? doc.instance_name.trim() : '';
					if (instName && !c.idTouched) {
						c.id = suggestUniqueId(instName, state.networks);
						els.id.value = c.id;
					}
					if (instName && !c.labelTouched && !c.label) {
						c.label = instName.slice(0, 60);
						els.label.value = c.label;
					}
					const devName = (doc.flags && typeof doc.flags.dev_name === 'string') ? doc.flags.dev_name.trim() : '';
					const ipv4 = typeof doc.ipv4 === 'string' ? doc.ipv4.trim() : '';
					const listenPorts = extractListenerPorts(doc.listeners);
					const peerCount = Array.isArray(doc.peer) ? doc.peer.length : 0;
					c.importParsed = { dev_name: devName, ipv4: ipv4, listener_ports: listenPorts, peer_count: peerCount };
					const warnings = [];
					const currentId = els.id.value.trim();
					if (devName && state.networks.some(n => n.dev_name === devName && n.id !== currentId))
						warnings.push(errorMessages.tun_device_conflict);
					if (ipv4 && validIPv4Prefix(ipv4) && state.networks.some(n => n.ipv4 && n.id !== currentId && ipv4CidrsOverlap(ipv4, n.ipv4)))
						warnings.push(errorMessages.tun_ipv4_conflict);
					if (listenPorts.length && state.networks.some(n => n.id !== currentId && (n.listener_ports || []).some(p => listenPorts.includes(p))))
						warnings.push(errorMessages.listener_port_conflict);
					statusNode.hidden = false;
					const summary = _('Parsed summary: TUN %s, IPv4 %s, listeners %s, peers %d')
						.replace('%s', devName || '—')
						.replace('%s', ipv4 || '—')
						.replace('%s', listenPorts.length ? listenPorts.join(', ') : '—')
						.replace('%d', '' + peerCount);
					if (warnings.length) {
						statusNode.className = 'etm-import-status etm-field-error';
						statusNode.textContent = summary + ' — ' + warnings.join(' ');
					} else {
						statusNode.className = 'etm-import-status etm-muted';
						statusNode.textContent = summary;
					}
				}

				els.importToml.addEventListener('input', () => {
					analyzeImportedToml(els.importToml.value);
					if (els.errors && els.errors.importToml) setFieldError(els.importToml, els.errors.importToml, null);
				});
				els.importFile.addEventListener('change', async () => {
					const file = els.importFile.files && els.importFile.files[0];
					if (!file) return;
					if (file.size > 65536) {
						setFieldError(els.importToml, els.errors && els.errors.importToml, _('File exceeds the 65,536-byte UTF-8 limit.'));
						els.importFile.value = '';
						return;
					}
					try {
						const text = await file.text();
						els.importToml.value = text;
						analyzeImportedToml(text);
						if (els.errors && els.errors.importToml) setFieldError(els.importToml, els.errors.importToml, null);
					} catch (e) {
						notify(_('Error'), _('Could not read the selected file.'), 'error');
					}
				});

				const modeJoin = E('button', { id: 'etm-mode-join', class: 'btn etm-mode-card' + (c.mode === 'join' ? ' selected' : ''), type: 'button', 'aria-pressed': c.mode === 'join' ? 'true' : 'false', click: () => setMode('join') }, [
					E('span', { class: 'etm-mode-title' }, _('Join existing network')),
					E('span', { class: 'etm-mode-desc' }, _('Connect using an existing network name, network secret, and peer URI.'))
				]);
				const modeCreate = E('button', { id: 'etm-mode-create', class: 'btn etm-mode-card' + (c.mode === 'create' ? ' selected' : ''), type: 'button', 'aria-pressed': c.mode === 'create' ? 'true' : 'false', click: () => setMode('create') }, [
					E('span', { class: 'etm-mode-title' }, _('Create new network identity')),
					E('span', { class: 'etm-mode-desc' }, _('Create an isolated network identity and generate a 256-bit secret to share with peers.'))
				]);
				const modeImport = E('button', { id: 'etm-mode-import', class: 'btn etm-mode-card' + (c.mode === 'import' ? ' selected' : ''), type: 'button', 'aria-pressed': c.mode === 'import' ? 'true' : 'false', click: () => setMode('import') }, [
					E('span', { class: 'etm-mode-title' }, _('Import TOML')),
					E('span', { class: 'etm-mode-desc' }, _('Paste an existing EasyTier TOML file or load one from your computer.'))
				]);
				let templateFieldsWrap = null;
				let importWrap = null;
				function setMode(nextMode) {
					if (nextMode !== 'join' && nextMode !== 'create' && nextMode !== 'import') return;
					if (c.mode === nextMode) return;
					c.mode = nextMode;
					const isJoin = nextMode === 'join';
					const isImport = nextMode === 'import';
					modeJoin.classList.toggle('selected', isJoin);
					modeJoin.setAttribute('aria-pressed', isJoin ? 'true' : 'false');
					modeCreate.classList.toggle('selected', nextMode === 'create');
					modeCreate.setAttribute('aria-pressed', nextMode === 'create' ? 'true' : 'false');
					modeImport.classList.toggle('selected', isImport);
					modeImport.setAttribute('aria-pressed', isImport ? 'true' : 'false');
					genSecret.hidden = isJoin;
					if (isImport) genSecret.hidden = true;
					if (templateFieldsWrap) templateFieldsWrap.hidden = isImport;
					if (importWrap) importWrap.hidden = !isImport;
					if (els.errors && els.errors.rpcBox) {
						els.errors.rpcBox.hidden = true;
						els.errors.rpcBox.textContent = '';
					}
				}
				const errLabel = E('div', { class: 'etm-field-error', id: 'etm-create-label-error', role: 'alert', hidden: true });
				const errId = E('div', { class: 'etm-field-error', id: 'etm-create-id-error', role: 'alert', hidden: true });
				const errName = E('div', { class: 'etm-field-error', id: 'etm-create-name-error', role: 'alert', hidden: true });
				const errSecret = E('div', { class: 'etm-field-error', id: 'etm-create-secret-error', role: 'alert', hidden: true });
				const errIpv4 = E('div', { class: 'etm-field-error', id: 'etm-create-ipv4-error', role: 'alert', hidden: true });
				const errPeer = E('div', { class: 'etm-field-error', id: 'etm-create-peer-error', role: 'alert', hidden: true });
				const errRpc = E('div', { class: 'etm-field-error', id: 'etm-create-port-error', role: 'alert', hidden: true });
				const errListen = E('div', { class: 'etm-field-error', id: 'etm-create-listen-error', role: 'alert', hidden: true });
				const errDevice = E('div', { class: 'etm-field-error', id: 'etm-create-device-error', role: 'alert', hidden: true });
				const errImportToml = E('div', { class: 'etm-field-error', id: 'etm-create-import-toml-error', role: 'alert', hidden: true });
				const errImportRpc = E('div', { class: 'etm-field-error', id: 'etm-create-import-port-error', role: 'alert', hidden: true });
				const rpcErrorBox = E('div', { class: 'etm-banner etm-banner-error', role: 'alert', hidden: true });
				els.errors = { label: errLabel, id: errId, name: errName, secret: errSecret, ipv4: errIpv4, peer: errPeer, rpc: errRpc, listen: errListen, device: errDevice, importToml: errImportToml, importRpc: errImportRpc, rpcBox: rpcErrorBox };
				const validateBtn = E('button', { class: 'btn cbi-button', id: 'etm-create-validate', type: 'button', click: () => submitCreate(false) }, _('Validate configuration'));
				const saveBtn = E('button', { class: 'btn cbi-button cbi-button-add important', id: 'etm-create', type: 'button', click: () => submitCreate(true) }, _('Save (keep disabled)'));
				els.validateBtn = validateBtn; els.saveBtn = saveBtn;
				const adv = E('details', { class: 'etm-adv-details', open: c.advOpen ? true : undefined }, [
					E('summary', { class: 'etm-adv-summary' }, [
						E('span', { class: 'etm-disclosure-caret', 'aria-hidden': 'true' }),
						E('span', {}, _('Advanced options (TUN device, local RPC port and listener port)'))
					]),
					E('div', { class: 'etm-adv-body' }, [
						fieldRow(_('TUN device'), E('div', { class: 'etm-input-group etm-input-group-compact' }, [els.device, resetDeviceBtn]), { required: true, help: _('Unique interface name (up to 15 ASCII characters). Suggested automatically until edited.'), errorId: 'etm-create-device-error' }),
						fieldRow(_('Local RPC port'), els.rpc, { required: true, help: _('Local loopback RPC port (1024-65535). Cannot be changed after creation.'), errorId: 'etm-create-port-error' }),
						fieldRow(_('Listener port'), els.listen, { required: true, help: _('Configures TCP and UDP listeners on this port.'), errorId: 'etm-create-listen-error' }),
						fieldRow(_('Passwall compatibility'), E('label', { class: 'etm-checkbox-inline' }, [els.passwallCompat, ' ', _('Enable Passwall compatibility')]), { help: _('Adds socket_mark = 255 and proxy_forward_by_system = true under [flags].') })
					])
				]);
				adv.addEventListener('toggle', () => { c.advOpen = !!adv.open; });
				const secretGroup = E('div', { class: 'etm-input-group' }, [els.secret, showSecret, genSecret]);
				templateFieldsWrap = E('div', { hidden: c.mode === 'import' ? true : undefined }, [
					fieldRow(_('EasyTier network name'), els.name, { required: true, errorId: 'etm-create-name-error' }),
					fieldRow(_('Network secret'), secretGroup, { required: true, errorId: 'etm-create-secret-error' }),
					fieldRow(_('TUN IPv4 / prefix'), els.ipv4, { required: true, errorId: 'etm-create-ipv4-error' }),
					fieldRow(_('Peer URI (one per line)'), els.peers, { help: _('Optional. Leave empty to wait for incoming peer connections.'), errorId: 'etm-create-peer-error' }),
					adv
				]);
				importWrap = E('div', { hidden: c.mode === 'import' ? undefined : true }, [
					E('div', { class: 'etm-banner etm-banner-privacy', role: 'note' }, _('Parsed locally in browser memory only. Never stored in browser storage and cleared when closed or when privacy mode is enabled.')),
					fieldRow(_('Load local .toml file'), els.importFile, {}),
					fieldRow(_('TOML configuration'), els.importToml, { required: true, errorId: 'etm-create-import-toml-error' }),
					els.importStatus,
					fieldRow(_('Local RPC port'), els.importRpc, { required: true, help: _('Local loopback RPC port (1024-65535). Cannot be changed after creation.'), errorId: 'etm-create-import-port-error' })
				]);
				const body = E('div', { class: 'etm-modal-body-inner' }, [
					E('div', { class: 'etm-mode-grid' }, [modeJoin, modeCreate, modeImport]),
					fieldRow(_('Display name'), els.label, { required: true, errorId: 'etm-create-label-error' }),
					fieldRow(_('Local ID'), els.id, { required: true, help: _('Lowercase letter first; only lowercase letters, digits and underscores; up to 24 characters.'), errorId: 'etm-create-id-error' }),
					templateFieldsWrap,
					importWrap,
					E('p', { class: 'etm-muted etm-form-note' }, _('New networks are saved disabled, with all ACL chains set to deny by default. Review ACL and firewall rules before enabling.')),
					rpcErrorBox,
					E('div', { class: 'etm-modal-footer' }, [
						E('button', { class: 'btn cbi-button', type: 'button', click: () => { cancelActiveModal(); } }, _('Cancel')),
						validateBtn,
						saveBtn
					])
				]);
				// Re-bind error elements created by fieldRow (they have the error ids)
				body.querySelectorAll('.etm-field-error').forEach(node => {
					if (node.id === 'etm-create-label-error') els.errors.label = node;
					if (node.id === 'etm-create-id-error') els.errors.id = node;
					if (node.id === 'etm-create-name-error') els.errors.name = node;
					if (node.id === 'etm-create-secret-error') els.errors.secret = node;
					if (node.id === 'etm-create-ipv4-error') els.errors.ipv4 = node;
					if (node.id === 'etm-create-peer-error') els.errors.peer = node;
					if (node.id === 'etm-create-port-error') els.errors.rpc = node;
					if (node.id === 'etm-create-listen-error') els.errors.listen = node;
					if (node.id === 'etm-create-device-error') els.errors.device = node;
					if (node.id === 'etm-create-import-toml-error') els.errors.importToml = node;
					if (node.id === 'etm-create-import-port-error') els.errors.importRpc = node;
				});
				return body;
			}
			function collect() {
				c.label = els.label.value.trim(); c.id = els.id.value.trim(); c.name = els.name.value.trim();
				c.secret = els.secret.value; c.ipv4 = els.ipv4.value.trim(); c.peersText = els.peers.value;
				c.device = els.device.value.trim();
				c.rpcPort = (c.mode === 'import' ? els.importRpc.value : els.rpc.value).trim();
				c.listenPort = els.listen.value.trim();
				c.importSource = els.importToml.value;
			}
			function validateLocal() {
				collect();
				let ok = true;
				const peerLines = c.peersText.split(/\r?\n/).map(s => s.trim()).filter(Boolean);
				function mark(input, errEl, msg, cond) {
					setFieldError(input, errEl, cond ? null : msg);
					if (!cond) ok = false;
				}
				mark(els.label, els.errors.label, _('Display name is required (up to 60 characters, no control characters).'),
					c.label.length > 0 && c.label.length <= 60 && !/[\x00-\x1f\x7f]/.test(c.label));
				mark(els.id, els.errors.id, _('Local ID must match ^[a-z][a-z0-9_]{0,23}$.'),
					/^[a-z][a-z0-9_]{0,23}$/.test(c.id));
				const rpcN = Number(c.rpcPort);
				if (c.mode === 'import') {
					mark(els.importRpc, els.errors.importRpc, _('Local RPC port must be an integer between 1024 and 65535.'),
						/^\d+$/.test(c.rpcPort) && rpcN >= 1024 && rpcN <= 65535);
					if (!c.importSource || !c.importSource.trim()) {
						setFieldError(els.importToml, els.errors.importToml, _('TOML configuration is required.'));
						ok = false;
					} else if (utf8Bytes(c.importSource) > 65536) {
						setFieldError(els.importToml, els.errors.importToml, _('TOML document exceeds the 65,536-byte UTF-8 limit.'));
						ok = false;
					} else {
						try {
							TOML.parse(c.importSource, { integersAsBigInt: 'asNeeded' });
							setFieldError(els.importToml, els.errors.importToml, null);
						} catch (e) {
							const line = (e && Number.isInteger(e.line) && e.line > 0) ? e.line : null;
							setFieldError(els.importToml, els.errors.importToml, line ? _('TOML syntax error on line %d.').replace('%d', '' + line) : _('The TOML document is not valid.'));
							ok = false;
						}
					}
					if (slugRow(c.id)) {
						setFieldError(els.id, els.errors.id, errorMessages.network_exists);
						ok = false;
					}
					if (state.networks.some(n => Number(n.rpc_port) === rpcN && n.id !== c.id)) {
						setFieldError(els.importRpc, els.errors.importRpc, errorMessages.rpc_port_conflict);
						ok = false;
					}
					if (els.errors.rpcBox) {
						els.errors.rpcBox.classList.remove('etm-banner-success');
						els.errors.rpcBox.classList.add('etm-banner-error');
						els.errors.rpcBox.setAttribute('role', 'alert');
						els.errors.rpcBox.hidden = true;
						els.errors.rpcBox.textContent = '';
					}
					return ok;
				}
				mark(els.name, els.errors.name, _('EasyTier network name is required.'), c.name.length > 0 && c.name.length <= 128);
				mark(els.secret, els.errors.secret, _('Network secret is required and cannot be blank.'),
					c.secret && c.secret.trim().length > 0);
				mark(els.ipv4, els.errors.ipv4, _('Enter a valid IPv4/prefix (e.g. 10.250.4.1/24).'), validIPv4Prefix(c.ipv4));
				mark(els.peers, els.errors.peer, _('Invalid peer URI. Use scheme://host:port (e.g. tcp://198.51.100.10:11010).'),
					peerLines.every(validUri));
				mark(els.device, els.errors.device, _('TUN device is required (1-15 characters).'),
					/^[a-zA-Z0-9_.-]{1,15}$/.test(c.device) && c.device[0] !== '.');
				const listenN = Number(c.listenPort);
				mark(els.rpc, els.errors.rpc, _('Local RPC port must be an integer between 1024 and 65535.'),
					/^\d+$/.test(c.rpcPort) && rpcN >= 1024 && rpcN <= 65535);
				mark(els.listen, els.errors.listen, _('Listener port must be an integer between 1024 and 65535.'),
					/^\d+$/.test(c.listenPort) && listenN >= 1024 && listenN <= 65535);
				// Cross-network client checks (display all at once)
				const conflicts = [];
				const existing = slugRow(c.id);
				if (existing) conflicts.push({ code: 'network_exists', input: els.id, err: els.errors.id });
				if (state.networks.some(n => Number(n.rpc_port) === rpcN && n.id !== c.id)) conflicts.push({ code: 'rpc_port_conflict', input: els.rpc, err: els.errors.rpc });
				if (c.device && state.networks.some(n => n.dev_name === c.device && n.id !== c.id)) conflicts.push({ code: 'tun_device_conflict', input: els.device, err: els.errors.device });
				if (c.ipv4 && validIPv4Prefix(c.ipv4)) {
					const sameNet = state.networks.some(n => {
						if (!n.ipv4 || n.id === c.id) return false;
						return ipv4CidrsOverlap(c.ipv4, n.ipv4);
					});
					if (sameNet) conflicts.push({ code: 'tun_ipv4_conflict', input: els.ipv4, err: els.errors.ipv4 });
				}
				if (state.networks.some(n => n.id !== c.id && (n.listener_ports || []).includes(listenN)))
					conflicts.push({ code: 'listener_port_conflict', input: els.listen, err: els.errors.listen });
				conflicts.forEach(cf => {
					setFieldError(cf.input, cf.err, errorMessages[cf.code] || cf.code);
					ok = false;
				});
				if (els.errors.rpcBox) {
					els.errors.rpcBox.classList.remove('etm-banner-success');
					els.errors.rpcBox.classList.add('etm-banner-error');
					els.errors.rpcBox.setAttribute('role', 'alert');
					els.errors.rpcBox.hidden = true;
					els.errors.rpcBox.textContent = '';
				}
				return ok;
			}
			async function submitCreate(isSave) {
				if (!writeGuard() || c.busy) return;
				if (!validateLocal()) {
					notify(_('Error'), _('Please fix the highlighted fields.'), 'error');
					return;
				}
				c.busy = true;
				if (els.validateBtn) els.validateBtn.disabled = true;
				if (els.saveBtn) els.saveBtn.disabled = true;
				const epoch = state.viewEpoch;
				// Never auto-generate on submit: secret comes only from explicit Generate action or user typing.
				const secret = c.secret;
				const listenN = Number(c.listenPort);
				const source = (c.mode === 'import') ? c.importSource : makeTemplate({ id: c.id, name: c.name, secret: secret, ipv4: c.ipv4, device: c.device, listenPort: listenN, peer: c.peersText, passwallCompat: c.passwallCompat });
				try {
					if (utf8Bytes(source) > 65536) throw { _uiMessage: _('TOML document exceeds the 65,536-byte UTF-8 limit.') };
					if (!isSave) {
						const v = await rpcApi.validate(c.id, source, Number(c.rpcPort), '', 0);
						if (epoch !== state.viewEpoch || state.privacy) return;
						if (!v || v.ok !== true) {
							assertResult(v);
						}
						if (els.errors.rpcBox) {
							els.errors.rpcBox.hidden = false;
							els.errors.rpcBox.classList.remove('etm-banner-error');
							els.errors.rpcBox.classList.add('etm-banner-success');
							els.errors.rpcBox.removeAttribute('role');
							els.errors.rpcBox.setAttribute('role', 'status');
							els.errors.rpcBox.textContent = _('Validation passed. No saved configuration was changed.');
						}
						notifySuccess(_('Validation passed. No saved configuration was changed.'));
						return;
					}
					const created = assertResult(await rpcApi.create(c.id, c.label, Number(c.rpcPort), source));
					if (epoch !== state.viewEpoch || state.privacy) return;
					c.secret = '';
					c.importSource = '';
					if (els.importToml) els.importToml.value = '';
					if (els.importFile) els.importFile.value = '';
					closeModal(true);
					notifySuccess(_('Network saved and kept disabled (revision r1). Review ACL and firewall rules before enabling.'));
					await refreshList(true);
				} catch (e) {
					if (epoch === state.viewEpoch && !state.privacy) {
						const failure = e && e.rpcFailure ? e.rpcFailure : null;
						const message = failure ? errorText(failure) : (e && e._uiMessage ? e._uiMessage : _('The request could not be completed.'));
						if (els.errors.rpcBox) {
							els.errors.rpcBox.classList.remove('etm-banner-success');
							els.errors.rpcBox.classList.add('etm-banner-error');
							els.errors.rpcBox.setAttribute('role', 'alert');
							els.errors.rpcBox.hidden = false;
							els.errors.rpcBox.textContent = message;
						}
						if (failure) {
							const code = failure.code;
							if (code === 'network_exists') setFieldError(els.id, els.errors.id, errorMessages[code]);
							if (code === 'rpc_port_conflict') {
								if (c.mode === 'import') setFieldError(els.importRpc, els.errors.importRpc, errorMessages[code]);
								else setFieldError(els.rpc, els.errors.rpc, errorMessages[code]);
							}
							if (code === 'tun_device_conflict') setFieldError(els.device, els.errors.device, errorMessages[code]);
							if (code === 'tun_ipv4_conflict') setFieldError(els.ipv4, els.errors.ipv4, errorMessages[code]);
							if (code === 'listener_port_conflict') setFieldError(els.listen, els.errors.listen, errorMessages[code]);
						}
						reportCaught(e);
					}
				}
				finally {
					c.busy = false;
					if (els.validateBtn) els.validateBtn.disabled = false;
					if (els.saveBtn) els.saveBtn.disabled = false;
				}
			}
			openModal(_('Create or join EasyTier network'), build(), 'etm-modal-lg', triggerEl, {
				kind: 'create',
				fallbackFocus: () => rootEl.querySelector('#etm-new-join, #etm-empty-join, #etm-refresh'),
				onCancel: () => {
					c.secret = '';
					c.importSource = '';
					if (els.importToml) els.importToml.value = '';
					if (els.importFile) els.importFile.value = '';
					closeModal(true);
				}
			});
		}

		// ---- Editor ----
		function clearEditorSession() {
			if (typeof applyFullscreenIsolation === 'function') { try { applyFullscreenIsolation(false); } catch (e) {} }
			state.editor = null;
			state.reloadingLatest = false;
			try { ui.hideIndicator('etm-unsaved'); } catch (e) {}
			editorEl.replaceChildren();
			editorEl.hidden = true;
			renderOverview();
			updatePolling();
		}

		function parseEditorDoc(session) {
			return TOML.parse(session.source, { integersAsBigInt: 'asNeeded' });
		}

		function patchEditorDoc(session, mutator, verify) {
			const before = session.source;
			const doc = parseEditorDoc(session);
			mutator(doc);
			const next = TOML.patch(before, doc);
			const parsed = TOML.parse(next, { integersAsBigInt: 'asNeeded' });
			if (verify) verify(parsed, doc, next);
			session.source = next;
			if (session.fieldErrors) delete session.fieldErrors.peers;
			session.validation = null;
			return next;
		}

		function isEditorDirty(session) {
			if (!session) return false;
			return session.source !== session.baseSource || session.label !== session.baseLabel || session.secretPolicy !== 'keep';
		}

		async function openEditor(id, triggerEl) {
			if (!writeGuard()) return;
			const row = slugRow(id);
			if (!requireFreshRow(row)) return;
			const epoch = ++state.viewEpoch;
			const seq = ++state.editorSeq;
			state.editorLoading = true;
			let result;
			try { result = await rpcApi.getSource(id); }
			catch (e) {
				if (seq === state.editorSeq) state.editorLoading = false;
				if (epoch === state.viewEpoch && seq === state.editorSeq && !state.privacy) reportCaught(e);
				return;
			}
			if (seq === state.editorSeq) state.editorLoading = false;
			if (epoch !== state.viewEpoch || seq !== state.editorSeq || state.privacy || state.readonly) return;
			try { assertResult(result); } catch (e) { reportCaught(e); return; }
			const session = {
				id: id,
				source: result.source,
				baseSource: result.source,
				label: result.label,
				baseLabel: result.label,
				enabled: result.enabled,
				running: row.running === true,
				local_ready: row.local_ready === true,
				readiness_code: row.readiness_code || null,
				rpcPort: result.rpc_port,
				generation: result.generation,
				revision: result.revision,
				tab: 'general',
				secretPolicy: 'keep',
				newSecret: '',
				validation: null,
				error: null,
				conflict: null,
				parseErrorLine: null,
				fieldErrors: {},
				peerMode: 'list',
				bulkText: '',
				fullscreen: false,
				triggerEl: triggerEl || null,
				rowDev: row.dev_name || null,
				rowIpv4: row.ipv4 || null
			};
			state.editor = session;
			renderEditor();
			updatePolling();
		}

		function requestLeaveEditor(onConfirmed, triggerEl) {
			const session = state.editor;
			if (state.applying || state.validating || state.reloadingLatest) return;
			if (!session || !isEditorDirty(session)) { bumpEpoch(); clearEditorSession(); if (onConfirmed) onConfirmed(); return; }
			confirmModal({
				title: _('Discard unsaved changes'),
				bodyText: _('Unsaved changes in browser memory will be lost immediately.'),
				confirmLabel: _('Discard changes'),
				danger: true,
				triggerEl: triggerEl || session.triggerEl,
				onConfirm: async () => { clearEditorSession(); bumpEpoch(); if (onConfirmed) onConfirmed(); }
			});
		}

		function syncDirtyUi(session) {
			const badge = editorEl.querySelector('#etm-dirty-badge');
			const validated = editorEl.querySelector('#etm-validated-badge');
			if (badge) badge.hidden = !isEditorDirty(session);
			if (validated) {
				let effOk = false;
				if (session.validation) {
					try { const eff = effectiveSourceForSave(session); effOk = !eff.error && eff.parseErrorLine == null && eff.source === session.validation.source; } catch (e) {}
				}
				validated.hidden = !(session.validation && effOk && session.validation.label === session.label);
			}
			try {
				if (isEditorDirty(session)) ui.showIndicator('etm-unsaved', _('Unsaved changes'), null, 'warning');
				else ui.hideIndicator('etm-unsaved');
			} catch (e) {}
		}

		function tryParseOrStay(session) {
			try {
				parseEditorDoc(session);
				session.parseErrorLine = null;
				return true;
			} catch (e) {
				session.parseErrorLine = (e && Number.isInteger(e.line) && e.line > 0) ? e.line : null;
				// Never display e.message (it embeds the failing source line, which may contain a secret).
				renderEditor();
				return false;
			}
		}

		function switchTab(session, nextTab) {
			if (session.tab === 'toml' && nextTab !== 'toml') {
				if (!tryParseOrStay(session)) {
					const ta = editorEl.querySelector('#etm-toml-source');
					if (ta) { ta.focus(); ta.setAttribute('aria-invalid', 'true'); }
					return false;
				}
			}
			session.tab = nextTab;
			renderEditor();
			const activeTab = editorEl.querySelector('[data-tab="' + nextTab + '"]');
			// focus stays in workspace; move to tabpanel heading region
			return true;
		}

		function editorBadgeText(session) {
			if (!session.enabled) return _('Stopped');
			if (session.running === true && session.local_ready === true) return _('Running · Local ready');
			if (session.running !== true) return _('Enabled · Not running');
			return session.readiness_code ? readinessText(session.readiness_code) : _('Enabled · Not ready');
		}

		function editorBadgeClass(session) {
			if (!session.enabled) return 'etm-badge etm-badge-stopped';
			if (session.running === true && session.local_ready === true) return 'etm-badge etm-badge-ready';
			return 'etm-badge etm-badge-warn';
		}

		function renderEditor() {
			const session = state.editor;
			let fsPreserve = null;
			if (session && session.fullscreen) {
				const oldTa = editorEl.querySelector('#etm-toml-source');
				const oldActive = document.activeElement;
				fsPreserve = {
					start: oldTa ? oldTa.selectionStart : (oldActive && oldActive.id === 'etm-toml-source' ? oldTa.selectionStart : 0),
					end: oldTa ? oldTa.selectionEnd : 0,
					top: oldTa ? oldTa.scrollTop : 0,
					activeId: oldActive && oldActive.id ? oldActive.id : null,
					wasTa: !!(oldTa && oldActive === oldTa)
				};
				try { if (oldTa) { fsPreserve.start = oldTa.selectionStart; fsPreserve.end = oldTa.selectionEnd; fsPreserve.top = oldTa.scrollTop; } } catch (e) {}
			}
			editorEl.replaceChildren();
			if (!session) { overviewEl.hidden = false; editorEl.hidden = true; return; }
			overviewEl.hidden = true;
			editorEl.hidden = false;
			let doc = null;
			let parseLine = session.parseErrorLine;
			try { doc = parseEditorDoc(session); }
			catch (e) { doc = null; parseLine = (e && Number.isInteger(e.line) && e.line > 0) ? e.line : parseLine; if (session.tab !== 'toml') { /* keep rendering TOML tab content */ } }

			const dirty = isEditorDirty(session);
			const header = E('div', { class: 'etm-workspace-header' }, [
				E('button', { class: 'btn cbi-button', id: 'etm-back-overview', disabled: state.applying || state.validating || state.reloadingLatest || undefined, click: ev => requestLeaveEditor(null, ev.currentTarget) }, _('Back to overview')),
				E('div', { class: 'etm-workspace-title' }, [
					E('strong', {}, session.label || session.id),
					E('span', { class: 'etm-muted' }, ' ' + session.id + ' · r' + session.revision),
					E('span', { class: editorBadgeClass(session), id: 'etm-editor-state-badge' },
						editorBadgeText(session))
				]),
				E('span', { class: 'etm-badge etm-badge-dirty', id: 'etm-dirty-badge', hidden: dirty ? undefined : true }, _('Unsaved changes')),
				E('span', { class: 'etm-badge etm-badge-ready', id: 'etm-validated-badge', hidden: (session.validation && session.validation.source === session.source && session.validation.label === session.label) ? undefined : true }, _('Validated (unsaved)'))
			]);
			editorEl.appendChild(header);

			if (session.conflict) {
				editorEl.appendChild(E('div', { class: 'etm-conflict-panel', role: 'alert' }, [
					E('p', {}, _('This network was changed by another administrator. Reload the latest configuration or copy your TOML before retrying.')),
					E('div', { class: 'etm-footer-actions' }, [
						E('button', { class: 'btn cbi-button', disabled: state.reloadingLatest || undefined, click: ev => confirmReloadLatest(session, ev.currentTarget) }, _('Reload latest')),
						E('button', { class: 'btn cbi-button', click: ev => confirmCopyToml(session, ev.currentTarget) }, _('Copy my TOML'))
					])
				]));
			}
			if (session.error) {
				editorEl.appendChild(E('div', { class: 'etm-banner etm-banner-error', role: 'alert' }, session.error));
			}
			if (session.tab === 'toml' && parseLine && !doc) {
				editorEl.appendChild(E('div', { class: 'etm-banner etm-banner-error', role: 'alert' },
					parseLine ? _('TOML syntax error on line %d.').replace('%d', '' + parseLine) : _('TOML syntax error. Fix syntax before switching tabs.')));
			}

			// Tab bar (native LuCI groups panes via data-tab; we render own bar for aria + keyboard)
			const tabsDef = [
				{ name: 'general', label: _('General') },
				{ name: 'peers', label: _('Peers (%d)').replace('%d', '' + (doc && Array.isArray(doc.peer) ? doc.peer.length : 0)) },
				{ name: 'acl', label: _('ACL policy') },
				{ name: 'toml', label: _('Advanced TOML') }
			];
			const tabBar = E('ul', { class: 'cbi-tabmenu etm-tabbar', role: 'tablist', 'aria-label': _('Editor sections') });
			tabsDef.forEach((td, i) => {
				const active = session.tab === td.name;
				const tabBtn = E('button', {
					class: active ? 'cbi-tab' : 'cbi-tab-disabled',
					role: 'tab',
					'aria-selected': active ? 'true' : 'false',
					'aria-controls': 'etm-panel-' + td.name,
					id: 'etm-tab-' + td.name,
					'data-tab': td.name,
					tabindex: active ? '0' : '-1',
					click: ev => { switchTab(session, td.name); requestAnimationFrame(() => { const n = editorEl.querySelector('#etm-tab-' + td.name); if (n) n.focus(); }); }
				}, td.label);
				tabBar.appendChild(E('li', { role: 'presentation', class: 'etm-tab-item' }, tabBtn));
			});
			tabBar.addEventListener('keydown', ev => {
				const names = tabsDef.map(t => t.name);
				let idx = names.indexOf(session.tab);
				if (ev.key === 'ArrowRight') { ev.preventDefault(); switchTab(session, names[(idx + 1) % names.length]); focusTab(names.indexOf(session.tab)); }
				else if (ev.key === 'ArrowLeft') { ev.preventDefault(); switchTab(session, names[(idx - 1 + names.length) % names.length]); focusTab(names.indexOf(session.tab)); }
				else if (ev.key === 'Home') { ev.preventDefault(); switchTab(session, names[0]); focusTab(0); }
				else if (ev.key === 'End') { ev.preventDefault(); switchTab(session, names[names.length - 1]); focusTab(names.length - 1); }
			});
			function focusTab(i) {
				requestAnimationFrame(() => {
					const el = editorEl.querySelector('#etm-tab-' + tabsDef[i].name);
					if (el) el.focus();
				});
			}
			editorEl.appendChild(tabBar);

			const panel = E('div', { class: 'etm-tabpanel', role: 'tabpanel', id: 'etm-panel-' + session.tab, 'aria-labelledby': 'etm-tab-' + session.tab, 'data-tab': session.tab, 'data-tab-title': tabsDef.find(t => t.name === session.tab).label, 'data-tab-active': 'true' });
			if (session.tab === 'general') panel.appendChild(renderGeneralTab(session, doc));
			else if (session.tab === 'peers') panel.appendChild(renderPeersTab(session, doc));
			else if (session.tab === 'acl') panel.appendChild(renderAclTab(session, doc));
			else panel.appendChild(renderTomlTab(session, doc, parseLine));
			editorEl.appendChild(panel);
			// Single authoritative tablist above; native initTabGroup would insert a duplicate hidden menu.

			const hint = session.enabled ?
				_('This network is enabled. Saving restarts only this instance when the configuration changes; renaming alone does not restart.') :
				_('This network is disabled. Saving updates the saved configuration without starting EasyTier Core.');
			const footer = E('div', { class: 'etm-workspace-footer' }, [
				E('p', { class: 'etm-muted etm-footer-hint' }, hint),
				E('div', { class: 'etm-footer-actions' }, [
					E('button', { class: 'btn cbi-button', id: 'etm-discard', disabled: state.applying || state.validating || state.reloadingLatest || undefined, click: ev => requestLeaveEditor(null, ev.currentTarget) }, _('Discard changes')),
					E('button', { class: 'btn cbi-button', id: 'etm-editor-validate', disabled: (state.validating || state.applying || state.reloadingLatest) || undefined, click: () => onEditorValidate(session) }, state.validating ? _('Validating...') : _('Validate configuration')),
					E('button', { class: 'btn cbi-button cbi-button-action important', id: 'etm-editor-save', disabled: (state.validating || state.applying || state.reloadingLatest) || undefined, click: () => onEditorSave(session) },
						session.enabled ? _('Save and apply') : _('Save configuration'))
				])
			]);
			editorEl.appendChild(footer);
			if (session.fullscreen) {
				applyFullscreenIsolation(true);
				requestAnimationFrame(() => {
					const ta2 = editorEl.querySelector('#etm-toml-source');
					if (!ta2) return;
					// Restore focus: same control if it was textarea/dialog, else textarea; preserve selection/scroll.
					let target = ta2;
					if (fsPreserve && fsPreserve.activeId && fsPreserve.activeId !== 'etm-toml-source') {
						const byId = editorEl.querySelector('#' + fsPreserve.activeId);
						if (byId && !byId.disabled) target = byId;
					}
					if (!target || target.disabled) target = ta2;
					target.focus();
					if (fsPreserve && target === ta2) {
						try { ta2.setSelectionRange(fsPreserve.start, fsPreserve.end); } catch (e) {}
						ta2.scrollTop = fsPreserve.top;
						const g2 = editorEl.querySelector('#etm-toml-gutter'); if (g2) g2.scrollTop = fsPreserve.top;
					}
				});
			}
			syncDirtyUi(session);
		}

		function routeToFirstError(session, local) {
			if (local && local.parseErrorLine != null) {
				if (!local.parseErrorLine) local.parseErrorLine = 1;
				if (session.tab !== 'toml') session.tab = 'toml';
				blockOnParseError(session, { parseErrorLine: local.parseErrorLine });
				return;
			}
			const errs = session.fieldErrors || {};
			if (errs.peers) { session.tab = 'peers'; renderEditor(); const inp = editorEl.querySelector('.etm-peer-uri[aria-invalid="true"], #etm-peer-bulk'); if (inp) inp.focus(); else { const t = editorEl.querySelector('#etm-tab-peers'); if (t) t.focus(); } return; }
			session.tab = 'general'; renderEditor();
			const first = editorEl.querySelector('[aria-invalid="true"]'); if (first) first.focus();
		}

		function validateEditorLocally(session) {
			// Returns {ok, parseErrorLine} and marks session.fieldErrors for inline display.
			session.fieldErrors = {};
			const label = session.label || '';
			if (!label.trim() || label.length > 60 || /[\x00-\x1f\x7f]/.test(label))
				session.fieldErrors.label = _('Display name is required (up to 60 characters, no control characters).');
			if (session.secretPolicy === 'replace' && (!session.newSecret || !session.newSecret.trim()))
				session.fieldErrors.newSecret = _('Network secret is required and cannot be blank.');
			let doc = null;
			try { doc = parseEditorDoc(session); }
			catch (e) { return { ok: false, parseErrorLine: (e && Number.isInteger(e.line) && e.line > 0) ? e.line : 0 }; }
			const identity = doc.network_identity || {};
			if (!identity.network_name || !('' + identity.network_name).trim())
				session.fieldErrors.netname = _('EasyTier network name is required.');
			if (!validIPv4Prefix(doc.ipv4 != null ? '' + doc.ipv4 : ''))
				session.fieldErrors.ipv4 = _('Enter a valid IPv4/prefix (e.g. 10.250.4.1/24).');
			if (Array.isArray(doc.listeners) && !doc.listeners.every(v => validUri('' + v)))
				session.fieldErrors.listeners = _('Invalid listener URI. Use scheme://host:port (e.g. tcp://0.0.0.0:11010).');
			if (Array.isArray(doc.peer) && !doc.peer.every(peer => validUri(peer.uri != null ? '' + peer.uri : '')))
				session.fieldErrors.peers = _('Invalid peer URI. Use scheme://host:port (e.g. tcp://198.51.100.10:11010).');
			if (session.secretPolicy === 'clear' && !doc.network_identity)
				session.fieldErrors.secretPolicy = _('No [network_identity] section exists; there is no secret to remove.');
			return { ok: Object.keys(session.fieldErrors).length === 0, parseErrorLine: null };
		}

		function applyFieldErrors(root, session) {
			const map = [
				['label', '#etm-edit-label', '#etm-edit-label-error'],
				['netname', '#etm-edit-netname', '#etm-edit-netname-error'],
				['ipv4', '#etm-edit-ipv4', '#etm-edit-ipv4-error'],
				['listeners', '#etm-edit-listeners', '#etm-edit-listeners-error'],
				['newSecret', '#etm-edit-new-secret', '#etm-edit-new-secret-error'],
				['secretPolicy', '#etm-edit-secret-mode', '#etm-edit-secret-policy-error'],
				['peers', null, '#etm-peers-error']
			];
			map.forEach(([key, inputSel, errSel]) => {
				const msg = session.fieldErrors && session.fieldErrors[key] ? session.fieldErrors[key] : null;
				const errEl = root.querySelector(errSel);
				const input = inputSel ? root.querySelector(inputSel) : null;
				if (input && msg) { setFieldError(input, errEl, msg); input.setAttribute('aria-describedby', ((input.getAttribute('aria-describedby') || '').split(' ').filter(x => x && x !== errSel.slice(1)).concat([errSel.slice(1)])).join(' ')); }
				else if (errEl && !msg && key !== 'newSecret') { /* leave hidden */ }
			});
		}

		function renderGeneralTab(session, doc) {
			const wrap = E('div');
			if (!doc) {
				wrap.appendChild(E('p', {}, _('TOML syntax error. Fix syntax before switching tabs.')));
				return wrap;
			}
			const identity = doc.network_identity || {};
			const flags = doc.flags || {};
			const labelInput = E('input', { id: 'etm-edit-label', class: 'cbi-input-text', type: 'text', maxlength: '60', autocomplete: 'off', value: session.label });
			if (session.fieldErrors && session.fieldErrors.label) { labelInput.setAttribute('aria-invalid', 'true'); }
			labelInput.addEventListener('input', () => {
				session.label = labelInput.value; session.validation = null;
				if (session.fieldErrors) delete session.fieldErrors.label;
				const slot = wrap.querySelector('#etm-edit-label-error');
				setFieldError(labelInput, slot, null);
				syncDirtyUi(session);
			});
			const hostnameInput = E('input', { id: 'etm-edit-hostname', class: 'cbi-input-text', type: 'text', maxlength: '128', autocomplete: 'off', value: doc.hostname != null ? '' + doc.hostname : '' });
			const syncHostname = () => {
				try {
					patchEditorDoc(session, d => { d.hostname = hostnameInput.value; });
					session.error = null;
				} catch (e) { session.error = _('The TOML document is not valid.'); }
				syncDirtyUi(session);
			};
			hostnameInput.addEventListener('input', syncHostname);
			hostnameInput.addEventListener('change', syncHostname);
			const netNameInput = E('input', { id: 'etm-edit-netname', class: 'cbi-input-text', type: 'text', maxlength: '128', autocomplete: 'off', value: identity.network_name != null ? '' + identity.network_name : '' });
			if (session.fieldErrors && session.fieldErrors.netname) netNameInput.setAttribute('aria-invalid', 'true');
			const syncNetName = () => {
				try {
					patchEditorDoc(session, d => { d.network_identity = d.network_identity || {}; d.network_identity.network_name = netNameInput.value; });
					session.error = null;
					const errEl = wrap.querySelector('#etm-edit-netname-error');
					if (netNameInput.value.trim()) {
						if (session.fieldErrors) delete session.fieldErrors.netname;
						setFieldError(netNameInput, errEl, null);
					} else {
						if (session.fieldErrors) session.fieldErrors.netname = _('EasyTier network name is required.');
						setFieldError(netNameInput, errEl, _('EasyTier network name is required.'));
					}
				} catch (e) { session.error = _('The TOML document is not valid.'); }
				syncDirtyUi(session);
			};
			netNameInput.addEventListener('input', syncNetName);
			netNameInput.addEventListener('change', syncNetName);
			const hasIdentity = !!(doc.network_identity && typeof doc.network_identity === 'object');
			const secretMode = E('select', { id: 'etm-edit-secret-mode', class: 'cbi-input-select' }, [
				E('option', { value: 'keep' }, _('Keep current secret')),
				E('option', { value: 'replace' }, _('Replace secret')),
				E('option', { value: 'clear', disabled: hasIdentity ? undefined : true }, _('Remove secret'))
			]);
			secretMode.value = session.secretPolicy;
			const newSecretWrap = E('div', { hidden: session.secretPolicy === 'replace' ? undefined : true });
			const newSecretInput = E('input', { id: 'etm-edit-new-secret', class: 'cbi-input-text', type: 'password', autocomplete: 'new-password', maxlength: '1024' });
			newSecretInput.value = session.newSecret || '';
			const showBtn = E('button', { class: 'btn cbi-button', type: 'button', click: ev => {
				const showing = newSecretInput.type === 'text';
				newSecretInput.type = showing ? 'password' : 'text';
				ev.currentTarget.textContent = showing ? _('Show') : _('Hide');
			} }, _('Show'));
			const genEditBtn = E('button', { class: 'btn cbi-button', id: 'etm-edit-gen-secret', type: 'button', click: () => {
				try {
					const nextSecret = generateRandomSecretHex();
					newSecretInput.value = nextSecret;
					session.newSecret = nextSecret;
					session.validation = null;
					if (session.fieldErrors) delete session.fieldErrors.newSecret;
					setFieldError(newSecretInput, wrap.querySelector('#etm-edit-new-secret-error'), null);
					syncDirtyUi(session);
				} catch (e) { notify(_('Error'), _('Could not generate a random secret in this browser.'), 'error'); }
			} }, _('Generate random secret'));
			newSecretWrap.appendChild(fieldRow(_('New network secret'), E('div', { class: 'etm-input-group' }, [newSecretInput, showBtn, genEditBtn]), { errorId: 'etm-edit-new-secret-error' }));
			if (session.fieldErrors && session.fieldErrors.newSecret) {
				const errSlot = newSecretWrap.querySelector('#etm-edit-new-secret-error');
				setFieldError(newSecretInput, errSlot, session.fieldErrors.newSecret);
			}
			newSecretInput.addEventListener('input', () => {
				session.newSecret = newSecretInput.value; session.validation = null;
				if (session.fieldErrors) delete session.fieldErrors.newSecret;
				setFieldError(newSecretInput, wrap.querySelector('#etm-edit-new-secret-error'), null);
				syncDirtyUi(session);
			});
			secretMode.addEventListener('change', () => {
				// Policy is non-destructive: session.source untouched until validate/save.
				session.secretPolicy = secretMode.value;
				session.validation = null;
				if (session.fieldErrors) delete session.fieldErrors.secretPolicy;
				renderEditor(); focusId('etm-edit-secret-mode');
			});
			const secretPolicyNote = E('div', {});
			if (!hasIdentity)
				secretPolicyNote.appendChild(E('p', { class: 'etm-muted' }, _('No [network_identity] section exists; there is no secret to remove.')));
			if (session.secretPolicy === 'clear' && hasIdentity)
				secretPolicyNote.appendChild(E('p', { class: 'etm-muted' }, _('Saving will remove [network_identity].network_secret from the active TOML configuration.')));
			// secretPolicy error text renders in the fieldRow slot (#etm-edit-secret-policy-error) via applyFieldErrors.
			const ipv4Input = E('input', { id: 'etm-edit-ipv4', class: 'cbi-input-text etm-input-md etm-mono-input', type: 'text', maxlength: '63', autocomplete: 'off', value: doc.ipv4 != null ? '' + doc.ipv4 : '' });
			if (session.fieldErrors && session.fieldErrors.ipv4) ipv4Input.setAttribute('aria-invalid', 'true');
			const syncIpv4 = () => {
				const val = ipv4Input.value.trim();
				const errEl = wrap.querySelector('#etm-edit-ipv4-error');
				try {
					patchEditorDoc(session, d => { d.ipv4 = val; });
					session.error = null;
				} catch (e) { session.error = _('The TOML document is not valid.'); }
				if (!validIPv4Prefix(val)) {
					if (session.fieldErrors) session.fieldErrors.ipv4 = _('Enter a valid IPv4/prefix (e.g. 10.250.4.1/24).');
					setFieldError(ipv4Input, errEl, _('Enter a valid IPv4/prefix (e.g. 10.250.4.1/24).'));
				} else {
					if (session.fieldErrors) delete session.fieldErrors.ipv4;
					setFieldError(ipv4Input, errEl, null);
				}
				syncDirtyUi(session);
			};
			ipv4Input.addEventListener('input', syncIpv4);
			ipv4Input.addEventListener('change', syncIpv4);
			const listenersText = Array.isArray(doc.listeners) ? doc.listeners.map(v => '' + v).join('\n') : '';
			const listenersInput = E('textarea', { id: 'etm-edit-listeners', class: 'cbi-input-textarea etm-peer-input', rows: '4', spellcheck: 'false' });
			listenersInput.value = listenersText;
			const syncListeners = () => {
				const lines = listenersInput.value.split(/\r?\n/).map(s => s.trim()).filter(Boolean);
				const errEl = wrap.querySelector('#etm-edit-listeners-error');
				try {
					patchEditorDoc(session, d => {
						if (lines.length) d.listeners = lines;
						else delete d.listeners;
					});
					session.error = null;
				} catch (e) { session.error = _('The TOML document is not valid.'); }
				if (!lines.every(validUri)) {
					if (session.fieldErrors) session.fieldErrors.listeners = _('Invalid listener URI. Use scheme://host:port (e.g. tcp://0.0.0.0:11010).');
					setFieldError(listenersInput, errEl, _('Invalid listener URI. Use scheme://host:port (e.g. tcp://0.0.0.0:11010).'));
				} else {
					if (session.fieldErrors) delete session.fieldErrors.listeners;
					setFieldError(listenersInput, errEl, null);
				}
				syncDirtyUi(session);
			};
			listenersInput.addEventListener('input', syncListeners);
			listenersInput.addEventListener('change', syncListeners);
			wrap.appendChild(fieldRow(_('Display name'), labelInput, { required: true, errorId: 'etm-edit-label-error' }));
			wrap.appendChild(fieldRow(_('Hostname'), hostnameInput, {}));
			wrap.appendChild(fieldRow(_('EasyTier network name'), netNameInput, { required: true, errorId: 'etm-edit-netname-error' }));
			wrap.appendChild(fieldRow(_('Network secret policy'), secretMode, { errorId: 'etm-edit-secret-policy-error' }));
			wrap.appendChild(secretPolicyNote);
			wrap.appendChild(newSecretWrap);
			wrap.appendChild(fieldRow(_('TUN IPv4 / prefix'), ipv4Input, { required: true, errorId: 'etm-edit-ipv4-error' }));
			wrap.appendChild(fieldRow(_('Listening URIs (one per line)'), listenersInput, { errorId: 'etm-edit-listeners-error' }));
			const strip = E('div', { class: 'etm-readonly-strip' }, [
				E('span', {}, 'id: ' + session.id),
				E('span', {}, 'dev_name: ' + (flags.dev_name != null ? '' + flags.dev_name : _('Unavailable'))),
				E('span', {}, 'rpc_port: ' + session.rpcPort),
				E('span', {}, 'generation: ' + session.generation),
				E('span', {}, 'revision: ' + session.revision)
			]);
			applyFieldErrors(wrap, session);
			wrap.appendChild(strip);
			return wrap;
		}

		function focusId(id) {
			requestAnimationFrame(() => { const n = editorEl.querySelector('#' + id); if (n) n.focus(); });
		}

		function peerProto(uri) {
			const m = ('' + uri).match(/^([a-zA-Z][a-zA-Z0-9+.-]*):\/\//);
			if (m) return m[1].toUpperCase();
			if (('' + uri).startsWith('wg:')) return 'WG';
			return _('Unknown');
		}

		function renderPeersTab(session, doc) {
			const wrap = E('div');
			if (session.fieldErrors && session.fieldErrors.peers)
				wrap.appendChild(E('div', { class: 'etm-field-error', id: 'etm-peers-error', role: 'alert' }, session.fieldErrors.peers));
			if (!doc) { wrap.appendChild(E('p', {}, _('TOML syntax error. Fix syntax before switching tabs.'))); return wrap; }
			const peers = Array.isArray(doc.peer) ? doc.peer : [];
			const headerChildren = [
				E('span', {}, _('Configured peers (%d)').replace('%d', '' + peers.length)),
				E('button', { class: 'btn cbi-button', click: () => { session.peerMode = session.peerMode === 'list' ? 'bulk' : 'list'; if (session.peerMode === 'bulk') { try { session.bulkText = (parseEditorDoc(session).peer || []).map(p => p.uri || '').join('\n'); } catch (e) { session.bulkText = ''; } } renderEditor(); } },
					session.peerMode === 'list' ? _('Bulk paste mode') : _('List mode'))
			];
			if (session.peerMode === 'list') headerChildren.push(E('button', { class: 'btn cbi-button cbi-button-add', click: () => {
				try { patchEditorDoc(session, d => { d.peer = Array.isArray(d.peer) ? d.peer : []; d.peer.push({ uri: '' }); }); }
				catch (e) { session.error = _('The TOML document is not valid.'); }
				renderEditor();
			} }, _('Add peer')));
			const header = E('div', { class: 'etm-subtoolbar' }, headerChildren);
			wrap.appendChild(header);
			if (session.peerMode === 'bulk') {
				const bulk = E('textarea', { id: 'etm-peer-bulk', class: 'cbi-input-textarea etm-peer-bulk', rows: '8', spellcheck: 'false' });
				bulk.value = session.bulkText || peers.map(p => p.uri || '').join('\n');
				bulk.addEventListener('input', () => { session.bulkText = bulk.value; });
				wrap.appendChild(E('p', { class: 'etm-muted' }, _('Enter one peer URI per line. Matching URIs automatically preserve extra peer fields and comments.')));
				wrap.appendChild(bulk);
				wrap.appendChild(E('div', { class: 'etm-footer-actions', style: 'margin-top:8px;' }, [
					E('button', { class: 'btn cbi-button', click: () => {
						if (!applyBulkPeers(session)) return;
						session.peerMode = 'list';
						renderEditor();
					} }, _('Switch to list mode'))
				]));
				return wrap;
			}
			if (!peers.length) {
				wrap.appendChild(E('div', { class: 'etm-empty-card' }, E('p', {}, _('No peers configured. Add a peer URI or leave empty for listen-only mode.'))));
				return wrap;
			}
			const list = E('div', { class: 'etm-peer-list' });
			peers.forEach((peer, idx) => {
				const uri = peer.uri != null ? '' + peer.uri : '';
				const hasExtra = Object.keys(peer).some(k => k !== 'uri');
				const peerErrId = 'etm-peer-uri-error-' + idx;
				const peerInvalid = !validUri(uri);
				const protoBadge = E('span', { class: 'etm-badge-proto' }, peerProto(uri));
				const input = E('input', { class: 'cbi-input-text etm-peer-uri', type: 'text', autocomplete: 'off', 'aria-label': _('Peer URI %d').replace('%d', '' + (idx + 1)), value: uri });
				const errEl = E('div', { class: 'etm-field-error', id: peerErrId, role: 'alert', hidden: peerInvalid ? undefined : true }, peerInvalid ? _('Invalid peer URI. Use scheme://host:port (e.g. tcp://198.51.100.10:11010).') : '');
				if (peerInvalid) { input.setAttribute('aria-invalid', 'true'); input.classList.add('cbi-input-invalid'); input.setAttribute('aria-describedby', peerErrId); }
				const syncPeerUri = () => {
					const val = input.value.trim();
					try {
						patchEditorDoc(session, d => {
							if (!Array.isArray(d.peer)) d.peer = [];
							if (!d.peer[idx]) d.peer[idx] = { uri: val };
							else d.peer[idx].uri = val;
						});
						session.error = null;
					} catch (e) { session.error = _('The TOML document is not valid.'); }
					protoBadge.textContent = peerProto(val);
					const invalidNow = !validUri(val);
					if (invalidNow) {
						setFieldError(input, errEl, _('Invalid peer URI. Use scheme://host:port (e.g. tcp://198.51.100.10:11010).'));
						input.setAttribute('aria-describedby', peerErrId);
					} else {
						setFieldError(input, errEl, null);
						input.removeAttribute('aria-describedby');
					}
					syncDirtyUi(session);
				};
				input.addEventListener('input', syncPeerUri);
				input.addEventListener('change', syncPeerUri);
				const rowChildren = [
					protoBadge,
					input
				];
				if (hasExtra) rowChildren.push(E('span', { class: 'etm-badge-extra' }, _('Extra fields preserved')));
				rowChildren.push(
					E('button', { class: 'btn cbi-button', 'aria-label': _('Move peer up'), title: _('Move peer up'), disabled: idx === 0 || undefined, click: () => { movePeer(session, idx, -1); } }, '↑'),
					E('button', { class: 'btn cbi-button', 'aria-label': _('Move peer down'), title: _('Move peer down'), disabled: idx === peers.length - 1 || undefined, click: () => { movePeer(session, idx, 1); } }, '↓'),
					E('button', { class: 'btn cbi-button cbi-button-negative', 'aria-label': _('Remove peer'), title: _('Remove peer'), click: () => {
						try { patchEditorDoc(session, d => { d.peer.splice(idx, 1); }); } catch (e) { session.error = _('The TOML document is not valid.'); }
						renderEditor();
					} }, _('Remove peer'))
				);
				const row = E('div', { class: 'etm-peer-row' }, rowChildren);
				row.appendChild(errEl);
				list.appendChild(row);
			});
			wrap.appendChild(list);
			return wrap;
		}

		function movePeer(session, idx, delta) {
			const j = idx + delta;
			try {
				patchEditorDoc(session, d => {
					const tmp = d.peer[idx];
					d.peer[idx] = d.peer[j];
					d.peer[j] = tmp;
				});
			} catch (e) { session.error = _('The TOML document is not valid.'); }
			renderEditor();
			requestAnimationFrame(() => {
				const inputs = editorEl.querySelectorAll('.etm-peer-uri');
				if (inputs[j]) inputs[j].focus();
			});
		}

		function applyBulkPeers(session) {
			const lines = (session.bulkText || '').split(/\r?\n/).map(s => s.trim()).filter(Boolean);
			if (!lines.every(validUri)) {
				session.error = _('Invalid peer URI. Use scheme://host:port (e.g. tcp://198.51.100.10:11010).');
				renderEditor();
				return false;
			}
			try {
				patchEditorDoc(session, d => {
					const original = Array.isArray(d.peer) ? d.peer : [];
					const queues = new Map();
					original.forEach(p => {
						const key = p.uri != null ? '' + p.uri : '';
						if (!queues.has(key)) queues.set(key, []);
						queues.get(key).push(p);
					});
					d.peer = lines.map(uri => {
						const q = queues.get(uri);
						return q && q.length ? q.shift() : { uri: uri };
					});
				});
				session.error = null;
				return true;
			} catch (e) {
				session.error = _('The TOML document is not valid.');
				renderEditor();
				return false;
			}
		}

		function aclProtocolLabel(code) {
			if (code == null || code === '') return '';
			const labels = {
				0: _('Unspecified (0)'),
				1: _('TCP (1)'),
				2: _('UDP (2)'),
				3: _('ICMP (3)'),
				4: _('ICMPv6 (4)'),
				5: _('Any (5)')
			};
			const key = typeof code === 'number' ? code : (/^\d+$/.test('' + code) ? Number(code) : null);
			if (key != null && Object.prototype.hasOwnProperty.call(labels, key)) return labels[key];
			return '' + code;
		}

		function renderAclTab(session, doc) {
			const wrap = E('div');
			if (!doc) { wrap.appendChild(E('p', {}, _('TOML syntax error. Fix syntax before switching tabs.'))); return wrap; }
			const intro = E('div', { class: 'etm-subtoolbar' }, [
				E('span', { class: 'etm-muted' }, _('Manage enabled state and default action for each ACL chain. Detailed rules are shown read-only; edit them in the Advanced TOML tab.')),
				E('button', { class: 'btn cbi-button', click: () => switchTab(session, 'toml') }, _('Edit rules in Advanced TOML'))
			]);
			wrap.appendChild(intro);
			const chains = doc.acl && doc.acl.acl_v1 && Array.isArray(doc.acl.acl_v1.chains) ? doc.acl.acl_v1.chains : [];
			if (!chains.length) {
				wrap.appendChild(E('div', { class: 'etm-empty-card' }, E('p', {}, _('No ACL chains are configured in this TOML document. Add [[acl.acl_v1.chains]] in Advanced TOML.'))));
				return wrap;
			}
			const grid = E('div', { class: 'etm-acl-grid' });
			chains.forEach((chain, idx) => {
				const titleKey = chain.chain_type === 1 ? _('Inbound chain (type 1, %s)') : chain.chain_type === 2 ? _('Outbound chain (type 2, %s)') : _('Forward chain (type 3, %s)');
				const title = titleKey.replace('%s', chain.name != null ? '' + chain.name : ('chain-' + (idx + 1)));
				const enabledCb = E('input', { type: 'checkbox', id: 'etm-acl-enabled-' + idx, checked: chain.enabled === true || undefined });
				enabledCb.addEventListener('change', () => {
					try { patchEditorDoc(session, d => { d.acl.acl_v1.chains[idx].enabled = enabledCb.checked; }); }
					catch (e) { session.error = _('The TOML document is not valid.'); }
					renderEditor(); focusId('etm-acl-enabled-' + idx);
				});
				const actionSel = E('select', { id: 'etm-acl-action-' + idx, class: 'cbi-input-select' }, [
					E('option', { value: '1' }, _('Allow (1)')),
					E('option', { value: '2' }, _('Deny (2)'))
				]);
				const known = chain.default_action === 1 || chain.default_action === 2;
				if (!known) actionSel.appendChild(E('option', { value: '' + chain.default_action }, _('Keep unknown value (%s)').replace('%s', '' + chain.default_action)));
				actionSel.value = '' + chain.default_action;
				actionSel.addEventListener('change', () => {
					if (!known && actionSel.value === ('' + chain.default_action)) return;
					try { patchEditorDoc(session, d => { d.acl.acl_v1.chains[idx].default_action = Number(actionSel.value); }); }
					catch (e) { session.error = _('The TOML document is not valid.'); }
					renderEditor(); focusId('etm-acl-action-' + idx);
				});
				let rulesNode;
				const rules = Array.isArray(chain.rules) ? chain.rules : [];
				if (!rules.length) {
					rulesNode = E('div', { class: 'etm-muted' }, _('No explicit rules: default action applies to all traffic.'));
				}
				else {
					const thead = E('thead', {}, E('tr', {}, [
						E('th', { scope: 'col' }, _('Enabled')),
						E('th', { scope: 'col' }, _('Rule name')),
						E('th', { scope: 'col' }, _('Priority')),
						E('th', { scope: 'col' }, _('Protocol')),
						E('th', { scope: 'col' }, _('Source IPs')),
						E('th', { scope: 'col' }, _('Destination IPs')),
						E('th', { scope: 'col' }, _('Source ports')),
						E('th', { scope: 'col' }, _('Ports')),
						E('th', { scope: 'col' }, _('Stateful')),
						E('th', { scope: 'col' }, _('Action'))
					]));
					const tbody = E('tbody');
					const fmtList = v => (Array.isArray(v) && v.length ? v.join(', ') : '*');
					rules.forEach(r => {
						const ruleEnabled = r.enabled !== false;
						const actText = r.action === 1 ? _('Allow (1)') : r.action === 2 ? _('Deny (2)') : '' + r.action;
						const descText = (typeof r.description === 'string' && r.description.trim()) ? r.description.trim() : null;
						const nameChildren = [E('div', { class: 'etm-mono' }, r.name != null ? '' + r.name : '')];
						if (descText) nameChildren.push(E('div', { class: 'etm-acl-rule-desc etm-muted' }, descText));
						const statefulText = r.stateful === true ? _('Yes') : (r.stateful === false ? _('No') : '—');
						tbody.appendChild(E('tr', { class: ruleEnabled ? undefined : 'etm-acl-rule-disabled' }, [
							E('td', { 'data-title': _('Enabled') }, E('span', { class: 'etm-badge ' + (ruleEnabled ? 'etm-badge-ready' : 'etm-badge-stopped') }, ruleEnabled ? _('Yes') : _('No'))),
							E('td', { 'data-title': _('Rule name'), title: descText || undefined }, nameChildren),
							E('td', { 'data-title': _('Priority'), class: 'etm-mono' }, r.priority != null ? '' + r.priority : ''),
							E('td', { 'data-title': _('Protocol'), class: 'etm-mono etm-nowrap' }, aclProtocolLabel(r.protocol)),
							E('td', { 'data-title': _('Source IPs'), class: 'etm-mono' }, fmtList(r.source_ips)),
							E('td', { 'data-title': _('Destination IPs'), class: 'etm-mono' }, fmtList(r.destination_ips)),
							E('td', { 'data-title': _('Source ports'), class: 'etm-mono' }, fmtList(r.source_ports)),
							E('td', { 'data-title': _('Ports'), class: 'etm-mono' }, fmtList(r.ports)),
							E('td', { 'data-title': _('Stateful') }, statefulText),
							E('td', { 'data-title': _('Action'), class: 'etm-nowrap' }, actText)
						]));
					});
					rulesNode = E('div', { class: 'etm-diag-table-scroll' }, E('table', { class: 'table etm-diag-table etm-diag-table--acl etm-responsive-table' }, [thead, tbody]));
				}
				const card = E('section', { class: 'etm-acl-card' }, [
					E('div', { class: 'etm-acl-card-header' }, [
						E('strong', {}, title),
						E('div', { class: 'etm-acl-controls' }, [
							E('label', { for: 'etm-acl-enabled-' + idx }, [_('Enable chain') + ' ', enabledCb]),
							E('label', {}, [_('Default action') + ' ', actionSel])
						])
					]),
					E('div', { class: 'etm-acl-card-body' }, rulesNode)
				]);
				grid.appendChild(card);
			});
			wrap.appendChild(grid);
			return wrap;
		}

		function updateTomlSizeIndicator(el, bytes) {
			if (!el) return;
			el.textContent = _('Size: %s / 65,536 bytes').replace('%s', '' + bytes.toLocaleString('en-US'));
			el.classList.toggle('etm-size-warn', bytes >= 57344 && bytes <= 65536);
			el.classList.toggle('etm-size-error', bytes > 65536);
		}

		function jumpTomlToLine(lineNumber) {
			if (!Number.isInteger(lineNumber) || lineNumber < 1) return;
			requestAnimationFrame(() => {
				const ta = editorEl.querySelector('#etm-toml-source');
				const gutter = editorEl.querySelector('#etm-toml-gutter');
				if (!ta) return;
				const lines = ta.value.split('\n');
				const clamped = Math.min(lineNumber, Math.max(1, lines.length));
				let offset = 0;
				for (let i = 0; i < clamped - 1; i++) offset += lines[i].length + 1;
				ta.focus();
				try { ta.setSelectionRange(offset, offset); } catch (e) {}
				const computed = window.getComputedStyle(ta);
				const lineHeight = parseFloat(computed.lineHeight) || 19.4;
				const targetScroll = Math.max(0, (clamped - 3) * lineHeight);
				ta.scrollTop = targetScroll;
				if (gutter) gutter.scrollTop = targetScroll;
			});
		}

		function renderTomlTab(session, doc, parseLine) {
			const wrap = E('div');
			const notice = E('div', { class: 'etm-banner etm-banner-privacy', role: 'note' },
				_('Security notice: this editor contains plaintext network secrets. Leaving the page, closing the editor, saving, or turning on privacy mode clears browser memory.'));
			const effDisplay = (session.secretPolicy === 'keep') ? session.source : (() => { try { const e2 = effectiveSourceForSave(session); return e2 && e2.source ? e2.source : session.source; } catch (err) { return session.source; } })();
			const byteCount = E('span', { class: 'etm-muted etm-mono', id: 'etm-toml-size' });
			updateTomlSizeIndicator(byteCount, utf8Bytes(effDisplay));
			const expandBtn = E('button', { class: 'cbi-button', id: 'etm-toml-expand', 'aria-label': session.fullscreen ? _('Exit fullscreen') : _('Expand fullscreen'), click: ev => toggleTomlFullscreen(session, !session.fullscreen, ev.currentTarget) },
				session.fullscreen ? _('Exit fullscreen') : _('Expand fullscreen'));
			const meta = E('div', { class: 'etm-toml-meta' }, [byteCount, expandBtn]);
			const gutter = E('div', { class: 'etm-toml-gutter', 'aria-hidden': 'true', id: 'etm-toml-gutter' });
			const textarea = E('textarea', {
				id: 'etm-toml-source', class: 'cbi-input-textarea etm-toml-textarea etm-toml-editor', spellcheck: 'false',
				'aria-label': _('Advanced TOML'), rows: '22'
			});
			textarea.value = effDisplay;
			const activeErrorLine = (Number.isInteger(parseLine) && parseLine > 0) ? parseLine :
				((Number.isInteger(session.parseErrorLine) && session.parseErrorLine > 0) ? session.parseErrorLine : null);
			if (activeErrorLine) textarea.setAttribute('aria-invalid', 'true');
			const syncGutter = () => {
				const n = textarea.value.split('\n').length;
				while (gutter.childElementCount < n) gutter.appendChild(E('div', {}, '' + (gutter.childElementCount + 1)));
				while (gutter.childElementCount > n) gutter.lastChild.remove();
				const errLine = (Number.isInteger(session.parseErrorLine) && session.parseErrorLine > 0) ? session.parseErrorLine :
					((Number.isInteger(parseLine) && parseLine > 0 && !session._tomlEditedSinceError) ? parseLine : null);
				for (let i = 0; i < gutter.childElementCount; i++) {
					gutter.children[i].classList.toggle('etm-gutter-error', errLine === i + 1);
				}
				gutter.scrollTop = textarea.scrollTop;
			};
			syncGutter();
			textarea.addEventListener('input', () => {
				if (session.secretPolicy !== 'keep') { session.secretPolicy = 'keep'; session.newSecret = ''; }
				session.source = textarea.value;
				session.validation = null;
				session.parseErrorLine = null;
				session._tomlEditedSinceError = true;
				textarea.removeAttribute('aria-invalid');
				updateTomlSizeIndicator(byteCount, utf8Bytes(session.source));
				syncGutter();
				syncDirtyUi(session);
			});
			textarea.addEventListener('scroll', () => { gutter.scrollTop = textarea.scrollTop; });
			textarea.addEventListener('keydown', ev => {
				if (ev.key === 'Tab' && !ev.shiftKey && textarea.selectionStart === textarea.selectionEnd) {
					ev.preventDefault();
					ev.stopPropagation();
					const start = textarea.selectionStart;
					textarea.setRangeText('  ', start, textarea.selectionEnd, 'end');
					textarea.dispatchEvent(new Event('input'));
				}
			});
			const shell = E('div', { class: 'etm-toml-shell' }, [gutter, textarea]);
			const inner = E('div', {}, [notice, meta, shell]);
			if (session.fullscreen) {
				const backdrop = E('div', { class: 'etm-toml-backdrop', 'aria-hidden': 'true', click: ev => toggleTomlFullscreen(session, false, ev.currentTarget) });
				const dialog = E('div', { class: 'etm-toml-fullscreen', role: 'dialog', 'aria-modal': 'true', 'aria-label': _('Advanced TOML') }, inner);
				wrap.appendChild(backdrop);
				wrap.appendChild(dialog);
			}
			else {
				wrap.appendChild(inner);
			}
			return wrap;
		}

		let fullscreenSaved = null;
		let fullscreenTracked = []; // {node, inert, ariaHidden} for every node THIS feature touched

		function fsRecord(node) {
			if (!node) return null;
			let rec = fullscreenTracked.find(r => r.node === node);
			if (rec) return rec;
			if (fullscreenSaved) {
				const outer = fullscreenSaved.find(r => r.node === node);
				if (outer) { rec = outer; fullscreenTracked.push(rec); return rec; }
			}
			rec = {
				node: node,
				inert: node.hasAttribute('inert') ? node.getAttribute('inert') : null,
				ariaHidden: node.getAttribute('aria-hidden')
			};
			fullscreenTracked.push(rec);
			return rec;
		}

		function fsIsolate(node) {
			if (!node) return;
			fsRecord(node);
			node.setAttribute('inert', '');
			node.setAttribute('aria-hidden', 'true');
		}

		function collectBackgroundIsolation() {
			const dialog = editorEl.querySelector('.etm-toml-fullscreen');
			const targets = new Set();
			const add = node => { if (node && node !== dialog && !(dialog && dialog.contains(node)) && !(dialog && node.contains(dialog))) targets.add(node); };
			document.querySelectorAll('body > *').forEach(n => add(n));
			['#maincontent', '.luci-header', 'header', 'footer', '#etm-root'].forEach(sel => document.querySelectorAll(sel).forEach(n => add(n)));
			if (rootEl) add(rootEl);
			add(overviewEl);
			// editorEl itself contains dialog: never isolate whole editorEl; isolate its explicit children instead.
			if (!fullscreenSaved) {
				fullscreenSaved = Array.from(targets).map(node => ({
					node: node,
					inert: node.hasAttribute('inert') ? node.getAttribute('inert') : null,
					ariaHidden: node.getAttribute('aria-hidden')
				}));
				fullscreenSaved.forEach(r => { if (!fullscreenTracked.includes(r)) fullscreenTracked.push(r); });
			}
		}

		function applyFullscreenIsolation(on) {
			if (on) {
				collectBackgroundIsolation();
				const dialog = editorEl.querySelector('.etm-toml-fullscreen');
				if (fullscreenSaved) fullscreenSaved.forEach(rec => {
					const node = rec.node;
					if (dialog && (node === dialog || dialog.contains(node) || node.contains(dialog))) return;
					node.setAttribute('inert', '');
					node.setAttribute('aria-hidden', 'true');
				});
				// Explicit editor siblings: tracked via fsRecord before touching.
				[editorEl.querySelector('.etm-workspace-header'), editorEl.querySelector('.etm-tabbar'),
				 editorEl.querySelector('.etm-workspace-footer'), editorEl.querySelector('.etm-conflict-panel')].forEach(n => fsIsolate(n));
				const panel = editorEl.querySelector('.etm-tabpanel');
				if (panel) {
					fsIsolate(panel);
					// panel itself stays recorded; dialog lives inside panel subtree so un-isolate panel but isolate non-dialog children wrappers.
					const prec = fullscreenTracked.find(r => r.node === panel);
					if (prec) { panel.removeAttribute('inert'); panel.removeAttribute('aria-hidden'); if (prec.inert != null) panel.setAttribute('inert', prec.inert); if (prec.ariaHidden != null) panel.setAttribute('aria-hidden', prec.ariaHidden); }
					Array.from(panel.children).forEach(child => {
						if (!child.querySelector || !child.querySelector('.etm-toml-fullscreen')) fsIsolate(child);
					});
				}
			}
			else {
				// Restore ONLY nodes this feature touched, to exact prior values.
				fullscreenTracked.forEach(rec => {
					if (rec.inert == null) rec.node.removeAttribute('inert'); else rec.node.setAttribute('inert', rec.inert);
					if (rec.ariaHidden == null) rec.node.removeAttribute('aria-hidden'); else rec.node.setAttribute('aria-hidden', rec.ariaHidden);
				});
				fullscreenTracked = [];
				fullscreenSaved = null;
			}
		}

		function toggleTomlFullscreen(session, next, triggerEl) {
			const textarea = editorEl.querySelector('#etm-toml-source');
			const preserve = textarea ? { start: textarea.selectionStart, end: textarea.selectionEnd, top: textarea.scrollTop, left: textarea.scrollLeft } : null;
			if (session.fullscreen === next) return;
			session.fullscreen = next;
			renderEditor();
			applyFullscreenIsolation(next);
			requestAnimationFrame(() => {
				const ta = editorEl.querySelector('#etm-toml-source');
				// Mockup focuses textarea on enter/exit (selection/scroll restored below).
				if (ta) ta.focus();
				if (ta && preserve) {
					try { ta.setSelectionRange(preserve.start, preserve.end); } catch (e) {}
					ta.scrollTop = preserve.top; ta.scrollLeft = preserve.left;
				}
				if (ta) { const g = editorEl.querySelector('#etm-toml-gutter'); if (g) g.scrollTop = ta.scrollTop; }
			});
		}

		function parseSourceLine(text) {
			try { TOML.parse(text, { integersAsBigInt: 'asNeeded' }); return null; }
			catch (e) { return (e && Number.isInteger(e.line) && e.line > 0) ? e.line : 0; }
		}

		function effectiveSourceForSave(session) {
			const ownLine = parseSourceLine(session.source);
			if (ownLine != null) return { parseErrorLine: ownLine };
			if (session.secretPolicy === 'replace') {
				if (!session.newSecret || !session.newSecret.trim()) return { error: _('Network secret is required and cannot be blank.') };
				try {
					const doc = parseEditorDoc(session);
					doc.network_identity = doc.network_identity || {};
					doc.network_identity.network_secret = session.newSecret;
					const next = TOML.patch(session.source, doc);
					const line = parseSourceLine(next);
					if (line != null) return { parseErrorLine: line };
					return { source: next };
				} catch (e) { return { error: _('The TOML document is not valid.') }; }
			}
			if (session.secretPolicy === 'clear' && !parseEditorDoc(session).network_identity) return { source: session.source };
			if (session.secretPolicy === 'clear') {
				try {
					const doc = parseEditorDoc(session);
					if (doc.network_identity) delete doc.network_identity.network_secret;
					const next = TOML.patch(session.source, doc);
					const line = parseSourceLine(next);
					if (line != null) return { parseErrorLine: line };
					return { source: next };
				} catch (e) { return { error: _('The TOML document is not valid.') }; }
			}
			return { source: session.source };
		}

		function blockOnParseError(session, eff) {
			session.parseErrorLine = eff.parseErrorLine || 1;
			session._tomlEditedSinceError = false;
			session.error = null;
			renderEditor();
			const ta = editorEl.querySelector('#etm-toml-source');
			if (ta) { ta.focus(); ta.setAttribute('aria-invalid', 'true'); }
			jumpTomlToLine(session.parseErrorLine);
			return true;
		}

		async function onEditorValidate(session) {
			if (!writeGuard() || state.validating || state.applying || state.reloadingLatest) return;
			const eff = effectiveSourceForSave(session);
			if (eff.parseErrorLine != null) { routeToFirstError(session, { parseErrorLine: eff.parseErrorLine || 1 }); return; }
			const local = validateEditorLocally(session);
			if (local.parseErrorLine != null) { routeToFirstError(session, local); return; }
			if (!local.ok) { session.error = null; routeToFirstError(session, local); return; }
			if (eff.error) { session.error = eff.error; renderEditor(); return; }
			if (utf8Bytes(eff.source) > 65536) { session.error = _('TOML document exceeds the 65,536-byte UTF-8 limit.'); renderEditor(); return; }
			state.validating = true;
			renderEditor();
			const epoch = state.viewEpoch;
			let backendErrorLine = null;
			try {
				const result = await rpcApi.validate(session.id, eff.source, session.rpcPort, session.generation, session.revision);
				if (epoch !== state.viewEpoch || state.privacy || state.editor !== session) return;
				assertResult(result);
				session.validation = { source: eff.source, label: session.label };
				session.error = null;
				session.conflict = null;
				session.parseErrorLine = null;
				notifySuccess(_('Validation passed. No saved configuration was changed.'));
			} catch (e) {
				if (epoch === state.viewEpoch && state.editor === session) {
					if (e && e.rpcFailure && (e.rpcFailure.code === 'revision_conflict' || e.rpcFailure.code === 'generation_mismatch')) {
						session.conflict = e.rpcFailure;
						session.error = errorText(e.rpcFailure);
						markStaleRow(session.id);
					}
					else session.error = e && e.rpcFailure ? errorText(e.rpcFailure) : _('The request could not be completed.');
					if (e && e.rpcFailure && e.rpcFailure.details && Number.isInteger(e.rpcFailure.details.line) && e.rpcFailure.details.line > 0) {
						backendErrorLine = e.rpcFailure.details.line;
						session.parseErrorLine = backendErrorLine;
						session._tomlEditedSinceError = false;
						session.tab = 'toml';
					}
					reportCaught(e);
				}
			}
			finally {
				state.validating = false;
				if (state.editor === session) {
					renderEditor();
					if (backendErrorLine) jumpTomlToLine(backendErrorLine);
				}
			}
		}

		async function onEditorSave(session) {
			if (!writeGuard() || state.applying || state.validating || state.reloadingLatest) return;
			const eff = effectiveSourceForSave(session);
			if (eff.parseErrorLine != null) { routeToFirstError(session, { parseErrorLine: eff.parseErrorLine || 1 }); return; }
			const local2 = validateEditorLocally(session);
			if (local2.parseErrorLine != null) { routeToFirstError(session, local2); return; }
			if (!local2.ok) { session.error = null; routeToFirstError(session, local2); return; }
			if (eff.error) { session.error = eff.error; renderEditor(); return; }
			if (utf8Bytes(eff.source) > 65536) { session.error = _('TOML document exceeds the 65,536-byte UTF-8 limit.'); renderEditor(); return; }
			state.applying = true;
			renderEditor();
			const epoch = state.viewEpoch;
			let backendErrorLine = null;
			try {
				const result = await rpcApi.apply(session.id, eff.source, session.label, session.generation, session.revision);
				if (epoch !== state.viewEpoch || state.privacy || state.editor !== session) return;
				assertResult(result);
				const wasReplace = session.secretPolicy === 'replace';
				session.newSecret = '';
				if (result.unchanged) {
					notifySuccess(_('No changes detected. Revision was not incremented and the instance was not restarted.'));
					bumpEpoch();
					markStaleRow(session.id);
					clearEditorSession();
					await refreshList(true);
					return;
				}
				if (wasReplace) { /* secret now in active; clear input already done */ }
				notifySuccess(session.enabled ? _('Configuration saved and applied.') : _('Configuration saved.'));
				bumpEpoch();
				markStaleRow(session.id);
				clearEditorSession();
				await refreshList(true);
			} catch (e) {
				if (epoch === state.viewEpoch && state.editor === session) {
					if (e && e.rpcFailure) {
						session.error = errorText(e.rpcFailure);
						if (e.rpcFailure.code === 'revision_conflict' || e.rpcFailure.code === 'generation_mismatch') {
							session.conflict = e.rpcFailure;
							markStaleRow(session.id);
						}
						if (e.rpcFailure.details && Number.isInteger(e.rpcFailure.details.line) && e.rpcFailure.details.line > 0) {
							backendErrorLine = e.rpcFailure.details.line;
							session.parseErrorLine = backendErrorLine;
							session._tomlEditedSinceError = false;
							session.tab = 'toml';
						}
						if (e.rpcFailure.code === 'runtime_not_ready' && e.rpcFailure.details && e.rpcFailure.details.rollback_completed === true)
							notify(_('Error'), _('Apply failed: the new configuration did not become ready. The previous configuration and running state were restored, and your edits were kept.'), 'error');
					}
					else session.error = _('The request could not be completed.');
					reportCaught(e);
				}
			}
			finally {
				state.applying = false;
				if (state.editor === session) {
					renderEditor();
					if (backendErrorLine) jumpTomlToLine(backendErrorLine);
				}
			}
		}

		function confirmReloadLatest(session, triggerEl) {
			confirmModal({
				title: _('Reload latest configuration'),
				bodyText: _('Reloading the latest configuration from the router will discard your unsaved local edits.'),
				confirmLabel: _('Reload latest'),
				triggerEl: triggerEl,
				onConfirm: async () => {
					const epoch = ++state.viewEpoch;
					const id = session.id;
					state.reloadingLatest = true;
					if (state.editor === session) renderEditor();
					let failure = null;
					let applied = false;
					const stale = () => epoch !== state.viewEpoch || state.privacy || state.editor !== session;
					try {
						let listResult;
						try { listResult = await rpcApi.list(); }
						catch (e) {
							if (stale()) return;
							markStaleRow(id);
							failure = e && e.rpcFailure ? e.rpcFailure : null;
							if (failure) { session.error = errorText(failure); notifyErrorResult(failure); }
							else { session.error = _('The request could not be completed.'); reportCaught(e); }
							return;
						}
						if (stale()) return;
						if (!listResult || listResult.ok === false || !Array.isArray(listResult.instances)) {
							failure = listResult || { code: 'operation_failed' };
						} else {
							const freshRow = listResult.instances.find(n => n && n.id === id);
							if (!freshRow) failure = { code: 'network_not_found' };
							else if (!freshRow.generation || !(freshRow.revision >= 1)) failure = { code: 'invalid_network_metadata' };
							else {
								let sourceResult;
								try { sourceResult = await rpcApi.getSource(id); }
								catch (e) {
									if (stale()) return;
									markStaleRow(id);
									failure = e && e.rpcFailure ? e.rpcFailure : null;
									if (failure) { session.error = errorText(failure); notifyErrorResult(failure); }
									else { session.error = _('The request could not be completed.'); reportCaught(e); }
									return;
								}
								if (stale()) return;
								if (!sourceResult || sourceResult.ok !== true) {
									failure = sourceResult || { code: 'operation_failed' };
								} else if (sourceResult.generation !== freshRow.generation ||
										sourceResult.revision !== freshRow.revision ||
										sourceResult.rpc_port !== freshRow.rpc_port ||
										sourceResult.enabled !== freshRow.enabled ||
										sourceResult.label !== freshRow.label) {
									failure = { _uiMessage: _('The network changed again while reloading the latest configuration. Reload latest and try again.') };
								} else {
									applyListResult(listResult);
									session.source = sourceResult.source; session.baseSource = sourceResult.source;
									session.label = sourceResult.label; session.baseLabel = sourceResult.label;
									session.enabled = sourceResult.enabled; session.rpcPort = sourceResult.rpc_port;
									session.generation = sourceResult.generation; session.revision = sourceResult.revision;
									session.running = freshRow.running === true;
									session.local_ready = freshRow.local_ready === true;
									session.readiness_code = freshRow.readiness_code || null;
									session.rowDev = freshRow.dev_name || null;
									session.rowIpv4 = freshRow.ipv4 || null;
									session.newSecret = ''; session.secretPolicy = 'keep';
									session.conflict = null; session.error = null; session.validation = null;
									session.parseErrorLine = null; session.fieldErrors = {};
									session.peerMode = 'list'; session.bulkText = '';
									delete state.staleIds[id];
									applied = true;
								}
							}
						}
						if (!applied) {
							markStaleRow(id);
							if (failure) {
								session.error = errorText(failure);
								if (failure._uiMessage) notify(_('Error'), failure._uiMessage, 'error');
								else notifyErrorResult(failure);
							}
						} else {
							notifySuccess(_('Loaded latest configuration.'));
						}
					} finally {
						if (state.editor === session) {
							state.reloadingLatest = false;
							if (!stale()) renderEditor();
						}
					}
				}
			});
		}

		function confirmCopyToml(session, triggerEl) {
			confirmModal({
				title: _('Copy TOML with plaintext secrets'),
				bodyText: _('The copied TOML contains plaintext network secrets. Only copy it to a trusted location and clear your clipboard afterward.'),
				confirmLabel: _('Copy my TOML'),
				triggerEl: triggerEl,
				onConfirm: async () => {
					const eff = effectiveSourceForSave(session);
					if (eff.parseErrorLine != null) { blockOnParseError(session, eff); return; }
					if (eff.error) { session.error = eff.error; renderEditor(); return; }
					try { await copyText(eff.source); notifySuccess(_('Current TOML copied to clipboard.')); }
					catch (e) { reportCaught(e); }
				}
			});
		}

		// ---- Diagnostics ----
		function isLocalPeerCost(cost) {
			if (cost == null || cost === '' || cost === 0 || cost === '0') return true;
			return String(cost).trim().toLowerCase() === 'local';
		}

		function isP2pPeerCost(cost) {
			if (cost === 1 || cost === '1') return true;
			return String(cost || '').trim().toLowerCase() === 'p2p';
		}

		function formatLossRate(value) {
			if (value == null || value === '') return null;
			if (typeof value === 'string') {
				const trimmed = value.trim();
				if (!trimmed || trimmed === '-') return null;
				if (trimmed.endsWith('%')) {
					const num = Number(trimmed.slice(0, -1).trim());
					if (!Number.isFinite(num) || num < 0) return trimmed;
					return num.toFixed(1) + '%';
				}
				const parsed = Number(trimmed);
				if (!Number.isFinite(parsed) || parsed < 0) return trimmed;
				const pct = parsed <= 1 ? parsed * 100 : parsed;
				return pct.toFixed(1) + '%';
			}
			if (typeof value === 'number' && Number.isFinite(value) && value >= 0) {
				const pct = value <= 1 ? value * 100 : value;
				return pct.toFixed(1) + '%';
			}
			return '' + value;
		}

		function formatByteKv(label, value) {
			const fmt = formatByteCount(value);
			if (fmt) return [label, fmt.text, fmt.raw + ' B'];
			return [label, value];
		}

		function formatByteCell(value) {
			const fmt = formatByteCount(value);
			if (fmt) return { text: fmt.text, title: fmt.raw + ' B' };
			return value;
		}

		function formatCostCell(cost) {
			if (cost == null || cost === '') return null;
			if (isLocalPeerCost(cost)) return { node: E('span', { class: 'etm-badge etm-badge-stopped' }, _('Local')) };
			if (isP2pPeerCost(cost)) return { node: E('span', { class: 'etm-badge etm-badge-ready' }, _('P2P')) };
			return { node: E('span', { class: 'etm-badge etm-badge-warn' }, _('Relay (%s)').replace('%s', '' + cost)) };
		}

		function kvGrid(items) {
			const grid = E('div', { class: 'etm-kv-grid' });
			items.forEach(([k, v, title]) => {
				const missing = v == null || v === '';
				grid.appendChild(E('div', { class: 'etm-kv-item' }, [
					E('div', { class: 'etm-kv-key' }, k),
					E('div', { class: 'etm-kv-val' + (missing ? ' etm-kv-unavailable' : ''), title: title || undefined }, missing ? _('Unavailable') : '' + v)
				]));
			});
			return grid;
		}

		function diagTable(headers, rows, modClass) {
			const thead = E('thead', {}, E('tr', {}, headers.map(h => E('th', { scope: 'col' }, h))));
			const tbody = E('tbody');
			rows.forEach(cells => {
				const tr = E('tr', {}, headers.map((h, i) => {
					const cell = cells[i];
					if (cell && typeof cell === 'object' && !Array.isArray(cell)) {
						if (cell.node) return E('td', { 'data-title': h, class: cell.cls || 'etm-nowrap', title: cell.title || undefined }, cell.node);
						return E('td', { 'data-title': h, class: cell.cls || 'etm-mono', title: cell.title || undefined }, cell.text == null ? _('Unavailable') : '' + cell.text);
					}
					return E('td', { 'data-title': h, class: 'etm-mono' }, cell == null ? _('Unavailable') : '' + cell);
				}));
				tbody.appendChild(tr);
			});
			const table = E('table', { class: 'table etm-diag-table etm-responsive-table' + (modClass ? ' ' + modClass : '') }, [thead, tbody]);
			return E('div', { class: 'etm-diag-table-scroll' }, table);
		}

		function diagSection(title, bodyNode, openDefault, secId) {
			const det = E('details', { class: 'etm-diag-section', open: openDefault ? true : undefined, 'data-sec': secId });
			det.appendChild(E('summary', {}, title));
			const bodyWrap = E('div', { class: 'etm-diag-body' });
			bodyWrap.appendChild(bodyNode);
			det.appendChild(bodyWrap);
			return det;
		}

		function buildDiagSummaryStrip(data, sectionsHost) {
			const allPeers = Array.isArray(data.peers) ? data.peers : [];
			const remotePeers = allPeers.filter(p => !isLocalPeerCost(p && p.cost));
			const p2pCount = remotePeers.filter(p => isP2pPeerCost(p && p.cost)).length;
			const relayCount = remotePeers.length - p2pCount;
			const routeCount = Array.isArray(data.routes) ? data.routes.length : 0;
			const failedCount = Array.isArray(data.diagnostic_errors) ? data.diagnostic_errors.length : 0;
			const kpiCard = (label, value, isErr) => E('div', { class: 'etm-diag-kpi' + (isErr ? ' etm-diag-kpi-error' : '') }, [
				E('div', { class: 'etm-diag-kpi-label' }, label),
				E('div', { class: 'etm-diag-kpi-val' }, value)
			]);
			const kpiStrip = E('div', { class: 'etm-diag-kpi-strip' }, [
				kpiCard(_('Peers'), '' + remotePeers.length, false),
				kpiCard(_('P2P / Relay'), p2pCount + ' / ' + relayCount, false),
				kpiCard(_('Routes'), '' + routeCount, false),
				kpiCard(_('Failed queries'), '' + failedCount, failedCount > 0)
			]);
			const toolbar = E('div', { class: 'etm-diag-controls' }, [
				E('button', { type: 'button', class: 'btn cbi-button', id: 'etm-diag-expand-all', click: () => {
					sectionsHost.querySelectorAll('details[data-sec]').forEach(d => { d.open = true; });
				} }, _('Expand all')),
				E('button', { type: 'button', class: 'btn cbi-button', id: 'etm-diag-collapse-all', click: () => {
					sectionsHost.querySelectorAll('details[data-sec]').forEach(d => { d.open = false; });
				} }, _('Collapse all'))
			]);
			return E('div', { class: 'etm-diag-top' }, [kpiStrip, toolbar]);
		}

		function buildDiagSections(data) {
			const sections = [];
			const proj = projectDiagnosis(data);
			const readinessCode = data.readiness ? data.readiness.code : null;
			const traffic = data.traffic || {};
			sections.push(diagSection(_('1. Local instance & interface'), kvGrid([
				[_('Readiness'), readinessCode ? readinessText(readinessCode).replace(/[.。]+$/, '') + ' (' + readinessCode + ')' : _('Unavailable')],
				[_('Enabled'), data.enabled ? _('Yes') : _('No')],
				[_('Running'), data.running ? _('Yes') : _('No')],
				[_('Locally ready'), data.local_ready ? _('Yes') : _('No')],
				[_('Process ID'), data.pid],
				[_('Process start time'), data.starttime],
				[_('Local RPC port'), data.rpc_port],
				[_('Core version'), data.core_version],
				[_('Revision'), data.revision],
				[_('RPC listener owned by Core'), data.listener_owned ? _('Yes') : _('No')],
				[_('TUN device'), data.dev_name],
				[_('TUN IPv4 address'), data.ipv4],
				formatByteKv(_('RX bytes'), traffic.rx_bytes),
				[_('RX packets'), traffic.rx_packets],
				formatByteKv(_('TX bytes'), traffic.tx_bytes),
				[_('TX packets'), traffic.tx_packets]
			]), true, 'local'));
			sections.push(diagSection(_('2. Node'), data.node ? kvGrid([
				[_('Peer ID'), data.node.peer_id],
				[_('Node IPv4'), data.node.ipv4_addr],
				[_('Hostname'), data.node.hostname],
				[_('Version'), data.node.version],
				[_('Listeners'), (data.node.listeners || []).join(', ')]
			]) : E('p', { class: 'etm-muted' }, _('Node information is unavailable.')), true, 'node'));
			sections.push(diagSection(_('3. Peers'), (data.peers && data.peers.length) ?
				diagTable([_('Hostname'), _('IPv4'), _('CIDR'), _('Peer ID'), _('Tunnel protocol'), _('NAT type'), _('Version'), _('Cost'), _('Latency (ms)'), _('Loss rate'), _('RX bytes'), _('TX bytes')],
					data.peers.map(p => [p.hostname, p.ipv4, p.cidr, p.id, p.tunnel_proto, p.nat_type != null ? natTypeLabel(p.nat_type) : null, p.version, formatCostCell(p.cost), p.lat_ms, formatLossRate(p.loss_rate), formatByteCell(p.rx_bytes), formatByteCell(p.tx_bytes)]), 'etm-diag-table--peers') :
				E('p', { class: 'etm-muted' }, _('No peers reported.')), true, 'peers'));
			sections.push(diagSection(_('4. Routes'), (data.routes && data.routes.length) ?
				diagTable([_('IPv4'), _('Hostname'), _('Proxy CIDRs'), _('Next hop IPv4'), _('Next hop hostname'), _('Next hop latency'), _('Path length'), _('Path latency')],
					data.routes.map(r => [r.ipv4, r.hostname, r.proxy_cidrs, r.next_hop_ipv4, r.next_hop_hostname, r.next_hop_lat, r.path_len, r.path_latency]), 'etm-diag-table--routes') :
				E('p', { class: 'etm-muted' }, _('No routes reported.')), true, 'routes'));
			const connBody = E('div');
			connBody.appendChild(E('h5', { class: 'etm-diag-subhead' }, _('Connectors')));
			connBody.appendChild((data.connectors && data.connectors.length) ?
				diagTable([_('URL'), _('Status')], data.connectors.map(c => [c.url, c.status]), 'etm-diag-table--connectors') :
				E('p', { class: 'etm-muted' }, _('No connectors configured.')));
			connBody.appendChild(E('h5', { class: 'etm-diag-subhead' }, _('Mapped listeners')));
			connBody.appendChild((data.mapped_listeners && data.mapped_listeners.length) ?
				diagTable([_('URL'), _('Port'), _('Protocol'), _('Status')], data.mapped_listeners.map(m => [m.url, m.port, m.protocol, m.status]), 'etm-diag-table--mapped') :
				E('p', { class: 'etm-muted' }, _('No mapped listeners reported.')));
			sections.push(diagSection(_('5. Connectors & mapped listeners'), connBody, true, 'connectors'));
			sections.push(diagSection(_('6. Peer center'), (data.peer_center && data.peer_center.length) ?
				diagTable([_('Node ID'), _('Hostname'), _('IPv4')], data.peer_center.map(p => [p.node_id, p.hostname, p.ipv4]), 'etm-diag-table--peer-center') :
				E('p', { class: 'etm-muted' }, _('No peer center entries reported.')), false, 'peer_center'));
			const vp = data.vpn_portal;
			sections.push(diagSection(_('7. VPN Portal'), (vp && (vp.vpn_type != null || vp.connected_clients != null)) ? kvGrid([
				[_('VPN type'), vp.vpn_type],
				[_('Connected clients'), vp.connected_clients]
			]) : E('p', { class: 'etm-muted' }, _('VPN Portal is not active or unavailable.')), false, 'vpn_portal'));
			sections.push(diagSection(_('8. Proxy'), (data.proxy && data.proxy.length) ?
				diagTable([_('Source'), _('Destination'), _('Start time'), _('State'), _('Transport type')],
					data.proxy.map(p => [p.src, p.dst, p.start_time, p.state, p.transport_type]), 'etm-diag-table--proxy') :
				E('p', { class: 'etm-muted' }, _('No proxy sessions reported (or node unavailable).')), false, 'proxy'));
			const aclGlobal = (data.acl_stats && data.acl_stats.global) || {};
			sections.push(diagSection(_('9. ACL statistics'), (aclGlobal.CacheSize != null || aclGlobal.CacheMaxSize != null) ? kvGrid([
				[_('Cache size'), aclGlobal.CacheSize],
				[_('Cache max size'), aclGlobal.CacheMaxSize]
			]) : E('p', { class: 'etm-muted' }, _('No ACL cache statistics reported.')), false, 'acl_stats'));
			const statsBody = (data.stats && data.stats.length) ?
				diagTable([_('Metric'), _('Value')], data.stats.map(s => [s.name, s.value]), 'etm-diag-table--stats') :
				E('p', { class: 'etm-muted' }, _('No numeric metrics reported.'));
			const trafficSummary = kvGrid([
				formatByteKv(_('RX bytes'), traffic.rx_bytes), [_('RX packets'), traffic.rx_packets],
				formatByteKv(_('TX bytes'), traffic.tx_bytes), [_('TX packets'), traffic.tx_packets]
			]);
			const sec10Body = E('div', [trafficSummary, statsBody]);
			sections.push(diagSection(_('10. Traffic & metrics'), sec10Body, false, 'stats'));
			return sections;
		}

		function diagAlertsNode(data) {
			const wrap = E('div');
			if (data && data.diagnostic_errors && data.diagnostic_errors.length) {
				const queries = data.diagnostic_errors.map(e => e.details ? e.details.query : e.code).join(', ');
				wrap.appendChild(E('div', { class: 'etm-banner etm-banner-error', role: 'alert' },
					_('Some diagnostic queries failed; remaining results are shown. (%s)').replace('%s', queries)));
			}
			if (data && (data._pidChanged || (data.readiness && data.readiness.code === 'process_changed_during_readiness_check'))) {
				wrap.appendChild(E('div', { class: 'etm-banner etm-banner-error', role: 'alert' },
					_('Instance changed during sampling; stale diagnostic data was discarded. Please resample.')));
			}
			return wrap;
		}

		async function openDiagnostics(id, triggerEl) {
			const row = slugRow(id) || {};
			const epoch = state.viewEpoch;
			const seq = ++state.diagSeq;
			const privacyAtStart = state.privacy;
			// Open immediately in loading state (like STUN); polling cannot cancel via shared seq.
			showDiagModal(row, null, null, triggerEl, { loading: true });
			let data = null;
			try {
				const result = await rpcApi.diagnose(id);
				if (epoch !== state.viewEpoch || seq !== state.diagSeq || privacyAtStart !== state.privacy || !state.modalOpen) return;
				data = assertResult(result);
			} catch (e) {
				if (epoch !== state.viewEpoch || seq !== state.diagSeq || privacyAtStart !== state.privacy || !state.modalOpen) return;
				state.diag = null;
				const handles = document.querySelector('.etm-diag-modal') && document.querySelector('.etm-diag-modal')._etmDiag;
				if (handles) handles.renderInto(handles.alertsHost, handles.sectionsHost, null, e);
				else showDiagModal(row, null, e, triggerEl);
				return;
			}
			if (data && data.readiness && data.readiness.code === 'process_changed_during_readiness_check') data._pidChanged = true;
			state.diag = (data && data._pidChanged) ? null : data;
			const handles2 = document.querySelector('.etm-diag-modal') && document.querySelector('.etm-diag-modal')._etmDiag;
			if (handles2) {
				handles2.renderInto(handles2.alertsHost, handles2.sectionsHost, data, null);
				if (handles2.copyBtn) handles2.copyBtn.disabled = !!(data && data._pidChanged);
			}
			else showDiagModal(row, data, null, triggerEl);
		}

		function showDiagModal(row, data, fetchError, triggerEl, opts) {
			const titleLabel = state.privacy ? _('Hidden') : (row.label || row.id || _('Unavailable'));
			const body = E('div', { class: 'etm-diag-modal' });
			const alertsHost = E('div', { class: 'etm-diag-alerts' });
			const sectionsHost = E('div', { class: 'etm-diag-sections' });
			const copyBtn = E('button', { class: 'btn cbi-button', id: 'etm-copy-diag', disabled: (!data || !!(data && (data._pidChanged || (data.readiness && data.readiness.code === 'process_changed_during_readiness_check')))) || undefined, click: async () => {
				if (!state.diag || state.diag._pidChanged) return;
				try { await copyText(JSON.stringify(projectDiagnosis(state.diag), null, 2)); notifySuccess(_('Privacy-safe diagnostics copied to clipboard.')); }
				catch (e) { reportCaught(e); }
			} }, _('Copy diagnostics'));
			const resampleBtn = E('button', { class: 'btn cbi-button', id: 'etm-diag-resample', click: async ev => { await resampleDiag(row, alertsHost, sectionsHost, copyBtn, ev.currentTarget); } }, _('Resample'));
			const closeBtn = E('button', { class: 'btn cbi-button', click: () => { closeActiveModalWithCancel(); } }, _('Close'));
			function renderInto(alerts, sections, current, fetchErr) {
				alerts.replaceChildren();
				sections.replaceChildren();
				alerts.appendChild(E('p', { class: 'etm-muted' }, _('Observability boundary: local readiness (process, RPC ownership and TUN address) does not prove remote peer reachability or firewall forwarding for application traffic.')));
				if (state.privacy) {
					alerts.appendChild(E('p', { class: 'etm-muted' }, _('Privacy mode is active: only privacy-safe readiness and query-status fields are shown or copied.')));
				}
				const shownError = fetchErr || fetchError;
				if (shownError && !current) {
					alerts.appendChild(E('div', { class: 'etm-banner etm-banner-error', role: 'alert' }, errorText(shownError && shownError.rpcFailure ? shownError.rpcFailure : null)));
				}
				if (!current) {
					sections.appendChild(E('p', { class: 'etm-muted' }, (opts && opts.loading && !shownError) ? _('Running instance diagnostics...') : _('Diagnostic sampling failed or timed out. Retry to query the instance again.')));
					return;
				}
				if (current._pidChanged || (current.readiness && current.readiness.code === 'process_changed_during_readiness_check')) {
					alerts.appendChild(diagAlertsNode(current));
					sections.appendChild(E('p', { class: 'etm-muted' }, _('Instance changed during sampling; stale diagnostic data was discarded. Please resample.')));
					return;
				}
				alerts.appendChild(diagAlertsNode(current));
				if (state.privacy) {
					const proj = projectDiagnosis(current);
					const failed = (proj.diagnostic_errors || []).map(e => e.details.query).join(', ') || _('None');
					sections.appendChild(kvGrid([
						[_('Privacy mode'), _('On')],
						[_('Readiness'), proj.readiness && proj.readiness.code ? readinessText(proj.readiness.code) : _('Unavailable')],
						[_('Failed diagnostic queries'), failed]
					]));
					return;
				}
				sections.appendChild(buildDiagSummaryStrip(current, sections));
				buildDiagSections(current).forEach(s => sections.appendChild(s));
			}
			renderInto(alertsHost, sectionsHost, data);
			body.appendChild(alertsHost);
			body.appendChild(sectionsHost);
			body.appendChild(E('div', { class: 'etm-modal-footer' }, [resampleBtn, copyBtn, closeBtn]));
			// store handles for resample
			body._etmDiag = { row: row, alertsHost: alertsHost, sectionsHost: sectionsHost, copyBtn: copyBtn, resampleBtn: resampleBtn, renderInto: renderInto };
			openModal(_('Instance diagnostics — %s').replace('%s', titleLabel), body, 'etm-modal-lg', triggerEl, {
				kind: 'diagnose',
				fallbackFocus: () => rootEl.querySelector('#etm-refresh'),
				onCancel: () => { bumpEpoch(); state.diag = null; closeModal(true); }
			});
		}

		async function resampleDiag(row, alertsHost, sectionsHost, copyBtn, btn) {
			const overlay = document.querySelector('#modal_overlay') || document.querySelector('.modal');
			const modal = document.querySelector('.modal');
			const savedOpen = {};
			let savedScroll = 0;
			const hadFocusId = document.activeElement && document.activeElement.id ? document.activeElement.id : null;
			if (modal) modal.querySelectorAll('details[data-sec]').forEach(d => { savedOpen[d.getAttribute('data-sec')] = d.open; });
			if (overlay) savedScroll = overlay.scrollTop || 0;
			if (btn) btn.disabled = true;
			const epochAtStart = state.viewEpoch;
			const privacyAtStart = state.privacy;
			const seq = ++state.diagSeq;
			try {
				const result = await rpcApi.diagnose(row.id);
				if (epochAtStart !== state.viewEpoch || seq !== state.diagSeq || privacyAtStart !== state.privacy) return;
				const fresh = assertResult(result);
				const prev = state.diag;
				if (fresh.readiness && fresh.readiness.code === 'process_changed_during_readiness_check') { fresh._pidChanged = true; state.diag = null; }
				else if (!fresh.running && prev && prev.running && fresh.pid == null && prev.pid != null && fresh.starttime == null) {
					fresh._pidChanged = true;
					state.diag = null;
				}
				else state.diag = fresh;
				alertsHost.replaceChildren();
				sectionsHost.replaceChildren();
				alertsHost.appendChild(E('p', { class: 'etm-muted' }, _('Observability boundary: local readiness (process, RPC ownership and TUN address) does not prove remote peer reachability or firewall forwarding for application traffic.')));
				if (state.privacy) alertsHost.appendChild(E('p', { class: 'etm-muted' }, _('Privacy mode is active: only privacy-safe readiness and query-status fields are shown or copied.')));
				alertsHost.appendChild(diagAlertsNode(fresh));
				if (state.privacy) {
					const proj = projectDiagnosis(fresh);
					const failed = (proj.diagnostic_errors || []).map(e => e.details.query).join(', ') || _('None');
					sectionsHost.appendChild(kvGrid([
						[_('Privacy mode'), _('On')],
						[_('Readiness'), proj.readiness && proj.readiness.code ? readinessText(proj.readiness.code) : _('Unavailable')],
						[_('Failed diagnostic queries'), failed]
					]));
				}
				else if (!fresh._pidChanged) {
					sectionsHost.appendChild(buildDiagSummaryStrip(fresh, sectionsHost));
					buildDiagSections(fresh).forEach(s2 => sectionsHost.appendChild(s2));
				}
				else {
					sectionsHost.appendChild(E('p', { class: 'etm-muted' }, _('Instance changed during sampling; stale diagnostic data was discarded. Please resample.')));
				}
				sectionsHost.querySelectorAll('details[data-sec]').forEach(d => {
					const sec = d.getAttribute('data-sec');
					if (sec in savedOpen) d.open = savedOpen[sec];
				});
				if (copyBtn) copyBtn.disabled = fresh._pidChanged || !state.diag;
				if (overlay) overlay.scrollTop = savedScroll;
				let restored = false;
				if (hadFocusId && modal) { const n = modal.querySelector('#' + hadFocusId); if (n) { n.focus(); restored = true; } }
				if (!restored && btn) btn.focus();
			} catch (e) {
				if (epochAtStart === state.viewEpoch && privacyAtStart === state.privacy) {
					alertsHost.appendChild(E('div', { class: 'etm-banner etm-banner-error', role: 'alert' }, _('Diagnostic sampling failed or timed out. Retry to query the instance again.')));
					reportCaught(e);
				}
			}
			finally { if (btn) btn.disabled = false; }
		}

		async function openStunModal(triggerEl) {
			const epoch = state.viewEpoch;
			const seq = ++state.stunSeq;
			const privacyAtStart = state.privacy;
			const introText = _('This probe runs a router-wide STUN check (easytier-cli stun). It is not bound to any EasyTier network RPC port and does not prove peer reachability.');
			const body = E('div', { class: 'etm-stun-modal' }, [
				E('p', { class: 'etm-muted etm-stun-intro' }, introText),
				E('div', { class: 'etm-stun-result' }, E('p', { id: 'etm-stun-loading', class: 'etm-muted' }, _('Running router-wide STUN probe...'))),
				E('div', { class: 'etm-modal-footer' }, [
					E('button', { class: 'btn cbi-button', type: 'button', click: () => { closeActiveModalWithCancel(); } }, _('Close'))
				])
			]);
			openModal(_('Global NAT / STUN probe'), body, 'etm-modal-md', triggerEl, {
				kind: 'stun',
				fallbackFocus: () => rootEl.querySelector('#etm-stun-btn'),
				onCancel: () => { bumpEpoch(); state.stunResult = null; closeModal(true); }
			});
			let result = null;
			let failureResult = null;
			try {
				result = assertResult(await rpcApi.stun());
			} catch (e) {
				if (epoch !== state.viewEpoch || seq !== state.stunSeq || privacyAtStart !== state.privacy) return;
				failureResult = e && e.rpcFailure ? e.rpcFailure : null;
				reportCaught(e);
			}
			if (epoch !== state.viewEpoch || seq !== state.stunSeq || privacyAtStart !== state.privacy || !state.modalOpen) return;
			if (result) state.stunResult = result.result;
			const proj = result ? projectStun(result.result) : null;
			body.replaceChildren();
			body.appendChild(E('p', { class: 'etm-muted etm-stun-intro' }, introText));
			const resultWrap = E('div', { class: 'etm-stun-result' });
			if (!result) {
				resultWrap.appendChild(E('div', { class: 'etm-banner etm-banner-error', role: 'alert' },
					failureResult ? errorText(failureResult) : _('Global STUN probe failed. The router may have no outbound STUN connectivity or the probe timed out.')));
			}
			else {
				const items = [
					[_('UDP NAT type'), natTypeLabel(proj.udp_nat_type)],
					[_('TCP NAT type'), natTypeLabel(proj.tcp_nat_type)]
				];
				if (state.privacy) {
					items.push([_('Public IPv4'), _('Hidden')]);
				}
				else {
					items.push([_('Public IPv4'), proj.public_ipv4 && proj.public_ipv4.length ? proj.public_ipv4.join(', ') : null]);
					if (proj.public_ipv6 && proj.public_ipv6.length)
						items.push([_('Public IPv6'), proj.public_ipv6.join(', ')]);
				}
				items.push([_('Observed mapped port range'), formatMappedPortRange(proj.min_port, proj.max_port)]);
				items.push([_('Probe command'), 'easytier-cli stun']);
				resultWrap.appendChild(kvGrid(items));
				if (state.privacy)
					resultWrap.appendChild(E('p', { class: 'etm-muted etm-stun-privacy-note' }, _('Privacy mode is active: public IP addresses are hidden and omitted when copying.')));
			}
			body.appendChild(resultWrap);
			const footerBtns = [];
			if (result) {
				footerBtns.push(E('button', {
					class: 'btn cbi-button',
					id: 'etm-stun-copy',
					type: 'button',
					click: async () => {
						if (!state.stunResult) return;
						try {
							await copyText(JSON.stringify(projectStun(state.stunResult), null, 2));
							notifySuccess(_('Privacy-safe STUN result copied to clipboard.'));
						} catch (e) { reportCaught(e); }
					}
				}, _('Copy result')));
			}
			footerBtns.push(E('button', { class: 'btn cbi-button', id: 'etm-stun-retry', type: 'button', click: () => openStunModal(triggerEl) }, _('Retry')));
			footerBtns.push(E('button', { class: 'btn cbi-button', type: 'button', click: () => { closeActiveModalWithCancel(); } }, _('Close')));
			body.appendChild(E('div', { class: 'etm-modal-footer' }, footerBtns));
		}

		ensureModalKeyHandler();

		const onEditorKeydown = ev => {
			if (!state.editor || state.modalOpen) return;
			if ((ev.ctrlKey || ev.metaKey) && !ev.altKey && !ev.shiftKey && ev.key && ev.key.toLowerCase() === 's') {
				ev.preventDefault();
				ev.stopPropagation();
				if (canWrite() && !state.applying && !state.validating && !state.reloadingLatest) {
					onEditorSave(state.editor);
				}
			}
		};
		editorEl.addEventListener('keydown', onEditorKeydown);

		rootEl.appendChild(statusEl);
		rootEl.appendChild(overviewEl);
		rootEl.appendChild(editorEl);

		const onPageHide = () => {
			if (pollRegistered) { poll.remove(pollTick); pollRegistered = false; }
			if (boundaryRaf) { cancelAnimationFrame(boundaryRaf); boundaryRaf = 0; }
			document.removeEventListener('click', onDocumentClick);
			window.removeEventListener('resize', onViewportResize);
			window.removeEventListener('scroll', onScroll, true);
			editorEl.removeEventListener('keydown', onEditorKeydown);
			closeFloatingMenu(false);
			bumpEpoch();
			try { applyFullscreenIsolation(false); } catch (e) {}
			state.editor = null;
			state.diag = null;
			state.stunResult = null;
			state.peerSummaries = {};
			state.peerSummarySeq++;
			state.staleIds = {};
			state.reloadingLatest = false;
			editorEl.replaceChildren();
			state.networks = [];
		};
		window.addEventListener('pagehide', onPageHide);
		window.addEventListener('beforeunload', ev => {
			if (state.editor && isEditorDirty(state.editor)) { ev.preventDefault(); ev.returnValue = ''; }
		});
		document.addEventListener('visibilitychange', () => {
			if (document.hidden) { /* pollTick skips when hidden */ }
		});

		try {
			if (ui.menu && typeof ui.menu.load === 'function') {
				const menuData = await ui.menu.load();
				const findNode = (tree, parts) => {
					let cur = tree;
					for (const part of parts) {
						if (!cur || !cur.children || !cur.children[part]) return null;
						cur = cur.children[part];
					}
					return cur;
				};
				if (menuData && typeof menuData === 'object') {
					state.navLinks.network = !!findNode(menuData, ['admin', 'network', 'network']);
					state.navLinks.firewall = !!findNode(menuData, ['admin', 'network', 'firewall']);
				}
			}
		} catch (e) {
			state.navLinks.network = false;
			state.navLinks.firewall = false;
		}

		await refreshList(false, { silent: true });
		updatePolling();
		return rootEl;
	},
	handleSave: null,
	handleSaveApply: null,
	handleReset: null,
	async load() {}
});
