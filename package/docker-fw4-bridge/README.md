# docker-fw4-bridge

Experimental opt-in IPv4 authorization for Docker user-defined NAT bridges.
Installation leaves dynamic authorization and the independent WAN guard disabled.
The x86 profile includes the package without enabling either policy. Site authorization and the WAN target inventory remain administrator decisions.

Docker owns bridges, IPAM and publishing. UCI owns authorization. Network names
and Compose labels do not confer privileges. The worker only queries network
metadata over the local Unix socket, checks Linux bridge identity and IPv4 source
prefixes, then atomically replaces fw4 sets. It neither edits Docker chains nor
writes UCI on network events. No additional resident event daemon is installed.

## Install and configure

Build from the repository root:

```sh
make -j2 package/docker-fw4-bridge/compile V=s
```

Install the generated `bin/packages/x86_64/base/docker-fw4-bridge_*.ipk` in the
isolated test guest. Package dependencies include fw4, Docker CLI/daemon, ucode
fs/UCI modules, ubus and flock. Site configuration is an opkg conffile.

Example site configuration (documentation addresses, never production defaults):

```uci
config globals 'main'
 option enabled '1'
 option auto_internet '1'
 option startup_gate '0'
 option external_guard '0'
 option external_host_guard '0'
 option external_ipv6_guard '0'
 option permission_ttl '180'
 option reconcile_seconds '60'
 list internet_device 'eth1'
 list reserved_device 'docker0'
 list reserved_device 'dproxy0'
 list reserved_device 'easytier0'
 list reserved_device 'dbr-admin'
 list reserved_device 'dbr-metrics'
 list protected_net '10.203.0.0/24'

config ingress_guard 'site'
 option enabled '1'
 option host_guard '1'
 option ipv6_guard '1'
 list source_device 'eth1'

config ingress_target 'lan'
 option device 'br-lan'
 list subnet '192.0.2.0/24'
 list subnet6 '2001:db8:1::/64'

config network 'excluded'
 option name 'private_default'
 option policy 'unmanaged'
```

Name the single globals section `main` and the single ingress guard section `site`, as above; other section names are rejected by `check`.

`auto_internet=0` requires explicit `network` sections with `policy=internet`.
`auto_internet=1` preauthorizes all eligible ordinary bridges; exclusions still
win. No default grant covers LAN, router management, other bridges or VPNs.
Keep management bridges in `reserved_device` independently of firewall zones:
deleting a management zone must never turn that bridge into ordinary internet.

The WAN target list declares **non-Docker** destinations allowed to continue
through fw4. Each entry requires both output device and IPv4 subnet. Inventory
all legitimate LAN, guest, UPnP and port-forward targets before enabling the
guard. Its accept verdict does not bypass subsequent fw4 filtering. Reply-direction
established/related traffic can return; original-direction WAN traffic to an
unlisted target is dropped after DNAT, regardless of discovery or bridge name.
The IPv4 guard remains independent of IPv6. Explicit `ipv6_guard=1` enables the
same WAN target boundary for IPv6, using each target's `subnet6` list. Enable it
only after inventorying legitimate IPv6 forwarding destinations. `host_guard=1`
also protects WAN INPUT before fw4, with reply-direction state, required ICMPv6
control traffic and explicit `host_tcp_port`/`host_udp_port` lists; every other WAN
host path is refused. Port lists use single numeric ports 1–65535. These are site
policies: enabling them without a complete inventory can interrupt existing
services.

`external_guard=1` substitutes an administrator's explicit external IPv4 FORWARD
protection claim for the effective local FORWARD guard. Status reports it as
`external-unverified`; the package does not verify an upstream firewall. It
cannot supply one of the three local boundaries required by the strict gate.
`external_host_guard=1` and `external_ipv6_guard=1` explicitly assert equivalent
external INPUT/IPv6 protection if those local guards are disabled. Local and
external modes are mutually exclusive for each effective boundary. A local
boundary requires `site.enabled=1` and its sub-switch. `forward_guard` defaults to
1 with the site switch enabled; set it to 0 to use external IPv4 FORWARD protection
with local INPUT and IPv6. Residual sub-switches with `site.enabled=0` do not provide
protection. Dynamic activation requires all three boundaries to have a local guard
or an explicit external assertion. External
assertions remain unverified in status. TTL is restricted to 120–600 seconds, minute correction is currently exactly 60
seconds. Configure actual upstream management prefixes in `protected_net`.

`check` validates configuration syntax and protection declarations before devices
exist. `reload` applies the configuration and checks runtime coverage before
allowing renewal. A failed coverage check stages the new guard and retains the
previous kernel guard; correction applies the staged policy only after coverage
becomes valid. By default each declared internet exit must also be a live
site source device. A typo, a missing/down device or incomplete multi-WAN coverage
withdraws all dynamic grants. A failed coverage check keeps minute correction
scheduled; device arrival/recovery can resume grants with the same configuration.

Device lists need not be equal. For PPPoE and tunnels, normally guard the IP
ingress device after decapsulation as well as the physical host ingress; a physical
underlay alone does not cover forwarded inner IP traffic. For an asymmetric site, explicitly
map each differently named exit to its actual protected ingress devices:

```uci
config coverage 'asymmetric'
 option internet_device 'wan-exit'
 list source_device 'wan-entry'
```

The exit must be listed in `main.internet_device`, and every mapped source must
be listed in `site.source_device` and be present/up. Unmapped exits use symmetric
coverage. This is an administrator's topology declaration, not automatic proof of
routing symmetry or protection of arbitrary decapsulation paths. List every real
untrusted ingress, including tunnel devices where applicable. All-external mode
still checks exit availability and reports coverage as unverified. Strict boot
also waits for the declared devices to obtain IPv4 addresses; late devices do not
permanently disable runtime correction.

Activate with `/etc/init.d/docker-fw4-bridge reload`. The package installs one
owned, fw4-compatible script include and one marked root cron line. The include
only schedules a short worker; it never executes a rendered nft transaction or
waits for the writer lock. Static WAN protection has one owner and stays in
`inet docker_site_guard` across ordinary fw4 reload/restart. A separate
`inet docker_bridge_guard` retains the finite source, destination and INPUT
restrictions while native fw4 rules are being rebuilt. The same atomic transaction
renews both its sets and the native fw4 sets. Positive internet allowance is
inserted after native rules and before fw4's final rejection. No raw nft include
defines or mutates package sets inside fw4. Before clearing native rules on an
old-package migration, reload withdraws prior grants and initializes an empty
finite barrier from the old owned interface set. It never renews those old leases;
this preserves already managed INPUT/LAN restrictions until fresh discovery.
Absent objects use exclusive creation so a newly appearing same-named object
causes an atomic failure. An independent dynamic restriction
is necessary because an asynchronous post-reload worker alone would leave a gap
when a site has a broad native allow.

Normal events make no UCI writes or full fw4 calls. Explicit configuration reload
performs one native reload; newly missing owned script registration can be restored
by this operation. Existing conflicting/disabled include declarations are rejected.
The tree's BusyBox crond reads `/etc/crontabs/root`. User cron lines are preserved.
Disabled/unavailable cron is reported as degradation; finite leases still expire.

## Upgrade ownership and UCI persistence

Version 0.1.2 supports genuine upgrades from 0.1.0 and 0.1.1, including an
unrebooted 0.1.0 → 0.1.1 → 0.1.2 installation. The live post-install hook runs
`/usr/libexec/docker-fw4-bridge migrate`. Normal start, boot, reload, sync and
cleanup require actual ownership comments on both static chains and their rules.
They never infer ownership from an unmarked chain or a remembered RAM flag.

Explicit migration accepts an unmarked chain only when its base-chain structure
and complete ordered rule expressions match the current site policy, ignoring
anonymous counter values. Named-counter references retain their identity and
cannot be accepted as old anonymous statistics. It accepts old unmarked rules and the mixed marked rules produced
by 0.1.1, and rejects any unknown extra rule or foreign comment. Verified old
chains are flushed, deleted and recreated with comments in the same atomic nft
transaction. The table and all other chains, sets and stateful objects remain.
Marked chains are retained, so repeated migration does not replace their handles.
Both actual chain comments are checked after the transaction. The independent
finite barrier is established before removing old raw fw4 includes.

If the old rule bodies no longer match the current configuration, or a foreign
rule prevents migration, the installed code retains the old WAN protection and
refuses new authorization. Resolve the exact conflicting object or restore the
matching site configuration, then run `migrate`, `opkg configure docker-fw4-bridge`
if needed, and `sync`. A reboot is unnecessary. Do not delete the whole table to
repair a conflict. Ownership comments and identical policy expressions cannot
identify a malicious privileged writer impersonating this package.

The package no longer ships a uci-defaults script: this tree's generic post-install
handler would otherwise execute a global `uci commit`. Offline image installation
uses the native init hook; first boot creates the owned include through the same
management path. The live hook only migrates and enables this package's service.

Include creation/removal and persistent disable use isolated libuci changes.
An unchanged configuration needs no persistent write. If a required write meets
shared pending changes, the operation refuses with a diagnostic; the administrator
must explicitly save or revert those changes. Pending include conflicts also
refuse. The package never commits or clears another component's pending changes,
and it preserves foreign same-named sections whose type, path or contents differ.
`stop` remains temporary and performs no configuration persistence.

A private savedir alone does not isolate the default delta search in this libuci.
The writer instead stages changes under a unique private package alias, verifies
the affected persistent objects again, then uses native merge commit with a
temporary alias on the target filesystem. Other disk changes are retained, and
pending shared deltas are checked again before committing. Temporary files are
removed; there is no periodic persistence or new resident process. Independent
rpcd/LuCI sessions retain their own deltas and use their normal Save & Apply path.
All package writers share the existing lock; arbitrary privileged writers do not
share it, so ownership comments and the checks are not a root-level security lock.

Uninstall preparation and removal also refuse shared pending changes to this
package, preventing native opkg from deleting an unmodified conffile beneath a
user delta. Save or revert that delta explicitly before removal.
Uninstall preparation persists only owned include removal before changing live
protection. A persistence failure leaves the current guard and grants intact.
If kernel cleanup subsequently fails, the script attempts to restore the owned
include and leaves the safe-removal marker absent; repair the reported conflict
and reload or repeat preparation. No include write is needed when none is owned.

## Fixed management bridges

Use separate Docker-owned devices for each trust subject:

```yaml
networks:
  management:
    driver: bridge
    driver_opts:
      com.docker.network.bridge.name: dbr-admin
    ipam:
      config:
        - subnet: 172.30.20.0/24
```

Bind an exact native UCI firewall zone to `dbr-admin`, with reject input/output
forwarding defaults as appropriate to the site. Permit only the management
client's `/32` over its LAN device to the published UI, and only this bridge to
the designated overlay peer's TCP 5001. Put precise allows and fallback denies
before zone DNAT acceptance. In this fw4 version, `src=lan` puts some rules in
`forward_lan`, after global fallback rules. Use native `src=*` plus
`device=br-lan`, `direction=in`, `src_ip=192.0.2.91/32` for a global UI allow; use
`src=*`, `device=dbr-admin`, `direction=in` for the global relay allow. Both
precede global rejects for the target/source bridge. The tested complete native
configuration is in the integration `fixtures/management.sh`. Add host INPUT rules for the UI port and direct
routing rules for the container path. A second service uses `dbr-metrics`, its own
zone, target and port, with no package code changes. These are native firewall
and LuCI policies, not policies synthesized by this package.

Every container joining the same management bridge inherits that bridge's network
permissions. Exclusive membership is an operational convention, not container
identity authentication. Docker socket access allows an administrator to join
any bridge, alter endpoints and bypass this trust model. Optional IP/MAC matches
are site rules, not the package's stable identity mechanism.

## Diagnostics, lifecycle and limits

```sh
/usr/libexec/docker-fw4-bridge check
/usr/libexec/docker-fw4-bridge sync
/usr/libexec/docker-fw4-bridge status
nft list set inet fw4 dfb_sources
nft list chain inet docker_site_guard forward_guard
```

RAM state is under `/var/run/docker-fw4-bridge`. `status` returns one JSON object
and performs bounded, read-only kernel/configuration observations. It neither
renews a lease nor recreates a table. It distinguishes:

- `persistent_configuration`, current UCI configuration and pending changes;
- temporary `stopped`, and current `disabled`, `active`, `idle`, `expired` or `degraded` state;
- actual leases in each table and their intersection, with kernel expiry in seconds (0 denotes the remaining fraction of a second);
- `kernel_authorization_present` from `authorization_valid` under current configuration/protection;
- actual owned static rules, configuration agreement, missing devices and uncovered exits;
- minute correction, current offload, the last successful snapshot and the latest failure.

Historical `accepted` networks and `valid_until` appear only inside
`last_success_snapshot`; they are not a claim of current permission. A failed
withdrawal can leave finite actual leases even after disable, and status shows
that distinction. Full network responses are temporary; container environments,
credentials and remote contexts are never queried.
Unknown or conflicting identity, IPv6 networks, internal networks, special gateway
modes, disabled masquerading and explicit/ambiguous UCI zones are excluded.
Device prefix wildcards and negation follow the native zone match. Unsupported
or ambiguous subnet/zone forms exclude candidates conservatively; netifd-owned
bridges are also excluded.

The dynamic fw4 restrictions reject original-direction inbound traffic to
automatically managed bridges. A service needing LAN publishing uses an explicit
native zone, which excludes it from automatic internet management. Rejections run in the independent dynamic hook before fw4, and also at the
head of native INPUT/FORWARD before established acceptance, global user allows
and DNAT acceptance. Positive public authorization runs at
chain-append before fw4's final default rejection, preserving native site denies. Source authorization combines ifindex and
IPv4 prefix with timeout. A separate interface set rejects spoofed sources and
IPv6 on admitted bridges. Same-bridge traffic may bypass routed hooks and is a
Docker/site responsibility. API failure stops renewal and attempts withdrawal;
transaction failure leaves only the previous finite leases. This does not flush
conntrack. Offloaded old sessions may continue after TTL; status reports offload.
The real guest confirmed incomplete/blocked API withdrawal and configuration
generation rejection. Object comments identify owned tables, chains, rules and sets. Every worker and
lifecycle update checks ownership; an unowned same-named object is preserved and
blocks its management. Static updates flush only owned chains, retaining unrelated
chains/sets/stateful objects in an owned table. Foreign rules in an owned
chain block its flush/removal. Only explicit migration may accept a complete
known legacy rule sequence under its marked table; normal operation always
requires actual chain and rule comments. Native rule removal uses owned rule handles. Unknown
or failed observations never authorize taking over an object. Native fw4 itself
deletes its whole table on restart; the package cannot preserve unrelated objects
inside that table against that native operation. A changed authorization configuration requires `reload`;
the worker never commits a snapshot from a different generation. The local firmware suites measure cold starts, old TCP sessions and failed transaction expiry. Enable both software and hardware offload only with the understanding that an already offloaded flow can bypass later routed-hook decisions.

`fw4 stop` deletes only `inet fw4` and leaves the guard. This tree's **firewall init
stop calls `fw4 flush`, which deletes every nft table**, including the guard.
A global flush, manual guard deletion, firewall complete stop and manual Docker
startup remain bypass paths. Local INPUT/IPv6 guards cover direct host-network and
docker-proxy WAN listeners when explicitly enabled; host reverse proxies and
application-level relays still need site application policy. The package currently
cannot claim continuous protection on these paths.

For strict boot, disable independent dockerd autostart first, then explicitly set
`startup_gate=1`. Boot prepares all three validated local guards before firewall/Docker. A bounded one-shot
gate then waits for the declared devices to acquire IPv4 addresses, reloads fw4
and calls the unchanged dockerd init script. It has no resident listener and no
respawn loop. This avoids an early fw4 reload before the boot-time modules and
network are ready. It rejects independent dockerd autostart on its
boot path. Test this mode on the target site before enabling it; the local KVM suite exercises three complete power cycles and both invalid configuration and failed guard loading. It does not stop a running daemon just
because configuration becomes invalid.

## Stop, upgrade, remove and rollback

`stop` marks a temporary stop, removes the marked cron task and withdraws both
source lease sets under the writer lock. `disable` also persists `main.enabled=0`.
Both retain static WAN protection and dynamic restrictions. `remove-guard` requires
an explicit isolation/equivalent-protection assertion, stops renewal and removes
only the owned WAN guard chains; dynamic restrictions are still present.

A genuine newer-version `opkg upgrade` withdraws dynamics while retaining the WAN
guard, preserves the conffile and recreates the owned script registration. Package
0.1.1 migrates only the older package's raw include paths. A same-version
`--force-reinstall` uses opkg's removal path and can be refused by the guard; it is
not an equivalent upgrade test. Use a genuine newer package, or safely prepare
removal before reinstalling in an isolated environment.

Before uninstall, isolate publishers or install equivalent protection and verify
its real connectivity and refusal controls. Then run:

```sh
/usr/libexec/docker-fw4-bridge prepare-uninstall --isolated-or-equivalent-protection
opkg remove docker-fw4-bridge
```

Preparation removes owned native rule references and unreferenced sets, the
independent dynamic barrier and owned static guard chains. It never deletes a
foreign same-named object. Unrelated chains/sets remain when present in an owned
table; only an empty owned table can be deleted. Cleanup does not depend on a
successful fw4 reload. A foreign reference or failed nft transaction prevents
successful preparation and leaves the safety marker absent. Repair the conflict
or transient failure and repeat; operations are idempotent. Configuration changes
during/after preparation invalidate it, and reload/activation/upgrade removes the
marker. `reload` can cancel successful preparation and restore the owned include
and policy.

The removal script verifies the marker's current configuration and the absence of
active package protection before allowing removal; it also safely cleans a
never-enabled installation. The post-removal hook deletes RAM state after opkg's
init-stop hook. Native zones/forwardings, bridges, service rules and unrelated cron
tasks are retained. This tree stops/disables the init service even when custom
removal refuses; deliberately re-enable it when continuing after a refusal.
Restore dockerd independent autostart deliberately when leaving strict gate mode.
For rollback, reinstall a supported package, restore the saved site configuration,
reload, sync, then repeat the same actual positive/negative connectivity controls.

## Validation

Run lightweight tests with:

```sh
python3 -B -m unittest discover -s scripts/tests -p test_docker_fw4_bridge.py -v
```

Tests execute the shipped ucode modules. They explicitly skip when neither a host
ucode nor the existing x86 build runtime is available. Local KVM instructions are
in `scripts/tests/integration/docker-fw4-bridge/README.md`. Normal CI runs only lightweight tests; complete VM validation remains an explicit local operation.

Technical references checked against the pinned local source: Docker Engine
29.6.1, fw4 2024-12-18, ucode 2026-07-09 and nftables 1.1.6. Current Docker docs
(version-specific Context7 result unavailable):
https://docs.docker.com/engine/network/port-publishing/ and
https://docs.docker.com/engine/network/drivers/bridge/ .
