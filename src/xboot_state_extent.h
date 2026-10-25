/* SPDX-License-Identifier: GPL-2.0-or-later */
#ifndef XBOOT_STATE_EXTENT_H
#define XBOOT_STATE_EXTENT_H

#include "xboot_state_core.h"

static inline unsigned int xb_state_u16(const uint8_t *p)
{
	return (unsigned int)p[0] | (unsigned int)p[1] << 8;
}

/* Deliberately support only a fully initialized, root-owned 8KiB extent file.
 * Upstream libext4 resolves/reads the inode; this constrains its data mappings
 * before any write. No indirect trees, unwritten extents or metadata writes.
 */
static inline bool xb_state_extents(const uint8_t inode[128], uint64_t fs_blocks,
				    uint64_t blocks[2])
{
	const uint8_t *header = inode + 40;
	unsigned int count, i, j;

	blocks[0] = blocks[1] = 0;
	if (xb_state_u16(inode) != 0100600 || xb_state_u16(inode + 2) ||
	    xb_state_u16(inode + 24) || xb_state_u16(inode + 26) != 1 ||
	    xb_state_u32(inode + 4) != XB_STATE_BYTES || xb_state_u32(inode + 108) ||
	    xb_state_u32(inode + 20) || xb_state_u32(inode + 28) != 16 ||
	    xb_state_u32(inode + 32) != 0x80000U ||
	    xb_state_u32(inode + 116) || xb_state_u32(inode + 120) ||
	    xb_state_u16(header) != 0xf30a || xb_state_u16(header + 4) != 4 ||
	    xb_state_u16(header + 6)) return false;
	count = xb_state_u16(header + 2);
	if (!count || count > 2) return false;
	for (i = 0; i < count; i++) {
		const uint8_t *e = header + 12 + i * 12;
		uint32_t logical = xb_state_u32(e);
		unsigned int len = xb_state_u16(e + 4);
		uint64_t start = (uint64_t)xb_state_u16(e + 6) << 32 | xb_state_u32(e + 8);

		if (!len || len > 2 || logical > 1 || len > 2 - logical ||
		    (count == 2 && logical != i) ||
		    !start || start >= fs_blocks || len > fs_blocks - start) return false;
		for (j = 0; j < len; j++) {
			if (blocks[logical + j]) return false;
			blocks[logical + j] = start + j;
		}
	}
	return blocks[0] && blocks[1] && blocks[0] != blocks[1];
}

#endif
