#!/usr/bin/ucode

import * as fs from 'fs';
import { cursor } from 'uci';

const root = '/etc/easytier-manager';
const pendingRoot = root + '/pending';
const cfg = 'easytier_manager';
const uci = cursor();
let fatal = false;

function record_enabled(record) {
	if (!record) return false;
	return record.enabled === true || record.enabled === 1 || record.enabled === '1' || record.enabled === 'true';
}

function valid_id(id) {
	return match(id, /^[a-z][a-z0-9_]{0,23}$/);
}

function path_name(path) {
	let parts = split(path, '/');
	return parts[length(parts) - 1];
}

function file_exists(path) {
	try { return fs.stat(path) != null; }
	catch (e) { return false; }
}

function sync_filesystem() {
	let process = fs.popen('/bin/sync', 'r');
	if (!process) return false;
	process.read('all');
	return process.close() == 0;
}

function remove_transaction(directory) {
	let transaction = directory + '/transaction.json';
	if (file_exists(transaction) && fs.unlink(transaction) !== true) return false;
	if (!sync_filesystem()) return false;
	for (let item in fs.glob(directory + '/*'))
		if (fs.unlink(item) !== true) return false;
	if (fs.rmdir(directory) !== true) return false;
	return sync_filesystem();
}

function replace_from_backup(path, backup, existed) {
	if (existed) {
		let content = fs.readfile(backup, 65537);
		if (content == null || length(content) > 65536)
			return false;
		let temporary = path + '.recover';
		if (fs.writefile(temporary, content) != length(content)) {
			fs.unlink(temporary);
			return false;
		}
		if (fs.chmod(temporary, 384) !== true || fs.rename(temporary, path) !== true) {
			fs.unlink(temporary);
			return false;
		}
	}
	else if (file_exists(path) && !fs.unlink(path)) {
		return false;
	}
	return sync_filesystem();
}

if (!file_exists(pendingRoot))
	exit(0);

function disable_instance(id) {
	uci.load(cfg);
	if (!uci.get(cfg, id)) return true;
	uci.set(cfg, id, 'enabled', '0');
	if (!uci.commit(cfg)) return false;
	return sync_filesystem();
}

for (let entry in fs.glob(pendingRoot + '/*')) {
	let id = path_name(entry);
	if (!valid_id(id))
		continue;
	if (!file_exists(entry + '/transaction.json')) {
		if (!remove_transaction(entry)) fatal = true;
		continue;
	}

	let record = null;
	try { record = json(fs.readfile(entry + '/transaction.json')); }
	catch (e) { record = null; }
	if (!record || record.id != id) {
		fatal = true;
		if (!disable_instance(id)) fatal = true;
		printf('EasyTier manager found an invalid recovery record for %s\n', id);
		continue;
	}
	uci.load(cfg);
	if (trim(fs.readfile(entry + '/committed', 16) || '') == '1') {
		if (!remove_transaction(entry)) fatal = true;
		continue;
	}

	let ok = true;
	let files = record.files;
	if (type(files) != 'array') files = [ 'active', 'last_good' ];
	for (let name in files) {
		if (name != 'active' && name != 'last_good') {
			ok = false;
			continue;
		}
		let marker = entry + '/had_' + name;
		let existed = file_exists(marker);
		let target = root + '/' + name + '/' + id + '.toml';
		let backup = entry + '/' + name + '.toml';
		if (!replace_from_backup(target, backup, existed))
			ok = false;
	}

	if (record.had_section) {
		uci.set(cfg, id, 'network');
		uci.set(cfg, id, 'display_name', record.display_name ?? id);
		uci.set(cfg, id, 'enabled', record_enabled(record) ? '1' : '0');
		uci.set(cfg, id, 'rpc_port', '' + record.rpc_port);
		if (record.generation) uci.set(cfg, id, 'generation', '' + record.generation);
		if (record.revision) uci.set(cfg, id, 'revision', '' + record.revision);
	}
	else {
		uci.delete(cfg, id);
	}
	if (!uci.commit(cfg))
		ok = false;
	else if (!sync_filesystem())
		ok = false;

	if (ok) {
		if (!remove_transaction(entry)) fatal = true;
	}
	else {
		uci.load(cfg);
		if (!disable_instance(id)) fatal = true;
		printf('EasyTier manager retained incomplete recovery record for %s\n', id);
	}
}

exit(fatal ? 1 : 0);
