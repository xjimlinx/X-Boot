/* SPDX-License-Identifier: GPL-2.0-or-later */
#ifndef XBOOT_MENU_H
#define XBOOT_MENU_H

/* Hooks leave all upstream bootmenu input and command execution intact. */
void xb_menu_begin(int count);
void xb_menu_frame(int active, int count);
void xb_menu_entry(int index, const char *title, int active, int count);
void xb_menu_end(const char *title);
void xb_menu_countdown(int seconds);
/* Returns zero for text fallback; caller owns input and returning to the loop. */
int xb_menu_result(const char *title, const char *line1, const char *line2, int success);
/* Close a result session without flashing a console transition on return. */
void xb_menu_result_end(void);

#endif
