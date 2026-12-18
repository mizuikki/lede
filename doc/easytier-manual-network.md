# EasyTier network and firewall configuration

`luci-app-easytier` 2.7.0-r8 manages the EasyTier Core process and its TUN device. It does not create, edit, remove, save, or reload OpenWrt `network` or `firewall` configuration. Starting, stopping, restarting, reloading, or disabling EasyTier leaves those packages and their pending changes alone. The EasyTier Web service remains available, but its ports are not opened automatically.

Configure OpenWrt networking separately when you need the TUN device to join netifd, a firewall zone, or routed traffic. Use the normal LuCI Network and Firewall pages, review the changes, and apply them there. EasyTier service actions do not apply those changes.

## Add the Core TUN device to OpenWrt

Start Core and identify the device name from the EasyTier configuration or the status page. For example, a TOML configuration may use `dev_name = "easytier0"`; the CLI configuration may use `tunname`. If those are unset, Core normally creates `tun0`. Configure the same device name in OpenWrt. Do not assign a second address to a TUN device when Core already owns its address.

One possible unmanaged interface configuration is:

```sh
uci set network.easytier=interface
uci set network.easytier.proto='none'
uci set network.easytier.device='easytier0'
uci commit network
/etc/init.d/network reload
```

This creates only the netifd interface association. It does not create a firewall zone or permit traffic. Before any explicit UCI commit, inspect `uci changes network` and ensure the pending package changes are yours; a package commit applies all shared pending changes for that package. The equivalent LuCI action is to add an unmanaged interface bound to the Core TUN device and review the resulting changes before applying them.

## Configure firewall access deliberately

Add a firewall zone for the interface only if the policy needs one. Choose the zone's input, output, and forward policies for the intended use, then add narrow allow rules or forwarding entries for the specific source, destination, protocol, and port. Avoid broad WAN input or forwarding allowances unless they are an explicit requirement. Apply these settings from the OpenWrt Firewall page after reviewing the changes.

The EasyTier Web service may listen on configured API and web ports, including wildcard addresses. If remote access is needed, configure the appropriate OpenWrt firewall rule manually and restrict its source and destination as needed. The removed `web_fw_web` and `web_fw_api` controls are ignored by r8.

EasyTier no longer forces the global `net.ipv4.ip_forward` sysctl to `1`. If a subnet proxy or another routing design depends on kernel forwarding, enable it through the system's persistent network or sysctl configuration and verify the corresponding firewall policy.

## Upgrade from earlier EasyTier package releases

The upgrade does not remove old network interfaces, firewall zones, WAN allow rules, or forwarding entries. Older auto-created sections may continue to be active after upgrading. Before or after the package upgrade, review the OpenWrt Network and Firewall pages and decide which existing objects are still needed. Common historical names include `network.EasyTier`, `firewall.easytierzone`, `firewall.easytierfwlan`, `firewall.easytierfwwan`, `firewall.lanfweasytier`, `firewall.wanfweasytier`, and `firewall.easytier_*`; names alone do not prove ownership, so inspect each object before changing it.

When an in-place package upgrade stops the old r7 service, its stop handler can stage deletion of `firewall.easytier_webserver`, `firewall.easytier_webapi`, and `firewall.easytier_webhtml` if `web_enabled` is `0`. R8 does not perform that cleanup, but it cannot prevent the old r7 hook from running. Inspect `/etc/config/firewall` and `uci changes firewall` before and after the upgrade. R8 does not commit or discard a delta left by r7; a native firewall reload may apply that pending deletion at runtime. Decide whether to save, revert, or restore a Web rule only after confirming its ownership and intended policy. Keep a configuration backup before upgrading.

The former `auto_config_interface`, `auto_config_firewall`, `interface_netmask`, `et_forward`, `web_fw_web`, and `web_fw_api` EasyTier options are no longer used. The upgrade leaves existing UCI values untouched; remove them manually only if desired. New installs no longer include those defaults. There is no automatic migration or cleanup because network and firewall ownership must be confirmed by the administrator.

The Core, TOML configuration mode, CLI, Web service, loopback RPC safeguards, and procd process lifecycle continue to work independently of OpenWrt network and firewall policy. A normal EasyTier stop or restart does not wait for, reject, commit, revert, or reload someone else's pending `network` or `firewall` changes.
