import assert from 'node:assert/strict';
import { readFile } from 'node:fs/promises';
import { parse, patch } from '../../package/luci-app-easytier-manager/htdocs/luci-static/resources/easytier-manager/toml-patch.js';

const path = new URL('./fixtures/easytier-rich.toml', import.meta.url);
const source = await readFile(path, 'utf8');
const original = parse(source, { integersAsBigInt: 'asNeeded' });
assert.equal(patch(source, original), source, 'no-op must preserve exact bytes');
assert.equal(original.future_experimental_quota, 9007199254740993n);

const updated = structuredClone(original);
updated.peer[1].uri = 'tcp://203.0.113.55:11010';
updated.acl.acl_v1.chains[0].default_action = 1;
updated.acl.acl_v1.chains[1].default_action = 2;
const changed = patch(source, updated);
const parsed = parse(changed, { integersAsBigInt: 'asNeeded' });
assert.equal(parsed.peer[1].uri, 'tcp://203.0.113.55:11010');
assert.equal(parsed.acl.acl_v1.chains[0].default_action, 1);
assert.equal(parsed.acl.acl_v1.chains[1].default_action, 2);
assert.equal(parsed.network_identity.network_secret, original.network_identity.network_secret);
assert.equal(parsed.future_experimental_quota, 9007199254740993n);
assert.ok(changed.includes("instance_name = 'prod-b'"));
assert.ok(changed.includes("inline_hint = { region = 'iad', tier = 2 }"));
assert.ok(changed.includes('# Secondary relay (RFC 5737 TEST-NET-2)'));
assert.equal(changed.split('\n').filter(line => line.startsWith('uri =')).length, 2);

const crlf = "# synthetic comment\r\n[network_identity]\r\nnetwork_name = 'before' # retained\r\nnetwork_secret = 'synthetic'\r\n[flags]\r\ndev_name = 'et_demo'";
const crlfValue = parse(crlf);
assert.equal(patch(crlf, crlfValue), crlf, 'CRLF and missing final newline must survive a no-op');
crlfValue.network_identity.network_name = 'after';
crlfValue.network_identity.network_secret = undefined;
const crlfChanged = patch(crlf, crlfValue);
assert.ok(crlfChanged.includes("network_name = 'after' # retained\r\n"));
assert.ok(!crlfChanged.includes('network_secret'));
assert.ok(!crlfChanged.includes('\n') || crlfChanged.includes('\r\n'));
assert.equal(parse(crlfChanged).network_identity.network_name, 'after');
assert.equal(parse(crlfChanged).network_identity.network_secret, undefined);

console.log(JSON.stringify({
  exact_noop: true,
  large_integer: String(parsed.future_experimental_quota),
  targeted_changes: 3,
  secret_preserved: parsed.network_identity.network_secret === original.network_identity.network_secret,
  CRLF_without_final_newline: true,
  explicit_secret_removal: true
}));
