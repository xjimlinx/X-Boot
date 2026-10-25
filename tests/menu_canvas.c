/* SPDX-License-Identifier: GPL-2.0-or-later */
#include <assert.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include "xboot_menu_canvas.h"

static const char *titles[] = {
	"1. Android / XeinOS", "2. Linux / Arch Linux ARM",
	"3. Verify boot bundle", "4. List available systems", "5. Console", "0. Exit"
};

static void menu(struct xb_canvas *c, int active)
{
	xb_canvas_frame(c, active, 6);
	for (int i = 0; i < 6; i++) xb_canvas_entry(c, i, titles[i], active, 6);
}

static void check(int w, int h, enum xb_pixel_format format)
{
	int n = format == XB_RGB565 ? 2 : 4;
	size_t stride = w * n + 31, size = stride * h;
	unsigned char *storage = malloc(size + 128), *expected = malloc(size);
	struct xb_canvas c = { storage + 64, size, stride, w, h, format, NULL, 0, 0 };
	assert(storage && expected);
	memset(storage, 0xa5, size + 128);
	assert(xb_canvas_valid(&c));
	/* Roles never depend on command/title strings; icon ink stays in its box. */
	for (int role = XB_ROLE_XEINOS; role <= XB_ROLE_SETTINGS; role++) {
		int side = w == 320 ? 8 : 52, cx = w / 2, cy = h / 2;
		memcpy(expected, c.pixels, size);
		xb_canvas_icon(&c, role, cx, cy, side, 0xff843eU);
		int ink = 0;
		for (int y = 0; y < h; y++) for (int x = 0; x < w; x++)
			if (memcmp(c.pixels + y * stride + x * n, expected + y * stride + x * n, n)) {
				assert(x >= cx - side / 2 && x <= cx + side / 2);
				assert(y >= cy - side / 2 && y <= cy + side / 2);
				ink++;
			}
		assert(ink); memcpy(c.pixels, expected, size);
	}
	assert(xb_menu_entry_role(0, 6) == XB_ROLE_XEINOS);
	assert(xb_menu_entry_role(5, 6) == XB_ROLE_EXIT);
	assert(xb_menu_entry_role(5, 7) == XB_ROLE_FASTBOOT);
	assert(xb_menu_entry_role(7, 8) == XB_ROLE_EXIT);
	assert(xb_menu_entry_role(8, 11) == XB_ROLE_RECOVERY);
	assert(xb_menu_entry_role(9, 11) == XB_ROLE_SETTINGS);
	assert(xb_menu_entry_role(10, 11) == XB_ROLE_EXIT);
	assert(xb_menu_entry_role(-1, 6) == XB_ROLE_GENERIC);
	menu(&c, 0); memcpy(expected, c.pixels, size);
	/* Actual incremental selection path must equal a fresh complete frame. */
	for (int old = 0, active = 1; active < 6; old = active++) {
		struct xb_canvas fresh = c;
		fresh.pixels = expected;
		xb_canvas_entry(&c, old, titles[old], active, 6);
		xb_canvas_entry(&c, active, titles[active], active, 6);
		menu(&fresh, active);
		if (memcmp(expected, c.pixels, size)) {
			for (size_t p = 0; p < size; p++) if (expected[p] != c.pixels[p]) {
				fprintf(stderr, "incremental diff %dx%d format=%d old=%d active=%d xy=%zu,%zu\n",
					w, h, format, old, active, (p % stride) / n, p / stride);
				break;
			}
		}
		assert(!memcmp(expected, c.pixels, size));
	}
	menu(&c, 0); memcpy(expected, c.pixels, size);
	menu(&c, 5); xb_canvas_countdown(&c, 15); xb_canvas_countdown(&c, 1);
	xb_canvas_countdown(&c, -1); xb_canvas_transition(&c, "2. Linux");
	xb_canvas_result(&c, "AVAILABLE SYSTEMS", "Android: XeinOS", "Linux: Arch Linux ARM", 1);
	xb_canvas_result(&c, "VERIFY BOOT BUNDLE", "Boot bundle needs attention", "See USB console for details", 0);
	menu(&c, 0);
	/* Returning/reselecting must erase every previous highlight/transition. */
	assert(!memcmp(expected, c.pixels, size));
	/* Expanded firmware menu and a settings page must respect FB/padding bounds. */
	for (int count = 9; count <= XB_MAX_ENTRIES; count++) {
		xb_canvas_frame(&c, count - 2, count);
		if (w == 1080 && h == 2400) {
			struct xb_region last = xb_canvas_entry_region(&c, count - 2, count);
			assert(last.y + last.height < xb_canvas_countdown_region(&c).y);
		}
		for (int i = 0; i < count; i++)
			xb_canvas_entry(&c, i, "Settings", count - 2, count);
	}
	for (int i = 0; i < 64; i++) {
		assert(storage[i] == 0xa5);
		assert(storage[64 + size + i] == 0xa5);
	}
	for (int y = 0; y < h; y++)
		for (size_t x = w * n; x < stride; x++)
			assert(c.pixels[y * stride + x] == 0xa5);
	c.size--; assert(!xb_canvas_valid(&c));
	free(expected); free(storage);
}

static void preview(const char *path, int mode)
{
	struct xb_canvas c = { .width = 1080, .height = 2400, .stride = 1080 * 4,
		.size = 1080 * 2400 * 4, .format = XB_XRGB8888 };
	FILE *f;
	c.pixels = calloc(1, c.size); assert(c.pixels);
	if (mode == 1) xb_canvas_transition(&c, "1. Android");
	else if (mode == 2)
		xb_canvas_result(&c, "AVAILABLE SYSTEMS", "Android: XeinOS", "Linux: Arch Linux ARM", 1);
	else { menu(&c, 0); xb_canvas_countdown(&c, 15); }
	f = fopen(path, "wb"); assert(f);
	fprintf(f, "P6\n%d %d\n255\n", c.width, c.height);
	for (int y = 0; y < c.height; y++)
		for (int x = 0; x < c.width; x++) {
			unsigned char *p = c.pixels + y * c.stride + x * 4;
			unsigned char rgb[3] = {p[2], p[1], p[0]};
			assert(fwrite(rgb, 1, 3, f) == 3);
		}
	assert(!fclose(f)); free(c.pixels);
}

int main(int argc, char **argv)
{
	if (argc > 1) { preview(argv[1], argc > 2 ? (!strcmp(argv[2], "result") ? 2 : 1) : 0); return 0; }
	for (int format = XB_RGB565; format <= XB_RGB101010; format++) {
		check(320, 480, format);
		check(1080, 2400, format);
		check(1920, 1080, format);
	}
	struct xb_canvas c = {0}; assert(!xb_canvas_valid(&c));
	xb_canvas_frame(&c, 0, 6); xb_canvas_entry(&c, 0, "Android", 0, 6);
	xb_canvas_transition(&c, "Linux");
	puts("framebuffer bounds, formats, padding and clean redraw: PASS");
	return 0;
}
