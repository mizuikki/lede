#include "tomlc17.h"

#include <arpa/inet.h>
#include <ctype.h>
#include <errno.h>
#include <fcntl.h>
#include <signal.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/stat.h>
#include <sys/types.h>
#include <sys/wait.h>
#include <time.h>
#include <unistd.h>

#ifndef CONFIG_ROOT
#define CONFIG_ROOT "/etc/easytier-manager"
#endif
#ifndef CORE_BIN
#define CORE_BIN "/usr/bin/easytier-core"
#endif
static int is_string(toml_datum_t value, size_t minimum, size_t maximum)
{
	return value.type == TOML_STRING && value.u.str.len >= 0 &&
		(size_t)value.u.str.len >= minimum && (size_t)value.u.str.len <= maximum && value.u.s != NULL;
}

static int valid_uri(toml_datum_t value, size_t maximum)
{
	int i;
	if (!is_string(value, 1, maximum))
		return 0;
	for (i = 0; i < value.u.str.len; i++) {
		unsigned char c = (unsigned char)value.u.s[i];
		if (c <= 0x20 || c == 0x7f)
			return 0;
	}
	return strstr(value.u.s, "://") != NULL;
}

static int valid_ipv4(const char *value, size_t length)
{
	char buffer[64];
	char *slash;
	char *end;
	unsigned long prefix = 32;
	struct in_addr address;

	if (length == 0 || length >= sizeof(buffer))
		return 0;

	memcpy(buffer, value, length);
	buffer[length] = '\0';
	slash = strchr(buffer, '/');
	if (slash != NULL) {
		*slash++ = '\0';
		if (*slash == '\0')
			return 0;
		errno = 0;
		prefix = strtoul(slash, &end, 10);
		if (errno != 0 || *end != '\0' || prefix < 1 || prefix > 32)
			return 0;
	}
	if (inet_pton(AF_INET, buffer, &address) != 1 || address.s_addr == 0)
		return 0;
	return 1;
}

static int valid_device(const char *value, size_t length)
{
	size_t i;
	if (length < 1 || length > 15 || value[0] == '.')
		return 0;
	for (i = 0; i < length; i++) {
		unsigned char c = (unsigned char)value[i];
		if (!(isalnum(c) || c == '_' || c == '-' || c == '.'))
			return 0;
	}
	return 1;
}

static int optional_boolean_false(toml_datum_t table, const char *key)
{
	toml_datum_t value = toml_get(table, key);
	return value.type == TOML_UNKNOWN ||
		(value.type == TOML_BOOLEAN && !value.u.boolean);
}

static int valid_acl(toml_datum_t root)
{
	toml_datum_t acl = toml_get(root, "acl");
	toml_datum_t v1, chains;
	int i, j;

	if (acl.type == TOML_UNKNOWN)
		return 1;
	if (acl.type != TOML_TABLE)
		return 0;
	v1 = toml_get(acl, "acl_v1");
	if (v1.type != TOML_TABLE)
		return 0;
	chains = toml_get(v1, "chains");
	if (chains.type != TOML_ARRAY || chains.u.arr.size < 1 || chains.u.arr.size > 128)
		return 0;
	for (i = 0; i < chains.u.arr.size; i++) {
		toml_datum_t chain = chains.u.arr.elem[i];
		toml_datum_t enabled = toml_get(chain, "enabled");
		toml_datum_t chain_type = toml_get(chain, "chain_type");
		toml_datum_t default_action = toml_get(chain, "default_action");
		toml_datum_t rules = toml_get(chain, "rules");
		if (chain.type != TOML_TABLE || enabled.type != TOML_BOOLEAN ||
			chain_type.type != TOML_INT64 || chain_type.u.int64 < 1 || chain_type.u.int64 > 3 ||
			default_action.type != TOML_INT64 || default_action.u.int64 < 1 || default_action.u.int64 > 2)
			return 0;
		if (rules.type == TOML_UNKNOWN)
			continue;
		if (rules.type != TOML_ARRAY || rules.u.arr.size > 512)
			return 0;
		for (j = 0; j < rules.u.arr.size; j++) {
			toml_datum_t rule = rules.u.arr.elem[j];
			toml_datum_t enabled_rule = toml_get(rule, "enabled");
			toml_datum_t action = toml_get(rule, "action");
			toml_datum_t priority = toml_get(rule, "priority");
			toml_datum_t protocol = toml_get(rule, "protocol");
			if (rule.type != TOML_TABLE || enabled_rule.type != TOML_BOOLEAN ||
				action.type != TOML_INT64 || action.u.int64 < 1 || action.u.int64 > 2 ||
				priority.type != TOML_INT64 || priority.u.int64 < 0 ||
				protocol.type != TOML_INT64 || protocol.u.int64 < 0)
				return 0;
		}
	}
	return 1;
}

static int valid_peer_array(toml_datum_t root)
{
	toml_datum_t peers = toml_get(root, "peer");
	int i;
	if (peers.type == TOML_UNKNOWN)
		return 1;
	if (peers.type != TOML_ARRAY || peers.u.arr.size > 256)
		return 0;
	for (i = 0; i < peers.u.arr.size; i++) {
		toml_datum_t peer = peers.u.arr.elem[i];
		toml_datum_t uri = toml_get(peer, "uri");
		if (peer.type != TOML_TABLE || !valid_uri(uri, 2048))
			return 0;
	}
	return 1;
}

static int valid_listeners(toml_datum_t root)
{
	toml_datum_t listeners = toml_get(root, "listeners");
	int i;
	if (listeners.type == TOML_UNKNOWN)
		return 1;
	if (listeners.type != TOML_ARRAY || listeners.u.arr.size > 64)
		return 0;
	for (i = 0; i < listeners.u.arr.size; i++) {
		toml_datum_t value = listeners.u.arr.elem[i];
		if (!valid_uri(value, 2048))
			return 0;
	}
	return 1;
}

static size_t collect_listener_ports(const char *path, unsigned int *ports, size_t capacity)
{
	toml_result_t result = toml_parse_file_ex(path);
	toml_datum_t listeners;
	size_t count = 0;
	int i;

	if (!result.ok)
		return 0;
	listeners = toml_get(result.toptab, "listeners");
	if (listeners.type == TOML_ARRAY) {
		for (i = 0; i < listeners.u.arr.size && count < capacity; i++) {
			toml_datum_t value = listeners.u.arr.elem[i];
			const char *colon;
			char *end;
			unsigned long port;
			size_t j;
			int duplicate = 0;

			if (!is_string(value, 1, 2048))
				continue;
			colon = strrchr(value.u.s, ':');
			if (!colon || !colon[1])
				continue;
			errno = 0;
			port = strtoul(colon + 1, &end, 10);
			if (errno || *end || port < 1 || port > 65535)
				continue;
			for (j = 0; j < count; j++)
				if (ports[j] == port) duplicate = 1;
			if (!duplicate) ports[count++] = (unsigned int)port;
		}
	}
	toml_free(result);
	return count;
}

static int validate_config(const char *path, char *device, size_t device_size,
		char *ipv4, size_t ipv4_size)
{
	toml_result_t result;
	toml_datum_t root, ip, identity, name, secret, flags, dev, dhcp;
	int ok = 0;

	result = toml_parse_file_ex(path);
	if (!result.ok)
		return 2;
	root = result.toptab;
	ip = toml_get(root, "ipv4");
	identity = toml_get(root, "network_identity");
	name = toml_get(identity, "network_name");
	secret = toml_get(identity, "network_secret");
	flags = toml_get(root, "flags");
	dev = toml_get(flags, "dev_name");
	dhcp = toml_get(root, "dhcp");
	if (root.type != TOML_TABLE || flags.type != TOML_TABLE ||
		!is_string(ip, 1, 63) || !valid_ipv4(ip.u.s, ip.u.str.len) ||
		!is_string(name, 1, 128) ||
		(secret.type != TOML_UNKNOWN && !is_string(secret, 0, 1024)) ||
		!is_string(dev, 1, 15) || !valid_device(dev.u.s, dev.u.str.len) ||
		(dhcp.type != TOML_UNKNOWN && (dhcp.type != TOML_BOOLEAN || dhcp.u.boolean)) ||
		!optional_boolean_false(flags, "enable_ipv6") ||
		!optional_boolean_false(flags, "no_tun") || !valid_acl(root) ||
		!valid_peer_array(root) || !valid_listeners(root))
		goto done;
	if ((size_t)ip.u.str.len >= ipv4_size || (size_t)dev.u.str.len >= device_size)
		goto done;
	memcpy(ipv4, ip.u.s, ip.u.str.len);
	ipv4[ip.u.str.len] = '\0';
	memcpy(device, dev.u.s, dev.u.str.len);
	device[dev.u.str.len] = '\0';
	ok = 1;
done:
	toml_free(result);
	return ok ? 0 : 3;
}

static int run_core_check(const char *path)
{
	pid_t child;
	int status;
	struct timespec delay = { .tv_sec = 0, .tv_nsec = 100000000 };
	int attempt;

	child = fork();
	if (child < 0)
		return 0;
	if (child == 0) {
		int nullfd = open("/dev/null", O_WRONLY);
		(void)setpgid(0, 0);
		if (nullfd >= 0) {
			(void)dup2(nullfd, STDOUT_FILENO);
			(void)dup2(nullfd, STDERR_FILENO);
			(void)close(nullfd);
		}
		execl(CORE_BIN, CORE_BIN, "--check-config", "-c", path, (char *)NULL);
		_exit(127);
	}
	(void)setpgid(child, child);
	for (attempt = 0; attempt < 100; attempt++) {
		pid_t result = waitpid(child, &status, WNOHANG);
		if (result == child)
			return WIFEXITED(status) && WEXITSTATUS(status) == 0;
		if (result < 0)
			return 0;
		(void)nanosleep(&delay, NULL);
	}
	(void)kill(-child, SIGKILL);
	(void)kill(child, SIGKILL);
	(void)waitpid(child, &status, 0);
	return 0;
}

static int valid_id(const char *id)
{
	size_t i, length = strlen(id);
	if (length < 1 || length > 24 || id[0] < 'a' || id[0] > 'z')
		return 0;
	for (i = 1; i < length; i++)
		if (!((id[i] >= 'a' && id[i] <= 'z') ||
			(id[i] >= '0' && id[i] <= '9') || id[i] == '_'))
			return 0;
	return 1;
}

int main(int argc, char **argv)
{
	char path[sizeof(CONFIG_ROOT) + 40];
	char device[16] = "";
	char ipv4[64] = "";
	unsigned int listener_ports[64];
	size_t listener_port_count = 0, i;
	struct stat st;
	int result, check_core, device_only;
	const char *directory;

	if (argc != 3 || !valid_id(argv[2])) {
		puts("{\"ok\":false,\"code\":\"invalid_instance_id\",\"error\":\"The instance ID is invalid.\",\"details\":{}}");
		return 2;
	}
	device_only = strcmp(argv[1], "--device-active") == 0;
	check_core = strcmp(argv[1], "--check") == 0;
	if (check_core)
		directory = "drafts";
	else if (device_only || strcmp(argv[1], "--inspect-active") == 0)
		directory = "active";
	else if (strcmp(argv[1], "--inspect-draft") == 0)
		directory = "drafts";
	else if (strcmp(argv[1], "--inspect-last-good") == 0)
		directory = "last_good";
	else {
		puts("{\"ok\":false,\"code\":\"invalid_operation\",\"error\":\"The requested operation is invalid.\",\"details\":{}}");
		return 2;
	}
	(void)snprintf(path, sizeof(path), CONFIG_ROOT "/%s/%s.toml",
		directory, argv[2]);
	if (lstat(path, &st) != 0 || !S_ISREG(st.st_mode) || st.st_size < 1 || st.st_size > 65536 ||
		access(path, R_OK) != 0) {
		puts("{\"ok\":false,\"code\":\"config_unavailable\",\"error\":\"The configuration file is unavailable or exceeds the size limit.\",\"details\":{}}");
		return 2;
	}
	result = validate_config(path, device, sizeof(device), ipv4, sizeof(ipv4));
	if (result != 0) {
		if (result == 2)
			puts("{\"ok\":false,\"code\":\"invalid_toml\",\"error\":\"The TOML document is not valid.\",\"details\":{\"category\":\"syntax\"}}");
		else
			puts("{\"ok\":false,\"code\":\"invalid_config\",\"error\":\"The configuration violates manager policy.\",\"details\":{\"category\":\"policy\"}}");
		return result;
	}
	if (device_only) {
		puts(device);
		return 0;
	}
	if (check_core && !run_core_check(path)) {
		puts("{\"ok\":false,\"code\":\"core_config_rejected\",\"error\":\"EasyTier Core rejected the configuration.\",\"details\":{}}");
		return 4;
	}
	listener_port_count = collect_listener_ports(path, listener_ports,
		sizeof(listener_ports) / sizeof(listener_ports[0]));
	printf("{\"ok\":true,\"dev_name\":\"%s\",\"ipv4\":\"%s\",\"listener_ports\":[", device, ipv4);
	for (i = 0; i < listener_port_count; i++)
		printf("%s%u", i ? "," : "", listener_ports[i]);
	puts("]}");
	return 0;
}
