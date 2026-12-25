# SPDX-License-Identifier: GPL-2.0-only

DRI_RENDER_GROUP_FILE="${DRI_RENDER_GROUP_FILE:-/etc/group}"
DRI_RENDER_LOCK_FILE="${DRI_RENDER_LOCK_FILE:-/var/lock/group}"
DRI_RENDER_DEV_DIR="${DRI_RENDER_DEV_DIR:-/dev/dri}"
DRI_RENDER_GROUP="${DRI_RENDER_GROUP:-render}"
DRI_RENDER_GID="${DRI_RENDER_GID:-109}"

_dri_render_log() {
	if command -v logger >/dev/null 2>&1; then
		logger -t dri-render-permissions "$1"
	else
		printf 'dri-render-permissions: %s\n' "$1" >&2
	fi
}

_dri_render_is_char_device() {
	if [ -n "${DRI_RENDER_IS_CHAR_DEVICE:-}" ]; then
		"$DRI_RENDER_IS_CHAR_DEVICE" "$1"
		return $?
	fi
	[ -c "$1" ]
}

_dri_render_lock() {
	if command -v lock >/dev/null 2>&1; then
		lock "$DRI_RENDER_LOCK_FILE"
		return $?
	fi
	return 0
}

_dri_render_unlock() {
	if command -v lock >/dev/null 2>&1; then
		lock -u "$DRI_RENDER_LOCK_FILE"
	fi
}

ensure_render_group() {
	local rc=0
	local existing_gid=""
	local occupied_name=""

	_dri_render_lock || {
		_dri_render_log "error: failed to acquire lock $DRI_RENDER_LOCK_FILE"
		return 1
	}

	if [ ! -f "$DRI_RENDER_GROUP_FILE" ]; then
		_dri_render_log "error: group file $DRI_RENDER_GROUP_FILE does not exist"
		_dri_render_unlock
		return 1
	fi

	existing_gid="$(awk -F: -v name="$DRI_RENDER_GROUP" '$1 == name { print $3; exit }' "$DRI_RENDER_GROUP_FILE")"
	if [ -n "$existing_gid" ]; then
		if [ "$existing_gid" != "$DRI_RENDER_GID" ]; then
			_dri_render_log "warning: group $DRI_RENDER_GROUP already exists with GID $existing_gid (expected $DRI_RENDER_GID); keeping existing group"
		fi
		_dri_render_unlock
		return 0
	fi

	occupied_name="$(awk -F: -v gid="$DRI_RENDER_GID" '$3 == gid { print $1; exit }' "$DRI_RENDER_GROUP_FILE")"
	if [ -n "$occupied_name" ]; then
		_dri_render_log "error: GID $DRI_RENDER_GID is already used by group $occupied_name; cannot create group $DRI_RENDER_GROUP"
		_dri_render_unlock
		return 1
	fi

	printf '%s:x:%s:\n' "$DRI_RENDER_GROUP" "$DRI_RENDER_GID" >> "$DRI_RENDER_GROUP_FILE" || {
		_dri_render_log "error: failed to append group $DRI_RENDER_GROUP (GID $DRI_RENDER_GID) to $DRI_RENDER_GROUP_FILE"
		rc=1
	}

	_dri_render_unlock
	return "$rc"
}

apply_render_node_permissions() {
	local node="$1"

	[ -n "$node" ] || return 1
	_dri_render_is_char_device "$node" || return 1

	ensure_render_group || return 1

	chgrp "$DRI_RENDER_GROUP" "$node" && chmod 0660 "$node"
}

apply_all_render_permissions() {
	local node

	ensure_render_group || return 1

	for node in "$DRI_RENDER_DEV_DIR"/renderD[0-9]*; do
		[ -e "$node" ] || continue
		_dri_render_is_char_device "$node" || continue
		chgrp "$DRI_RENDER_GROUP" "$node" && chmod 0660 "$node" || return 1
	done

	return 0
}
