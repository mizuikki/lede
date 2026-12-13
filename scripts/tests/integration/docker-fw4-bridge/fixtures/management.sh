#!/bin/sh
set -eu
# Test-owned native UCI only. No package source depends on either service.
for name in dadmin dmetrics overlay; do
	uci -q delete "firewall.dfw_$name" || true
	uci set "firewall.dfw_$name=zone"
	uci set "firewall.dfw_$name.name=$name"
	uci set "firewall.dfw_$name.input=REJECT"
	uci set "firewall.dfw_$name.output=ACCEPT"
	uci set "firewall.dfw_$name.forward=REJECT"
done
uci add_list firewall.dfw_dadmin.device=dbr-admin
uci add_list firewall.dfw_dmetrics.device=dbr-metrics
uci add_list firewall.dfw_overlay.device=eth2
uci set firewall.dfw_overlay.masq=1
uci set firewall.dfw_overlay.mtu_fix=1
rule() {
	local name=$1 src=$2 dest=$3 port=$4 target=$5
	uci -q delete "firewall.$name" || true
	uci set "firewall.$name=rule"
	uci set "firewall.$name.name=$name"
	uci set "firewall.$name.src=*"
	case "$src" in lan) device=br-lan;; dadmin) device=dbr-admin;; dmetrics) device=dbr-metrics;; *) device='';; esac
	[ -z "$device" ] || { uci set "firewall.$name.device=$device"; uci set "firewall.$name.direction=in"; }
	[ "$dest" = input ] || uci set "firewall.$name.dest=$dest"
	uci set "firewall.$name.proto=tcp"
	[ "$port" = all ] || uci set "firewall.$name.dest_port=$port"
	uci set "firewall.$name.target=$target"
}
for spec in 'dadmin 5001' 'dmetrics 9100'; do
	set -- $spec; service=$1; port=$2
	rule "dfw_${service}_ui" lan "$service" "$port" ACCEPT
	uci set "firewall.dfw_${service}_ui.src_ip=192.0.2.91/32"
	rule "dfw_${service}_in_deny" '*' "$service" all REJECT
	rule "dfw_${service}_relay" "$service" overlay "$port" ACCEPT
	uci set "firewall.dfw_${service}_relay.dest_ip=10.203.0.2/32"
	rule "dfw_${service}_out_deny" "$service" '*' all REJECT
	rule "dfw_${service}_host_ui" lan input "$port" ACCEPT
	uci set "firewall.dfw_${service}_host_ui.src_ip=192.0.2.91/32"
	rule "dfw_${service}_host_deny" '*' input "$port" REJECT
done
uci -q delete firewall.dfw_dadmin_udp || true
uci set firewall.dfw_dadmin_udp=rule
uci set firewall.dfw_dadmin_udp.src="*"
uci set firewall.dfw_dadmin_udp.device=dbr-admin
uci set firewall.dfw_dadmin_udp.direction=in
uci set firewall.dfw_dadmin_udp.dest='*'
uci set firewall.dfw_dadmin_udp.proto='all'
uci set firewall.dfw_dadmin_udp.target=REJECT
uci -q delete firewall.dfw_dmetrics_udp || true
uci set firewall.dfw_dmetrics_udp=rule
uci set firewall.dfw_dmetrics_udp.src="*"
uci set firewall.dfw_dmetrics_udp.device=dbr-metrics
uci set firewall.dfw_dmetrics_udp.direction=in
uci set firewall.dfw_dmetrics_udp.dest='*'
uci set firewall.dfw_dmetrics_udp.proto='all'
uci set firewall.dfw_dmetrics_udp.target=REJECT
uci commit firewall
for bridge in dbr-admin dbr-metrics; do
	uci -q del_list "docker-fw4-bridge.main.reserved_device=$bridge" || true
	uci add_list "docker-fw4-bridge.main.reserved_device=$bridge"
done
uci commit docker-fw4-bridge
/etc/init.d/docker-fw4-bridge reload
