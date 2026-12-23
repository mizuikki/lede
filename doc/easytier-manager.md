# EasyTier multi-network manager

This guide covers the three local packages included in the current x86_64 firmware: `easytier-noweb` provides EasyTier Core and CLI 2.7.0, `easytier-manager` 2.0.3 provides the rpcd backend and one procd Core instance per network, and `luci-app-easytier-manager` 2.0.3 provides the LuCI interface and its Simplified Chinese translation (`luci-i18n-easytier-manager-zh-cn` 2.0.3). Installing the packages does not start a network. The current configuration contract requires the v2 layout introduced in 2.0.0 and maintained through 2.0.2 and 2.0.3; 2.0.2 made the global STUN probe non-blocking with a 12-second CLI budget and decoupled create/join mode card selection styling from focus, and 2.0.3 removes remaining legacy compatibility code and documentation.

The page follows the language selected for LuCI. Its built-in translations cover English and Simplified Chinese; missing entries fall back to English.

## Overview

The overview lists each network with its display name, ID, revision, RPC port, status badge, TUN device and IPv4 address (including prefix when configured in TOML), and receive/transmit traffic formatted adaptively in B/KiB/MiB/GiB (with exact byte counts in hover tooltip and raw counters preserved in backend data). Use **Refresh** to reload, **Global STUN probe** for the router-wide NAT probe, **Copy status** for a privacy-safe summary, and **Privacy mode** to hide names, IDs, addresses, devices, ports, traffic, and diagnostic details. Turning privacy mode on clears open dialogs, editor memory, and previous notifications, disables write actions, and displays a single concise in-page banner. Read-only users see no create, edit, enable, disable, restore, or delete controls; the rpcd ACL enforces the same boundary on the server.

Each row offers **Edit**, **Enable** or **Disable**, **Diagnose**, and **More** (restore and delete in a viewport-aware top-layer menu that is never clipped by table containers). On short pages, the collapsible **Network interface & firewall notes** section sits cleanly above the LuCI footer without overlapping page content, and follows naturally below the last row on long lists.

Read-only banner: Read-only access: changes and secret access are disabled.

Privacy banner: Privacy mode is on: names, IDs, addresses, devices, ports, traffic and diagnostics are hidden, and edits are disabled.

## Creating or joining a network

1. Sign in to LuCI from the LAN and open **VPN → EasyTier multi-network manager**.
2. Choose **New / Join network**. Join mode uses an existing network name, secret, and peer URIs; create mode generates a new isolated identity and can generate a 256-bit random secret with **Generate random secret**.
3. Enter a display name (up to 60 characters), a local ID (`^[a-z][a-z0-9_]{0,23}$`), the EasyTier network name, the network secret, a TUN IPv4/prefix, and optional peer URIs. Advanced options set the TUN device (`flags.dev_name`), the local loopback RPC port (1024–65535, immutable after creation), and the listener port, which generates TCP and UDP listeners.
4. Choose **Validate configuration** to run an ephemeral check. The candidate TOML is staged in a root-only tmpfs file, checked by `easytier-manager-tomlcheck --check-file` and EasyTier Core 2.7.0, and deleted immediately. Validation writes no UCI, active, or last_good state.
5. Choose **Save (keep disabled)**. A successful save validates again inside the manager transaction, then writes the same TOML to `active/<id>.toml` and `last_good/<id>.toml`, creates the UCI section with `enabled='0'`, a random 16-hex `generation`, and `revision='1'`. Core is not started and no TUN is created. Validation or save failure keeps every entered value, including the secret, in the dialog. The TUN device name is suggested automatically from the local ID (unique and capped at 15 ASCII characters) until manually edited; **Use suggested** restores automatic suggestion.

The ACL template denies inbound, outbound, and forwarded traffic by default. Add rules for the required traffic directions before enabling them. Manager validation accepts ACL priorities from 0 through 65535 and protocol selectors from 0 through 5. The local TOML checker accepts TOML 1.1 syntax, while EasyTier Core 2.7.0 is the final compatibility check.

## Editing a network

Choose **Edit** on a row. The full-width workspace loads the active TOML once with `get_source` and keeps a single in-memory TOML string plus the display label as the only editing source. There is no persistent draft.

- **General** edits display name (kept outside TOML and saved with the apply transaction), hostname, EasyTier network name, TUN IPv4/prefix, and listening URIs. The network secret policy keeps the current secret, replaces it (a new value is required), or removes it. Read-only metadata shows `id`, `dev_name` from TOML, `rpc_port`, `generation`, and `revision`.
- **Peers** lists configured peers with protocol badges and preserves unknown peer fields such as `cost`. Move, remove, add, or bulk-paste peer URIs; matching URIs keep their existing peer objects and block comments.
- **ACL policy** edits only each chain `enabled` state and `default_action` (Allow 1 / Deny 2). Unknown default actions are preserved. Detailed rules are read-only; edit them in Advanced TOML.
- **Advanced TOML** edits the raw document with line numbers, a UTF-8 byte counter (`/ 65,536 bytes`), and fullscreen mode. Switching back to a structured tab parses first; invalid TOML stays on the TOML tab with a line-number error and never exposes the failing source line.

Structured edits patch the raw TOML through the bundled `toml-patch` CST library, preserving comments, unknown fields, CRLF line endings, and large integers. Use **Validate configuration** for an ephemeral check with no persistent writes. Use **Save configuration** (disabled network) or **Save and apply** (enabled network):

- A TOML change on an enabled network stops only that instance, writes active, commits UCI, updates `last_good` to the previous active, restarts that instance, and waits for local readiness. A label-only or unchanged save does not restart the instance and does not increment revision when nothing changed.
- A disabled network save writes active and `last_good` without starting Core.
- If another administrator changed the network first, save returns `revision_conflict` or `generation_mismatch`. Your edits stay in memory; choose **Reload latest** (discards local edits after confirmation) or **Copy my TOML** (explicitly contains plaintext secrets). After **Reload latest** succeeds, the overview row and its generation/revision tokens are refreshed from the backend before leaving the editor, so a subsequent row action uses the new tokens; no old write is replayed automatically. If the list refresh fails or the network changes again while reloading, the conflict state stays available to retry **Reload latest**.
- If the new configuration does not become ready, the manager rolls back to the previous active configuration and runtime state and reports `runtime_not_ready` with `rollback_completed`. Your edits are preserved for correction.

Leaving the workspace, saving, turning on privacy mode, or leaving the page clears in-memory secrets and TOML. Discarding a dirty editor asks for confirmation.

## Enable, disable, restore, and delete

- **Enable** and **Disable** use the token-checked `set_enabled` RPC. Enabling validates the active TOML and resource conflicts first, then starts only that instance. Disabling stops the instance, flushes the TUN IPv4 address, and sets the link down; active, last_good, the persistent TUN, and metadata are preserved. A disabled network does not start after reboot.
- **Restore last good** (row **More** menu) swaps active and last_good inside one transaction, increments revision by 1, and restarts the instance only when enabled. Restoring again swaps back. The overview, diagnostics, and editor are reloaded from the backend; the UI never swaps TOML text locally.
- **Delete** requires confirmation. It stops the instance, removes its manager-owned persistent TUN, and deletes active, last_good, and UCI metadata. Existing sysupgrade backups may still contain old network secrets.

## Diagnostics and the global STUN probe

**Diagnose** samples one instance and shows ten sections: local instance and kernel interface, node, peers, routes, connectors and mapped listeners, peer center, VPN portal, proxy, ACL stats, and traffic and metrics. Partial failures appear as a warning listing the failed query names while the remaining sections still render. **Resample** keeps section open state, scroll position, and focus. **Copy diagnostics** copies the same privacy-safe projection that is rendered; it never copies raw CLI output, TOML, or secrets.

Observability boundary: local readiness (process, RPC ownership and TUN address) does not prove remote peer reachability or firewall forwarding for application traffic. Global STUN is a separate router-wide probe (`easytier-cli -o json stun`, no instance RPC port) executed non-blockingly on rpcd's `uloop` via `request.defer()` and `ucode-mod-uloop` so concurrent `list` and unrelated ubus calls stay responsive. It enforces single-flight execution (at most one active probe process, coalescing concurrent callers up to 16 waiters) and in-memory pipe capture with a 12-second CLI timeout (`timeout -k 2 12`), a 15-second watchdog timer, and `nobatch: true` in LuCI (below the default 20-second XHR RPC timeout, 30-second `rpcd`/`ubus`/`uhttpd` timeouts, and 60-second `uhttpd` script timeout). Failure details distinguish `timeout`, `exec_failed`, `empty_output`, `invalid_json`, and `probe_busy` under the stable `stun_failed` code without implying tunnels are offline. It reports localized NAT types (with original enum names in Chinese for troubleshooting), sanitized public IPv4/IPv6 addresses from EasyTier v2.7.0 `repeated string public_ip`, and the observed mapped port range (`min_port`–`max_port`, shown once when equal and hidden as unavailable when unobserved). It also provides a privacy-safe **Copy result** action that omits public IP addresses when privacy mode is on. It does not prove any peer is reachable. Lists and diagnostics do not return Core configuration text, raw CLI JSON, or network secrets.

## Data and recovery

UCI `/etc/config/easytier_manager` stores per-network `display_name`, `enabled`, `rpc_port`, `generation` (16 lowercase hex characters), and `revision` (positive integer). The TUN device name is read only from the active TOML `flags.dev_name`. Per-network TOML files and recovery copies are stored in root-only directories with mode `0700`; files use mode `0600`:

| Path | Purpose |
|---|---|
| `/etc/easytier-manager/active/<id>.toml` | The only configuration used to start Core |
| `/etc/easytier-manager/last_good/<id>.toml` | Previous successful active copy; create initializes it equal to active, apply stores the previous active, restore swaps it with active |
| `/etc/easytier-manager/pending/<id>/` | Transaction backups and record while a change is being committed |
| `/etc/easytier-manager/devices/<dev>` | Persistent TUN ownership markers |
| `/var/run/easytier-manager/tmp/` | Root-only tmpfs staging for ephemeral validation files, cleaned after every check |

At boot, the manager recovers each unfinished transaction before starting any Core instance. An invalid recovery record (unparseable, or its `id` does not match the pending directory) disables the corresponding UCI instance, retains the record, and fails manager startup (`recover.uc` exits nonzero), so the service does not start with uncertain configuration until an operator resolves the retained record; the same fail-closed startup applies when the disabled UCI state cannot be written. On a startup failure the init script records a root-only marker at `/var/run/easytier-manager/start-failure` (`recovery_failed`, `network_start_failed`, or `state_unavailable`), `/etc/init.d/easytier-manager start` returns nonzero through `rc.common`/procd, and `status` reports a nonzero exit with `degraded: <code>`. The pending recovery record is retained for inspection. After resolving it, a successful start clears the marker and restores normal return and status behavior; the generic OpenWrt rc.common/procd framework is not modified.

The management page reads and writes configuration only through authenticated, narrow rpcd methods: read = `list`, `diagnose`, `stun`; write = `get_source`, `validate`, `create`, `apply`, `set_enabled`, `set_label`, `restore`, `delete`. Mutations of an existing network require `expected_generation` and `expected_revision`. The `create` method issues new tokens. For `validate`, token checks apply when a generation is supplied. Source access (`get_source`) is available to write-authorized users only after they explicitly open an editor. Do not open the source in a shared terminal, a page visible to browser extensions, or during screen sharing. Secrets are not included in ordinary lists, copied status, browser storage, or system logs.

This version has no persistent drafts and no legacy import. The manager never creates, reads, modifies, or deletes leftover files or directories from earlier firmware.

## Upgrading and rollback

The minimum maintained configuration layout is the v2 structure used by 2.0.2 (`generation` and `revision` in `/etc/config/easytier_manager`, with per-network files under `active/`, `last_good/`, `pending/`, and `devices/`). Package installation and firmware boot do not rewrite metadata or automatically remove leftover legacy files.

Before upgrading, finish or abandon any in-progress operation, confirm no transaction is pending under `/etc/easytier-manager/pending/`, create a sensitive backup (`sysupgrade -b` or the LuCI backup, stored with restricted permissions), and keep the matching old firmware image for rollback.

Supported paths:

- **Fresh install**: installs the empty configuration and creates the root-only runtime directories (`active/`, `last_good/`, `pending/`, `devices/`) with mode `0700`. No network is started until created and enabled by an administrator.
- **Preserved-config firmware upgrade**: install the coordinated 2.0.3 manager/UI/i18n packages in the x86_64 firmware image while preserving `/etc/config/easytier_manager` and `/etc/easytier-manager/`. Existing `generation`, `revision`, `active/`, `last_good/`, `devices/`, and enabled intent remain usable without migration. Verify the overview, diagnostics, global STUN probe, peer status, and unchanged OpenWrt network/firewall UCI after reboot.
- **Coordinated package update**: when replacing packages directly while keeping the matching firmware image for rollback, update `easytier-manager`, `luci-app-easytier-manager`, and `luci-i18n-easytier-manager-zh-cn` together to the same version. The `easytier-manager` package declares `/etc/config/easytier_manager` as a configuration file so `opkg` preserves existing UCI sections during replacement. Do not use partial package updates or force-reinstall as an upgrade path.
- **Unexpected or missing metadata**: if a section lacks valid `generation`/`revision` tokens or an abnormal pending transaction exists, the manager refuses unsafe writes and fails closed on startup rather than inventing tokens or deleting data. Stop and inspect the retained state or restore a matched backup.

Rollback requires the matching old firmware image plus the pre-upgrade backup. Restore them as a pair; do not mix a backup from one release with firmware from another.

## Firmware builds and package upgrades

Build the local version with:

```sh
scripts/apply-profile.sh x86_64-passwall-docker --locked-feeds
make -j"$(nproc)"
```

Package definitions are in `package/easytier-noweb/`, `package/easytier-manager/`, and `package/luci-app-easytier-manager/`. The target profile installs these three packages and the `luci-i18n-easytier-manager-zh-cn` translation package; it does not install the upstream `luci-app-easytier` package or its translation. The Core archive uses the standard download flow and its fixed `PKG_HASH`. The two manager packages can be updated independently, so changing the UI does not require downloading EasyTier Core again. The manager, LuCI app, and i18n package use coordinated 2.0.3 versions (with `easytier-manager` depending on `ucode-mod-uloop` for non-blocking STUN execution); Core remains 2.7.0.

Before a system upgrade, back up `/etc/config/easytier_manager` and `/etc/easytier-manager/` using the LuCI system backup or `sysupgrade -b`. The package `keep.d` rule preserves these paths, but check the generated upgrade list. Validate image upgrade and restore in an isolated VM first.

The current page targets static IPv4 TUNs. IPv6, DHCP, no-TUN mode, cross-network routing policy, and home proxy rules must be kept in user TOML and reviewed for their intended use. The manager does not replace system firewall policy. Do not treat a path that has not been checked on the target network and device as connected.
