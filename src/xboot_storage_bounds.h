/* SPDX-License-Identifier: GPL-2.0-or-later */
#ifndef XBOOT_STORAGE_BOUNDS_H
#define XBOOT_STORAGE_BOUNDS_H

#include <stdbool.h>
#include <stddef.h>

#define XB_STORAGE_MAX (96UL * 1024 * 1024)

/* Canonical absolute paths only; neither traversal nor shell interpretation. */
static inline bool xb_storage_path(const char *s)
{
	unsigned int i, start = 1;

	if (!s || s[0] != '/' || !s[1])
		return false;
	for (i = 1; i < 256; i++) {
		char c = s[i];

		if (!c || c == '/') {
			if (i == start || (i - start == 1 && s[start] == '.') ||
			    (i - start == 2 && s[start] == '.' && s[start + 1] == '.'))
				return false;
			if (!c)
				return true;
			start = i + 1;
		} else if (!((c >= 'a' && c <= 'z') || (c >= 'A' && c <= 'Z') ||
			     (c >= '0' && c <= '9') || c == '_' || c == '-' || c == '.')) {
			return false;
		}
	}
	return false;
}

/* Exactly one canonical GPT UUID, never an abbreviation or a path. */
static inline bool xb_storage_uuid(const char *s)
{
	unsigned int i;

	if (!s)
		return false;
	for (i = 0; i < 36; i++) {
		if (!s[i])
			return false;
		if (i == 8 || i == 13 || i == 18 || i == 23) {
			if (s[i] != '-')
				return false;
		} else if (!((s[i] >= '0' && s[i] <= '9') ||
			     (s[i] >= 'a' && s[i] <= 'f') ||
			     (s[i] >= 'A' && s[i] <= 'F'))) {
			return false;
		}
	}
	return s[36] == 0;
}

/* Subtraction/division keep untrusted GPT/FDT arithmetic from overflowing. */
static inline bool xb_storage_extent(unsigned long long disk_blocks,
		unsigned long long start, unsigned long long part_blocks,
		unsigned long block_size, unsigned long fit_size,
		unsigned long *blocks)
{
	unsigned long n;

	if ((block_size != 512 && block_size != 4096) || !part_blocks ||
	    start >= disk_blocks || part_blocks > disk_blocks - start ||
	    fit_size < 40 || fit_size > XB_STORAGE_MAX)
		return false;
	n = fit_size / block_size + !!(fit_size % block_size);
	if (n > part_blocks)
		return false;
	*blocks = n;
	return true;
}

#endif
