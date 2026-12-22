# EasyTier multi-network manager

This guide covers the three local packages included in the current x86_64 firmware: `easytier-noweb` provides EasyTier Core and CLI 2.7.0, `easytier-manager` provides the rpcd backend and one procd Core instance per network, and `luci-app-easytier-manager` provides the LuCI interface and its Simplified Chinese translation. Installing the packages does not start a network.

The page follows the language selected for LuCI. Its built-in translations cover English and Simplified Chinese; missing entries fall back to English.

## Overview

The overview lists each network with its display name, ID, revision, RPC port, status badge, TUN device and IPv4 address, and receive/transmit traffic. Use **Refresh** to reload, **Global STUN probe** for the router-wide NAT probe, **Copy status** for a privacy-safe summary, and **Privacy mode** to hide names, IDs, addresses, devices, ports, traffic, and diagnostic details. Privacy mode also disables every write action and clears open dialogs, editor memory, and previous notifications. Read-only users see no create, edit, enable, disable, restore, or delete controls; the rpcd ACL enforces the same boundary on the server.

Each row offers **Edit**, **Enable** or **Disable**, **Diagnose**, and **More** (restore and delete). The page footer states the boundary: this manager does not modify OpenWrt network interfaces, firewall zones, or Passwall configuration.

Read-only banner: Read-only access: changes and secret access are disabled in this view and by the manager service.

Privacy banner: Privacy mode is on: names, IDs, addresses, devices, ports, traffic and diagnostic details are hidden. New and edit actions are disabled.

## Creating or joining a network

1. Sign in to LuCI from the LAN and open **VPN → EasyTier multi-network manager**.
2. Choose **New / Join network**. Join mode uses an existing network name, secret, and peer URIs; create mode generates a new isolated identity and can generate a 256-bit random secret with **Generate random secret**.
3. Enter a display name (up to 60 characters), a local ID (`^[a-z][a-z0-9_]{0,23}$`), the EasyTier network name, the network secret, a TUN IPv4/prefix, and optional peer URIs. Advanced options set the TUN device (`flags.dev_name`), the local loopback RPC port (1024–65535, immutable after creation), and the listener port, which generates TCP and UDP listeners.
4. Choose **Validate configuration** to run an ephemeral check. The candidate TOML is staged in a root-only tmpfs file, checked by `easytier-manager-tomlcheck --check-file` and EasyTier Core 2.7.0, and deleted immediately. Validation writes no UCI, active, or last_good state.
5. Choose **Save (disabled)**. A successful save validates again inside the manager transaction, then writes the same TOML to `active/<id>.toml` and `last_good/<id>.toml`, creates the UCI section with `enabled='0'`, a random 16-hex `generation`, and `revision='1'`. Core is not started and no TUN is created. Validation or save failure keeps every entered value, including the secret, in the dialog.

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
- If another administrator changed the network first, save returns `revision_conflict` or `generation_mismatch`. Your edits stay in memory; choose **Reload latest** (discards local edits after confirmation) or **Copy my TOML** (explicitly contains plaintext secrets).
- If the new configuration does not become ready, the manager rolls back to the previous active configuration and runtime state and reports `runtime_not_ready` with `rollback_completed`. Your edits are preserved for correction.

Leaving the workspace, saving, turning on privacy mode, or leaving the page clears in-memory secrets and TOML. Discarding a dirty editor asks for confirmation.

## Enable, disable, restore, and delete

- **Enable** and **Disable** use the token-checked `set_enabled` RPC. Enabling validates the active TOML and resource conflicts first, then starts only that instance. Disabling stops the instance, flushes the TUN IPv4 address, and sets the link down; active, last_good, the persistent TUN, and metadata are preserved. A disabled network does not start after reboot.
- **Restore last good** (row **More** menu) swaps active and last_good inside one transaction, increments revision by 1, and restarts the instance only when enabled. Restoring again swaps back. The overview, diagnostics, and editor are reloaded from the backend; the UI never swaps TOML text locally.
- **Delete** requires confirmation. It stops the instance, removes its manager-owned persistent TUN, and deletes active, last_good, and UCI metadata. Existing sysupgrade backups may still contain old network secrets.

## Diagnostics and the global STUN probe

**Diagnose** samples one instance and shows ten sections: local instance and kernel interface, node, peers, routes, connectors and mapped listeners, peer center, VPN portal, proxy, ACL stats, and traffic and metrics. Partial failures appear as a warning listing the failed query names while the remaining sections still render. **Resample** keeps section open state, scroll position, and focus. **Copy diagnostics** copies the same privacy-safe projection that is rendered; it never copies raw CLI output, TOML, or secrets.

Observability boundary: local readiness (process, RPC ownership and TUN address) does not prove remote peer reachability or firewall forwarding for application traffic. Global STUN is a separate router-wide probe (`easytier-cli -o json stun`, no instance RPC port) that reports NAT type and external IPv4; it does not prove any peer is reachable. Lists and diagnostics do not return Core configuration text, raw CLI JSON, or network secrets.

## Data and recovery

UCI `/etc/config/easytier_manager` stores per-network `display_name`, `enabled`, `rpc_port`, `generation` (16 lowercase hex characters), and `revision` (positive integer). The TUN device name is read only from the active TOML `flags.dev_name`. Per-network TOML files and recovery copies are stored in root-only directories with mode `0700`; files use mode `0600`:

| Path | Purpose |
|---|---|
| `/etc/easytier-manager/active/<id>.toml` | The only configuration used to start Core |
| `/etc/easytier-manager/last_good/<id>.toml` | Previous successful active copy; create initializes it equal to active, apply stores the previous active, restore swaps it with active |
| `/etc/easytier-manager/pending/<id>/` | Transaction backups and record while a change is being committed |
| `/etc/easytier-manager/devices/<dev>` | Persistent TUN ownership markers |
| `/var/run/easytier-manager/tmp/` | Root-only tmpfs staging for ephemeral validation files, cleaned after every check |

At boot, the manager recovers each unfinished transaction before starting any Core instance. An invalid recovery record (unparseable, or its `id` does not match the pending directory) disables the corresponding UCI instance, retains the record, and fails manager startup (`recover.uc` exits nonzero), so the service does not start with uncertain configuration until an operator resolves the retained record; the same fail-closed startup applies when the disabled UCI state cannot be written.

The management page reads and writes configuration only through authenticated, narrow rpcd methods: read = `list`, `diagnose`, `stun`; write = `get_source`, `validate`, `create`, `apply`, `set_enabled`, `set_label`, `restore`, `delete`. Write methods require `expected_generation` and `expected_revision`. Source access (`get_source`) is available to write-authorized users only after they explicitly open an editor. Do not open the source in a shared terminal, a page visible to browser extensions, or during screen sharing. Secrets are not included in ordinary lists, copied status, browser storage, or system logs.

This version has no persistent drafts and no legacy import. Existing `/etc/easytier-manager/drafts/` directories from older firmware are not read, created, or deleted by the manager; handle them only during the one-time upgrade described below.

## Upgrading from an older manager and rollback

Before upgrading, freeze changes on the old firmware: finish or abandon any in-progress operation, confirm no transaction is pending, create a sensitive backup (`sysupgrade -b` or the LuCI backup, mode restricted to the operator), and keep the matching old firmware image. If an old unapplied draft exists, either apply it on the old firmware or explicitly abandon it; the new manager will not read it. Initialize `generation` (unique 16-hex per network) and `revision` (`max(1, active_revision)`) on the old firmware while it is still running, keep the old fields for rollback, and re-check that display name, enabled intent, RPC port, and active files are unchanged. From token initialization until the new manager is verified, make no further old-version writes.

After the user-personal upgrade and verification (packages installed, overview shows generation/revision, diagnostics and STUN work, firewall and network UCI unchanged), remove the legacy `draft_revision`/`active_revision` options and archive or delete the old drafts directory manually. The manager never deletes user data automatically.

Rollback requires the matching old firmware image plus the pre-upgrade backup. Restore them as a pair; do not mix a new backup with old firmware. Full rollback details are operator procedures performed by the user on the device, not by this documentation.

## Firmware builds and package upgrades

Build the local version with:

```sh
scripts/apply-profile.sh x86_64-passwall-docker --locked-feeds
make -j"$(nproc)"
```

Package definitions are in `package/easytier-noweb/`, `package/easytier-manager/`, and `package/luci-app-easytier-manager/`. The target profile installs these three packages and the `luci-i18n-easytier-manager-zh-cn` translation package; it does not install the upstream `luci-app-easytier` package or its translation. The Core archive uses the standard download flow and its fixed `PKG_HASH`. The two manager packages can be updated independently, so changing the UI does not require downloading EasyTier Core again.

Before a system upgrade, back up `/etc/config/easytier_manager` and `/etc/easytier-manager/` using the LuCI system backup or `sysupgrade -b`. The package `keep.d` rule preserves these paths, but check the generated upgrade list. Validate image upgrade and restore in an isolated VM first.

The current page targets static IPv4 TUNs. IPv6, DHCP, no-TUN mode, cross-network routing policy, and home proxy rules must be kept in user TOML and reviewed for their intended use. The manager does not replace system firewall policy. Do not treat a path that has not been checked on the target network and device as connected.
