# Route A templates

The package installs reference files under `/usr/share/et-route-a/`. They do
not replace `/etc/config/network`, `/etc/config/firewall`, or the EasyTier
configuration installed by LuCI. The proxy service is not enabled by package
installation.

## EasyTier 2.7.0

Review the existing `/etc/config/easytier` first. If using the manual section,
make `ra_core` the only or first section of type `easytier`; the upstream init
script reads `easytier.@easytier[0]`. Merge `network.uci.example`,
`firewall.uci.example`, and `easytier.uci.example` into their matching UCI
files. All section names use the `ra_` prefix. Do not add the omitted
`ra_transport_input` section for the current no-public-WAN topology.

Copy `easytier.toml.example` to `/etc/easytier/config.toml`, then fill the
network name, device-only network secret, and domestic relay address on the
router. Keep `socket_mark = 255`, `proxy_forward_by_system = true`, and
`enable_exit_node = false`. Check this exact file with the installed 2.7.0
binary before starting the EasyTier LuCI service. The TOML ACL is an initial
stateful policy; fw4 remains the host firewall boundary.

## Isolated Sing-box HTTP proxy

Copy `/etc/et-http-proxy/config.json.example` to
`/etc/et-http-proxy/config.json`. Fill a dedicated HTTP username and password,
the fixed public VLESS server IP and port, the VLESS UUID, and the TLS SNI name
from the actual node. If its transport uses WebSocket or gRPC, keep the TLS
`server_name` and transport `Host` aligned with the node. Extend both copies of
the CIDR deny list with the router's WAN public address, management addresses,
and any other nonstandard local ranges. This protects against hairpin access
and routes that are private in this installation but not in the standard
private ranges.

The route checks literal private and reserved addresses first, resolves domain
destinations through `safe-dns` over the sole `overseas` VLESS outbound, then
rejects private and listed CIDR results. The template has no `direct` outbound.
The init script refuses placeholders, wildcard or alternate listeners,
missing capabilities, invalid configuration, and config files that are not
owned by `etproxy` with mode `0600`.

This OpenWrt tree's procd supports `procd_set_param capabilities` through
`procd-ujail`; the service runs as non-root `etproxy` and receives only
`CAP_NET_ADMIN` so Sing-box can apply `routing_mark = 255`. If deploying onto a
different image without that procd/ujail capability support, remove
`routing_mark` from the VLESS outbound and add the fixed VLESS server IP to
Passwall's `direct_ip` bypass list before enabling the proxy.

After editing the configuration on the router, set its owner and mode and
validate it before enabling the service:

```sh
chown etproxy:etproxy /etc/et-http-proxy/config.json
chmod 0600 /etc/et-http-proxy/config.json
/usr/bin/sing-box check -c /etc/et-http-proxy/config.json
/etc/init.d/et-http-proxy enable
/etc/init.d/et-http-proxy start
```

The shipped fw4 OUTPUT rule is only a template. Replace its two endpoint
placeholders with the same fixed public VLESS IP and TCP port, then install it
as `/etc/nftables.d/15-et-http-proxy-output.nft`. It permits the `etproxy` UID
to contact that endpoint and permits replies for established inbound proxy
connections; all other output from that UID is rejected. fw4 includes these
files inside `table inet fw4`, before its normal filter chains. Review the
rendered rules with `fw4 print`, then reload the firewall and confirm the rule
survives a firewall restart.

Do not start the proxy until its endpoint-specific OUTPUT rule is installed.
Verify there are no earlier rules that grant `etproxy` broader output access.
