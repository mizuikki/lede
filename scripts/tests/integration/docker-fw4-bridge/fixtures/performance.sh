#!/bin/sh
set -eu
n=$1
case "$n" in 1|10|30) ;; *) exit 2;; esac
r=/var/run/docker-fw4-bridge
cp /etc/config/docker-fw4-bridge /tmp/dfw-perf-config
cleanup() {
	[ ! -f /usr/bin/docker.dfw-real ] || mv /usr/bin/docker.dfw-real /usr/bin/docker
	[ ! -f /sbin/fw4.dfw-real ] || mv /sbin/fw4.dfw-real /sbin/fw4
	cp /tmp/dfw-perf-config /etc/config/docker-fw4-bridge
	for i in $(seq 1 "$n"); do docker network rm "dfw-perf-$i" >/dev/null 2>&1 || true; done
	/etc/init.d/cron start
	/usr/libexec/docker-fw4-bridge start >/dev/null 2>&1
	/usr/libexec/docker-fw4-bridge sync >/dev/null 2>&1
}
trap cleanup EXIT
/etc/init.d/cron stop
/usr/libexec/docker-fw4-bridge stop
uci set docker-fw4-bridge.main.auto_internet=0
for i in $(seq 1 "$n"); do
	docker network create --subnet "172.28.$i.0/24" "dfw-perf-$i" >/dev/null
	uci set "docker-fw4-bridge.perf_$i=network"
	uci set "docker-fw4-bridge.perf_$i.name=dfw-perf-$i"
	uci set "docker-fw4-bridge.perf_$i.policy=internet"
done
uci commit docker-fw4-bridge
/usr/libexec/docker-fw4-bridge start >/dev/null 2>&1
/usr/libexec/docker-fw4-bridge sync >/dev/null 2>&1
ucode -e 'import {readfile} from "fs"; if(length(json(readfile("/var/run/docker-fw4-bridge/status")).accepted)!=int(ARGV[0])) die("authorized bridge count mismatch");' "$n"
/etc/init.d/cron stop
mv /usr/bin/docker /usr/bin/docker.dfw-real
cat >/usr/bin/docker <<'WRAP'
#!/bin/sh
case "$*" in *'network ls'*|*'network inspect'*) printf 'start\n' >>/tmp/dfw-cli-starts;; esac
exec /usr/bin/docker.dfw-real "$@"
WRAP
chmod +x /usr/bin/docker
mv /sbin/fw4 /sbin/fw4.dfw-real
cat >/sbin/fw4 <<'WRAP'
#!/bin/sh
printf 'reload-or-query\n' >>/tmp/dfw-fw4-starts
exec /sbin/fw4.dfw-real "$@"
WRAP
chmod +x /sbin/fw4
: >/tmp/dfw-fw4-starts
uci export docker-fw4-bridge >/tmp/dfw-config-before
uci export firewall >/tmp/dfw-firewall-before
total_networks=$(docker network ls -q | wc -l)
printf "NETWORKS authorized=%s total=%s\n" "$n" "$total_networks"
for sample in 1 2 3; do
	: >/tmp/dfw-cli-starts
	time -v -o /tmp/dfw-time /usr/libexec/docker-fw4-bridge sync &
	runner=$!
	peak=0
	while kill -0 "$runner" 2>/dev/null; do
		total=0
		for file in /proc/[0-9]*/comm; do
			read -r comm < "$file" || continue
			case "$comm" in docker|docker.dfw-real|ucode|nft|docker-fw4*)
				v=$(awk '/^Pss:/{print $2}' "${file%/comm}/smaps_rollup" 2>/dev/null || true)
				total=$((total + ${v:-0}));;
			esac
		done
		[ "$total" -le "$peak" ] || peak=$total
		ucode -e 'sleep(50)'
	done
	wait "$runner"
	peak_display=$peak
	[ -f /proc/1/smaps_rollup ] || peak_display=unavailable
	printf 'PERF n=%s sample=%s cli_starts=%s peak_sum_pss_kb=%s\n' "$n" "$sample" "$(wc -l </tmp/dfw-cli-starts)" "$peak_display"
	cat /tmp/dfw-time
done
if command -v strace >/dev/null; then
	strace -f -qq -e trace=execve -o /tmp/dfw-execs /usr/libexec/docker-fw4-bridge sync
	printf 'SUCCESSFUL_EXECVE n=%s count=%s\n' "$n" "$(grep -c 'execve.*= 0' /tmp/dfw-execs)"
fi
uci export docker-fw4-bridge >/tmp/dfw-config-after
uci export firewall >/tmp/dfw-firewall-after
cmp /tmp/dfw-config-before /tmp/dfw-config-after
cmp /tmp/dfw-firewall-before /tmp/dfw-firewall-after
test ! -s /tmp/dfw-fw4-starts
printf 'NO_FW4_RELOADS n=%s\n' "$n"
printf 'NO_UCI_WRITES n=%s\n' "$n"
flock -w 30 /var/run/docker-fw4-bridge/lock true
! ps w | awk '/\/usr\/libexec\/docker-fw4-bridge (worker|gate)( |$)/ && !/awk/ {found=1} END {exit !found}' || exit 1
printf 'NO_RESIDENT_WORKER n=%s\n' "$n"
