/* SPDX-License-Identifier: GPL-2.0-or-later */
#include "xboot_menu_canvas.h"

#define BG 0x09090dU
#define TEXT 0xf4f0edU
#define MUTED 0x918c8eU
#define RED 0xf52c3eU
#define ORANGE 0xff843eU

#include "xboot_menu_font.h"

static int bytes(const struct xb_canvas *c)
{
	return c->format == XB_RGB565 ? 2 : 4;
}

int xb_canvas_valid(const struct xb_canvas *c)
{
	if (!c || !c->pixels || c->width < 320 || c->height < 480 ||
	    c->width > 8192 || c->height > 8192 || c->format < XB_RGB565 ||
	    c->format > XB_RGB101010)
		return 0;
	if (c->stride < (size_t)c->width * bytes(c) ||
	    c->stride > c->size / (size_t)c->height)
		return 0;
	return 1;
}

static unsigned int pixel(const struct xb_canvas *c, unsigned int rgb)
{
	unsigned int r = (rgb >> 16) & 255, g = (rgb >> 8) & 255, b = rgb & 255;

	switch (c->format) {
	case XB_RGB565: return ((r >> 3) << 11) | ((g >> 2) << 5) | (b >> 3);
	case XB_XBGR8888: return (b << 16) | (g << 8) | r;
	case XB_RGBA8888: return (r << 24) | (g << 16) | (b << 8) | 255;
	case XB_RGB101010: return (r << 22) | (g << 12) | (b << 2);
	default: return rgb;
	}
}

static void dot(struct xb_canvas *c, int x, int y, unsigned int rgb)
{
	unsigned char *p;
	unsigned int v;
	int i, n = bytes(c);

	if (x < 0 || y < 0 || x >= c->width || y >= c->height)
		return;
	p = c->pixels + (size_t)y * c->stride + (size_t)x * n;
	v = pixel(c, rgb);
	for (i = 0; i < n; i++)
		p[i] = (unsigned char)(v >> (i * 8));
}

static void rect(struct xb_canvas *c, int x, int y, int w, int h, unsigned int rgb)
{
	int i, j;

	if (x < 0) { w += x; x = 0; }
	if (y < 0) { h += y; y = 0; }
	if (w > c->width - x) w = c->width - x;
	if (h > c->height - y) h = c->height - y;
	for (j = 0; j < h; j++)
		for (i = 0; i < w; i++)
			dot(c, x + i, y + j, rgb);
}

static unsigned int mix(unsigned int a, unsigned int b, int n, int d)
{
	unsigned int out = 0;
	int shift;

	for (shift = 0; shift <= 16; shift += 8) {
		int x = (a >> shift) & 255, y = (b >> shift) & 255;
		out |= (unsigned int)(x + (y - x) * n / d) << shift;
	}
	return out;
}

static void round_rect(struct xb_canvas *c, int x, int y, int w, int h,
		       int r, unsigned int rgb)
{
	int row, cut;

	if (r > h / 2) r = h / 2;
	for (row = 0; row < h; row++) {
		int d = row < r ? r - row - 1 : row >= h - r ? row - (h - r) : 0;
		cut = 0;
		while (d * d + (r - cut) * (r - cut) > r * r) cut++;
		rect(c, x + cut, y + row, w - cut * 2, 1, rgb);
	}
}

static int length(const char *s)
{
	int n = 0;
	while (s && s[n] && n < 96) n++;
	return n;
}

static unsigned int read_rgb(const struct xb_canvas *c, int x, int y)
{
 const unsigned char *p = c->pixels + (size_t)y * c->stride + (size_t)x * bytes(c);
 unsigned int v = p[0] | ((unsigned int)p[1] << 8);
 if (bytes(c) == 4) v |= ((unsigned int)p[2] << 16) | ((unsigned int)p[3] << 24);
 switch (c->format) {
 case XB_RGB565: return (((v >> 11) & 31) * 255 / 31 << 16) |
                       (((v >> 5) & 63) * 255 / 63 << 8) | ((v & 31) * 255 / 31);
 case XB_XBGR8888: return ((v & 255) << 16) | (v & 0xff00) | ((v >> 16) & 255);
 case XB_RGBA8888: return v >> 8;
 case XB_RGB101010: return ((v >> 6) & 0xff0000) | ((v >> 4) & 0xff00) | ((v >> 2) & 255);
 default: return v & 0xffffff;
 }
}

static int font_width(const char *s, int scale, int tracking)
{
 const struct xb_glyph *glyphs = scale >= 5 ? xb_font_bold : xb_font_regular;
 int cap = scale >= 5 ? XB_FONT_CAP_BOLD : XB_FONT_CAP_REGULAR;
 int n = length(s), width = 0;
 for (int i = 0; i < n; i++) {
  unsigned char ch = (unsigned char)s[i];
  if (ch < 32 || ch > 126) ch = '?';
  width += (glyphs[ch - 32].advance * 7 * scale + cap * 32) / (cap * 64) + tracking;
 }
 return width - (n ? tracking : 0);
}

static void text(struct xb_canvas *c, int x, int y, const char *s, int scale,
                 unsigned int rgb, int tracking)
{
 const struct xb_glyph *glyphs = scale >= 5 ? xb_font_bold : xb_font_regular;
 const unsigned char *atlas = scale >= 5 ? xb_alpha_bold : xb_alpha_regular;
 int cap = scale >= 5 ? XB_FONT_CAP_BOLD : XB_FONT_CAP_REGULAR, height = 7 * scale;
 for (int i = 0; s && s[i] && i < 96; i++) {
  unsigned char ch = (unsigned char)s[i];
  const struct xb_glyph *g;
  int w, h, gx, gy;
  if (ch < 32 || ch > 126) ch = '?';
  g = &glyphs[ch - 32];
  w = (g->width * height + cap - 1) / cap;
  h = (g->height * height + cap - 1) / cap;
  gx = x + g->x * height / cap; gy = y + g->y * height / cap;
  for (int row = 0; row < h; row++) for (int col = 0; col < w; col++) {
   int sx = col * cap * 256 / height, sy = row * cap * 256 / height;
   int ix = sx >> 8, iy = sy >> 8, ax = sx & 255, ay = sy & 255;
   int ix1, iy1, alpha, xx = gx + col, yy = gy + row;
   const unsigned char *a = atlas + g->offset;
   if (xx < 0 || yy < 0 || xx >= c->width || yy >= c->height) continue;
   if (ix >= g->width) ix = g->width - 1;
   if (iy >= g->height) iy = g->height - 1;
   ix1 = ix + 1 < g->width ? ix + 1 : ix;
   iy1 = iy + 1 < g->height ? iy + 1 : iy;
   alpha = ((a[iy * g->width + ix] * (256 - ax) + a[iy * g->width + ix1] * ax) * (256 - ay) +
            (a[iy1 * g->width + ix] * (256 - ax) + a[iy1 * g->width + ix1] * ax) * ay) >> 16;
   if (alpha) dot(c, xx, yy, mix(read_rgb(c, xx, yy), rgb, alpha, 255));
  }
  x += (g->advance * height + cap * 32) / (cap * 64) + tracking;
 }
}

static void center(struct xb_canvas *c, int y, const char *s, int scale,
                   unsigned int rgb, int tracking)
{
 text(c, (c->width - font_width(s, scale, tracking)) / 2, y, s, scale, rgb, tracking);
}

/* Four subpixel samples, round caps, one shared stroke weight. Integer-only
 * geometry works on firmware, host renderers and future display adapters. */
static void icon_line(struct xb_canvas *c, int x1, int y1, int x2, int y2,
		      int weight, unsigned int rgb)
{
	int left = (x1 < x2 ? x1 : x2) - weight, top = (y1 < y2 ? y1 : y2) - weight;
	int right = (x1 > x2 ? x1 : x2) + weight, bottom = (y1 > y2 ? y1 : y2) + weight;
	long long vx = (x2 - x1) * 4, vy = (y2 - y1) * 4, len = vx * vx + vy * vy;
	long long radius2 = (long long)weight * weight * 4;
	if (left < 0) left = 0;
	if (top < 0) top = 0;
	if (right >= c->width) right = c->width - 1;
	if (bottom >= c->height) bottom = c->height - 1;
	for (int y = top; y <= bottom; y++) for (int x = left; x <= right; x++) {
		int hits = 0;
		for (int sy = 1; sy <= 3; sy += 2) for (int sx = 1; sx <= 3; sx += 2) {
			long long dx = x * 4 + sx - x1 * 4, dy = y * 4 + sy - y1 * 4;
			long long t = dx * vx + dy * vy, cross = dx * vy - dy * vx;
			if (t <= 0 || !len) hits += dx * dx + dy * dy <= radius2;
			else if (t >= len) {
				dx -= vx; dy -= vy; hits += dx * dx + dy * dy <= radius2;
			} else hits += cross * cross <= radius2 * len;
		}
		if (hits) dot(c, x, y, mix(read_rgb(c, x, y), rgb, hits, 4));
	}
}

void xb_canvas_icon(struct xb_canvas *c, enum xb_menu_role role,
		    int cx, int cy, int size, unsigned int rgb)
{
	/* Segment coordinates occupy a shared 24-unit optical box. */
	static const signed char xeinos[][4] = {
		{12,7,16,8},{16,8,17,12},{17,12,16,16},{16,16,12,17},
		{12,17,8,16},{8,16,7,12},{7,12,8,8},{8,8,12,7},
		{3,3,7,7},{21,3,17,7},{3,21,7,17},{21,21,17,17} };
	static const signed char arch[][4] = {
		{3,21,12,3},{12,3,21,21},{3,21,8,21},{16,21,21,21},
		{8,21,8,17},{8,17,12,14},{12,14,16,17},{16,17,16,21} };
	static const signed char verify[][4] = {
		{12,3,21,7},{21,7,19,16},{19,16,12,21},{12,21,5,16},
		{5,16,3,7},{3,7,12,3},{7,12,11,16},{11,16,17,9} };
	static const signed char systems[][4] = {
		{4,5,4,5},{9,5,20,5},{4,12,4,12},{9,12,20,12},{4,19,4,19},{9,19,20,19} };
	static const signed char console[][4] = {
		{3,4,21,4},{21,4,21,20},{21,20,3,20},{3,20,3,4},
		{7,9,11,12},{11,12,7,15},{14,16,18,16} };
	static const signed char exit[][4] = {
		{13,4,4,4},{4,4,4,20},{4,20,13,20},{10,12,22,12},{18,8,22,12},{22,12,18,16} };
	const signed char (*segments)[4];
	int n, weight, x, y;
	if (!xb_canvas_valid(c) || size < 6 || size > 1024) return;
	if (cx < -size || cy < -size || cx > c->width + size || cy > c->height + size) return;
	x = cx - size / 2; y = cy - size / 2;
	weight = size / 12; if (weight < 1) weight = 1;
	switch (role) {
	case XB_ROLE_XEINOS: segments = xeinos; n = sizeof(xeinos) / 4; break;
	case XB_ROLE_ARCH: segments = arch; n = sizeof(arch) / 4; break;
	case XB_ROLE_VERIFY: segments = verify; n = sizeof(verify) / 4; break;
	case XB_ROLE_SYSTEMS: segments = systems; n = sizeof(systems) / 4; break;
	case XB_ROLE_EXIT: segments = exit; n = sizeof(exit) / 4; break;
	default: segments = console; n = sizeof(console) / 4; break;
	}
	for (int i = 0; i < n; i++)
		icon_line(c, x + segments[i][0] * size / 24, y + segments[i][1] * size / 24,
			  x + segments[i][2] * size / 24, y + segments[i][3] * size / 24, weight, rgb);
}

enum xb_menu_role xb_menu_entry_role(int index, int count)
{
	if (index < 0 || index >= count) return XB_ROLE_GENERIC;
	if (index == count - 1) return XB_ROLE_EXIT;
	if (index <= 4) return (enum xb_menu_role)index;
	return XB_ROLE_GENERIC;
}

/* Flat XeinOS symbol: four split rays and a red/orange circular core. */
static int in_ray(int x, int y, int r)
{
	const int vx[4] = {-100, -32, -56, -47};
	const int vy[4] = {-100, -45, -55, -24};
	int i, j, inside = 0;
	for (i = 0, j = 3; i < 4; j = i++) {
		int xi = vx[i] * r / 100, yi = vy[i] * r / 100;
		int xj = vx[j] * r / 100, yj = vy[j] * r / 100;
		if ((yi > y) != (yj > y) && x < (xj - xi) * (y - yi) / (yj - yi) + xi)
			inside = !inside;
	}
	return inside;
}

static void logo(struct xb_canvas *c, int cx, int cy, int r)
{
	int x, y;
	for (y = -r; y <= r; y++)
		for (x = -r; x <= r; x++) {
			int ax = x < 0 ? -x : x, ay = y < 0 ? -y : y;
			int rr = r * 44 / 100, thick = r * 7 / 100;
			int radius = x * x + y * y;
			int ring = radius <= rr * rr && radius >= (rr - thick) * (rr - thick);
			int ray = in_ray(-ax, -ay, r);
			if (ring || ray)
				dot(c, cx + x, cy + y, mix(RED, ORANGE, x + r, 2 * r));
		}
}

struct xb_menu_layout xb_menu_layout(const struct xb_canvas *c, int count)
{
	struct xb_menu_layout l;
	int hunit = c->height / (120 + (count > 2 ? count - 2 : 0) * 13);
	l.unit = c->width / 80;
	if (l.unit > hunit) l.unit = hunit;
	if (l.unit < 2) l.unit = 2;
	l.left = (c->width - 64 * l.unit) / 2;
	l.width = 64 * l.unit;
	l.top = (c->height - (75 + (count > 2 ? count - 2 : 0) * 13) * l.unit) / 2;
	if (l.top < 42 * l.unit) l.top = 42 * l.unit;
	l.main_h = 23 * l.unit;
	l.gap = 3 * l.unit;
	l.tool_h = 10 * l.unit;
	return l;
}

struct xb_region xb_canvas_entry_region(const struct xb_canvas *c, int index, int count)
{
	struct xb_menu_layout l = xb_menu_layout(c, count);
	/* Include long labels at small resolutions; their alpha pixels may extend
	 * beyond the rounded card. The surrounding band is otherwise plain BG. */
	struct xb_region r = { 0, l.top + 7 * l.unit, c->width,
		index < 2 ? l.main_h : l.tool_h };
	if (index < 0 || index >= count) return (struct xb_region) {0};
	if (count > 4 && index == count - 1)
		return (struct xb_region) {0, c->height - 22 * l.unit, c->width, 5 * l.unit};
	if (index == 1) r.y += l.main_h + l.gap;
	if (index >= 2) r.y += 2 * (l.main_h + l.gap) + (index - 2) * (l.tool_h + l.gap);
	return r;
}

struct xb_region xb_canvas_countdown_region(const struct xb_canvas *c)
{
	int u = xb_menu_layout(c, 6).unit;
	return (struct xb_region) {0, c->height - 30 * u, c->width, 5 * u};
}

void xb_canvas_frame(struct xb_canvas *c, int active, int count)
{
	struct xb_menu_layout l;
	int u, i;
	(void)active;
	if (!xb_canvas_valid(c)) return;
	l = xb_menu_layout(c, count); u = l.unit;
	rect(c, 0, 0, c->width, c->height, BG);
	/* A restrained warm top light, avoiding a full-screen gradient. */
	for (i = 0; i < 12 * u; i++)
		rect(c, 0, i, c->width, 1, mix(0x271016U, BG, i, 12 * u));
	logo(c, c->width / 2, l.top - 28 * u, 10 * u);
	center(c, l.top - 13 * u, "XEINOS", u / 2 + 1, TEXT, u);
	center(c, l.top - 6 * u, "OCTOBER ZWEI", u / 5 + 1, ORANGE, u / 2);
	text(c, l.left + 2 * u, l.top, "CHOOSE YOUR SYSTEM", u / 5 + 1, MUTED, u / 3 + 1);
	text(c, l.left + l.width - 15 * u, l.top, "X-BOOT", u / 5 + 1, MUTED, u / 3 + 1);
	center(c, c->height - 10 * u, "UP / DOWN - MOVE     ENTER OR POWER - SELECT", u / 6 + 1, MUTED, 0);
	center(c, c->height - 5 * u, "USB 1 ANDROID / 2 LINUX / C CONSOLE", u / 6 + 1, MUTED, u / 4);
}

void xb_canvas_entry(struct xb_canvas *c, int index, const char *title,
		     int active, int count)
{
	xb_canvas_entry_role(c, index, title, active, count, xb_menu_entry_role(index, count));
}

void xb_canvas_entry_role(struct xb_canvas *c, int index, const char *title,
			 int active, int count, enum xb_menu_role role)
{
	struct xb_menu_layout l;
	int u, x, y, h, selected, ts;
	const char *name, *sub;
	struct xb_region r;
	if (!xb_canvas_valid(c) || index < 0 || index >= count) return;
	l = xb_menu_layout(c, count); u = l.unit; x = l.left;
	/* Clear only this entry before alpha blending: no old highlight or glyphs. */
	r = xb_canvas_entry_region(c, index, count);
	rect(c, r.x, r.y, r.width, r.height, BG);
	if (count > 4 && index == count - 1) {
		int tw = font_width("0 OR ESC - RETURN TO CONSOLE", u / 5 + 1, u / 3);
		int tx = (c->width - tw - 5 * u) / 2;
		xb_canvas_icon(c, role, tx + 2 * u, c->height - 21 * u + 7 * (u / 5 + 1) / 2,
			       3 * u, index == active ? ORANGE : MUTED);
		text(c, tx + 5 * u, c->height - 21 * u, "0 OR ESC - RETURN TO CONSOLE",
		     u / 5 + 1, index == active ? ORANGE : MUTED, u / 3);
		return;
	}
	y = r.y; h = r.height;
	selected = index == active;
	round_rect(c, x, y, l.width, h, 2 * u, selected ? 0x8e2934U : 0x30272bU);
	round_rect(c, x + 1, y + 1, l.width - 2, h - 2, 2 * u,
		   selected ? 0x2d161cU : 0x17151aU);
	if (selected) {
		int j;
		for (j = 0; j < h - 4 * u; j++)
			rect(c, x + 2 * u, y + 2 * u + j, u / 3 + 1, 1,
			     mix(RED, ORANGE, j, h - 4 * u));
	}
	round_rect(c, x + 5 * u, y + h / 2 - 3 * u, 6 * u, 6 * u, u,
		   selected ? 0xf43b42U : 0x302a30U);
	xb_canvas_icon(c, role, x + 8 * u, y + h / 2, 4 * u, selected ? TEXT : 0xb9afb2U);
	name = title && title[0] && title[1] == '.' ? title + 3 : title;
	sub = NULL;
	if (role == XB_ROLE_XEINOS) { name = "ANDROID"; sub = "XEINOS - OCTOBER ZWEI"; }
	if (role == XB_ROLE_ARCH) { name = "LINUX"; sub = "ARCH LINUX ARM"; }
	if (role == XB_ROLE_VERIFY) name = "VERIFY BOOT BUNDLE";
	if (role == XB_ROLE_SYSTEMS) name = "AVAILABLE SYSTEMS";
	if (role == XB_ROLE_CONSOLE) name = "RESCUE CONSOLE";
	if (role == XB_ROLE_EXIT) name = "RETURN TO CONSOLE";
	ts = index < 2 ? u / 2 : u / 4 + 1;
	if (ts < 1) ts = 1;
	text(c, x + 15 * u, y + h / 2 - (sub ? 5 * u : 7 * ts / 2), name, ts,
	     selected ? TEXT : 0xc8c1c2U, ts);
	if (sub)
		text(c, x + 15 * u, y + h / 2 + 3 * u, sub, u / 5 + 1, MUTED, u / 3);
	/* Crisp forward affordance. */
	{
		int j;
		for (j = 0; j < 2 * u; j++) {
			rect(c, x + l.width - 7 * u + j / 2, y + h / 2 - 2 * u + j, u / 4 + 1, 1, selected ? ORANGE : MUTED);
			rect(c, x + l.width - 7 * u + j / 2, y + h / 2 + 2 * u - j, u / 4 + 1, 1, selected ? ORANGE : MUTED);
		}
	}
}

void xb_canvas_transition(struct xb_canvas *c, const char *title)
{
	struct xb_menu_layout l;
	const char *name = "OPENING CONSOLE";
	int u;
	if (!xb_canvas_valid(c)) return;
	l = xb_menu_layout(c, 6); u = l.unit;
	if (title && (title[0] == '1')) name = "BOOTING ANDROID";
	else if (title && title[0] == '2') name = "BOOTING LINUX";
	else if (title && title[0] == '3') name = "VERIFYING BUNDLE";
	else if (title && title[0] == '4') name = "READING SYSTEMS";
	rect(c, 0, 0, c->width, c->height, BG);
	logo(c, c->width / 2, c->height / 2 - 15 * u, 10 * u);
	center(c, c->height / 2 + 4 * u, name, u / 3 + 1, TEXT, u / 2);
	center(c, c->height / 2 + 12 * u, "XEINOS - OCTOBER ZWEI", u / 6 + 1, MUTED, u / 3);
	for (int i = 0; i < 30 * u; i++)
		rect(c, c->width / 2 - 15 * u + i, c->height / 2 + 20 * u, 1, u / 4 + 1,
		     mix(RED, ORANGE, i, 30 * u));
}

void xb_canvas_countdown(struct xb_canvas *c, int seconds)
{
	struct xb_menu_layout l;
	char caption[] = "ANDROID STARTS IN 00 S - ANY KEY TO PAUSE";
	int u;
	if (!xb_canvas_valid(c)) return;
	l = xb_menu_layout(c, 6); u = l.unit;
	rect(c, 0, c->height - 30 * u, c->width, 5 * u, BG);
	if (seconds < 0) {
		center(c, c->height - 29 * u, "AUTOBOOT PAUSED - CHOOSE WHEN READY", u / 5 + 1, MUTED, u / 5);
		return;
	}
	if (seconds > 99) seconds = 99;
	caption[18] = '0' + seconds / 10;
	caption[19] = '0' + seconds % 10;
	center(c, c->height - 29 * u, caption, u / 5 + 1, ORANGE, u / 5);
}

void xb_canvas_result(struct xb_canvas *c, const char *title,
		      const char *line1, const char *line2, int success)
{
	struct xb_menu_layout l;
	int u, y;
	if (!xb_canvas_valid(c)) return;
	l = xb_menu_layout(c, 6); u = l.unit; y = c->height / 2;
	rect(c, 0, 0, c->width, c->height, BG);
	logo(c, c->width / 2, y - 31 * u, 10 * u);
	center(c, y - 13 * u, title ? title : "BOOT INFORMATION", u / 3 + 1, TEXT, u / 3);
	round_rect(c, l.left, y - 3 * u, l.width, 26 * u, 2 * u, 0x30272bU);
	round_rect(c, l.left + 1, y - 3 * u + 1, l.width - 2, 26 * u - 2, 2 * u, 0x17151aU);
	center(c, y + u, success ? "READY" : "ATTENTION NEEDED", u / 4 + 1,
	       success ? ORANGE : RED, u / 3);
	center(c, y + 10 * u, line1 ? line1 : "", u / 5 + 1, TEXT, 0);
	center(c, y + 16 * u, line2 ? line2 : "", u / 5 + 1, MUTED, 0);
	center(c, c->height - 12 * u, "POWER / ENTER / ESC - BACK TO MENU", u / 6 + 1, ORANGE, 0);
	center(c, c->height - 6 * u, "XEINOS - OCTOBER ZWEI", u / 6 + 1, MUTED, u / 4);
}
