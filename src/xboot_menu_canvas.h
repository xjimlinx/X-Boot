/* SPDX-License-Identifier: GPL-2.0-or-later */
#ifndef XBOOT_MENU_CANVAS_H
#define XBOOT_MENU_CANVAS_H

#include <stddef.h>

/* No U-Boot dependency: the same renderer produces the host preview. */
enum xb_pixel_format {
	XB_RGB565, XB_XRGB8888, XB_XBGR8888, XB_RGBA8888, XB_RGB101010
};
struct xb_canvas {
	unsigned char *pixels;
	size_t size, stride;
	int width, height;
	enum xb_pixel_format format;
};
struct xb_menu_layout {
	int unit, left, width, top, main_h, gap, tool_h;
};
struct xb_region { int x, y, width, height; };
/* Semantic IDs stay independent of translated labels and platform commands. */
enum xb_menu_role { XB_ROLE_XEINOS, XB_ROLE_ARCH, XB_ROLE_VERIFY,
	XB_ROLE_SYSTEMS, XB_ROLE_CONSOLE, XB_ROLE_EXIT, XB_ROLE_GENERIC };

int xb_canvas_valid(const struct xb_canvas *c);
struct xb_menu_layout xb_menu_layout(const struct xb_canvas *c, int count);
struct xb_region xb_canvas_entry_region(const struct xb_canvas *c, int index, int count);
struct xb_region xb_canvas_countdown_region(const struct xb_canvas *c);
void xb_canvas_frame(struct xb_canvas *c, int active, int count);
void xb_canvas_entry(struct xb_canvas *c, int index, const char *title,
		     int active, int count);
void xb_canvas_entry_role(struct xb_canvas *c, int index, const char *title,
			 int active, int count, enum xb_menu_role role);
enum xb_menu_role xb_menu_entry_role(int index, int count);
void xb_canvas_icon(struct xb_canvas *c, enum xb_menu_role role,
		    int cx, int cy, int size, unsigned int rgb);
void xb_canvas_transition(struct xb_canvas *c, const char *title);
void xb_canvas_countdown(struct xb_canvas *c, int seconds);
void xb_canvas_result(struct xb_canvas *c, const char *title,
		      const char *line1, const char *line2, int success);

#endif
