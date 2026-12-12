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

`external_guard=1` substitutes an administrator's explicit external protection
claim for the local guard. It is mutually exclusive with `site.enabled=1`; status
reports it as `external-unverified`. It cannot enable the strict startup gate.
`external_host_guard=1` and `external_ipv6_guard=1` explicitly assert equivalent
external INPUT/IPv6 protection if those local guards are disabled. Local and
external modes are mutually exclusive. Dynamic activation requires all three
boundaries to have a local guard or an explicit external assertion. External
assertions remain unverified in status. TTL is restricted to 120–600 seconds, minute correction is currently exactly 60
seconds. Configure actual upstream management prefixes in `protected_net`.

Activate configuration with `/etc/init.d/docker-fw4-bridge reload`. One fw4 reload
installs static definitions; ordinary network events update sets without reloading
fw4. The package adds only its named firewall includes and one marked root cron
line. The tree's BusyBox crond reads `/etc/crontabs/root`, rather than `/etc/cron.d`.
User cron lines are preserved. Disabled/unavailable cron is a degraded condition.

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

RAM state is under `/var/run/docker-fw4-bridge`. Status includes accepted bridge
indices/prefixes, exclusion reasons, lease expiry, offload status, last success,
last failure and cron/guard availability. Full network responses are temporary;
container environments, credentials and remote contexts are never queried.
Unknown or conflicting identity, IPv6 networks, internal networks, special gateway
modes, disabled masquerading and explicit/ambiguous UCI zones are excluded.
Device prefix wildcards and negation follow the native zone match. Unsupported
or ambiguous subnet/zone forms exclude candidates conservatively; netifd-owned
bridges are also excluded.

The dynamic fw4 restrictions reject original-direction inbound traffic to
automatically managed bridges. A service needing LAN publishing uses an explicit
native zone, which excludes it from automatic internet management. Rejections run at
chain-prepend before established acceptance,
global user allows and DNAT acceptance. Positive public authorization runs at
chain-append before fw4's final default rejection, preserving native site denies. Source authorization combines ifindex and
IPv4 prefix with timeout. A separate interface set rejects spoofed sources and
IPv6 on admitted bridges. Same-bridge traffic may bypass routed hooks and is a
Docker/site responsibility. API failure stops renewal and attempts withdrawal;
transaction failure leaves only the previous finite leases. This does not flush
conntrack. Offloaded old sessions may continue after TTL; status reports offload.
The real guest confirmed incomplete/blocked API withdrawal and configuration
generation rejection. Object comments identify owned sets and the independent table; an unowned same-named table blocks replacement and removal. A changed authorization configuration requires `reload`;
the worker never commits a snapshot from a different generation. The local firmware suites measure cold starts, old TCP sessions and failed transaction expiry. Enable both software and hardware offload only with the understanding that an already offloaded flow can bypass later routed-hook decisions.

`fw4 stop` deletes only `inet fw4` and leaves the guard. This tree's **firewall init
stop calls `fw4 flush`, which deletes every nft table**, including the guard.
A global flush, manual guard deletion, firewall complete stop and manual Docker
startup remain bypass paths. Local INPUT/IPv6 guards cover direct host-network and
docker-proxy WAN listeners when explicitly enabled; host reverse proxies and
application-level relays still need site application policy. The package currently
cannot claim continuous protection on these paths.

For strict boot, disable independent dockerd autostart first, then explicitly set
`startup_gate=1`. Boot prepares a validated local guard before firewall/Docker. A bounded one-shot
gate then waits for the declared devices to acquire IPv4 addresses, reloads fw4
and calls the unchanged dockerd init script. It has no resident listener and no
respawn loop. This avoids an early fw4 reload before the boot-time modules and
network are ready. It rejects independent dockerd autostart on its
boot path. Test this mode on the target site before enabling it; the local KVM suite exercises three complete power cycles and both invalid configuration and failed guard loading. It does not stop a running daemon just
because configuration becomes invalid.

## Stop, upgrade, remove and rollback

`disable` persists `main.enabled=0`, withdraws dynamic authorization and removes
only the marked cron line. `stop` performs temporary withdrawal. Neither removes
the independent static guard. Upgrades preserve the conffile and native site
firewall/Compose configuration.

Before uninstalling, isolate published services or install equivalent protection,
restore the site's previous explicit zones/forwardings and verify their behavior.
Only then use `prepare-uninstall --isolated-or-equivalent-protection` and uninstall.
The command withdraws authorization and removes only this package's guard and
owned include paths. This tree's opkg default prerm stops/disables the package init service even when its custom removal check refuses; static protection remains. Re-enable the package service deliberately if continuing after a refused removal. Removal refuses an active local guard until this preparation
has been performed. `remove-guard` separately requires the same explicit
isolation/equivalent-protection assertion. Preserve management bridge reservations
and restore dockerd autostart deliberately if the startup gate was used. Do not
remove unrelated tables, zones, bridges or cron tasks. The disposable-guest lifecycle suite exercises conffile-preserving reinstall, refused unprepared removal, prepared uninstall and local rollback.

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
