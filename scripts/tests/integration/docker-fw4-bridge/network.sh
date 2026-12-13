#!/bin/sh
# Minimal privileged helper. All interfaces exist only in the new netns.
set -eu
work=$1; uid=$2; gid=$3; driver=$4
[ "$(id -u)" = 0 ]
[ -z "$(ip route show default)" ]
[ "$(ip -o link show | wc -l)" = 1 ]
children=''
cleanup() {
	for p in $children; do kill "$p" 2>/dev/null || true; done
	wait || true
}
trap cleanup EXIT INT TERM
ip link set lo up
for side in lan wan tun; do
	ip link add "sw$side" type bridge
	ip link set "sw$side" up
	ip tuntap add "tap$side" mode tap user "$uid"
	ip link set "tap$side" master "sw$side"
	ip link set "tap$side" up
done
: > "$work/peers"
for spec in 'admin lan 192.0.2.91/24' 'ordinary lan 192.0.2.92/24' 'server lan 192.0.2.80/24' 'upstream wan 198.51.100.1/24' 'outside wan 198.51.100.90/24' 'overlay tun 10.203.0.2/24'; do
	set -- $spec; role=$1; side=$2; address=$3
	if [ -f "$work/secondary" ]; then
		case "$role" in upstream) address=198.51.100.11/24;; outside) address=198.51.100.190/24;; overlay) address=10.203.0.12/24;; esac
	fi
	unshare --net sh -c 'exec sleep infinity' &
	p=$!; children="$children $p"
	# Wait for the child to finish unshare; never move an interface into the host netns.
	for n in $(seq 1 100); do
		[ "$(readlink /proc/$p/ns/net)" != "$(readlink /proc/self/ns/net)" ] && break
		sleep .02
	done
	[ "$(readlink /proc/$p/ns/net)" != "$(readlink /proc/self/ns/net)" ]
	ip link add "v$role" type veth peer name "c$role"
	ip link set "v$role" master "sw$side"
	ip link set "v$role" up
	ip link set "c$role" netns "$p"
	nsenter -t "$p" -n ip link set lo up
	nsenter -t "$p" -n ip link set "c$role" name eth0
	nsenter -t "$p" -n ip link set eth0 up
	nsenter -t "$p" -n ip address add "$address" dev eth0
	case "$side" in lan) ip6=2001:db8:1::${address#192.0.2.};; wan) ip6=2001:db8:2::${address#198.51.100.};; tun) ip6=2001:db8:3::2/24;; esac
	ip6=${ip6%/24}
	nsenter -t "$p" -n ip -6 address add "$ip6/64" dev eth0
	case "$side" in lan) gateway=192.0.2.1;; wan) gateway=198.51.100.2; [ ! -f "$work/secondary" ] || gateway=198.51.100.3;; tun) gateway=10.203.0.1;; esac
	# Only test subnet routes: no physical or internet default route.
	nsenter -t "$p" -n ip route add 172.16.0.0/12 via "$gateway"
	case "$side" in
		lan) nsenter -t "$p" -n ip route add 198.51.100.0/24 via "$gateway"; nsenter -t "$p" -n ip route add 1.1.1.1/32 via "$gateway";;
		wan) nsenter -t "$p" -n ip route add 192.0.2.0/24 via "$gateway";;
		tun) nsenter -t "$p" -n ip route add 192.0.2.0/24 via "$gateway";;
	esac
	if [ "$role" = upstream ]; then nsenter -t "$p" -n ip address add 1.1.1.1/32 dev lo; fi
	printf '%s %s %s\n' "$role" "$p" "$(readlink /proc/$p/ns/net)" >> "$work/peers"
done
chown "$uid:$gid" "$work/peers"
setpriv --reuid="$uid" --regid="$gid" --init-groups /usr/bin/python3 -B "$driver" serve --workdir "$work"
