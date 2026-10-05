/* SPDX-License-Identifier: GPL-2.0-or-later */
#include <assert.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include "xboot_bounds.h"

int main(void)
{
	unsigned char gzip[48] = {0x1f, 0x8b, 8, 0};
	char args[4096], before[4096];
	uint32_t state = 0x1234;
	size_t len, i;

	/* Minimum header and optional fields must never consume trailer bytes. */
	for (len = 0; len < 19; len++)
		assert(!xb_gzip_header(gzip, len));
	assert(xb_gzip_header(gzip, 19));
	gzip[3] = 4;
	gzip[10] = 0xff;
	gzip[11] = 0xff;
	assert(!xb_gzip_header(gzip, sizeof(gzip)));
	gzip[3] = 8 | 16;
	memset(gzip + 10, 'x', sizeof(gzip) - 10);
	assert(!xb_gzip_header(gzip, sizeof(gzip)));
	gzip[10] = 0;
	assert(!xb_gzip_header(gzip, sizeof(gzip)));
	gzip[11] = 0;
	assert(xb_gzip_header(gzip, sizeof(gzip)));
	gzip[3] = 0x20;
	assert(!xb_gzip_header(gzip, sizeof(gzip)));

	/* Exact allocations let ASan detect even a one-byte header overread. */
	for (len = 0; len < 512; len++) {
		unsigned char *data = malloc(len ? len : 1);
		unsigned int trial;

		assert(data);
		for (trial = 0; trial < 256; trial++) {
			for (i = 0; i < len; i++) {
				state = state * 1664525 + 1013904223;
				data[i] = state >> 24;
			}
			if (len >= 4) {
				data[0] = 0x1f;
				data[1] = 0x8b;
				data[2] = 8;
				data[3] = trial;
			}
			(void)xb_gzip_header(data, len);
		}
		free(data);
	}

	/* A suffix must either fit in full or leave the command line unchanged. */
	memset(args, 'x', sizeof(args));
	args[4090] = 0;
	assert(xb_arg_append(args, sizeof(args), "slot", 4));
	assert(args[4095] == 0);
	memcpy(before, args, sizeof(args));
	assert(!xb_arg_append(args, sizeof(args), "a", 1));
	assert(!memcmp(args, before, sizeof(args)));
	memset(args, 'x', sizeof(args));
	assert(!xb_arg_append(args, sizeof(args), "a", 1));
	args[0] = 0;
	assert(!xb_arg_append(args, sizeof(args), "a", (size_t)-1));
	assert(args[0] == 0);
	puts("gzip bounds and bootargs boundary regressions passed");
	return 0;
}
