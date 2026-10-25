/* SPDX-License-Identifier: GPL-2.0-or-later */
#include "xboot_menu_canvas.h"

#define BG 0x09090dU
#define TEXT 0xf4f0edU
#define MUTED 0x918c8eU
#define RED 0xf52c3eU
#define ORANGE 0xff843eU
/* Subtitle size is a fixed one-half of the title size, rounded up. */
#define XB_SUB_SCALE(ts) (((ts) + 1) / 2)
/* One uniform card height for every entry (in layout units); the exit row
 * keeps its own short height. */
#define XB_ENTRY_H 14
/* Token overrides: a zero colour or non-positive metric keeps the firmware
 * default, so a NULL theme is bit-for-bit identical. */
#define COL(field, def) ((c)->theme && (c)->theme->field ? \
	(c)->theme->field : (unsigned int)(def))
#define MET(field, def) ((c)->theme && (c)->theme->field > 0 ? \
	(c)->theme->field : (int)(def))

/* Runtime status line (e.g. A/B slot) supplied by the platform adapter. */
static const char *xb_status_text;
void xb_canvas_set_status(const char *text) { xb_status_text = text; }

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

static const struct xb_glyph *font_glyphs(int scale, int bold,
					  const unsigned char **atlas, int *cap)
{
 int heavy = bold < 0 ? scale >= 5 : bold;
 if (heavy) {
  if (atlas) *atlas = xb_alpha_bold;
  *cap = XB_FONT_CAP_BOLD;
  return xb_font_bold;
 }
 if (atlas) *atlas = xb_alpha_regular;
 *cap = XB_FONT_CAP_REGULAR;
 return xb_font_regular;
}

static int font_width(const char *s, int scale, int tracking, int bold)
{
 const struct xb_glyph *glyphs;
 int cap, n = length(s), width = 0;
 glyphs = font_glyphs(scale, bold, NULL, &cap);
 for (int i = 0; i < n; i++) {
  unsigned char ch = (unsigned char)s[i];
  if (ch < 32 || ch > 126) ch = '?';
  width += (glyphs[ch - 32].advance * 7 * scale + cap * 32) / (cap * 64) + tracking;
 }
 return width - (n ? tracking : 0);
}

static void text(struct xb_canvas *c, int x, int y, const char *s, int scale,
                 unsigned int rgb, int tracking, int bold)
{
 const struct xb_glyph *glyphs;
 const unsigned char *atlas;
 int cap, height = 7 * scale;
 glyphs = font_glyphs(scale, bold, &atlas, &cap);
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

static void style_resolve(const struct xb_canvas *c, enum xb_text_id id,
			  int *scale, unsigned int *rgb, int *tracking, int *bold)
{
 const struct xb_text_style *t = c->theme ? &c->theme->text[id] : NULL;
 *bold = -1;
 if (!t) return;
 if (t->scale_pct > 0) {
  int s = *scale * t->scale_pct / 100;
  *scale = s < 1 ? 1 : s;
 }
 if (t->tracking != XB_TRACKING_DEFAULT) *tracking = t->tracking;
 if (t->rgb) *rgb = t->rgb;
 if (t->bold >= 0) *bold = t->bold;
}

static void themed_center(struct xb_canvas *c, enum xb_text_id id, int y,
			  const char *s, int scale, unsigned int rgb, int tracking)
{
 int bold;
 style_resolve(c, id, &scale, &rgb, &tracking, &bold);
 text(c, (c->width - font_width(s, scale, tracking, bold)) / 2, y, s, scale,
      rgb, tracking, bold);
}

/* Editable text: a NULL theme entry keeps the firmware default string. */
static const char *xstr(const struct xb_canvas *c, enum xb_str_id id, const char *def)
{
	return (c->theme && c->theme->str[id]) ? c->theme->str[id] : def;
}

/* Substitute the two zero-padded seconds digits into a "{s}" placeholder. */
static void format_seconds(char *dst, int n, const char *fmt, int seconds)
{
	int i = 0, j = 0;

	if (seconds < 0) seconds = 0;
	if (seconds > 99) seconds = 99;
	while (fmt && fmt[i] && j < n - 1) {
		if (fmt[i] == '{' && fmt[i + 1] == 's' && fmt[i + 2] == '}' && j < n - 3) {
			dst[j++] = (char)('0' + seconds / 10);
			dst[j++] = (char)('0' + seconds % 10);
			i += 3;
		} else {
			dst[j++] = fmt[i++];
		}
	}
	dst[j] = 0;
}

static void copy_str(char *dst, int n, const char *src)
{
	int i = 0;

	if (n <= 0) return;
	while (src && src[i] && i + 1 < n) { dst[i] = src[i]; i++; }
	dst[i] = 0;
}

/* Keep a rendered label inside the standard text column. Because the glyphs
 * are rendered from the font, the fit is done by lowering the scale first
 * (so the full text still shows), and only ellipsizing if scale 1 cannot fit. */
static void fit_label(char *out, int outn, const char *s, int *scale,
		      int tracking, int bold, int max_w)
{
	char tmp[104];
	int len, keep, i;

	if (!s) s = "";
	while (*scale > 1 && font_width(s, *scale, tracking, bold) > max_w)
		(*scale)--;
	if (font_width(s, *scale, tracking, bold) <= max_w) {
		copy_str(out, outn, s);
		return;
	}
	if (font_width("...", *scale, tracking, bold) > max_w) {
		copy_str(out, outn, s);
		return;
	}
	len = length(s);
	if (len > 96) len = 96;
	for (keep = len; keep > 0; keep--) {
		for (i = 0; i < keep; i++) tmp[i] = s[i];
		tmp[keep] = '.'; tmp[keep + 1] = '.'; tmp[keep + 2] = '.';
		tmp[keep + 3] = 0;
		if (font_width(tmp, *scale, tracking, bold) <= max_w) {
			copy_str(out, outn, tmp);
			return;
		}
	}
	copy_str(out, outn, s);
}

/* Ellipsize only: used once the scale is fixed, so the fixed title/subtitle
 * ratio is never broken to make room. */
static void clip_label(char *out, int outn, const char *s, int scale,
		       int tracking, int bold, int max_w)
{
	char tmp[104];
	int len, keep, i;

	if (!s) s = "";
	if (font_width(s, scale, tracking, bold) <= max_w) {
		copy_str(out, outn, s);
		return;
	}
	len = length(s);
	if (len > 96) len = 96;
	for (keep = len; keep > 0; keep--) {
		for (i = 0; i < keep; i++) tmp[i] = s[i];
		tmp[keep] = '.'; tmp[keep + 1] = '.'; tmp[keep + 2] = '.';
		tmp[keep + 3] = 0;
		if (font_width(tmp, scale, tracking, bold) <= max_w) {
			copy_str(out, outn, tmp);
			return;
		}
	}
	copy_str(out, outn, s);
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
	/* Fastboot: a lightning bolt in the same 24-unit box. */
	static const signed char fastboot[][4] = {
		{13,3,7,14},{7,14,12,13},{12,13,9,21},{9,21,17,11},
		{17,11,12,12},{12,12,13,3} };
	/* Reboot: an open ring with an arrowhead at the gap. */
	static const signed char reboot[][4] = {
		{16,9,18,13},{18,13,16,17},{16,17,12,19},{12,19,8,17},{8,17,6,13},{6,13,8,9},
		{16,9,12,5},{16,9,19,6} };
	/* Shutdown: the power symbol, the same open ring with a top bar. */
	static const signed char shutdown[][4] = {
		{16,9,18,13},{18,13,16,17},{16,17,12,19},{12,19,8,17},{8,17,6,13},{6,13,8,9},
		{12,4,12,12} };
	static const signed char recovery[][4] = {
		{4,7,20,7},{20,7,20,20},{20,20,4,20},{4,20,4,7},
		{8,7,8,4},{8,4,16,4},{16,4,16,7},{12,10,12,17},{8,14,16,14} };
	static const signed char settings[][4] = {
		{4,6,20,6},{4,12,20,12},{4,18,20,18},
		{8,3,8,9},{16,9,16,15},{10,15,10,21} };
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
	case XB_ROLE_FASTBOOT: segments = fastboot; n = sizeof(fastboot) / 4; break;
	case XB_ROLE_REBOOT: segments = reboot; n = sizeof(reboot) / 4; break;
	case XB_ROLE_SHUTDOWN: segments = shutdown; n = sizeof(shutdown) / 4; break;
	case XB_ROLE_RECOVERY: segments = recovery; n = sizeof(recovery) / 4; break;
	case XB_ROLE_SETTINGS: segments = settings; n = sizeof(settings) / 4; break;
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
	if (index == 5) return XB_ROLE_FASTBOOT;
	if (index == 6) return XB_ROLE_REBOOT;
	if (index == 7) return XB_ROLE_SHUTDOWN;
	if (index == 8) return XB_ROLE_RECOVERY;
	if (index == 9) return XB_ROLE_SETTINGS;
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
	unsigned int a = COL(logo_a, RED), b = COL(logo_b, ORANGE);
	int x, y;
	if (c->theme && c->theme->logo_scale > 0)
		r = r * c->theme->logo_scale / 100;
	for (y = -r; y <= r; y++)
		for (x = -r; x <= r; x++) {
			int ax = x < 0 ? -x : x, ay = y < 0 ? -y : y;
			int rr = r * 44 / 100, thick = r * 7 / 100;
			int radius = x * x + y * y;
			int ring = radius <= rr * rr && radius >= (rr - thick) * (rr - thick);
			int ray = in_ray(-ax, -ay, r);
			if (ring || ray)
				dot(c, cx + x, cy + y, mix(a, b, x + r, 2 * r));
		}
}

/* A theme flag of -1 hides the element; 0 keeps the firmware default. */
#define SHOWN(field) (!c->theme || c->theme->field != -1)

/* Fonts and visibility never move the cards; only explicit metric overrides do. */
static int layout_overridden(const struct xb_canvas *c)
{
	int i;
	if (!c->theme) return 0;
	if (c->theme->gap > 0) return 1;
	for (i = 0; i < XB_MAX_ENTRIES; i++)
		if (c->theme->heights[i] > 0) return 1;
	return 0;
}

struct xb_menu_layout xb_menu_layout(const struct xb_canvas *c, int count)
{
	struct xb_menu_layout l;
	int rows = count > 4 ? count - 1 : count;
	int hunit = c->height / (49 + rows * XB_ENTRY_H + (rows - 1) * 3 + 34);
	int i, stack, content = 0;

	l.unit = c->width / 80;
	if (l.unit > hunit) l.unit = hunit;
	if (l.unit < 2) l.unit = 2;
	l.left = (c->width - 64 * l.unit) / 2;
	l.width = 64 * l.unit;
	l.main_h = XB_ENTRY_H * l.unit;
	l.gap = 3 * l.unit;
	l.tool_h = XB_ENTRY_H * l.unit;
	for (i = 0; i < XB_MAX_ENTRIES; i++)
		l.heights[i] = XB_ENTRY_H * l.unit;
	if (count > 4) l.heights[count - 1] = 5 * l.unit;
	if (c->theme) {
		if (c->theme->gap > 0) l.gap = c->theme->gap * l.unit;
		for (i = 0; i < XB_MAX_ENTRIES; i++)
			if (c->theme->heights[i] > 0)
				l.heights[i] = c->theme->heights[i] * l.unit;
	}
	if (layout_overridden(c)) {
		/* Center the stacked cards when the design tool overrides metrics. */
		stack = count > 4 ? count - 1 : count;
		for (i = 0; i < stack; i++) {
			content += l.heights[i];
			if (i < stack - 1) content += l.gap;
		}
		l.top = (c->height - content) / 2 - 7 * l.unit;
		if (l.top < 30 * l.unit) l.top = 30 * l.unit;
	} else {
		l.top = (c->height - (75 + (count > 2 ? count - 2 : 0) * 13) * l.unit) / 2;
		if (l.top < 42 * l.unit) l.top = 42 * l.unit;
	}
	return l;
}

struct xb_region xb_canvas_entry_region(const struct xb_canvas *c, int index, int count)
{
	struct xb_menu_layout l = xb_menu_layout(c, count);
	int i, y;

	if (index < 0 || index >= count) return (struct xb_region) {0};
	/* The exit row is bottom-anchored; other cards stack from the header. */
	if (count > 4 && index == count - 1)
		return (struct xb_region) {0, c->height - 17 * l.unit - l.heights[index],
			c->width, l.heights[index]};
	y = l.top + 7 * l.unit;
	for (i = 0; i < index; i++) y += l.heights[i] + l.gap;
	/* Long labels can spill past a card at small sizes, so the whole band
	 * repaints; the surrounding rows are plain background. */
	return (struct xb_region) {0, y, c->width, l.heights[index]};
}

struct xb_region xb_canvas_countdown_region(const struct xb_canvas *c)
{
	int u = xb_menu_layout(c, c->menu_count >= 2 ? c->menu_count : 6).unit;
	return (struct xb_region) {0, c->height - 30 * u, c->width, 5 * u};
}

void xb_canvas_frame(struct xb_canvas *c, int active, int count)
{
	struct xb_menu_layout l;
	int u, i;
	(void)active;
	if (!xb_canvas_valid(c)) return;
	c->menu_count = count;
	l = xb_menu_layout(c, count); u = l.unit;
	rect(c, 0, 0, c->width, c->height, COL(bg, BG));
	/* A restrained warm top light, avoiding a full-screen gradient. */
	if (SHOWN(show_glow)) {
		int gh = MET(glow_h, 12) * u;
		unsigned int gc = COL(glow, 0x271016U);
		for (i = 0; i < gh; i++)
			rect(c, 0, i, c->width, 1, mix(gc, COL(bg, BG), i, gh));
	}
	if (SHOWN(show_logo)) {
		int dx = c->theme ? c->theme->logo_dx : 0;
		int dy = c->theme ? c->theme->logo_dy : 0;
		logo(c, c->width / 2 + dx * u, l.top - 28 * u + dy * u, 10 * u);
	}
	if (SHOWN(show_brand)) {
		themed_center(c, XB_TX_BRAND_TITLE, l.top - 13 * u,
			      xstr(c, XB_STR_BRAND_TITLE, "X-BOOT"), u / 2 + 1, TEXT, u);
		themed_center(c, XB_TX_BRAND_SUB, l.top - 6 * u,
			      xstr(c, XB_STR_BRAND_SUB, "OCTOBER ZWEI"), u / 5 + 1, ORANGE, u / 2);
	}
	if (SHOWN(show_header)) {
		/* One centred header line: the right segment is appended when set. */
		const char *hl = xstr(c, XB_STR_HEADER_LEFT, "CHOOSE YOUR SYSTEM");
		const char *hr = xstr(c, XB_STR_HEADER_RIGHT, "X-BOOT V0.1");
		char hdr[200];
		int n = 0, k;

		for (k = 0; hl && hl[k] && n < (int)sizeof(hdr) - 1; k++) hdr[n++] = hl[k];
		if (hr && hr[0]) {
			const char *sep = "    ";
			for (k = 0; sep[k] && n < (int)sizeof(hdr) - 1; k++) hdr[n++] = sep[k];
			for (k = 0; hr[k] && n < (int)sizeof(hdr) - 1; k++) hdr[n++] = hr[k];
		}
		hdr[n] = 0;
		themed_center(c, XB_TX_HEADER, l.top, hdr, u / 5 + 1, MUTED, u / 3 + 1);
	}
	if (xb_status_text && xb_status_text[0])
		themed_center(c, XB_TX_HEADER, l.top + 4 * u, xb_status_text,
			      u / 6 + 1, ORANGE, u / 4);
	/* Bottom key/USB hints were removed by request; only the exit row and the
	 * auto-boot countdown share the footer. */
}

void xb_canvas_entry(struct xb_canvas *c, int index, const char *title,
		     int active, int count)
{
	xb_canvas_entry_role(c, index, title, active, count, xb_menu_entry_role(index, count));
}

static void default_label(enum xb_menu_role role, const char **name, const char **sub)
{
	*sub = NULL;
	if (role == XB_ROLE_XEINOS) { *name = "ANDROID"; *sub = "XEINOS - OCTOBER ZWEI"; }
	if (role == XB_ROLE_ARCH) { *name = "LINUX"; *sub = "ARCH LINUX ARM"; }
	if (role == XB_ROLE_VERIFY) *name = "VERIFY BOOT BUNDLE";
	if (role == XB_ROLE_SYSTEMS) *name = "AVAILABLE SYSTEMS";
	if (role == XB_ROLE_CONSOLE) *name = "RESCUE CONSOLE";
	if (role == XB_ROLE_EXIT) *name = "RETURN TO CONSOLE";
	if (role == XB_ROLE_FASTBOOT) *name = "FASTBOOT";
	if (role == XB_ROLE_REBOOT) *name = "REBOOT";
	if (role == XB_ROLE_SHUTDOWN) *name = "SHUTDOWN";
	if (role == XB_ROLE_RECOVERY) *name = "RECOVERY";
	if (role == XB_ROLE_SETTINGS) { *name = "SETTINGS"; *sub = "DEFAULT / QUIET / TIMEOUT"; }
}

void xb_canvas_entry_role(struct xb_canvas *c, int index, const char *title,
			 int active, int count, enum xb_menu_role role)
{
	const char *name = title && title[0] && title[1] == '.' ? title + 3 : title;
	const char *sub = NULL;
	default_label(role, &name, &sub);
	xb_canvas_entry_custom(c, index, name, sub, active, count, role);
}

void xb_canvas_entry_custom(struct xb_canvas *c, int index, const char *name,
			    const char *sub, int active, int count,
			    enum xb_menu_role role)
{
	struct xb_menu_layout l;
	int u, x, y, h, selected, ts, ss, two, maxw, maxs, puck, ny, sy;
	int ntrack, nbold, strack, sbold;
	unsigned int ncolor, scolor;
	char nb[104], sb[104], lb[104];
	struct xb_region r;
	if (!xb_canvas_valid(c) || index < 0 || index >= count) return;
	/* Empty label falls back to the semantic default for the role. */
	if ((!name || !name[0]) && !(count > 4 && index == count - 1))
		default_label(role, &name, &sub);
	l = xb_menu_layout(c, count); u = l.unit; x = l.left;
	/* Clear only this entry before alpha blending: no old highlight or glyphs. */
	r = xb_canvas_entry_region(c, index, count);
	rect(c, r.x, r.y, r.width, r.height, BG);
	y = r.y; h = r.height;
	selected = index == active;

	if (count > 4 && index == count - 1) {
		/* Standard footer row: the same height-derived scale as a card. */
		const char *label = name && name[0] ? name : "0 OR ESC - RETURN TO CONSOLE";
		unsigned int ink = selected ? ORANGE : MUTED;
		int scale = u / 5 + 1, track = u / 3, bold = -1, tw, tx, vmax;

		style_resolve(c, XB_TX_EXIT, &scale, &ink, &track, &bold);
		vmax = (h - 2) / 7;
		if (vmax < 1) vmax = 1;
		if (scale > vmax) scale = vmax;
		if (scale < 1) scale = 1;
		maxw = c->width - 6 * u;
		if (maxw < u) maxw = u;
		fit_label(lb, sizeof(lb), label, &scale, track, bold, maxw);
		tw = font_width(lb, scale, track, bold);
		tx = (c->width - tw - 5 * u) / 2;
		xb_canvas_icon(c, role, tx + 2 * u, y + h / 2, 3 * u, ink);
		text(c, tx + 5 * u, y + (h - 7 * scale) / 2, lb, scale, ink, track, bold);
		return;
	}

	/* One metric rule for every card: the label scale follows the card height,
	 * never the index, and is truncated to the standard text column. Any height
	 * or label length therefore stays inside a consistent frame. */
	ts = (h + 30) / 46;
	if (ts < 2) ts = 2;
	two = SHOWN(show_subtitle) && sub && sub[0];
	maxw = l.width - 23 * u;	/* title column stops before the arrow */
	if (maxw < u) maxw = u;
	maxs = l.width - 22 * u;	/* subtitle also stays clear of the arrow */
	if (maxs < maxw) maxs = maxw;
	puck = 6 * u;
	if (puck > h - 2 * u) puck = h - 2 * u;
	if (c->theme && c->theme->icon_scale > 0)
		puck = puck * c->theme->icon_scale / 100;
	if (puck < 3) puck = 3;

	ntrack = ts; nbold = -1;
	ncolor = selected ? COL(name_sel, TEXT) : COL(name, 0xc8c1c2U);
	strack = u / 4; sbold = -1; scolor = MUTED;
	style_resolve(c, XB_TX_ENTRY_NAME, &ts, &ncolor, &ntrack, &nbold);
	{
		/* Take subtitle colour/weight/tracking, but never its size: the
		 * title:subtitle ratio stays fixed at 2:1 for every card. */
		int ignored = XB_SUB_SCALE(ts);
		style_resolve(c, XB_TX_ENTRY_SUB, &ignored, &scolor, &strack, &sbold);
	}
	if (ts < 1) ts = 1;
	{
		int vmax = (h - 2 * u) / 7;
		if (vmax < 1) vmax = 1;
		if (ts > vmax) ts = vmax;
	}
	/* Shrink the title until both fixed-ratio lines fit; the subtitle follows. */
	while (ts > 1 &&
	       (font_width(name ? name : "", ts, ntrack, nbold) > maxw ||
		(two && font_width(sub, XB_SUB_SCALE(ts), strack, sbold) > maxs)))
		ts--;
	ss = XB_SUB_SCALE(ts);
	two = two && (7 * ts + u + 7 * ss <= h - 2 * u);
	clip_label(nb, sizeof(nb), name ? name : "", ts, ntrack, nbold, maxw);
	if (two)
		clip_label(sb, sizeof(sb), sub, ss, strack, sbold, maxs);
	if (two) {
		int total = 7 * ts + u + 7 * ss;
		ny = y + (h - total) / 2;
		sy = ny + 7 * ts + u;
	} else {
		ny = y + (h - 7 * ts) / 2;
		sy = ny;
	}

	if (SHOWN(show_card)) {
		int rad = MET(card_radius, 2) * u;
		round_rect(c, x, y, l.width, h, rad,
			   selected ? COL(card_border_sel, 0x8e2934U) : COL(card_border, 0x30272bU));
		round_rect(c, x + 1, y + 1, l.width - 2, h - 2, rad,
			   selected ? COL(card_fill_sel, 0x2d161cU) : COL(card_fill, 0x17151aU));
		if (selected) {
			int j;
			for (j = 0; j < h - 4 * u; j++)
				rect(c, x + 2 * u, y + 2 * u + j, u / 3 + 1, 1,
				     mix(COL(accent_a, RED), COL(accent_b, ORANGE), j, h - 4 * u));
		}
	}
	if (SHOWN(show_icon)) {
		round_rect(c, x + 5 * u, y + h / 2 - puck / 2, puck, puck, u,
			   selected ? COL(puck_sel, 0xf43b42U) : COL(puck, 0x302a30U));
		xb_canvas_icon(c, role, x + 5 * u + puck / 2, y + h / 2, puck * 2 / 3,
			       selected ? COL(icon_sel, TEXT) : COL(icon, 0xb9afb2U));
	}
	if (SHOWN(show_label))
		text(c, x + 15 * u, ny, nb, ts, ncolor, ntrack, nbold);
	if (two)
		text(c, x + 15 * u, sy, sb, ss, scolor, strack, sbold);
	/* Crisp forward affordance. */
	if (SHOWN(show_arrow)) {
		int j;
		unsigned int ac = selected ? COL(arrow_sel, ORANGE) : COL(arrow, MUTED);
		for (j = 0; j < 2 * u; j++) {
			rect(c, x + l.width - 7 * u + j / 2, y + h / 2 - 2 * u + j, u / 4 + 1, 1, ac);
			rect(c, x + l.width - 7 * u + j / 2, y + h / 2 + 2 * u - j, u / 4 + 1, 1, ac);
		}
	}
}

void xb_canvas_transition(struct xb_canvas *c, const char *title)
{
	struct xb_menu_layout l;
	const char *name = "OPENING CONSOLE";
	int u;
	if (!xb_canvas_valid(c)) return;
	l = xb_menu_layout(c, c->menu_count >= 2 ? c->menu_count : 6); u = l.unit;
	if (title && (title[0] == '1')) name = "BOOTING ANDROID";
	else if (title && title[0] == '2') name = "BOOTING LINUX";
	else if (title && title[0] == '3') name = "VERIFYING BUNDLE";
	else if (title && title[0] == '4') name = "READING SYSTEMS";
	else if (title && title[0] == '6') name = "ENTERING FASTBOOT";
	else if (title && title[0] == '7') name = "REBOOTING";
	else if (title && title[0] == '8') name = "POWERING OFF";
	else if (title && title[0] == '9') name = "ENTERING RECOVERY";
	else if (title && (title[0] == 'A' || title[0] == 'a')) name = "OPENING SETTINGS";
	name = xstr(c, XB_STR_TRANS_TITLE, name);
	rect(c, 0, 0, c->width, c->height, COL(bg, BG));
	if (SHOWN(show_logo)) {
		int dx = c->theme ? c->theme->logo_dx : 0;
		int dy = c->theme ? c->theme->logo_dy : 0;
		logo(c, c->width / 2 + dx * u, c->height / 2 - 15 * u + dy * u, 10 * u);
	}
	themed_center(c, XB_TX_TRANS_TITLE, c->height / 2 + 4 * u, name, u / 3 + 1, TEXT, u / 2);
	themed_center(c, XB_TX_TRANS_SUB, c->height / 2 + 12 * u,
		      xstr(c, XB_STR_TRANS_SUB, "X-BOOT - OCTOBER ZWEI"), u / 6 + 1, MUTED, u / 3);
	for (int i = 0; i < 30 * u; i++)
		rect(c, c->width / 2 - 15 * u + i, c->height / 2 + 20 * u, 1, u / 4 + 1,
		     mix(COL(bar_a, RED), COL(bar_b, ORANGE), i, 30 * u));
}

void xb_canvas_countdown(struct xb_canvas *c, int seconds)
{
	struct xb_menu_layout l;
	char caption[128];
	int u;
	if (!xb_canvas_valid(c)) return;
	l = xb_menu_layout(c, c->menu_count >= 2 ? c->menu_count : 6); u = l.unit;
	rect(c, 0, c->height - 30 * u, c->width, 5 * u, COL(bg, BG));
	if (seconds < 0) {
		themed_center(c, XB_TX_COUNTDOWN, c->height - 29 * u,
			      xstr(c, XB_STR_COUNTDOWN_PAUSED, "AUTOBOOT PAUSED - CHOOSE WHEN READY"),
			      u / 5 + 1, MUTED, u / 5);
		return;
	}
	format_seconds(caption, sizeof(caption),
		       xstr(c, XB_STR_COUNTDOWN, c->default_linux ?
			     "LINUX STARTS IN {s} S - ANY KEY TO PAUSE" :
			     "ANDROID STARTS IN {s} S - ANY KEY TO PAUSE"),
		       seconds);
	themed_center(c, XB_TX_COUNTDOWN, c->height - 29 * u, caption, u / 5 + 1, ORANGE, u / 5);
}

void xb_canvas_result(struct xb_canvas *c, const char *title,
		      const char *line1, const char *line2, int success)
{
	struct xb_menu_layout l;
	int u, y;
	if (!xb_canvas_valid(c)) return;
	l = xb_menu_layout(c, c->menu_count >= 2 ? c->menu_count : 6); u = l.unit; y = c->height / 2;
	rect(c, 0, 0, c->width, c->height, COL(bg, BG));
	if (SHOWN(show_logo)) {
		int dx = c->theme ? c->theme->logo_dx : 0;
		int dy = c->theme ? c->theme->logo_dy : 0;
		logo(c, c->width / 2 + dx * u, y - 31 * u + dy * u, 10 * u);
	}
	themed_center(c, XB_TX_RESULT_TITLE, y - 13 * u,
		      title ? title : "BOOT INFORMATION", u / 3 + 1, TEXT, u / 3);
	if (SHOWN(show_card)) {
		int rad = MET(card_radius, 2) * u;
		round_rect(c, l.left, y - 3 * u, l.width, 26 * u, rad,
			   COL(result_card, 0x30272bU));
		round_rect(c, l.left + 1, y - 3 * u + 1, l.width - 2, 26 * u - 2, rad,
			   COL(result_card_fill, 0x17151aU));
	}
	themed_center(c, XB_TX_RESULT_STATUS, y + u,
		      success ? xstr(c, XB_STR_RESULT_STATUS_OK, "READY") :
				xstr(c, XB_STR_RESULT_STATUS_BAD, "ATTENTION NEEDED"),
		      u / 4 + 1, success ? COL(status_ok, ORANGE) : COL(status_bad, RED), u / 3);
	themed_center(c, XB_TX_RESULT_LINE, y + 10 * u, line1 ? line1 : "", u / 5 + 1, TEXT, 0);
	themed_center(c, XB_TX_RESULT_LINE, y + 16 * u, line2 ? line2 : "", u / 5 + 1, MUTED, 0);
	themed_center(c, XB_TX_RESULT_HINT, c->height - 12 * u,
		      xstr(c, XB_STR_RESULT_HINT1, "POWER / ENTER / ESC - BACK TO MENU"),
		      u / 6 + 1, ORANGE, 0);
	themed_center(c, XB_TX_RESULT_HINT, c->height - 6 * u,
		      xstr(c, XB_STR_RESULT_HINT2, "X-BOOT - OCTOBER ZWEI"),
		      u / 6 + 1, MUTED, u / 4);
}
