#!/bin/sh
# Consume request headers before closing, so TCP does not reset unread data.
while IFS= read -r line; do
	[ -n "$(printf '%s' "$line" | tr -d '\r')" ] || break
done
body=${TEST_MARKER:-SERVICE}
printf 'HTTP/1.1 200 OK\r\nContent-Length: %s\r\nConnection: close\r\n\r\n%s' "${#body}" "$body"
