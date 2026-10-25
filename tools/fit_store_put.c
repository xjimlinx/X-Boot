// SPDX-License-Identifier: GPL-2.0-or-later
/* Durable single-image publisher. No partition, mount or bootloader writes. */
#define _GNU_SOURCE
#include <errno.h>
#include <fcntl.h>
#include <libfdt.h>
#include <stdbool.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/file.h>
#include <sys/mman.h>
#include <sys/stat.h>
#include <sys/wait.h>
#include <unistd.h>

#define MAX_FIT (96UL * 1024 * 1024)

static void checkpoint(const char *stage)
{
#ifdef XBOOT_STORE_TEST
	const char *stop = getenv("XBOOT_STORE_TEST_AT");
	if (stop && !strcmp(stop, stage)) {
		printf("CHECKPOINT %s\n", stage);
		fflush(stdout);
		for (;;) pause();
	}
#else
	(void)stage;
#endif
}

static bool digest_string(const char *s)
{
	if (strlen(s) != 64) return false;
	for (unsigned i = 0; i < 64; i++)
		if (!((s[i] >= '0' && s[i] <= '9') || (s[i] >= 'a' && s[i] <= 'f')))
			return false;
	return true;
}

/* Use the platform SHA-256 utility with an already opened FD, never a shell. */
static int digest_fd(int fd, char digest[65])
{
	int output[2], status;
	pid_t child;
	char text[128] = {0};
	ssize_t n, used = 0;
	const char *program = access("/system/bin/sha256sum", X_OK) ?
		"/usr/bin/sha256sum" : "/system/bin/sha256sum";

	if (lseek(fd, 0, SEEK_SET) < 0 || pipe2(output, O_CLOEXEC)) return -1;
	child = fork();
	if (child < 0) { close(output[0]); close(output[1]); return -1; }
	if (!child) {
		if (dup2(fd, STDIN_FILENO) < 0 || dup2(output[1], STDOUT_FILENO) < 0)
			_exit(126);
		close(output[0]); close(output[1]);
		execl(program, program, "-", (char *)NULL);
		_exit(127);
	}
	close(output[1]);
	while (used < (ssize_t)sizeof(text) - 1 &&
	       (n = read(output[0], text + used, sizeof(text) - 1 - used)) != 0) {
		if (n < 0) { if (errno == EINTR) continue; break; }
		used += n;
	}
	close(output[0]);
	while (waitpid(child, &status, 0) < 0) if (errno != EINTR) return -1;
	if (!WIFEXITED(status) || WEXITSTATUS(status) || used < 65 || text[64] != ' ')
		return -1;
	memcpy(digest, text, 64); digest[64] = 0;
	return digest_string(digest) ? 0 : -1;
}

static const char *one_string(const void *fit, int node, const char *property)
{
	int size;
	const char *s = fdt_getprop(fit, node, property, &size);
	return s && size > 0 && !s[size - 1] && strnlen(s, size) == (size_t)size - 1 ? s : NULL;
}

static int role_check(int fd, const char *role, const char *target)
{
	struct stat st;
	void *fit;
	const char *value;
	int configs, node, result = -1;

	if (fstat(fd, &st) || !S_ISREG(st.st_mode) || st.st_size < 40 ||
	    st.st_size > (off_t)MAX_FIT) return -1;
	fit = mmap(NULL, st.st_size, PROT_READ, MAP_PRIVATE, fd, 0);
	if (fit == MAP_FAILED) return -1;
	if (fdt_check_full(fit, st.st_size) || fdt_totalsize(fit) != st.st_size) goto done;
	value = one_string(fit, 0, "xboot,target");
	if (!value || strcmp(value, target)) goto done;
	configs = fdt_path_offset(fit, "/configurations");
	if (configs < 0) goto done;
	node = fdt_first_subnode(fit, configs);
	if (node < 0 || strcmp(fdt_get_name(fit, node, NULL), role) ||
	    fdt_next_subnode(fit, node) != -FDT_ERR_NOTFOUND) goto done;
	value = one_string(fit, node, "xboot,os");
	if (value && !strcmp(value, role)) result = 0;
done:
	munmap(fit, st.st_size);
	return result;
}

int main(int argc, char **argv)
{
	int dir = -1, lock = -1, input = -1, temp = -1, current = -1, result = 1;
	char name[32], previous[48], tmp[64] = {0}, prev_tmp[64] = {0}, lock_name[40];
	char digest[65];
	bool temp_owned = false, prev_owned = false, published = false;
	struct stat st;
	unsigned long total = 0;
	char buffer[65536];
	ssize_t n;

	if (argc != 7 || (strcmp(argv[2], "android") && strcmp(argv[2], "linux")) ||
	    !digest_string(argv[4]) || (strcmp(argv[5], "-") && !digest_string(argv[5]))) {
		fprintf(stderr, "usage: fit-store-put DIRECTORY ROLE TARGET NEW_SHA OLD_SHA_OR_- INPUT\n");
		return 2;
	}
	snprintf(name, sizeof(name), "%s.itb", argv[2]);
	snprintf(previous, sizeof(previous), "%s.previous.itb", argv[2]);
	snprintf(lock_name, sizeof(lock_name), ".%s.lock", argv[2]);
	snprintf(tmp, sizeof(tmp), ".%s.%ld.next", argv[2], (long)getpid());
	snprintf(prev_tmp, sizeof(prev_tmp), ".%s.%ld.previous", argv[2], (long)getpid());
	dir = open(argv[1], O_DIRECTORY | O_RDONLY | O_NOFOLLOW | O_CLOEXEC);
	if (dir < 0 || fstat(dir, &st) || st.st_uid != geteuid() || (st.st_mode & 0022)) goto done;
	lock = openat(dir, lock_name, O_CREAT | O_RDWR | O_NOFOLLOW | O_CLOEXEC, 0600);
	if (lock < 0 || fstat(lock, &st) || !S_ISREG(st.st_mode) ||
	    st.st_uid != geteuid() || flock(lock, LOCK_EX | LOCK_NB)) goto done;
	current = openat(dir, name, O_RDONLY | O_NONBLOCK | O_NOFOLLOW | O_CLOEXEC);
	if (current >= 0) {
		if (fstat(current, &st) || !S_ISREG(st.st_mode) || st.st_size < 40 ||
		    st.st_size > (off_t)MAX_FIT || !strcmp(argv[5], "-") ||
		    digest_fd(current, digest) || strcmp(digest, argv[5])) goto done;
	} else if (errno != ENOENT || strcmp(argv[5], "-")) goto done;
	input = open(argv[6], O_RDONLY | O_NONBLOCK | O_NOFOLLOW | O_CLOEXEC);
	if (input < 0 || fstat(input, &st) || !S_ISREG(st.st_mode) ||
	    st.st_size < 40 || st.st_size > (off_t)MAX_FIT) goto done;
	temp = openat(dir, tmp, O_CREAT | O_EXCL | O_RDWR | O_NOFOLLOW | O_CLOEXEC, 0600);
	if (temp < 0) goto done;
	temp_owned = true;
	while ((n = read(input, buffer, sizeof(buffer))) != 0) {
		if (n < 0) { if (errno == EINTR) continue; goto done; }
		if ((unsigned long)n > MAX_FIT - total) goto done;
		for (ssize_t written = 0; written < n;) {
			ssize_t w = write(temp, buffer + written, n - written);
			if (w < 0 && errno == EINTR) continue;
			if (w <= 0) goto done;
			written += w;
		}
		total += n;
	}
	if (fchmod(temp, 0644) || fsync(temp) || digest_fd(temp, digest) ||
	    strcmp(digest, argv[4]) || role_check(temp, argv[2], argv[3])) goto done;
	checkpoint("payload-synced");
	if (current >= 0) {
		if (linkat(dir, name, dir, prev_tmp, 0)) goto done;
		prev_owned = true;
		if (renameat(dir, prev_tmp, dir, previous)) goto done;
		prev_owned = false;
		if (fsync(dir)) goto done;
	}
	checkpoint("previous-synced");
	if (renameat(dir, tmp, dir, name)) goto done;
	temp_owned = false;
	published = true;
	checkpoint("current-renamed");
	if (fsync(dir)) goto done;
	printf("PUBLISHED %s %s %lu\n", name, digest, total);
	result = 0;
done:
	if (result && published) result = 3;
	if (result) fprintf(stderr, "fit-store-put: %s; no peer-image operation\n",
		published ? "publication durability uncertain; inspect current/previous" : "update rejected");
	if (temp_owned) unlinkat(dir, tmp, 0);
	if (prev_owned) unlinkat(dir, prev_tmp, 0);
	if (current >= 0) close(current);
	if (temp >= 0) close(temp);
	if (input >= 0) close(input);
	if (lock >= 0) close(lock);
	if (dir >= 0) close(dir);
	return result;
}
