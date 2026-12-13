# Isolated local firmware acceptance

Run as an ordinary user with noninteractive sudo, KVM, QEMU/OVMF, Python 3
with pexpect, iproute2, nsenter, unshare and setpriv. Real UI validation additionally
uses the existing `playwright-cli`, Node and Chrome. `doctor` verifies prerequisites;
none of these commands installs system tools or changes the host Docker service.
Reserve 4 GiB guest RAM and at least 12 GiB disk per main lab. Use repository `tmp`
for private qcow2 disks, logs, accounts and results. Never delete a live directory.

The privileged helper creates a new network namespace with three unnumbered
switch bridges and LAN/WAN/overlay TAPs. Separate management (.91), ordinary
(.92), legal server (.80), upstream (.1), outside (.90) and overlay peer namespaces
have only explicit test routes. The guest uses LAN 192.0.2.1/24, WAN
198.51.100.2/24; the upstream owns the isolated simulated public address
1.1.1.1/32. No physical interface or default host route joins the lab. The third
NIC simulates an overlay during network tests; actual EasyTier replaces that
route during the application phase. Match guest NICs by the documented test
MACs rather than assuming enumeration. QEMU, controller, protocol services and
browser run as the ordinary user. Only fixture DNS receives bind capability;
TUN capability, if used by a peer, is restricted to the identified EasyTier binary.

Prepare the public Alpine fixture from the already verified host cache, read only:

```sh
umask 077
mkdir -p tmp/dfw-development/transfer
sudo -n docker -H unix:///var/run/docker.sock image save alpine:3.23 >tmp/dfw-development/transfer/alpine.tar
```

Build the selected profile and start a **new** lab directory. `up` reuses an
existing disk even when `--image` changes; it never substitutes a new firmware
beneath a live or retained overlay.

```sh
scripts/apply-profile.sh x86_64-passwall-docker --defconfig-only
make download -j6
make -j"$(nproc)"
driver=scripts/tests/integration/docker-fw4-bridge/run.sh
$driver doctor
$driver up --image bin/targets/x86/64/openwrt-x86-64-generic-ext4-combined-efi.img.gz --workdir tmp/dfw-accept --cpus 4 --memory 4096
$driver test --workdir tmp/dfw-accept --suite all
$driver down --workdir tmp/dfw-accept
```

`all` includes the original 25 phases plus two second-round regression phases, and starts with fresh-image default-off and original failure controls, then
runs native dual-management policy, publishing, transport, UDP/Fullcone, UPnP,
actual Passwall/Xray, native deny ordering, events, API/transaction/session
faults, TTL, actual LuCI Save & Apply, event density, three cold boots, failed
strict gate, and lifecycle/uninstall/rollback. Each assertion fails with a
nonzero exit code. `results/all.json` sets `complete=true` only after all these
phases finish; it explicitly lists the separate resource and two-VM application
phases. Individual suites write JSON and retain failure logs; restarting a
partially completed `all` on the same configured disk is not a fresh-install
check. Use a new directory or resume the named failing suite after correcting it.

| Suite | Preconditions / purpose |
| --- | --- |
| bootstrap | Fresh included package, no old UCI, public Alpine tar; default-off and same-bridge before/after control |
| basic | Bootstrap site; real finite concatenated sets, HTTP, LAN refusal, plain fw4 stop |
| management | Bootstrap; two Compose businesses, direct routing, INPUT, IP/MAC change, recreation and same-bridge inheritance |
| publishing | Management fixtures; legacy wildcard TCP, IPv6 proxy, host listener and non-Docker DNAT |
| transport | Bootstrap; HTTP/TLS, DNS port 53, UDP, observed SNAT and reduced MTU |
| udp-fullcone / upnp | Publishing fixtures; real native Fullcone/miniupnpd regressions |
| passwall | Bootstrap; actual Passwall/Xray SOCKS node, retained-redirect failure and reserved proxy device |
| site-rules | Transport service; native public deny before the package's late accept |
| events / density | Real custom-name hotplug, deletion/index replacement, missed cron compensation, density 1/10/30 |
| faults / ttl / advanced | API partial/hang/empty, locking/generation, atomic failure, withdrawal, finite expiry and old sessions |
| limits / ipv6 | Bootstrap service; snapshot bounds, context isolation, veth storm, strong kill, legitimate IPv6 forwarding and native deny |
| luci | Basic service live; generated temporary guest root password, real UI save/apply, shadow restored |
| coldboot / static-gate-failure | Management and publishing fixtures, independent Docker autostart disabled, `startup_gate=1` |
| config-matrix / coverage / ownership / state / readiness | Protection combinations and render races; live/missing/mapped WAN devices; foreign table/set preservation across all entry points; actual leases and current status; delayed/failed/conflicting services |
| lifecycle | Publishing positive control; actual daemon restart, complete firewall-stop bypass, disable, genuine local-feed upgrade, kernel cleanup, native replacement policy and uninstall/rollback |
| performance | Prepared debug guest with `time -v` (BusyBox or GNU), strace and `CONFIG_KERNEL_PROC_PAGE_MONITOR=y`; 1/10/30, three samples each |
| application-setup / applications | Companion guest and cached Dockge image; actual two-VM application phase below |

Run mutable suites sequentially within each lab. The full firewall-stop test
**expects** a reachable legacy publisher after the real init script's global
flush, then checks restoration. This records an explicitly unsupported bypass;
it does not claim uninterrupted protection. New-connection probes cover finite
TTL; old/offloaded sessions are measured separately. Event recovery samples are
observations at a 0.2-second polling interval, not guaranteed worst-case bounds.
Cold-boot WAN probes start before QEMU and report each target's largest blind gap.
UPnP temporarily permits reserved WAN address reporting because this lab uses
RFC 5737 addresses; mapping policy and native firewall checks remain in force.

The debug kernel is separate from the final firmware. Its PSS sampler records
observed sums at a target 50 ms interval, so short processes can be missed.
When returning to the normal kernel, rebuild any out-of-tree modules that were
compiled against the debug BTF (in this lab `fullconenat-nft`) before regenerating
images. Verify actual module loading in the fresh normal guest.

Additional controls:

```sh
$driver guest --workdir tmp/dfw-accept 'docker version'
$driver peer --workdir tmp/dfw-accept --role admin -- python3 -c 'print("isolated peer")'
$driver transfer --workdir tmp/dfw-accept --target /tmp/package.ipk bin/packages/x86_64/base/docker-fw4-bridge_0.1.2-1_all.ipk
$driver console --workdir tmp/dfw-accept
```

The Unix socket is mode 0600 inside a 0700 directory. `console` is optional.
`down` affects only the specified guest and owned children, preserves disks and
is repeatable. If initial observation times out, inspect controller and launcher
logs; never start a second controller merely because readiness was slow. Close
all **named lab browser sessions** before `down`; a detached browser otherwise
retains its peer namespace. Never use global browser, Docker or QEMU kill commands.

## Actual applications on two firmware guests

Use a second fresh normal image with `--secondary --cpus 2 --memory 2048`. Its WAN
is 198.51.100.3, peer addresses and MACs differ. `connect` verifies both live lab
namespaces and adds only a cross-link between their artificial WAN bridges.
Download the public `louislam/dockge:1` image without host registry credentials:

```sh
python3 scripts/tests/integration/docker-fw4-bridge/download-image.py --output tmp/dfw-development/transfer/dockge.tar
$driver up --image bin/targets/x86/64/openwrt-x86-64-generic-ext4-combined-efi.img.gz --workdir tmp/dfw-agent --secondary --cpus 2 --memory 2048
$driver test --workdir tmp/dfw-accept --companion tmp/dfw-agent --suite application-setup
```

Run application setup after the single-guest matrix; it replaces the simulated
controller on UI 5001, imports only the two public images, creates random
EasyTier network identity/secret, removes the simulated overlay route and starts
real TCP peers on `dfwet0`. Both Dockge sockets are the **guest** Docker sockets;
QEMU mounts no host filesystem or host socket. The helper is a fresh-setup phase,
not an idempotent replacement of an existing application deployment.

Use `browser.Browser(work, name)` from the driver directory to open each guest's
LAN UI in its own management peer namespace. Create random private test accounts
through the actual setup wizard; store `{"username": ..., "password": ...}` in
that lab's mode-0600 `dockge-auth.json`. Use `Browser.call(..., private=True)` for
credential entry; never include passwords in run-code output or shell arguments.
Add the Agent at `http://10.203.0.2:5001` through the controller UI. Create harmless
stacks `dfw-acceptance` (Current) and `dfw-agent-check` (Agent) through Compose UI:

```yaml
services:
  witness:
    image: alpine:3.23
    pull_policy: never
    command: [sleep, "86400"]
    restart: unless-stopped
```

The upstream Dockge requirement to use the same absolute stacks directory inside
and outside the container is respected by the setup helper (`/opt/stacks`).
Then run `--suite applications --companion tmp/dfw-agent`. It performs a separate
real login, checks lists, starts/stops both real witnesses through the UI, verifies
actual guest Docker states, TCP EasyTier, Agent-observed SNAT and unauthorized
ordinary/second-business paths. The application setup wizard and stack creation
are UI operations, and must not be reported as simulated HTTP endpoint checks.
Close only the named sessions created for these labs before shutting down both.

All results are local. No disk, log, screenshot, credential, image tar or private
acceptance report belongs in Git; only the driver, fixtures and documentation do.

The readiness helper verifies the actual HTTP/protocol marker against an owned live
process handle. It has a deadline, distinguishes reuse/port collision/early exit,
and stops newly launched failed services. Negative container controls explicitly
check running state and available tools. The upgrade fixture changes only the
built test IPK version metadata and uses an isolated local opkg feed; it tests the
real `PKG_UPGRADE` path without contacting a remote firmware feed. No test image
or account is published.

The separate `migration` suite requires a prepared original 0.1.0 image/overlay
and the final new IPK. It probes a managed bridge's live LAN target during a
genuine old-to-new upgrade with a broad native site allow, and verifies public
egress afterward. It is distinct from the fresh-image `all` result. Reuse an
isolated original-image lab prepared by the original bootstrap fixture; never
run it on production. The full current-image lifecycle also tests upgrade, stale
preparation, reactivation, failed cleanup and foreign set references.

The current `all` contains 27 continuous phases. `migration-owner` checks actual
chain/rule comments and foreign expressions/handles across sync, reload, start,
explicit migrate, native reload and cleanup. `uci-isolation` checks shared pending
changes, unchanged disk bytes/inodes, missing and foreign includes, persistent
disable, real opkg upgrade, a separate native RPC session, commit failures and
concurrent mutations between planning and persistence. It preserves the original
25 phases and their positive and negative controls.

Package paths in the harness are resolved from the current Makefile version and
release; build that IPK before testing. The metadata-only higher-release fixture
is for current-package lifecycle tests. Historical migration requires actual old
firmware and IPKs and never substitutes synthetic metadata for those versions.
`migration.test()` accepts explicit old/new versions and a pre-upgrade callback;
`migration_conflicts.test()` starts from a real old prepared guest and verifies
conservative refusal, retained rule bodies/handles, an atomic submission failure,
a partial marking state and a recoverable policy mismatch. Each old guest and
continuous fresh-image run has its own results directory.

`migration_named.test()` additionally changes an old anonymous counter into a
named counter reference without changing the routing verdict or rule count. The
upgrade must refuse and retain that exact rule, handle and counter identity;
normal counter increases are allowed. It then verifies explicit conflict recovery.

The `migration-conflicts`, `migration-named` and `migration-wan` CLI suites each
require a separately prepared actual 0.1.0 guest. Run them on independent overlays;
they intentionally mutate and upgrade that guest. Arbitrary old/new version paths
remain available through `migration.test()` for local orchestration.
