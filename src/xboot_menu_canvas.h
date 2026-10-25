/* SPDX-License-Identifier: GPL-2.0-or-later */
#ifndef XBOOT_MENU_CANVAS_H
#define XBOOT_MENU_CANVAS_H

#include <stddef.h>

/* No U-Boot dependency: the same renderer produces the host preview. */
enum xb_pixel_format {
	XB_RGB565, XB_XRGB8888, XB_XBGR8888, XB_RGBA8888, XB_RGB101010
};

/* Text elements the design tool may restyle. Defaults are the firmware
 * values, so leaving the theme unset reproduces the shipped menu exactly. */
enum xb_text_id {
	XB_TX_BRAND_TITLE, XB_TX_BRAND_SUB, XB_TX_HEADER, XB_TX_HINT,
	XB_TX_COUNTDOWN, XB_TX_ENTRY_NAME, XB_TX_ENTRY_SUB, XB_TX_EXIT,
	XB_TX_TRANS_TITLE, XB_TX_TRANS_SUB, XB_TX_RESULT_TITLE,
	XB_TX_RESULT_STATUS, XB_TX_RESULT_LINE, XB_TX_RESULT_HINT, XB_TX_COUNT
};

/* Editable text content. A NULL entry keeps the firmware default string. */
enum xb_str_id {
	XB_STR_BRAND_TITLE, XB_STR_BRAND_SUB, XB_STR_HEADER_LEFT, XB_STR_HEADER_RIGHT,
	XB_STR_TRANS_TITLE, XB_STR_TRANS_SUB, XB_STR_COUNTDOWN, XB_STR_COUNTDOWN_PAUSED,
	XB_STR_RESULT_STATUS_OK, XB_STR_RESULT_STATUS_BAD,
	XB_STR_RESULT_HINT1, XB_STR_RESULT_HINT2, XB_STR_COUNT
};

/* "Default" sentinels keep a zero-initialized style neutral. */
#define XB_TRACKING_DEFAULT (-10000)

struct xb_text_style {
	int scale_pct;		/* percent of the default scale, 0 = default */
	int tracking;		/* absolute tracking, XB_TRACKING_DEFAULT = default */
	int bold;		/* -1 auto (scale>=5), 0 regular, 1 bold */
	unsigned int rgb;	/* 0 = default colour */
};

/* Maximum menu entries (including the bottom exit row). */
#define XB_MAX_ENTRIES 12

/* Optional presentation overrides. A NULL theme is bit-for-bit firmware.
 * Colour fields are 0 = default; metric fields are <=0 = default. */
struct xb_menu_theme {
	int gap;		/* inter-entry gap in units, 0 = default */
	int heights[XB_MAX_ENTRIES];	/* per-entry height in units, 0 = default */
	int show_glow, show_logo, show_brand, show_header, show_hint;
	int show_card, show_subtitle, show_icon, show_arrow, show_label;
	struct xb_text_style text[XB_TX_COUNT];

	/* Surfaces and accents. */
	unsigned int bg;
	unsigned int glow;		/* top light colour */
	int glow_h;			/* top light height in units, 0 = default */
	unsigned int logo_a, logo_b;	/* logo gradient ends */
	int logo_scale;			/* percent of the default logo radius */
	int logo_dx, logo_dy;		/* logo offset in units from its anchor */
	unsigned int card_border, card_fill, card_border_sel, card_fill_sel;
	int card_radius;		/* card corner radius in units */
	unsigned int accent_a, accent_b;	/* selected card accent bar */
	unsigned int puck, puck_sel, icon, icon_sel;
	int icon_scale;			/* percent of the default puck size */
	unsigned int name, name_sel;	/* entry label (un)selected */
	unsigned int arrow, arrow_sel;
	unsigned int bar_a, bar_b;	/* transition progress bar */
	unsigned int result_card, result_card_fill;
	unsigned int status_ok, status_bad;

	/* Editable label overrides; NULL keeps the default text. */
	const char *str[XB_STR_COUNT];
};

struct xb_canvas {
	unsigned char *pixels;
	size_t size, stride;
	int width, height;
	enum xb_pixel_format format;
	const struct xb_menu_theme *theme;
	int menu_count, default_linux;
};
struct xb_menu_layout {
	int unit, left, width, top, main_h, gap, tool_h;
	int heights[XB_MAX_ENTRIES];
};
struct xb_region { int x, y, width, height; };
/* Semantic IDs stay independent of translated labels and platform commands. */
enum xb_menu_role { XB_ROLE_XEINOS, XB_ROLE_ARCH, XB_ROLE_VERIFY,
	XB_ROLE_SYSTEMS, XB_ROLE_CONSOLE, XB_ROLE_EXIT, XB_ROLE_FASTBOOT,
	XB_ROLE_REBOOT, XB_ROLE_SHUTDOWN, XB_ROLE_GENERIC,
	XB_ROLE_RECOVERY, XB_ROLE_SETTINGS };

int xb_canvas_valid(const struct xb_canvas *c);
struct xb_menu_layout xb_menu_layout(const struct xb_canvas *c, int count);
struct xb_region xb_canvas_entry_region(const struct xb_canvas *c, int index, int count);
struct xb_region xb_canvas_countdown_region(const struct xb_canvas *c);
void xb_canvas_set_status(const char *text);
void xb_canvas_frame(struct xb_canvas *c, int active, int count);
void xb_canvas_entry(struct xb_canvas *c, int index, const char *title,
		     int active, int count);
void xb_canvas_entry_role(struct xb_canvas *c, int index, const char *title,
			 int active, int count, enum xb_menu_role role);
void xb_canvas_entry_custom(struct xb_canvas *c, int index, const char *name,
			    const char *sub, int active, int count,
			    enum xb_menu_role role);
enum xb_menu_role xb_menu_entry_role(int index, int count);
void xb_canvas_icon(struct xb_canvas *c, enum xb_menu_role role,
		    int cx, int cy, int size, unsigned int rgb);
void xb_canvas_transition(struct xb_canvas *c, const char *title);
void xb_canvas_countdown(struct xb_canvas *c, int seconds);
void xb_canvas_result(struct xb_canvas *c, const char *title,
		      const char *line1, const char *line2, int success);

#endif
