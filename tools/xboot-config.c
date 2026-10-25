// SPDX-License-Identifier: GPL-2.0-or-later
/* Native filesystem client for a preallocated redundant settings file. */
#define _GNU_SOURCE
#include <errno.h>
#include <fcntl.h>
#include <inttypes.h>
#include <stdio.h>
#include <stdlib.h>
#include <sys/file.h>
#include <sys/random.h>
#include <sys/stat.h>
#include <unistd.h>
#include "xboot_state_core.h"

static int transfer(int fd, void *buffer, size_t size, off_t offset, bool write_it)
{
	uint8_t *p = buffer;
	while (size) {
		ssize_t n = write_it ? pwrite(fd, p, size, offset) : pread(fd, p, size, offset);
		if (n < 0 && errno == EINTR) continue;
		if (n <= 0) return -1;
		p += n; size -= n; offset += n;
	}
	return 0;
}

static int identify(const uint8_t *data, uint8_t id[16])
{
	struct xb_state_values a, b;
	uint64_t seq;
	bool va = xb_state_decode(data, data + 16, 0, &a, &seq);
	bool vb = xb_state_decode(data + XB_STATE_SLOT, data + XB_STATE_SLOT + 16, 1, &b, &seq);
	if ((!va && !vb) || (va && vb && memcmp(data + 16, data + XB_STATE_SLOT + 16, 16))) return -1;
	memcpy(id, data + (va ? 0 : XB_STATE_SLOT) + 16, 16);
	return 0;
}

static int change(struct xb_state_values *v, const char *key, const char *value)
{
	uint8_t *flag;
	char *end;
	long delay;
	if (!strcmp(key, "default")) {
		if (!strcmp(value, "android")) v->default_os = 0;
		else if (!strcmp(value, "linux")) v->default_os = 1;
		else if (!strcmp(value, "last")) v->default_os = 2;
		else return -1;
	} else if (!strcmp(key, "last")) {
		if (!strcmp(value, "android")) v->last_os = 0;
		else if (!strcmp(value, "linux")) v->last_os = 1;
		else return -1;
	} else if (!strcmp(key, "timeout")) {
		if (!*value) return -1;
		errno = 0; delay = strtol(value, &end, 10);
		if (errno || *end || delay < -1 || delay > 3600) return -1;
		v->delay = (int32_t)delay;
	} else {
		if (!strcmp(key, "remember")) flag = &v->remember;
		else if (!strcmp(key, "quiet")) flag = &v->quiet;
		else if (!strcmp(key, "graphics")) flag = &v->graphics;
		else return -1;
		if (!strcmp(value, "yes")) *flag = 1;
		else if (!strcmp(value, "no")) *flag = 0;
		else return -1;
	}
	return 0;
}

int main(int argc, char **argv)
{
	struct xb_state_values v = { 2, 0, 1, 0, 1, 3 };
	struct stat st;
	uint8_t data[XB_STATE_BYTES], next[XB_STATE_SLOT], verify[XB_STATE_SLOT], id[16];
	uint64_t seq;
	int dir = -1, fd = -1, status = 1, slot;
	bool create, writing, owned = false;

	if (argc < 3 || !((argc == 3 && (!strcmp(argv[1], "create") || !strcmp(argv[1], "show"))) ||
	                 (argc == 5 && !strcmp(argv[1], "set")))) {
		fprintf(stderr, "usage: xboot-config create|show DIRECTORY\n"
		                "       xboot-config set DIRECTORY default|last|remember|quiet|graphics|timeout VALUE\n");
		return 2;
	}
	create = !strcmp(argv[1], "create");
	writing = strcmp(argv[1], "show") != 0;
	dir = open(argv[2], O_DIRECTORY | O_RDONLY | O_NOFOLLOW | O_CLOEXEC);
	if (dir < 0 || fstat(dir, &st) || st.st_uid != geteuid() || (st.st_mode & 0022)) goto done;
	fd = openat(dir, "xboot.state", (writing ? O_RDWR : O_RDONLY) | O_NOFOLLOW | O_CLOEXEC | O_NONBLOCK |
	            (create ? O_CREAT | O_EXCL : 0), 0600);
	if (fd < 0) goto done;
	owned = create;
	if (fstat(fd, &st) || !S_ISREG(st.st_mode) || st.st_uid != geteuid() ||
	    st.st_nlink != 1 || (st.st_mode & 0022) ||
	    flock(fd, (writing ? LOCK_EX : LOCK_SH) | LOCK_NB)) goto done;
	if (create) {
		size_t got = 0;
		while (got < sizeof(id)) {
			ssize_t n = getrandom(id + got, sizeof(id) - got, 0);
			if (n < 0 && errno == EINTR) continue;
			if (n <= 0) goto done;
			got += n;
		}
		if (posix_fallocate(fd, 0, XB_STATE_BYTES) ||
		    !xb_state_encode(data, id, 0, &v, 1) ||
		    !xb_state_encode(data + XB_STATE_SLOT, id, 1, &v, 2) ||
		    transfer(fd, data, sizeof(data), 0, true) || fsync(fd) || fsync(dir)) goto done;
		owned = false;
	} else if (st.st_size != XB_STATE_BYTES || transfer(fd, data, sizeof(data), 0, false)) goto done;
	if (identify(data, id) || (slot = xb_state_choose(data, id, &v, &seq)) < 0) goto done;
	if (!strcmp(argv[1], "set")) {
		if (change(&v, argv[3], argv[4])) goto done;
		slot = xb_state_next(data, id, &v, next, false);
		if (slot < 0 || transfer(fd, next, sizeof(next), slot * XB_STATE_SLOT, true) || fsync(fd) ||
		    transfer(fd, verify, sizeof(verify), slot * XB_STATE_SLOT, false) ||
		    memcmp(next, verify, sizeof(next))) goto done;
		memcpy(data + slot * XB_STATE_SLOT, next, sizeof(next));
		if (xb_state_choose(data, id, &v, &seq) != slot) goto done;
	}
	if (fstat(fd, &st)) goto done;
	printf("{\"file_id\":\"");
	for (unsigned int i = 0; i < sizeof(id); i++) printf("%02x", id[i]);
	printf("\",\"inode\":%ju,\"generation\":%" PRIu64 ",\"slot\":%d,"
	       "\"default\":\"%s\",\"last\":\"%s\",\"remember\":%s,\"quiet\":%s,"
	       "\"graphics\":%s,\"timeout\":%d}\n", (uintmax_t)st.st_ino, seq, slot,
	       v.default_os == 2 ? "last" : v.default_os ? "linux" : "android",
	       v.last_os ? "linux" : "android", v.remember ? "true" : "false",
	       v.quiet ? "true" : "false", v.graphics ? "true" : "false", v.delay);
	status = 0;
done:
	if (owned) unlinkat(dir, "xboot.state", 0);
	if (fd >= 0) close(fd);
	if (dir >= 0) close(dir);
	if (status) fputs("xboot-config: rejected or durability not confirmed; inspect state\n", stderr);
	return status;
}
