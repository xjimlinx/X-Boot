/* SPDX-License-Identifier: GPL-2.0-or-later */
#ifndef XBOOT_BOUNDS_H
#define XBOOT_BOUNDS_H

#include <stddef.h>
#include <string.h>

/* U-Boot's gzip_parse_header() scans optional fields without bounds checks. */
static inline int xb_gzip_header(const unsigned char *src, size_t len)
{
	size_t end, pos = 10, extra;
	unsigned int flags, bit;

	if (len < 19 || src[0] != 0x1f || src[1] != 0x8b || src[2] != 8)
		return 0;
	flags = src[3];
	if (flags & 0xe0)
		return 0;
	end = len - 8; /* Exclude the CRC32/ISIZE trailer from header scanning. */
	if (flags & 4) {
		if (end - pos < 2)
			return 0;
		extra = src[pos] | ((unsigned int)src[pos + 1] << 8);
		pos += 2;
		if (extra > end - pos)
			return 0;
		pos += extra;
	}
	for (bit = 8; bit <= 16; bit <<= 1) {
		if (!(flags & bit))
			continue;
		while (pos < end && src[pos])
			pos++;
		if (pos == end)
			return 0;
		pos++;
	}
	if (flags & 2) {
		if (end - pos < 2)
			return 0;
		pos += 2;
	}
	return pos < end;
}

/* Append a token atomically, including its leading space and trailing NUL. */
static inline int xb_arg_append(char *dst, size_t cap, const char *token, size_t len)
{
	size_t used = strnlen(dst, cap);

	if (used >= cap || cap - used < 2 || len > cap - used - 2)
		return 0;
	dst[used++] = ' ';
	memcpy(dst + used, token, len);
	dst[used + len] = 0;
	return 1;
}

#endif
