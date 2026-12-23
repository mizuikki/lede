#!/bin/sh
# Isolated dual-VM network namespace helper for EasyTier manager acceptance.
# All bridges, taps, and peer netns exist ONLY inside the unshared netns.
set -eu
work=$1; uid=$2; gid=$3; shift 3
[ "$(id -u)" = 0 ]
[ -z "$(ip route show default)" ]
[ "$(ip -o link show | wc -l)" = 1 ]

children=""
cleanup() {
    for p in $children; do kill "$p" 2>/dev/null || true; done
    wait 2>/dev/null || true
}
trap cleanup EXIT INT TERM

ip link set lo up
printf '0 2147483647\n' >/proc/sys/net/ipv4/ping_group_range

for br in swlan1 swwan swlan2; do
    ip link add "$br" type bridge
    ip link set "$br" up
done

for spec in "tap1lan swlan1" "tap1wan swwan" "tap2lan swlan2" "tap2wan swwan"; do
    set -- $spec
    tap=$1; br=$2
    ip tuntap add "$tap" mode tap user "$uid"
    ip link set "$tap" master "$br"
    ip link set "$tap" up
done

umask 022
tcpdump -nn -l -i tap1lan -tttt icmp >"$work/logs/router-lan-icmp.capture" 2>&1 &
children="$children $!"
tcpdump -nn -l -i tap1wan -tttt icmp >"$work/logs/router-wan-icmp.capture" 2>&1 &
children="$children $!"

make_peer() {
    local name=$1 br=$2 ipcidr=$3 vhost=$4 vpeer=$5
    unshare --net sh -c 'exec sleep infinity' &
    local pid=$!
    children="$children $pid"
    for _ in $(seq 1 100); do
        [ "$(readlink /proc/$pid/ns/net)" != "$(readlink /proc/self/ns/net)" ] && break
        sleep 0.02
    done
    [ "$(readlink /proc/$pid/ns/net)" != "$(readlink /proc/self/ns/net)" ]
    ip link add "$vhost" type veth peer name "$vpeer"
    ip link set "$vhost" master "$br"
    ip link set "$vhost" up
    ip link set "$vpeer" netns "$pid"
    nsenter -t "$pid" -n ip link set lo up
    nsenter -t "$pid" -n ip link set "$vpeer" name eth0
    nsenter -t "$pid" -n ip link set eth0 up
    nsenter -t "$pid" -n ip address add "$ipcidr" dev eth0
    nsenter -t "$pid" -n ip route add default via 192.168.5.1
    printf '%s %s\n' "$pid" "$(readlink /proc/$pid/ns/net)" > "$work/${name}.peer"
    chown "$uid:$gid" "$work/${name}.peer"
}

# Admin PC on VM1 LAN (192.168.5.91/24)
make_peer admin swlan1 192.168.5.91/24 vadmin cadmin
# Ordinary LAN client on VM1 LAN (192.168.5.92/24)
make_peer ordinary swlan1 192.168.5.92/24 vord cord

exec setpriv --reuid="$uid" --regid="$gid" --init-groups /usr/bin/python3 -B "${ACCEPT_SCRIPT}" "$@"
