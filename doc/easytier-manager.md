# EasyTier multi-network manager

This guide covers the three local packages included in the current x86_64 firmware: `easytier-noweb` provides EasyTier Core and CLI 2.7.0, `easytier-manager` provides the rpcd backend and one procd Core instance per network, and `luci-app-easytier-manager` provides the LuCI interface and its Simplified Chinese translation. Installing the packages does not start a network.

The page follows the language selected for LuCI. Its built-in translations cover English and Simplified Chinese; missing entries fall back to English.

## Initial setup

1. Sign in to LuCI from the LAN and open **VPN → EasyTier multi-network manager**.
2. In **Create network**, enter a local ID (lowercase letter first, followed by lowercase letters, digits, or underscores), display name, EasyTier network name, TUN IPv4 address and prefix, TUN device, local RPC port, EasyTier listener port, and Peer URIs. Use different ports for the RPC service and EasyTier listeners. The page suggests unused values based on configured networks, and the backend rejects listener ports duplicated by another applied network. If the network secret is empty, the browser generates a random 256-bit value.
3. Select **Save disabled draft**. Core will not start and no TUN will be created.
4. Select the new network and choose **Explicitly load source**. The source contains the network secret and is sent to the browser only after this action. After editing Peers, listeners, and ACL rules, choose **Apply Peer and ACL form edits to TOML**. The advanced TOML editor can change the full configuration.
5. Choose **Save draft**, then **Validate on router**. The router runs a read-only TOML checker and the EasyTier Core binary from the target image against the draft. After validation succeeds, choose **Apply draft**. Select **Enable this network after applying** to start this instance; otherwise only the active configuration is updated.
6. After confirming connectivity, create an unmanaged interface for the TUN, a dedicated firewall zone, and policy routes in native LuCI under **Network → Interfaces** and **Network → Firewall**. The manager does not modify `network`, `firewall`, or Passwall configuration.

The ACL template denies inbound, outbound, and forwarded traffic by default. Add rules for the required traffic directions before enabling them. Manager validation accepts ACL priorities from 0 through 65535 and protocol selectors from 0 through 5. The local TOML checker accepts TOML 1.1 syntax, while EasyTier Core 2.7.0 is the final compatibility check; use **Validate on router** before applying a configuration. EasyTier Core being online, overlay connectivity, and the local TUN being ready are separate states. An offline Peer does not trigger an automatic configuration rollback.

## Editing, disabling, and recovery

- After choosing **Explicitly load source**, you can edit common settings, Peers, ACL rules, and the complete TOML. The secret form keeps the current value by default. Replacing it requires a new value; choosing removal deletes the field from TOML. Leaving the page clears the browser working text. Changing networks or entering privacy mode asks whether to discard unsaved edits.
- **Save draft** does not change the running Core. **Apply draft** reconfigures only the selected instance; if it was enabled, only that instance is restarted. Applying content identical to the active configuration does not restart it. The persistent TUN is created on first enable. Saving or validating a draft does not create a device.
- **Disable network** stops the selected Core, clears its IPv4 address, and brings the link down. It keeps the reusable persistent TUN, draft, active configuration, and last known good configuration. A disabled network does not start after reboot.
- **Restore last known good config** checks and restores the last successfully applied configuration while keeping the current draft. The replaced active configuration becomes the next recovery copy, so repeated restores switch between the two most recent active configurations. Deletion requires confirmation. It stops and waits for the selected instance, then removes its persistent TUN, active configuration, draft, recovery copy, and UCI metadata. A separate sysupgrade backup may still contain the secret.
- **Global STUN probe** uses the selected running network's local RPC port. **Sample diagnostics** shows the local process identity, RPC listener ownership, and TUN address. Lists and diagnostics do not return Core configuration text, raw CLI JSON, or network secrets. **Copy status** copies display data only. Privacy mode hides network IDs, display names, addresses, device names, traffic counters, and Core version.

## Data and recovery

UCI `/etc/config/easytier_manager` stores only display names, enable intent, RPC ports, and revision numbers. Per-network TOML files and recovery copies are stored in root-only directories with mode `0700`; files use mode `0600`:

| Path | Purpose |
|---|---|
| `/etc/easytier-manager/drafts/<id>.toml` | Working draft; the service does not read it at startup |
| `/etc/easytier-manager/active/<id>.toml` | The only configuration used to start Core |
| `/etc/easytier-manager/last_good/<id>.toml` | Last confirmed usable configuration; a successful change keeps the previous version, and the first successful apply creates the initial recovery copy |
| `/etc/easytier-manager/pending/<id>/` | Previous state and transaction record while a change is being committed |

At boot, the manager recovers each unfinished transaction before starting any Core instance. An invalid recovery record disables the corresponding UCI instance. If even the disabled UCI state cannot be written, manager startup fails so it does not start with uncertain configuration.

The management page reads and writes configuration only through authenticated, narrow rpcd methods. Source access is available to write-authorized users only after they explicitly load it in the page. Do not open the source in a shared terminal, a page visible to browser extensions, or during screen sharing. Secrets are not included in ordinary lists, copied status, browser `localStorage`, or system logs.

## Importing an existing r8 configuration

The new firmware removes the old single-instance EasyTier LuCI page. Before flashing, create a system backup in the old r8 LuCI and check that its file list includes `/etc/easytier/config.toml`. After booting the new firmware, check the TUN, ports, and firewall policy before opening the EasyTier manager:

- If `/etc/easytier/config.toml` is still present, choose **Read fixed legacy config path**. If a target network already exists, its source is loaded in the browser first. Otherwise, the page creates a disabled draft using the entered local ID, display name, and RPC port. Import does not start Core.
- If the configuration exists only inside an old sysupgrade backup, extract that TOML file, create a disabled draft, select it, and choose **Explicitly load source**. Then choose **Import legacy Core TOML** and paste the extracted TOML into the source editor. Do not upload the full backup archive to the manager.
- After saving a draft, check each Peer, TUN address, device name, listener, `socket_mark`, and ACL. Routes, firewall rules, and host proxy marks are not migrated automatically. Enable the manager instance only after confirming that the old Core has stopped.

The old image and its matching configuration backup form a rollback pair. After restoring the r8 firmware, restore the matching backup in the old LuCI. Installing only the old LuCI package does not restore its startup service or associated configuration.

## Firmware builds and package upgrades

Build the local version with:

```sh
scripts/apply-profile.sh x86_64-passwall-docker --locked-feeds
make -j"$(nproc)"
```

Package definitions are in `package/easytier-noweb/`, `package/easytier-manager/`, and `package/luci-app-easytier-manager/`. The target profile installs these three packages and the `luci-i18n-easytier-manager-zh-cn` translation package; it does not install the upstream `luci-app-easytier` package or its translation. The Core archive uses the standard download flow and its fixed `PKG_HASH`. The two manager packages can be updated independently, so changing the UI does not require downloading EasyTier Core again.

Before a system upgrade, back up `/etc/config/easytier_manager` and `/etc/easytier-manager/` using the LuCI system backup or `sysupgrade -b`. The package `keep.d` rule preserves these paths, but check the generated upgrade list. Validate image upgrade and restore in an isolated VM first. A full rollback requires flashing the saved r8 EFI image and restoring its matching configuration backup.

The current page targets static IPv4 TUNs. IPv6, DHCP, no-TUN mode, cross-network routing policy, and home proxy rules must be kept in user TOML and reviewed for their intended use. The manager does not replace system firewall policy. Do not treat a path that has not been checked on the target network and device as connected.
