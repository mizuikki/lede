`easytier-2.7.0-cli.json` contains status output captured from the packaged EasyTier Core/CLI 2.7.0 (`2.7.0-8b7f1f01`) in two isolated KVM guests. Identities, addresses and network names belong to synthetic lab configuration. The status API filtered credentials before capture. No production configuration was used.

Node, peer, route, connector, peer center, ACL counters, statistics and startup summary contain live output. STUN timed out without external connectivity; VPN portal, proxy and mapped listeners were not configured. Their populated formats are supplemented by synthetic cases, rather than treating empty results as behavioral coverage.

Version-matched source references:

- [CLI tables and rendering](https://github.com/EasyTier/EasyTier/blob/v2.7.0/easytier/src/easytier-cli.rs): numbered listeners, Markdown table headers, comma-joined protocols, Local and DIRECT sentinels.
- [Cost formatting](https://github.com/EasyTier/EasyTier/blob/v2.7.0/easytier/src/utils/string.rs): cost 1 is `p2p`; other signed integer costs become `relay(cost)`.
- [NAT types](https://github.com/EasyTier/EasyTier/blob/v2.7.0/easytier-proto/proto/common.proto).
- [Metric names](https://github.com/EasyTier/EasyTier/blob/v2.7.0/easytier-core/src/foundation/stats.rs).

Regression checks assert both identity removal and diagnostic retention. Unknown fields, malformed endpoints, unknown protocol tokens and metric names remain hidden.
