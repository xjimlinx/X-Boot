/* SPDX-License-Identifier: GPL-2.0-or-later */
#ifndef XBOOT_STATE_CORE_H
#define XBOOT_STATE_CORE_H

#include <stdbool.h>
#include <stdint.h>
#include <stddef.h>
#include <string.h>
#ifdef __UBOOT__
#include <linux/types.h>
#endif

/* Two initialized filesystem data blocks; never filesystem metadata. */
#define XB_STATE_SLOT 4096U
#define XB_STATE_BYTES (2U * XB_STATE_SLOT)
#define XB_STATE_CRC 40U

struct xb_state_values {
	uint8_t default_os; /* 0 Android, 1 Linux, 2 last verified request */
	uint8_t last_os;
	uint8_t remember, quiet, graphics;
	int32_t delay;
};

static inline uint32_t xb_state_u32(const uint8_t *p)
{
	return (uint32_t)p[0] | (uint32_t)p[1] << 8 |
	       (uint32_t)p[2] << 16 | (uint32_t)p[3] << 24;
}

static inline uint64_t xb_state_u64(const uint8_t *p)
{
	return (uint64_t)xb_state_u32(p) | (uint64_t)xb_state_u32(p + 4) << 32;
}

static inline void xb_state_put32(uint8_t *p, uint32_t n)
{
	unsigned int i;
	for (i = 0; i < 4; i++) p[i] = (uint8_t)(n >> (8 * i));
}

static inline void xb_state_put64(uint8_t *p, uint64_t n)
{
	xb_state_put32(p, (uint32_t)n);
	xb_state_put32(p + 4, (uint32_t)(n >> 32));
}

static inline uint32_t xb_state_crc(const uint8_t *p)
{
	uint32_t crc = UINT32_MAX;
	unsigned int i, bit;
	for (i = 0; i < XB_STATE_SLOT; i++) {
		crc ^= (i >= XB_STATE_CRC && i < XB_STATE_CRC + 4) ? 0 : p[i];
		for (bit = 0; bit < 8; bit++)
			crc = (crc >> 1) ^ (0xedb88320U & (0U - (crc & 1U)));
	}
	return ~crc;
}

static inline bool xb_state_values_valid(const struct xb_state_values *v)
{
	return v->default_os <= 2 && v->last_os <= 1 && v->remember <= 1 &&
	       v->quiet <= 1 && v->graphics <= 1 && v->delay >= -1 && v->delay <= 3600;
}

/* Even an invalid inactive record must still identify its owned data block. */
static inline bool xb_state_owned(const uint8_t *p, const uint8_t id[16], int slot)
{
	return slot >= 0 && slot < 2 && !memcmp(p, "XBSTv1\0", 8) &&
	       xb_state_u32(p + 8) == 1 && xb_state_u32(p + 12) == XB_STATE_SLOT &&
	       !memcmp(p + 16, id, 16) && p[49] == (unsigned int)slot;
}

static inline bool xb_state_decode(const uint8_t *p, const uint8_t id[16], int slot,
				   struct xb_state_values *v, uint64_t *seq)
{
	unsigned int i;
	uint32_t delay;
	if (!xb_state_owned(p, id, slot) || !xb_state_u64(p + 32) ||
	    xb_state_u32(p + XB_STATE_CRC) != xb_state_crc(p)) return false;
	v->default_os = p[44]; v->last_os = p[45]; v->remember = p[46];
	v->quiet = p[47]; v->graphics = p[48];
	delay = xb_state_u32(p + 52);
	if (delay != UINT32_MAX && delay > 3600) return false;
	v->delay = delay == UINT32_MAX ? -1 : (int32_t)delay;
	if (!xb_state_values_valid(v) || p[50] || p[51]) return false;
	for (i = 56; i < XB_STATE_SLOT; i++) if (p[i]) return false;
	*seq = xb_state_u64(p + 32);
	return true;
}

static inline bool xb_state_encode(uint8_t *p, const uint8_t id[16], int slot,
				   const struct xb_state_values *v, uint64_t seq)
{
	if (!seq || slot < 0 || slot > 1 || !xb_state_values_valid(v)) return false;
	memset(p, 0, XB_STATE_SLOT);
	memcpy(p, "XBSTv1\0", 8); xb_state_put32(p + 8, 1);
	xb_state_put32(p + 12, XB_STATE_SLOT); memcpy(p + 16, id, 16);
	xb_state_put64(p + 32, seq);
	p[44] = v->default_os; p[45] = v->last_os; p[46] = v->remember;
	p[47] = v->quiet; p[48] = v->graphics; p[49] = (uint8_t)slot;
	xb_state_put32(p + 52, (uint32_t)v->delay);
	xb_state_put32(p + XB_STATE_CRC, xb_state_crc(p));
	return true;
}

/* No valid generation or conflicting equal generations => use compiled defaults. */
static inline int xb_state_choose(const uint8_t *data, const uint8_t id[16],
				 struct xb_state_values *v, uint64_t *seq)
{
	struct xb_state_values other = { 0 };
	uint64_t a = 0, b = 0;
	bool va = xb_state_decode(data, id, 0, v, &a);
	bool vb = xb_state_decode(data + XB_STATE_SLOT, id, 1, &other, &b);
	if (!va && !vb) return -1;
	if (va && vb && a == b &&
	    (v->default_os != other.default_os || v->last_os != other.last_os ||
	     v->remember != other.remember || v->quiet != other.quiet ||
	     v->graphics != other.graphics || v->delay != other.delay)) return -1;
	if (vb && (!va || b > a)) { *v = other; *seq = b; return 1; }
	*seq = a; return 0;
}

/* Build only the inactive record; caller preserves the entire active record. */
static inline int xb_state_next(const uint8_t *data, const uint8_t id[16],
				 const struct xb_state_values *v, uint8_t *next,
				 bool require_owned_inactive)
{
	struct xb_state_values old = { 0 };
	uint64_t seq = 0;
	int active = xb_state_choose(data, id, &old, &seq), target;
	if (active < 0 || seq == UINT64_MAX) return -1;
	target = 1 - active;
	if (require_owned_inactive && !xb_state_owned(data + target * XB_STATE_SLOT, id, target))
		return -1;
	return xb_state_encode(next, id, target, v, seq + 1) ? target : -1;
}

#endif
