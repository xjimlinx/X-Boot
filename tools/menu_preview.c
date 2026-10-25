/* SPDX-License-Identifier: GPL-2.0-or-later */
/*
 * Host-side driver for the real xboot menu canvas renderer.
 *
 * It accepts key=value arguments and/or a config file (config=FILE) and writes
 * a 24-bit BMP or binary PPM. The pixels come from src/xboot_menu_canvas.c, so
 * the preview shares the firmware layout. "mode=regions" prints the entry hit
 * boxes as JSON instead of an image.
 */
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include "xboot_menu_canvas.h"

#define MAXE XB_MAX_ENTRIES

struct entry {
	char name[96], sub[96];
	int role;	/* -1 = role derived from the index */
	int h;		/* height in units, 0 = default */
};

struct options {
	int width, height, active, count, seconds, success, countdown;
	int gap, regions;
	char mode[16], title[96], line1[96], line2[96], out[256];
	char status[96];
	struct entry entries[MAXE];
	struct xb_menu_theme theme;
	char strings[XB_STR_COUNT][160];
};

static const char *const str_names[XB_STR_COUNT] = {
	"brand_title", "brand_sub", "header_left", "header_right", "trans_title",
	"trans_sub", "countdown", "countdown_paused", "result_status_ok",
	"result_status_bad", "result_hint1", "result_hint2"
};

static const char *const text_ids[XB_TX_COUNT] = {
	"brand_title", "brand_sub", "header", "hint", "countdown",
	"entry_name", "entry_sub", "exit", "trans_title", "trans_sub",
	"result_title", "result_status", "result_line", "result_hint"
};

static const char *const role_names[] = {
	"xeinos", "arch", "verify", "systems", "console", "exit", "fastboot",
	"reboot", "shutdown", "generic", "recovery", "settings"
};

static const char *const show_names[] = {
	"glow", "logo", "brand", "header", "hint", "card", "subtitle",
	"label", "icon", "arrow"
};
#define SHOW_COUNT 10

struct theme_field { const char *name; size_t off; int metric; };
static const struct theme_field theme_fields[] = {
	{ "bg", offsetof(struct xb_menu_theme, bg), 0 },
	{ "glow", offsetof(struct xb_menu_theme, glow), 0 },
	{ "glow_h", offsetof(struct xb_menu_theme, glow_h), 1 },
	{ "logo_a", offsetof(struct xb_menu_theme, logo_a), 0 },
	{ "logo_b", offsetof(struct xb_menu_theme, logo_b), 0 },
	{ "logo_scale", offsetof(struct xb_menu_theme, logo_scale), 1 },
	{ "logo_dx", offsetof(struct xb_menu_theme, logo_dx), 1 },
	{ "logo_dy", offsetof(struct xb_menu_theme, logo_dy), 1 },
	{ "card_border", offsetof(struct xb_menu_theme, card_border), 0 },
	{ "card_fill", offsetof(struct xb_menu_theme, card_fill), 0 },
	{ "card_border_sel", offsetof(struct xb_menu_theme, card_border_sel), 0 },
	{ "card_fill_sel", offsetof(struct xb_menu_theme, card_fill_sel), 0 },
	{ "card_radius", offsetof(struct xb_menu_theme, card_radius), 1 },
	{ "accent_a", offsetof(struct xb_menu_theme, accent_a), 0 },
	{ "accent_b", offsetof(struct xb_menu_theme, accent_b), 0 },
	{ "puck", offsetof(struct xb_menu_theme, puck), 0 },
	{ "puck_sel", offsetof(struct xb_menu_theme, puck_sel), 0 },
	{ "icon", offsetof(struct xb_menu_theme, icon), 0 },
	{ "icon_sel", offsetof(struct xb_menu_theme, icon_sel), 0 },
	{ "icon_scale", offsetof(struct xb_menu_theme, icon_scale), 1 },
	{ "name", offsetof(struct xb_menu_theme, name), 0 },
	{ "name_sel", offsetof(struct xb_menu_theme, name_sel), 0 },
	{ "arrow", offsetof(struct xb_menu_theme, arrow), 0 },
	{ "arrow_sel", offsetof(struct xb_menu_theme, arrow_sel), 0 },
	{ "bar_a", offsetof(struct xb_menu_theme, bar_a), 0 },
	{ "bar_b", offsetof(struct xb_menu_theme, bar_b), 0 },
	{ "result_card", offsetof(struct xb_menu_theme, result_card), 0 },
	{ "result_card_fill", offsetof(struct xb_menu_theme, result_card_fill), 0 },
	{ "status_ok", offsetof(struct xb_menu_theme, status_ok), 0 },
	{ "status_bad", offsetof(struct xb_menu_theme, status_bad), 0 },
};
#define THEME_FIELD_COUNT (sizeof(theme_fields) / sizeof(theme_fields[0]))

static int copy(char *dst, size_t n, const char *src)
{
	snprintf(dst, n, "%s", src);
	return 0;
}

static int parse_role(const char *v)
{
	int i;

	for (i = 0; i < (int)(sizeof(role_names) / sizeof(role_names[0])); i++)
		if (!strcmp(v, role_names[i])) return i;
	return atoi(v);
}

static int find_name(const char *const *names, int n, const char *v)
{
	int i;

	for (i = 0; i < n; i++)
		if (!strcmp(v, names[i])) return i;
	return -1;
}

static void theme_defaults(struct xb_menu_theme *t)
{
	int i;

	memset(t, 0, sizeof(*t));
	for (i = 0; i < XB_TX_COUNT; i++) {
		t->text[i].tracking = XB_TRACKING_DEFAULT;
		t->text[i].bold = -1;
	}
}

static void set_entry(struct options *o, int i, const char *field, const char *v)
{
	if (i < 0 || i >= MAXE) return;
	if (!strcmp(field, "name")) copy(o->entries[i].name, sizeof(o->entries[i].name), v);
	else if (!strcmp(field, "sub")) copy(o->entries[i].sub, sizeof(o->entries[i].sub), v);
	else if (!strcmp(field, "role")) o->entries[i].role = parse_role(v);
	else if (!strcmp(field, "h")) o->entries[i].h = atoi(v);
}

static void set_show(struct xb_menu_theme *t, const char *name, const char *v)
{
	int idx = find_name(show_names, SHOW_COUNT, name);
	int *fields[SHOW_COUNT] = { &t->show_glow, &t->show_logo, &t->show_brand,
		&t->show_header, &t->show_hint, &t->show_card,
		&t->show_subtitle, &t->show_label, &t->show_icon, &t->show_arrow };

	if (idx >= 0) *fields[idx] = atoi(v);
}

static void set_theme(struct xb_menu_theme *t, const char *name, const char *v)
{
	size_t i;

	for (i = 0; i < THEME_FIELD_COUNT; i++) {
		if (!strcmp(name, theme_fields[i].name)) {
			unsigned int *p = (unsigned int *)((char *)t + theme_fields[i].off);
			*p = theme_fields[i].metric ? (unsigned int)atoi(v)
						    : (unsigned int)strtoul(v, NULL, 0);
			return;
		}
	}
}

static void set_text(struct xb_menu_theme *t, const char *id, const char *field,
		     const char *v)
{
	int idx = find_name(text_ids, XB_TX_COUNT, id);
	struct xb_text_style *s;

	if (idx < 0) return;
	s = &t->text[idx];
	if (!strcmp(field, "scale")) s->scale_pct = atoi(v);
	else if (!strcmp(field, "tracking")) s->tracking = atoi(v);
	else if (!strcmp(field, "bold")) s->bold = atoi(v);
	else if (!strcmp(field, "rgb")) s->rgb = (unsigned int)strtoul(v, NULL, 0);
}

static void set_str(struct options *o, const char *name, const char *v)
{
	int idx = find_name(str_names, XB_STR_COUNT, name);

	if (idx < 0) return;
	snprintf(o->strings[idx], sizeof(o->strings[idx]), "%s", v);
	o->theme.str[idx] = o->strings[idx];
}

static void set_option(struct options *o, const char *key, const char *v)
{
	const char *dot;

	if (!strncmp(key, "str.", 4)) {
		set_str(o, key + 4, v);
	} else if (!strncmp(key, "entry.", 6)) {
		int i = atoi(key + 6);
		dot = strchr(key + 6, '.');
		if (dot) set_entry(o, i, dot + 1, v);
	} else if (!strncmp(key, "text.", 5) && (dot = strchr(key + 5, '.'))) {
		char id[32];
		size_t n = (size_t)(dot - (key + 5));
		if (n >= sizeof(id)) n = sizeof(id) - 1;
		memcpy(id, key + 5, n); id[n] = 0;
		set_text(&o->theme, id, dot + 1, v);
	} else if (!strncmp(key, "show.", 5)) {
		set_show(&o->theme, key + 5, v);
	} else if (!strncmp(key, "theme.", 6)) {
		set_theme(&o->theme, key + 6, v);
	} else if (!strcmp(key, "width")) o->width = atoi(v);
	else if (!strcmp(key, "height")) o->height = atoi(v);
	else if (!strcmp(key, "active")) o->active = atoi(v);
	else if (!strcmp(key, "count")) o->count = atoi(v);
	else if (!strcmp(key, "seconds")) o->seconds = atoi(v);
	else if (!strcmp(key, "countdown")) o->countdown = atoi(v);
	else if (!strcmp(key, "success")) o->success = atoi(v);
	else if (!strcmp(key, "gap")) o->gap = atoi(v);
	else if (!strcmp(key, "regions")) o->regions = atoi(v);
	else if (!strcmp(key, "mode")) copy(o->mode, sizeof(o->mode), v);
	else if (!strcmp(key, "title")) copy(o->title, sizeof(o->title), v);
	else if (!strcmp(key, "line1")) copy(o->line1, sizeof(o->line1), v);
	else if (!strcmp(key, "line2")) copy(o->line2, sizeof(o->line2), v);
	else if (!strcmp(key, "out")) copy(o->out, sizeof(o->out), v);
	else if (!strcmp(key, "status")) copy(o->status, sizeof(o->status), v);
}

static int load_config(struct options *o, const char *path)
{
	char line[512];
	FILE *f = fopen(path, "r");

	if (!f) { perror(path); return -1; }
	while (fgets(line, sizeof(line), f)) {
		char *eq = strchr(line, '='), *nl;
		if (!eq) continue;
		*eq = 0;
		nl = eq + 1 + strlen(eq + 1);
		while (nl > eq + 1 && (nl[-1] == '\n' || nl[-1] == '\r')) *--nl = 0;
		set_option(o, line, eq + 1);
	}
	fclose(f);
	return 0;
}

static int put_le32(FILE *f, unsigned int v)
{
	unsigned char b[4] = { v, v >> 8, v >> 16, v >> 24 };
	return fwrite(b, 1, 4, f) == 4;
}

static int put_le16(FILE *f, unsigned int v)
{
	unsigned char b[2] = { v, v >> 8 };
	return fwrite(b, 1, 2, f) == 2;
}

static int write_bmp(FILE *f, const struct xb_canvas *c)
{
	int x, y, pad = (4 - (c->width * 3 % 4)) % 4;
	unsigned int data = (unsigned int)(c->width * 3 + pad) * c->height;
	unsigned char zero[3] = { 0, 0, 0 };
	int ok = 1;

	ok &= fwrite("BM", 1, 2, f) == 2 && put_le32(f, 54 + data) &&
	      put_le32(f, 0) && put_le32(f, 54) && put_le32(f, 40) &&
	      put_le32(f, (unsigned int)c->width) && put_le32(f, (unsigned int)c->height) &&
	      put_le16(f, 1) && put_le16(f, 24) && put_le32(f, 0) &&
	      put_le32(f, data) && put_le32(f, 2835) && put_le32(f, 2835) &&
	      put_le32(f, 0) && put_le32(f, 0);
	for (y = c->height - 1; ok && y >= 0; y--) {
		for (x = 0; x < c->width; x++) {
			const unsigned char *p = c->pixels + (size_t)y * c->stride + (size_t)x * 4;
			unsigned char bgr[3] = { p[0], p[1], p[2] };
			ok &= fwrite(bgr, 1, 3, f) == 3;
		}
		ok &= !pad || fwrite(zero, 1, pad, f) == (size_t)pad;
	}
	return ok;
}

static int write_ppm(FILE *f, const struct xb_canvas *c)
{
	int x, y;

	if (fprintf(f, "P6\n%d %d\n255\n", c->width, c->height) < 0)
		return 0;
	for (y = 0; y < c->height; y++)
		for (x = 0; x < c->width; x++) {
			const unsigned char *p = c->pixels + (size_t)y * c->stride + (size_t)x * 4;
			unsigned char rgb[3] = { p[2], p[1], p[0] };
			if (fwrite(rgb, 1, 3, f) != 3)
				return 0;
		}
	return 1;
}

static void apply_theme(struct options *o, struct xb_canvas *c)
{
	int i, custom = 0;

	o->theme.gap = o->gap;
	for (i = 0; i < MAXE; i++) {
		o->theme.heights[i] = o->entries[i].h;
		custom |= o->entries[i].name[0] || o->entries[i].sub[0];
	}
	for (i = 0; i < XB_TX_COUNT; i++) {
		const struct xb_text_style *t = &o->theme.text[i];
		custom |= t->scale_pct || t->tracking != XB_TRACKING_DEFAULT ||
			  t->bold != -1 || t->rgb;
	}
	custom |= o->theme.show_glow | o->theme.show_logo | o->theme.show_brand |
		  o->theme.show_header | o->theme.show_hint | o->theme.show_card |
		  o->theme.show_subtitle | o->theme.show_label |
		  o->theme.show_icon | o->theme.show_arrow;
	for (i = 0; i < (int)THEME_FIELD_COUNT; i++)
		custom |= *(unsigned int *)((char *)&o->theme + theme_fields[i].off) != 0;
	for (i = 0; i < XB_STR_COUNT; i++)
		custom |= o->theme.str[i] != NULL;
	/* Keep the untouched default path exactly like the firmware. */
	c->theme = custom || o->gap ? &o->theme : NULL;
}

static void render(struct xb_canvas *c, const struct options *o)
{
	int i;

	c->menu_count = o->count;
	if (!strcmp(o->mode, "transition")) {
		xb_canvas_transition(c, o->title);
		return;
	}
	if (!strcmp(o->mode, "result")) {
		xb_canvas_result(c, o->title, o->line1, o->line2, o->success);
		return;
	}
	xb_canvas_frame(c, o->active, o->count);
	for (i = 0; i < o->count && i < MAXE; i++) {
		enum xb_menu_role role = o->entries[i].role < 0 ?
			xb_menu_entry_role(i, o->count) :
			(enum xb_menu_role)o->entries[i].role;
		const char *name = o->entries[i].name[0] ? o->entries[i].name : NULL;
		const char *sub = o->entries[i].sub[0] ? o->entries[i].sub : NULL;
		xb_canvas_entry_custom(c, i, name, sub, o->active, o->count, role);
	}
	if (o->countdown)
		xb_canvas_countdown(c, o->seconds);
}

static void print_regions(const struct options *o)
{
	struct xb_canvas c;
	struct xb_menu_layout l;
	int i;

	memset(&c, 0, sizeof(c));
	c.width = o->width; c.height = o->height; c.format = XB_XRGB8888;
	c.theme = &o->theme;
	l = xb_menu_layout(&c, o->count);
	printf("{\"unit\":%d,\"left\":%d,\"width\":%d,\"cards\":[", l.unit, l.left, l.width);
	for (i = 0; i < o->count; i++) {
		struct xb_region r = xb_canvas_entry_region(&c, i, o->count);
		printf("%s{\"index\":%d,\"x\":%d,\"y\":%d,\"w\":%d,\"h\":%d}",
		       i ? "," : "", i, l.left, r.y, l.width, r.height);
	}
	printf("]}\n");
}

static void usage(const char *prog)
{
	fprintf(stderr,
		"usage: %s [config=FILE] [key=value ...]\n"
		"  width=W height=H mode=menu|transition|result|regions\n"
		"  active=N count=N seconds=N countdown=0|1 success=0|1 gap=N\n"
		"  title=S line1=S line2=S status=S out=FILE.bmp|FILE.ppm|-\n"
		"  entry.N.name=S entry.N.sub=S entry.N.role=NAME|0-6 entry.N.h=N\n"
		"  text.ID.scale=PCT text.ID.tracking=N text.ID.bold=-1|0|1 text.ID.rgb=0xRRGGBB\n"
		"  show.glow|logo|brand|header|hint|card|subtitle|label|icon|arrow=-1|0|1\n"
		"  theme.bg|glow|glow_h|logo_a|logo_b|logo_scale|card_*|accent_*|puck*|icon*|\n"
		"        name|name_sel|arrow*|bar_*|result_card*|status_*=VALUE\n", prog);
}

int main(int argc, char **argv)
{
	struct options o;
	struct xb_canvas c;
	FILE *f;
	int i, rc = 1;

	memset(&o, 0, sizeof(o));
	o.width = 540; o.height = 1200; o.count = 6; o.seconds = 15;
	o.countdown = 1; o.success = 1; o.regions = 0;
	copy(o.mode, sizeof(o.mode), "menu");
	copy(o.title, sizeof(o.title), "1. Android");
	copy(o.line1, sizeof(o.line1), "Android: XeinOS");
	copy(o.line2, sizeof(o.line2), "Linux: Arch Linux ARM");
	copy(o.out, sizeof(o.out), "-");
	for (i = 0; i < MAXE; i++) o.entries[i].role = -1;
	theme_defaults(&o.theme);

	for (i = 1; i < argc; i++) {
		char *eq = strchr(argv[i], '=');
		if (!eq) { usage(argv[0]); return 2; }
		*eq = 0;
		if (!strcmp(argv[i], "config")) {
			if (load_config(&o, eq + 1)) return 1;
		} else {
			set_option(&o, argv[i], eq + 1);
		}
	}
	if (o.count < 2) o.count = 2;
	if (o.count > MAXE) o.count = MAXE;
	if (o.active < 0) o.active = 0;
	if (o.active >= o.count) o.active = o.count - 1;
	if (o.width < 320) o.width = 320;
	if (o.height < 480) o.height = 480;
	if (!strcmp(o.mode, "regions")) o.regions = 1;

	memset(&c, 0, sizeof(c));
	c.width = o.width; c.height = o.height; c.format = XB_XRGB8888;
	c.stride = (size_t)o.width * 4;
	c.size = c.stride * (size_t)o.height;
	apply_theme(&o, &c);
	xb_canvas_set_status(o.status[0] ? o.status : NULL);
	if (o.regions) { print_regions(&o); return 0; }

	c.pixels = calloc(1, c.size);
	if (!c.pixels || !xb_canvas_valid(&c)) {
		fprintf(stderr, "invalid canvas %dx%d\n", o.width, o.height);
		free(c.pixels);
		return 1;
	}
	render(&c, &o);
	f = !strcmp(o.out, "-") ? stdout : fopen(o.out, "wb");
	if (!f) { perror(o.out); free(c.pixels); return 1; }
	if (strlen(o.out) > 4 && !strcmp(o.out + strlen(o.out) - 4, ".ppm"))
		rc = write_ppm(f, &c) ? 0 : 1;
	else
		rc = write_bmp(f, &c) ? 0 : 1;
	if (f != stdout && fclose(f)) rc = 1;
	free(c.pixels);
	return rc;
}
