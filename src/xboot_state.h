/* SPDX-License-Identifier: GPL-2.0-or-later */
#ifndef XBOOT_STATE_H
#define XBOOT_STATE_H
#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>
#ifdef __UBOOT__
#include <linux/types.h>
#endif

struct xb_state_binding {
	const char *uuid, *label, *path;
	uint8_t id[16];
	uint32_t inode;
};

#ifdef CONFIG_XBOOT_STATE
bool xb_state_bound(const void *fit);
int xb_state_load(const void *fit);
int xb_state_save(void);
bool xb_state_available(void);
bool xb_state_dirty(void);
bool xb_state_safe(void);
void xb_state_report(void);
void xb_state_inhibit(bool inhibit);
int xb_state_bootargs(char *args, size_t size);
#else
static inline bool xb_state_bound(const void *fit) { (void)fit; return false; }
static inline int xb_state_load(const void *fit) { (void)fit; return 0; }
static inline int xb_state_save(void) { return 0; }
static inline bool xb_state_available(void) { return false; }
static inline bool xb_state_dirty(void) { return false; }
static inline bool xb_state_safe(void) { return true; }
static inline void xb_state_report(void) { }
static inline void xb_state_inhibit(bool inhibit) { (void)inhibit; }
static inline int xb_state_bootargs(char *args, size_t size) { (void)args; (void)size; return 0; }
#endif
#endif
