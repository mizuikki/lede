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

// --- v2 extensions: peer reorder/add/delete/bulk, ACL unknown preservation, secret replace ---
{
  const src = [
    '# header comment',
    'instance_name = "demo"',
    'hostname = "old-host"',
    'ipv4 = "10.250.0.1/24"',
    'future_quota = 9007199254740993',
    '',
    '[network_identity]',
    'network_name = "demo-net"',
    'network_secret = "old-secret-123"',
    '',
    '# first peer comment',
    '[[peer]]',
    'uri = "tcp://192.0.2.1:11010"',
    'cost = 7',
    'extra_hint = "keep-me"',
    '',
    '# second peer comment',
    '[[peer]]',
    'uri = "udp://198.51.100.2:11010"',
    'cost = 9',
    '',
    '[flags]',
    'dev_name = "et_demo"',
    '',
    '[[acl.acl_v1.chains]]',
    'name = "inbound-policy"',
    'chain_type = 1',
    'enabled = true',
    'default_action = 9',
    '',
    '[[acl.acl_v1.chains.rules]]',
    'name = "allow-one"',
    'priority = 100',
    'enabled = true',
    'protocol = 1',
    'action = 1',
    '',
    '[[acl.acl_v1.chains]]',
    'name = "outbound-policy"',
    'chain_type = 2',
    'enabled = false',
    'default_action = 2',
    ''
  ].join('\n');
  const doc = parse(src, { integersAsBigInt: 'asNeeded' });
  // Hostname patch then display-name-only flow simulation: hostname in TOML must survive unrelated patch.
  const d1 = parse(src, { integersAsBigInt: 'asNeeded' });
  d1.hostname = 'toml-custom-host';
  const s1 = patch(src, d1);
  const d2 = parse(s1, { integersAsBigInt: 'asNeeded' });
  assert.equal(d2.hostname, 'toml-custom-host');
  // Peer reorder preserves objects (extra fields) and comments.
  const d3 = parse(s1, { integersAsBigInt: 'asNeeded' });
  const tmp = d3.peer[0]; d3.peer[0] = d3.peer[1]; d3.peer[1] = tmp;
  const s3 = patch(s1, d3);
  const p3 = parse(s3, { integersAsBigInt: 'asNeeded' });
  assert.equal(p3.peer[0].uri, 'udp://198.51.100.2:11010');
  assert.equal(p3.peer[0].cost, 9);
  assert.equal(p3.peer[1].extra_hint, 'keep-me');
  assert.equal(p3.future_quota, 9007199254740993n);
  assert.ok(s3.includes('# first peer comment') || s3.includes('# second peer comment'), 'peer comments preserved');
  // Peer add + delete.
  const d4 = parse(s3, { integersAsBigInt: 'asNeeded' });
  d4.peer.push({ uri: 'tcp://203.0.113.9:11010' });
  const s4 = patch(s3, d4);
  assert.equal(parse(s4).peer.length, 3);
  const d5 = parse(s4);
  d5.peer.splice(0, 1);
  const s5 = patch(s4, d5);
  assert.equal(parse(s5).peer.length, 2);
  // Bulk replace reusing matching objects preserves extras.
  const d6 = parse(s5, { integersAsBigInt: 'asNeeded' });
  const byUri = new Map((d6.peer || []).map(p => [p.uri, p]));
  d6.peer = ['tcp://192.0.2.1:11010', 'tcp://203.0.113.9:11010'].map(uri => byUri.get(uri) || { uri });
  const s6 = patch(s5, d6);
  const p6 = parse(s6);
  assert.equal(p6.peer[0].extra_hint, 'keep-me');
  // ACL: unknown default_action 9 preserved when untouched; toggling enabled + known action keeps rules.
  const d7 = parse(src, { integersAsBigInt: 'asNeeded' });
  assert.equal(d7.acl.acl_v1.chains[0].default_action, 9);
  d7.acl.acl_v1.chains[0].enabled = false;
  d7.acl.acl_v1.chains[1].default_action = 1;
  const s7 = patch(src, d7);
  const p7 = parse(s7);
  assert.equal(p7.acl.acl_v1.chains[0].default_action, 9);
  assert.equal(p7.acl.acl_v1.chains[0].enabled, false);
  assert.equal(p7.acl.acl_v1.chains[0].rules[0].name, 'allow-one');
  assert.equal(p7.acl.acl_v1.chains[1].default_action, 1);
  // Secret replace with special characters; clear removes key.
  const d8 = parse(src, { integersAsBigInt: 'asNeeded' });
  d8.network_identity.network_secret = 'abc"def\\ghi';
  const s8 = patch(src, d8);
  assert.equal(parse(s8).network_identity.network_secret, 'abc"def\\ghi');
  const d9 = parse(s8);
  delete d9.network_identity.network_secret;
  const s9 = patch(s8, d9);
  assert.equal(parse(s9).network_identity.network_secret, undefined);
  assert.ok(!s9.includes('network_secret'));
  // Parse error exposes line without requiring message (production must only read line).
  let caught = null;
  try { parse('hostname = "x"\nbroken [\n'); } catch (e) { caught = e; }
  assert.ok(caught, 'invalid TOML must throw');
  assert.equal(caught.line, 2);
}
console.log(JSON.stringify({ v2_extensions: true }));
