/* SPDX-License-Identifier: GPL-2.0-or-later */
#include <assert.h>
#include <stdio.h>
#include "xboot_state_core.h"
#include "xboot_state_extent.h"

int main(void)
{
	uint8_t data[XB_STATE_BYTES], torn[XB_STATE_BYTES], next[XB_STATE_SLOT];
	uint8_t id[16] = { 1, 2, 3 }, other[16] = { 4 }, inode[128] = { 0 }, bad[128];
	struct xb_state_values a = { 2, 0, 1, 0, 1, 3 }, b, out;
	uint64_t seq, blocks[2];
	unsigned int i;
	assert(xb_state_encode(data, id, 0, &a, 1));
	assert(xb_state_encode(data + XB_STATE_SLOT, id, 1, &a, 2));
	assert(xb_state_choose(data, id, &out, &seq) == 1 && seq == 2);
	assert(xb_state_choose(data, other, &out, &seq) == -1);
	b = a; b.last_os = 1; b.delay = -1;
	assert(xb_state_next(data, id, &b, next, true) == 0);
	/* Every prefix of an interrupted inactive-block update keeps old or new. */
	for (i = 0; i <= XB_STATE_SLOT; i++) {
		memcpy(torn, data, sizeof(data)); memcpy(torn, next, i);
		assert(xb_state_choose(torn, id, &out, &seq) >= 0);
		assert((seq == 2 && out.last_os == 0 && out.delay == 3) ||
		       (seq == 3 && out.last_os == 1 && out.delay == -1));
		assert(!memcmp(torn + XB_STATE_SLOT, data + XB_STATE_SLOT, XB_STATE_SLOT));
	}
	/* Any changed header byte or representative padding cannot replace active. */
	for (i = 0; i < XB_STATE_SLOT; i += i < 64 ? 1 : 37) {
		memcpy(torn, data, sizeof(data)); torn[XB_STATE_SLOT + i] ^= 1;
		assert(xb_state_choose(torn, id, &out, &seq) == 0 && seq == 1);
	}
	memcpy(torn, data, sizeof(data)); torn[0] ^= 1;
	assert(xb_state_choose(torn, id, &out, &seq) == 1);
	assert(xb_state_next(torn, id, &b, next, true) < 0);
	assert(xb_state_next(torn, id, &b, next, false) == 0); /* native FS repair */
	assert(xb_state_encode(torn, id, 0, &a, 5));
	assert(xb_state_encode(torn + XB_STATE_SLOT, id, 1, &b, 5));
	assert(xb_state_choose(torn, id, &out, &seq) < 0);
	assert(xb_state_encode(torn + XB_STATE_SLOT, id, 1, &b, UINT64_MAX));
	assert(xb_state_next(torn, id, &b, next, true) < 0);
	b.default_os = 3;
	assert(!xb_state_encode(next, id, 0, &b, 3));
	memcpy(torn, data, sizeof(data)); torn[44] = 9;
	xb_state_put32(torn + XB_STATE_CRC, xb_state_crc(torn));
	assert(!xb_state_decode(torn, id, 0, &out, &seq));
	/* A depth-0 initialized extent maps exactly the two owned data blocks. */
	inode[0] = 0x80; inode[1] = 0x81; /* regular0600 */
	xb_state_put32(inode + 4, XB_STATE_BYTES); inode[26] = 1;
	xb_state_put32(inode + 28, 16); xb_state_put32(inode + 32, 0x80000);
	inode[40] = 0x0a; inode[41] = 0xf3; inode[42] = 1; inode[44] = 4;
	inode[56] = 2; xb_state_put32(inode + 60, 100);
	assert(xb_state_extents(inode, 1000, blocks) && blocks[0] == 100 && blocks[1] == 101);
	for (i = 0; i < 128; i++) {
		if (i != 0 && i != 2 && i != 4 && i != 20 && i != 24 && i != 26 &&
		    i != 28 && i != 32 && i != 40 && i != 42 && i != 44 && i != 46 &&
		    i != 108 && i != 120) continue;
		memcpy(bad, inode, sizeof(bad)); bad[i] ^= 1;
		assert(!xb_state_extents(bad, 1000, blocks));
	}
	memcpy(bad, inode, sizeof(bad)); bad[57] = 0x80; /* unwritten */
	assert(!xb_state_extents(bad, 1000, blocks));
	assert(!xb_state_extents(inode, 101, blocks));
	puts("redundant state, all torn prefixes, ownership, bounds and generation policy: PASS");
	return 0;
}
