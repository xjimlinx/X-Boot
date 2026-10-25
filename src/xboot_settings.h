/* SPDX-License-Identifier: GPL-2.0-or-later */
#ifndef XBOOT_SETTINGS_H
#define XBOOT_SETTINGS_H

#include <stdbool.h>
#include <stddef.h>

/* ENV_IS_NOWHERE: all changes below are session-only, never saveenv. */
bool xb_settings_active(void);
bool xb_settings_quiet(void);
int xb_settings_default_index(void);
int xb_settings_delay(void);
int xb_settings_bootargs(char *args, size_t size);
int xb_settings_record(const char *name);
int xb_settings_open(void);
int xb_settings_prepare(void);
int xb_settings_action(const char *action);
int xb_settings_close(void);

#endif
