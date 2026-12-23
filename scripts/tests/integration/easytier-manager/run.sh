#!/bin/sh
set -eu
repo=$(CDPATH= cd -- "$(dirname -- "$0")/../../../.." && pwd)
work=${1:-tmp/easytier-web-manager-acceptance}
case "$work" in /*) ;; *) work="$repo/$work" ;; esac
mkdir -p "$work/logs" "$work/disks" "$work/results"
exec sudo -n unshare --net --pid --fork --kill-child --mount-proc env \
	ACCEPT_SCRIPT="$repo/scripts/tests/integration/easytier-manager/accept.py" \
	EASYTIER_ACCEPT_WORK="$work" \
	LAB_NODE_BIN="$(command -v node)" \
	LAB_PW_CLI="$(command -v playwright-cli)" \
	/bin/sh "$repo/scripts/tests/integration/easytier-manager/run-isolated.sh" "$work" "$(id -u)" "$(id -g)"
