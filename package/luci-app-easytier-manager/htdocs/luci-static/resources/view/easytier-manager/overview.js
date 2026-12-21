'use strict';
'require rpc';
'require view';

function call(name, params) {
	return rpc.declare({ object: 'luci.easytier-manager', method: name, params: params || [] });
}

return view.extend({
	async render() {
		const TOML = await import('/luci-static/resources/easytier-manager/toml-patch.js');
		const rpc = {
			list: call('list'),
		stun: call('stun'),
			get: call('get_source', [ 'id' ]),
			create: call('create', [ 'id', 'label', 'rpc_port', 'source' ]),
			save: call('save_draft', [ 'id', 'source', 'expected_revision' ]),
			validate: call('validate', [ 'id' ]),
			apply: call('apply', [ 'id', 'expected_revision', 'enable' ]),
			enable: call('set_enabled', [ 'id', 'enabled' ]),
			restore: call('restore', [ 'id' ]),
			remove: call('delete', [ 'id' ]),
			label: call('set_label', [ 'id', 'label' ]),
			diagnose: call('diagnose', [ 'id' ]),
			importLegacy: call('import_legacy')
		};
		let privacy = false;
		let loaded = false;
		let originalSource = null;
		let editorBaseline = null;
		let peerBaseline = '';
		let sourceRevision = 0;
		let settingsBaseline = {};
		let networks = [];
		let dirty = false;
		let sourceDirty = false;
		let formsDirty = false;
		let currentDiagnosis = null;
		let viewEpoch = 0;
		let sourceRequestSeq = 0;
		let refreshRequestSeq = 0;
		let writeBusy = false;
		let autoPort = true;
		let autoListenPort = true;
		const status = E('div', { id: 'etm-status', class: 'alert-message', role: 'status' });
		const picker = E('select', { id: 'etm-picker' });
		const secretInput = E('input', { type: 'password', autocomplete: 'new-password', maxlength: '1024' });
		const source = E('textarea', { id: 'etm-source', rows: '24', spellcheck: 'false', hidden: true,
			style: 'width:100%;font-family:monospace' });
		const peerEditor = E('textarea', { rows: '5', spellcheck: 'false', style: 'width:100%;font-family:monospace' });
		const aclControls = E('div');
		const editorPanel = E('section', { class: 'cbi-section', hidden: true });
		const settingsPanel = E('section', { class: 'cbi-section', hidden: true });
		const peerPanel = E('section', { class: 'cbi-section', hidden: true });
		const aclPanel = E('section', { class: 'cbi-section', hidden: true });
		const startAfterApply = E('input', { id: 'etm-start-after-apply', type: 'checkbox' });
		const rows = E('div');

		const errorMessages = {
			active_config_invalid: _('The applied configuration could not be read or validated.'),
			active_config_missing: _('No configuration has been applied. Save and apply a draft first.'),
			active_config_write_failed: _('Could not write the active configuration.'),
			config_delete_failed: _('Could not delete the configuration files. Network recovery was attempted.'),
			config_unavailable: _('The configuration file is unavailable or exceeds the size limit.'),
			transaction_commit_failed: _('The operation could not be finalized, and the previous state may need recovery.'),
			create_failed: _('Could not create the network draft.'),
			diagnostic_query_failed: _('A diagnostic query failed.'),
			display_name_save_failed: _('Could not save the display name.'),
			draft_changed: _('The draft changed during validation. Reload it and validate again.'),
			draft_revision_conflict: _('The draft revision is stale or the configuration is unavailable.'),
			draft_revision_save_failed: _('Could not save the draft revision.'),
			draft_save_failed: _('Could not save the draft.'),
			invalid_display_name: _('The display name is invalid.'),
			invalid_enabled_state: _('The network or enabled state is invalid.'),
			invalid_instance_id: _('The network ID is invalid.'),
			invalid_config: _('The configuration violates manager policy.'),
			invalid_network_metadata: _('The network ID or display name is invalid.'),
			invalid_operation: _('The requested operation is invalid.'),
			invalid_rpc_port: _('The local RPC port must be between 1024 and 65535.'),
			invalid_source: _('The draft is invalid or exceeds the 64 KiB limit.'),
			invalid_toml: _('The TOML document is not valid.'),
			last_good_missing: _('The last known good configuration does not exist.'),
			last_good_write_failed: _('Could not update the last known good configuration.'),
			legacy_config_unavailable: _('The legacy configuration file is unavailable or exceeds the size limit.'),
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
			rpc_port_conflict: _('The RPC port is already used by another network.'),
			runtime_not_ready: _('The network did not become ready.'),
			runtime_start_failed: _('The network could not be started.'),
			runtime_stop_failed: _('The network could not be stopped.'),
			state_write_failed: _('Could not save the network state.'),
			stun_failed: _('The global STUN probe timed out or the current network is unreachable.'),
			transaction_cleanup_failed: _('The configuration changed, but its recovery record could not be removed.'),
			transaction_write_failed: _('Could not persist the recovery record.'),
			tun_cleanup_failed: _('Could not clean up the manager-owned TUN.'),
			tun_device_conflict: _('The TUN device name is already used by another network.'),
			tun_ipv4_conflict: _('The TUN IPv4 address is already used by another network.'),
			validation_failed: _('The draft configuration could not be validated.'),
			validator_unavailable: _('The configuration validator could not complete the request.'),
			core_config_rejected: _('EasyTier Core rejected the configuration.')
		};

		function errorText(result) {
			const message = Object.prototype.hasOwnProperty.call(errorMessages, result?.code) ?
				errorMessages[result.code] : _('The operation failed. No further information is available.');
			const details = result?.details || {};
			let extra = '';
			if (Number.isInteger(details.current_revision))
				extra += ` ${_('Current draft revision')}: ${details.current_revision}.`;
			if (details.rollback_completed === true)
				extra += ` ${_('The previous state was restored.')}`;
			else if (details.rollback_completed === false)
				extra += ` ${_('Automatic recovery is incomplete.')}`;
			if (details.readiness_code)
				extra += ` ${readinessText(details.readiness_code)}`;
			return `${_('Error')}: ${message}${extra}`;
		}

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

		function reportError(error) {
			if (error?.rpcFailure) return say(error.rpcFailure, true);
			if (error?.uiMessage) return say(error.uiMessage, true);
			say(_('The request could not be completed.'), true);
		}

		function assertResult(result) {
			if (!result || result.ok !== true) throw { rpcFailure: result };
			return result;
		}

		function tomlString(value) {
			return '"' + ('' + value).replace(/\\/g, '\\\\').replace(/"/g, '\\"')
				.replace(/\r/g, '\\r').replace(/\n/g, '\\n') + '"';
		}

		function makeTemplate(values) {
			const peers = values.peer.trim().split(/\n+/).map(s => s.trim()).filter(Boolean)
				.map(uri => `[[peer]]\nuri = ${tomlString(uri)}\n`).join('\n');
			return `# EasyTier network config; change ACL defaults intentionally before enabling.\n` +
				`instance_name = ${tomlString(values.id)}\nhostname = "openwrt"\n` +
				`ipv4 = ${tomlString(values.ipv4)}\ndhcp = false\n` +
				`listeners = [${tomlString('tcp://0.0.0.0:' + values.listenPort)}, ${tomlString('udp://0.0.0.0:' + values.listenPort)}]\n\n` +
				`[network_identity]\nnetwork_name = ${tomlString(values.name)}\nnetwork_secret = ${tomlString(values.secret)}\n\n` +
				peers + `\n[flags]\nprivate_mode = true\nenable_ipv6 = false\nenable_encryption = true\n` +
				`dev_name = ${tomlString(values.device)}\naccept_dns = false\ndisable_upnp = true\n\n` +
				`[[acl.acl_v1.chains]]\nname = "inbound-default-deny"\nchain_type = 1\nenabled = true\ndefault_action = 2\n\n` +
				`[[acl.acl_v1.chains]]\nname = "outbound-default-deny"\nchain_type = 2\nenabled = true\ndefault_action = 2\n\n` +
				`[[acl.acl_v1.chains]]\nname = "forward-default-deny"\nchain_type = 3\nenabled = true\ndefault_action = 2\n`;
		}

		function activeId() { return picker.value; }
		function selected() { return networks.find(x => x.id === activeId()); }
		function say(value, error) {
			if (value?.ok === false) {
				status.className = 'alert-message alert-message-error';
				status.textContent = errorText(value);
				return;
			}
			status.className = error ? 'alert-message alert-message-error' : 'alert-message';
			status.textContent = error ? (typeof value === 'string' ? value : _('The operation failed. No further information is available.')) :
				typeof value === 'string' ? value : JSON.stringify(value, null, 2);
		}
		function publicRows() {
			return networks.map(row => privacy ? {
				id: _('Hidden'), label: _('Hidden'), enabled: row.enabled, running: row.running,
				local_ready: row.local_ready, has_draft: row.has_draft
			} : {
				id: row.id, label: row.label, enabled: row.enabled, running: row.running,
				local_ready: row.local_ready, dev_name: row.dev_name, ipv4: row.ipv4,
				rpc_port: row.rpc_port, has_draft: row.has_draft, traffic: row.traffic,
				core_version: row.core_version
			});
		}
		function publicDiagnosis() {
			if (!currentDiagnosis || !privacy) return currentDiagnosis;
			return {
				ok: currentDiagnosis.ok, enabled: currentDiagnosis.enabled, running: currentDiagnosis.running,
				local_ready: currentDiagnosis.local_ready, listener_owned: currentDiagnosis.listener_owned,
				readiness: currentDiagnosis.readiness
			};
		}
		function localizedDiagnosis(value) {
			const labels = {
				active_revision: _('Active revision'), acl_stats: _('ACL statistics'), code: _('Code'),
				connectors: _('Connectors'), core_version: _('Core version'), details: _('Details'),
				diagnostic_errors: _('Diagnostic errors'), dev_name: _('TUN device'), draft_revision: _('Draft revision'),
				enabled: _('Enabled'), error: _('Error'), ipv4: _('TUN IPv4 address'), listener_owned: _('RPC listener owned by Core'),
				mapped_listeners: _('Mapped listeners'), node: _('Local node'), ok: _('Status'), peer_center: _('Peer center'),
				peers: _('Peers'), pid: _('Process ID'), proxy: _('Proxy sessions'), query: _('Query'), readiness: _('Readiness'),
				routes: _('Routes'), rpc_port: _('Local RPC port'), running: _('Running'), starttime: _('Process start time'),
				result: _('Result'), stats: _('Traffic metrics'), traffic: _('Interface counters'), udp_nat_type: _('UDP NAT type'),
				tcp_nat_type: _('TCP NAT type'), vpn_portal: _('VPN portal'), local_ready: _('TUN address ready'),
				public_ip: _('Public IP'), min_port: _('Minimum port'), max_port: _('Maximum port')
			};
			if (Array.isArray(value)) return value.map(localizedDiagnosis);
			if (value && typeof value === 'object') {
				if (value.code === 'diagnostic_query_failed') {
					const query = value.details?.query || '';
					const queries = {
						acl_stats: _('ACL statistics'), connectors: _('Connectors'), mapped_listeners: _('Mapped listeners'),
						node: _('Local node'), peer_center: _('Peer center'), peers: _('Peers'), proxy: _('Proxy sessions'),
						routes: _('Routes'), stats: _('Traffic metrics'), vpn_portal: _('VPN portal')
					};
					return { [labels.query]: queries[query] || _('Unknown query'), [labels.error]: errorMessages.diagnostic_query_failed };
				}
				if (value.code && value.details)
					return { [_('Status')]: readinessText(value.code) };
				const result = {};
				for (const [key, item] of Object.entries(value)) {
					const label = labels[key] || key;
					result[label] = localizedDiagnosis(item);
				}
				return result;
			}
			if (typeof value === 'boolean') return value ? _('Yes') : _('No');
			if (value == null) return _('Unavailable');
			return value;
		}
		function summary(row) {
			if (!row) return _('No EasyTier networks have been created.');
			return `${row.label} (${row.id}) · ${row.enabled ? _('Enabled') : _('Stopped')} · ` +
				`${row.running ? _('Running') : _('Stopped')} · ${row.local_ready ? _('Locally ready') : _('Not ready')} · ` +
				`${row.has_draft ? _('Unapplied draft') : _('No unapplied draft')}`;
		}
		async function refresh(keep, quiet) {
			const requestId = ++refreshRequestSeq;
			const epoch = viewEpoch;
			let result;
			try { result = await rpc.list(); }
			catch (error) {
				if (requestId === refreshRequestSeq && epoch === viewEpoch) throw error;
				return false;
			}
			if (requestId !== refreshRequestSeq || epoch !== viewEpoch) return false;
			networks = result.instances || [];
			picker.replaceChildren();
			for (const row of networks)
				picker.append(E('option', { value: row.id }, privacy ? `${_('Network')} · ${row.running ? _('Running') : _('Stopped')}` : summary(row)));
			if (autoPort) {
				const occupied = new Set(networks.map(row => Number(row.rpc_port)));
				let suggestion = 15901;
				while (occupied.has(suggestion) && suggestion < 16000) suggestion++;
				createPort.value = '' + suggestion;
			}
			if (autoListenPort) {
				const occupied = new Set(networks.flatMap(row => row.listener_ports || []));
				let suggestion = 11010;
				while (occupied.has(suggestion) && suggestion < 11100) suggestion += 10;
				createListenPort.value = '' + suggestion;
			}
			if (keep && networks.some(row => row.id === keep)) picker.value = keep;
			if (!lastPickerId && picker.value) lastPickerId = picker.value;
			if (keep && networks.some(row => row.id === keep)) lastPickerId = keep;
			if (loaded && selected()) labelInput.value = selected().label;
			rows.replaceChildren(...networks.map(row => E('div', { class: 'cbi-value' }, [
				E('strong', {}, privacy ? _('Network') : `${row.label} (${row.id})`),
				E('span', {}, ` · ${row.enabled ? _('Enabled') : _('Stopped')} · ${row.local_ready ? _('Locally ready') : _('Not ready')}`),
				E('span', {}, row.has_draft ? ` · ${_('Unapplied draft')}` : ''),
				E('span', {}, !privacy && row.traffic ? ` · ${_('Received')} ${row.traffic.rx_bytes || '0'} B / ${_('Sent')} ${row.traffic.tx_bytes || '0'} B` : ''),
				E('span', {}, !privacy && row.core_version ? ` · ${row.core_version}` : '')
			])));
			if (!quiet) say(_('Status refreshed.'));
		}
		async function refreshAfterOperation(id, failed) {
			try { await refresh(id, failed); }
			catch (error) { if (!failed) reportError(error); }
		}
		function populateSettings() {
			try {
				const doc = TOML.parse(source.value, { integersAsBigInt: 'asNeeded' });
				const identity = doc.network_identity || {};
				const flags = doc.flags || {};
				const listeners = Array.isArray(doc.listeners) ? doc.listeners.map(value => '' + value).join('\n') : '';
				const current = selected();
				labelInput.value = current?.label || '';
				nameInput.value = identity.network_name || '';
				hostnameInput.value = doc.hostname || '';
				addressInput.value = doc.ipv4 || '';
				deviceInput.value = flags.dev_name || '';
				listenersInput.value = listeners;
				secretInput.value = '';
				secretMode.value = 'keep';
				settingsBaseline = {
					name: identity.network_name || '', hostname: doc.hostname || '',
					address: doc.ipv4 || '', device: flags.dev_name || '', listeners: listeners
				};
			} catch (error) {
				settingsBaseline = {};
				reportError(error);
			}
		}
		function populateStructured() {
			try {
				const doc = TOML.parse(source.value, { integersAsBigInt: 'asNeeded' });
				const peers = Array.isArray(doc.peer) ? doc.peer : [];
				peerEditor.value = peers.map(peer => peer.uri || '').join('\n');
				peerBaseline = peerEditor.value;
				aclControls.replaceChildren();
				const chains = doc.acl?.acl_v1?.chains;
				if (!Array.isArray(chains) || chains.length === 0) {
					aclControls.textContent = _('No editable ACL chains');
					return;
				}
				chains.forEach((chain, index) => {
					const enabled = E('input', { type: 'checkbox', checked: chain.enabled === true });
					const action = E('select', {}, [
						E('option', { value: '1' }, _('Allow (1)')),
						E('option', { value: '2' }, _('Deny (2)'))
					]);
					if (Number(chain.default_action) !== 1 && Number(chain.default_action) !== 2)
						action.append(E('option', { value: '' + chain.default_action },
							_('Preserve current value (%s)').replace('%s', '' + chain.default_action)));
					action.value = '' + chain.default_action;
					action.dataset.originalValue = '' + chain.default_action;
					aclControls.append(E('div', { class: 'cbi-value', 'data-chain': '' + index }, [
						E('strong', {}, `${_('Chain')}: ${chain.name || index}`),
						E('label', {}, [_('Enabled'), enabled]),
						E('label', {}, [_('Default action'), action])
					]));
				});
			} catch (error) {
				aclControls.textContent = _('The source could not be parsed as TOML. Check its syntax and values.');
			}
		}
		function secretFrom(value) {
			try { return TOML.parse(value, { integersAsBigInt: 'asNeeded' }).network_identity?.network_secret ?? null; }
			catch (e) { return null; }
		}
		async function loadSource(id) {
			const requestId = ++sourceRequestSeq;
			const epoch = viewEpoch;
			let result;
			try { result = await rpc.get(id); }
			catch (error) {
				if (requestId === sourceRequestSeq && epoch === viewEpoch && !privacy && activeId() === id) throw error;
				return false;
			}
			if (requestId !== sourceRequestSeq || epoch !== viewEpoch || privacy || activeId() !== id)
				return false;
			if (!result.ok) assertResult(result);
			originalSource = result.source;
			source.value = result.source;
			source.hidden = false;
			lastPickerId = id;
			editorBaseline = source.value;
			sourceRevision = result.revision;
			loaded = true;
			dirty = false;
			sourceDirty = false;
			formsDirty = false;
			editorPanel.hidden = false;
			settingsPanel.hidden = false;
			peerPanel.hidden = false;
			aclPanel.hidden = false;
			populateSettings();
			populateStructured();
			say(_('Source is loaded in this browser. It contains credentials.'));
			return true;
		}
		function displayedSource() {
			return source.value === editorBaseline ? originalSource : source.value;
		}
		function finishEditing() {
			sourceRequestSeq++;
			currentDiagnosis = null;
			loaded = false;
			dirty = false;
			sourceDirty = false;
			formsDirty = false;
			originalSource = null;
			editorBaseline = null;
			peerBaseline = '';
			sourceRevision = 0;
			source.value = '';
			source.hidden = true;
			peerEditor.value = '';
			labelInput.value = '';
			nameInput.value = '';
			hostnameInput.value = '';
			addressInput.value = '';
			deviceInput.value = '';
			listenersInput.value = '';
			secretMode.value = 'keep';
			aclControls.replaceChildren();
			settingsPanel.hidden = true;
			secretInput.value = '';
			settingsBaseline = {};
			editorPanel.hidden = true;
			peerPanel.hidden = true;
			aclPanel.hidden = true;
		}

		const title = E('h2', {}, _('EasyTier multi-network manager'));
		const privacyButton = E('button', { id: 'etm-privacy', class: 'btn' }, _('Privacy mode'));
		const refreshButton = E('button', { class: 'btn' }, _('Refresh status'));
		const copyButton = E('button', { id: 'etm-copy', class: 'btn' }, _('Copy status'));
		const stunButton = E('button', { id: 'etm-stun', class: 'btn' }, _('Global STUN probe'));
		const pickerRow = E('div', { class: 'cbi-value' }, [E('label', {}, _('Network')), picker]);
		const labelInput = E('input', { id: 'etm-label', maxlength: '60' });
		const saveLabelButton = E('button', { class: 'btn' }, _('Save display name'));
		const nameInput = E('input', { id: 'etm-name', maxlength: '128' });
		const hostnameInput = E('input', { id: 'etm-hostname', maxlength: '128' });
		const addressInput = E('input', { id: 'etm-address', maxlength: '63' });
		const deviceInput = E('input', { id: 'etm-device', maxlength: '15' });
		const listenersInput = E('textarea', { id: 'etm-listeners', rows: '4', spellcheck: 'false' });
		const secretMode = E('select', { id: 'etm-secret-mode' }, [
			E('option', { value: 'keep' }, _('Keep current secret')),
			E('option', { value: 'replace' }, _('Replace secret')),
			E('option', { value: 'clear' }, _('Remove secret'))
		]);
		const createId = E('input', { id: 'etm-create-id', value: 'net_a', maxlength: '24' });
		const createLabel = E('input', { id: 'etm-create-label', value: 'Personal network', maxlength: '60' });
		const createName = E('input', { id: 'etm-create-name', value: 'personal-network', maxlength: '128' });
		const createSecret = E('input', { id: 'etm-create-secret', type: 'password', autocomplete: 'new-password', value: '' });
		const createAddress = E('input', { id: 'etm-create-address', value: '10.250.0.1/24' });
		const createDevice = E('input', { id: 'etm-create-device', value: 'et_net_a', maxlength: '15' });
		const createPort = E('input', { id: 'etm-create-port', value: '15901', inputmode: 'numeric' });
		createPort.oninput = () => { autoPort = false; };
		const createListenPort = E('input', { id: 'etm-create-listen-port', value: '11010', inputmode: 'numeric' });
		createListenPort.oninput = () => { autoListenPort = false; };
		const createPeer = E('textarea', { id: 'etm-create-peer', rows: '3', spellcheck: 'false' });
		const createButton = E('button', { id: 'etm-create', class: 'btn cbi-button-add' }, _('Save disabled draft'));
		settingsPanel.append(
			E('h3', {}, _('Common settings')),
			E('div', { class: 'cbi-value' }, [E('label', {}, _('Display name')), labelInput, saveLabelButton]),
			E('div', { class: 'cbi-value' }, [E('label', {}, _('Network name')), nameInput]),
			E('div', { class: 'cbi-value' }, [E('label', {}, _('Local node name')), hostnameInput]),
			E('div', { class: 'cbi-value' }, [E('label', {}, _('TUN IPv4 / prefix')), addressInput]),
			E('div', { class: 'cbi-value' }, [E('label', {}, _('TUN device')), deviceInput]),
			E('div', { class: 'cbi-value' }, [E('label', {}, _('Listener URI (one per line)')), listenersInput]),
			E('div', { class: 'cbi-value' }, [E('label', {}, _('Network secret')), secretMode]),
			E('div', { class: 'cbi-value' }, [E('label', {}, _('New secret')), secretInput])
		);
		const generated = E('section', { class: 'cbi-section' }, [
			E('h3', {}, _('Create network')),
			E('p', {}, _('The template denies ACL traffic by default. Add only intended allow rules, then set LAN, WAN and cross-network policy separately.')),
			E('div', { class: 'cbi-value' }, [E('label', {}, _('Local ID')), createId]),
			E('div', { class: 'cbi-value' }, [E('label', {}, _('Display name')), createLabel]),
			E('div', { class: 'cbi-value' }, [E('label', {}, _('Network name')), createName]),
			E('div', { class: 'cbi-value' }, [E('label', {}, _('Network secret')), createSecret]),
			E('div', { class: 'cbi-value' }, [E('label', {}, _('TUN IPv4 / prefix')), createAddress]),
			E('div', { class: 'cbi-value' }, [E('label', {}, _('TUN device')), createDevice]),
			E('div', { class: 'cbi-value' }, [E('label', {}, _('Local RPC port')), createPort]),
			E('div', { class: 'cbi-value' }, [E('label', {}, _('EasyTier listener port')), createListenPort]),
			E('div', { class: 'cbi-value' }, [E('label', {}, _('Peer URI (one per line; optional)')), createPeer]), createButton
		]);
		const actions = E('div', { class: 'cbi-value' });
		const loadButton = E('button', { id: 'etm-load-source', class: 'btn' }, _('Explicitly load source'));
		const saveButton = E('button', { id: 'etm-save', class: 'btn' }, _('Save draft'));
		const validateButton = E('button', { id: 'etm-validate', class: 'btn' }, _('Validate on router'));
		const applyButton = E('button', { id: 'etm-apply', class: 'btn cbi-button-action' }, _('Apply draft'));
		const enableButton = E('button', { id: 'etm-enable', class: 'btn' }, _('Enable network'));
		const disableButton = E('button', { id: 'etm-disable', class: 'btn' }, _('Disable network'));
		const restoreButton = E('button', { id: 'etm-restore', class: 'btn' }, _('Restore last known good config'));
		const deleteButton = E('button', { id: 'etm-delete', class: 'btn cbi-button-reset' }, _('Delete network'));
		const diagnoseButton = E('button', { id: 'etm-diagnose', class: 'btn' }, _('Sample diagnostics'));
		const importButton = E('button', { id: 'etm-import', class: 'btn' }, _('Read fixed legacy config path'));
		const importPasteButton = E('button', { id: 'etm-import-paste', class: 'btn' }, _('Import legacy Core TOML'));
		const syncFormButton = E('button', { id: 'etm-sync-form', class: 'btn' }, _('Apply Peer and ACL form edits to TOML'));
		const copySourceNotice = E('p', {}, _('If no legacy file exists, paste TOML extracted from your backup into the source editor.'));
		const checklist = E('p', { class: 'alert-message' }, _('Network boundary: configure an unmanaged interface, a dedicated firewall zone and a fallback route in native LuCI first. This manager does not change network, firewall or Passwall.'));
		const privacyNote = E('p');
		const sourcesTitle = E('h3', {}, _('Advanced TOML (contains secrets; cleared when leaving this page)'));
		const peerTitle = E('h3', {}, _('Peer form'));
		const aclTitle = E('h3', {}, _('ACL chain form'));

		actions.append(loadButton, saveButton, validateButton, applyButton,
			E('label', {}, [_('Enable this network after applying'), startAfterApply]), enableButton, disableButton,
			restoreButton, deleteButton, diagnoseButton, importButton, importPasteButton);
		editorPanel.append(sourcesTitle, copySourceNotice, source);
		peerPanel.append(peerTitle, peerEditor);
		aclPanel.append(aclTitle, aclControls, syncFormButton);

		privacyButton.onclick = async () => {
			if (!privacy && dirty && !confirm(_('Entering privacy mode clears unsaved source from this browser. Continue?'))) return;
			privacy = !privacy;
			viewEpoch++;
			if (privacy) {
				finishEditing();
				clearCreateForm();
			}
			privacyNote.textContent = privacy ? _('Privacy mode: network names and addresses are hidden from status.') : '';
			await refresh(activeId());
		};
		refreshButton.onclick = () => refresh(activeId()).catch(error => reportError(error));
		copyButton.onclick = async () => {
			const text = JSON.stringify({ networks: publicRows(), diagnosis: publicDiagnosis() }, null, 2);
			try {
				if (navigator.clipboard?.writeText) await navigator.clipboard.writeText(text);
				else {
					const fallback = E('textarea', { readonly: true });
					fallback.value = text; document.body.append(fallback); fallback.select();
					const copied = document.execCommand('copy'); fallback.remove();
					if (!copied) throw { uiMessage: _('Could not copy status automatically.') };
				}
				say(_('Status copied.'));
			} catch (error) { reportError(error); }
		};
		stunButton.onclick = async () => {
			try {
				let result = await rpc.stun();
				if (privacy && result?.ok) result = { ok: true, result: {
					udp_nat_type: result.result?.udp_nat_type ?? null,
					tcp_nat_type: result.result?.tcp_nat_type ?? null
				} };
				say(result?.ok === true ? localizedDiagnosis(result) : result, result?.ok !== true);
			}
			catch (error) { reportError(error); }
		};
		let lastPickerId = '';
		const markFormChanged = () => { if (loaded) { formsDirty = true; dirty = true; } };
		picker.onchange = () => {
			if (dirty && !confirm(_('Discard unsaved browser edits?'))) {
				picker.value = lastPickerId;
				return;
			}
			lastPickerId = picker.value;
			viewEpoch++;
			finishEditing();
		};
		source.oninput = () => { sourceDirty = true; dirty = true; };
		peerEditor.oninput = markFormChanged;
		nameInput.oninput = markFormChanged;
		hostnameInput.oninput = markFormChanged;
		addressInput.oninput = markFormChanged;
		deviceInput.oninput = markFormChanged;
		listenersInput.oninput = markFormChanged;
		secretMode.onchange = markFormChanged;
		secretInput.oninput = markFormChanged;
		aclControls.onchange = markFormChanged;
		saveLabelButton.onclick = async () => {
			const id = activeId();
			const epoch = viewEpoch;
			try { const result = await rpc.label(id, labelInput.value.trim()); assertResult(result); await refresh(id); say(_('Display name saved.')); }
			catch (error) { if (epoch === viewEpoch && activeId() === id) reportError(error); }
		};
		createButton.onclick = async () => {
			const id = createId.value.trim();
			const port = Number(createPort.value);
			const listenPort = Number(createListenPort.value);
			const networkSecret = createSecret.value || [...crypto.getRandomValues(new Uint8Array(32))]
				.map(value => value.toString(16).padStart(2, '0')).join('');
			createSecret.value = networkSecret;
			const draft = makeTemplate({ id: id, name: createName.value.trim(), secret: networkSecret,
				ipv4: createAddress.value.trim(), device: createDevice.value.trim(), port: port,
				listenPort: listenPort,
				peer: createPeer.value });
			try {
				createSecret.value = '';
				const epoch = viewEpoch;
				const result = await rpc.create(id, createLabel.value.trim(), port, draft);
				assertResult(result);
				if (epoch !== viewEpoch) {
					await refresh(activeId());
					return;
				}
				await refresh(id);
				if (!privacy) await loadSource(id);
				say(_('The network was saved as a disabled draft. Core was not started.'));
			} catch (error) { reportError(error); }
		};
		loadButton.onclick = () => loadSource(activeId()).catch(error => reportError(error));
		saveButton.onclick = async () => {
			if (!loaded) return say(_('Explicitly load the source first.'), true);
			try {
				patchStructuredSource();
				const result = await rpc.save(activeId(), displayedSource(), sourceRevision);
				assertResult(result);
				sourceRevision = result.revision;
				originalSource = displayedSource();
				source.value = originalSource; editorBaseline = source.value; dirty = false;
				sourceDirty = false; formsDirty = false;
				await refresh(activeId());
				say(_('Draft saved.'));
			} catch (error) { reportError(error); }
		};
		validateButton.onclick = async () => {
			if (!loaded) return say(_('Explicitly load the source first.'), true);
			try {
				patchStructuredSource();
				if (dirty) {
					const saved = await rpc.save(activeId(), displayedSource(), sourceRevision);
					assertResult(saved);
					sourceRevision = saved.revision; originalSource = displayedSource(); source.value = originalSource;
					editorBaseline = source.value; dirty = false; sourceDirty = false; formsDirty = false;
				}
				const result = await rpc.validate(activeId());
				say(result?.ok === true ? _('Configuration is valid.') : result, result?.ok !== true);
			} catch (error) { reportError(error); }
		};
		applyButton.onclick = async () => {
			if (!loaded) return say(_('Explicitly load the source first.'), true);
			try {
				patchStructuredSource();
				if (dirty) {
					const saved = await rpc.save(activeId(), displayedSource(), sourceRevision);
					assertResult(saved);
					sourceRevision = saved.revision; originalSource = displayedSource(); source.value = originalSource;
					editorBaseline = source.value; dirty = false; sourceDirty = false; formsDirty = false;
				}
				const result = await rpc.apply(activeId(), sourceRevision, startAfterApply.checked);
				assertResult(result);
				await refresh(activeId());
				say(_('Configuration applied.'));
			} catch (error) { reportError(error); }
		};
		enableButton.onclick = async () => {
			if (!confirm(_('Enable this network?'))) return;
			const id = activeId();
			const epoch = viewEpoch;
			try { const result = await rpc.enable(id, true); say(result?.ok ? _('Network enabled.') : result, !result?.ok); await refreshAfterOperation(id, !result?.ok); }
			catch (error) { if (epoch === viewEpoch && activeId() === id) reportError(error); }
		};
		disableButton.onclick = async () => {
			if (!confirm(_('Disable this network?'))) return;
			const id = activeId();
			const epoch = viewEpoch;
			try { const result = await rpc.enable(id, false); say(result?.ok ? _('Network disabled.') : result, !result?.ok); await refreshAfterOperation(id, !result?.ok); }
			catch (error) { if (epoch === viewEpoch && activeId() === id) reportError(error); }
		};
		restoreButton.onclick = async () => {
			if (!confirm(_('Restore the last known good config? The current draft is preserved, and the active config becomes the next recovery copy.'))) return;
			const id = activeId();
			const epoch = viewEpoch;
			try { const result = await rpc.restore(id); say(result?.ok ? _('The last known good configuration was restored.') : result, !result?.ok); await refreshAfterOperation(id, !result?.ok); }
			catch (error) { if (epoch === viewEpoch && activeId() === id) reportError(error); }
		};
		deleteButton.onclick = async () => {
			if (!confirm(_('Delete this network active config, draft, recovery copy and metadata? Separate backups may still contain its secret.'))) return;
			try { const result = await rpc.remove(activeId()); if (!result?.ok) return say(result, true); viewEpoch++; finishEditing(); await refresh(); say(_('Network deleted.')); }
			catch (error) { reportError(error); }
		};
		diagnoseButton.onclick = async () => {
			const id = activeId();
			const epoch = viewEpoch;
			try {
				const result = await rpc.diagnose(id);
				if (epoch !== viewEpoch || activeId() !== id) return;
				currentDiagnosis = result;
				say(currentDiagnosis?.ok ? localizedDiagnosis(publicDiagnosis()) : currentDiagnosis, !currentDiagnosis?.ok);
			}
			catch (error) { if (epoch === viewEpoch && activeId() === id) reportError(error); }
		};
		importButton.onclick = async () => {
			const epoch = viewEpoch;
			const selectedId = activeId();
			try {
				if (dirty && !confirm(_('Discard unsaved browser edits and load the legacy config?'))) return;
				const result = await rpc.importLegacy();
				if (epoch !== viewEpoch || privacy || activeId() !== selectedId) return;
				assertResult(result);
				if (selected()) {
					if (!loaded) await loadSource(activeId());
					if (epoch !== viewEpoch || privacy || activeId() !== selectedId || !loaded) return;
					viewEpoch++;
					currentDiagnosis = null;
					originalSource = result.source; source.value = result.source; source.hidden = false;
					editorBaseline = source.value; dirty = true;
					populateSettings(); populateStructured();
					say(_('The legacy configuration is loaded in this browser. Save it as a draft and review the network boundaries.'));
					return;
				}
				if (!confirm(_('Import the old config as a disabled draft? Core will not start.'))) return;
				const parsed = TOML.parse(result.source, { integersAsBigInt: 'asNeeded' });
				createName.value = parsed.network_identity?.network_name || createName.value;
				createAddress.value = parsed.ipv4 || createAddress.value;
				createDevice.value = parsed.flags?.dev_name || createDevice.value;
				const created = await rpc.create(createId.value.trim(), createLabel.value.trim(), Number(createPort.value), result.source);
				assertResult(created);
				if (epoch !== viewEpoch || privacy) {
					await refresh(activeId());
					return;
				}
				await refresh(created.id);
				if (epoch === viewEpoch && !privacy) await loadSource(created.id);
				say(_('The legacy configuration was imported as a disabled draft. Review the network boundaries and validate it before applying.'));
			} catch (error) { if (epoch === viewEpoch && !privacy && activeId() === selectedId) reportError(error); }
		};
		importPasteButton.onclick = () => {
			if (!activeId()) return say(_('Create or select a disabled draft before importing legacy TOML.'), true);
			if (!loaded) return loadSource(activeId()).catch(error => reportError(error));
			source.focus(); source.select(); say(_('If no legacy file exists, paste TOML extracted from your backup into the source editor.'));
		};
		function patchStructuredSource() {
			if (!loaded) throw { uiMessage: _('Explicitly load the source first.') };
			if (sourceDirty && formsDirty) throw { uiMessage: _('Edit either the source or structured fields, then reload before mixing both modes.') };
			if (sourceDirty || !formsDirty) return;
			const before = displayedSource();
			const next = TOML.parse(before, { integersAsBigInt: 'asNeeded' });
			if (nameInput.value.trim() !== settingsBaseline.name) { next.network_identity = next.network_identity || {}; next.network_identity.network_name = nameInput.value.trim(); }
			if (hostnameInput.value.trim() !== settingsBaseline.hostname) next.hostname = hostnameInput.value.trim();
			if (addressInput.value.trim() !== settingsBaseline.address) next.ipv4 = addressInput.value.trim();
			if (deviceInput.value.trim() !== settingsBaseline.device) { next.flags = next.flags || {}; next.flags.dev_name = deviceInput.value.trim(); }
			const listenerLines = listenersInput.value.split(/\n+/).map(value => value.trim()).filter(Boolean);
			if (listenerLines.join('\n') !== settingsBaseline.listeners) next.listeners = listenerLines;
			if (secretMode.value === 'replace') {
				if (!secretInput.value) throw { uiMessage: _('The replacement network secret is empty.') };
				next.network_identity = next.network_identity || {};
				next.network_identity.network_secret = secretInput.value;
			}
			else if (secretMode.value === 'clear' && next.network_identity)
				delete next.network_identity.network_secret;
			const peerLines = peerEditor.value.split(/\n+/).map(value => value.trim()).filter(Boolean);
			if (peerEditor.value !== peerBaseline) {
				const original = Array.isArray(next.peer) ? next.peer : [];
				const byUri = new Map();
				for (const peer of original) {
					const values = byUri.get(peer.uri) || [];
					values.push(peer);
					byUri.set(peer.uri, values);
				}
				next.peer = peerLines.map(uri => {
					const retained = byUri.get(uri)?.shift();
					return retained ? { ...retained, uri } : { uri };
				});
			}
			const chains = next.acl?.acl_v1?.chains;
			if (Array.isArray(chains)) {
				aclControls.querySelectorAll('[data-chain]').forEach(row => {
					const index = Number(row.dataset.chain);
					const chain = chains[index];
					if (!chain) return;
					chain.enabled = row.querySelector('input[type=checkbox]').checked;
					const action = row.querySelector('select');
					if (action.value !== action.dataset.originalValue)
						chain.default_action = Number(action.value);
				});
			}
			const patched = TOML.patch(before, next);
			const verified = TOML.parse(patched, { integersAsBigInt: 'asNeeded' });
			if (JSON.stringify((verified.peer || []).map(peer => peer.uri)) !== JSON.stringify(peerLines))
				throw { uiMessage: _('The Peer result differs from the form. The source was not changed.') };
			const secretChanged = String(secretFrom(before) ?? '') !== String(secretFrom(patched) ?? '');
			if (secretMode.value === 'keep' && secretChanged) throw { uiMessage: _('The structured edit unexpectedly changed the network secret.') };
			if (secretMode.value === 'replace' && String(secretFrom(patched) ?? '') !== secretInput.value) throw { uiMessage: _('The replacement secret did not round-trip.') };
			if (secretMode.value === 'clear' && secretFrom(patched) != null) throw { uiMessage: _('The secret key was not removed.') };
			originalSource = patched; source.value = patched; source.hidden = false; editorBaseline = source.value;
			populateSettings(); populateStructured();
			sourceDirty = false; formsDirty = false; dirty = true;
			say(_('Network secret changed: %s; source size: %d bytes')
				.replace('%s', secretChanged ? _('Yes') : _('No'))
				.replace('%d', '' + patched.length));
		}
		syncFormButton.onclick = () => {
			try { patchStructuredSource(); }
			catch (error) { reportError(error); }
		};
		window.addEventListener('beforeunload', event => {
			if (dirty) { event.preventDefault(); event.returnValue = ''; }
		});
		window.addEventListener('pagehide', () => {
			viewEpoch++;
			finishEditing();
			clearCreateForm();
		});

		function clearCreateForm() {
			createId.value = '';
			createLabel.value = '';
			createName.value = '';
			createSecret.value = '';
			createAddress.value = '';
			createDevice.value = '';
			createPeer.value = '';
		}

		const writeButtons = [ saveLabelButton, createButton, saveButton, validateButton, applyButton,
			enableButton, disableButton, restoreButton, deleteButton, importButton ];
		for (const button of writeButtons) {
			const handler = button.onclick;
			button.onclick = async event => {
				if (writeBusy) return;
				writeBusy = true;
				const controls = [...writeButtons, picker];
				const disabled = controls.map(control => control.disabled);
				controls.forEach(control => { control.disabled = true; });
				try { await handler.call(button, event); }
				finally {
					writeBusy = false;
					controls.forEach((control, index) => { control.disabled = disabled[index]; });
				}
			};
		}

		const page = E('div', { class: 'cbi-map' }, [
			E('div', { class: 'cbi-section' }, [title, privacyButton, refreshButton, copyButton, stunButton, privacyNote, rows]),
			pickerRow, settingsPanel, actions, checklist, generated, editorPanel, peerPanel, aclPanel, status
		]);
		await refresh();
		return page;
	}
});
