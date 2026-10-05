/* SPDX-License-Identifier: GPL-2.0-or-later */
/* Included after the actual adapter and host video/env mocks. */
static const char *titles[] = { "1. Android", "2. Linux", "3. Verify",
	"4. Systems", "5. Console", "0. Exit" };

static void render(int active)
{
	xb_menu_frame(active, 6);
	for (int i = 0; i < 6; i++) xb_menu_entry(i, titles[i], active, 6);
}

static int inside(struct xb_region r, int x, int y)
{
	return x >= r.x && x < r.x + r.width && y >= r.y && y < r.y + r.height;
}

int main(void)
{
	const size_t size = (1080 * 4 + 16) * 2400;
	unsigned char *snapshot = malloc(size), *reference = malloc(size);
	struct xb_canvas fresh;
	assert(snapshot && reference);
	mock_priv = (struct video_priv) { .fb = malloc(size), .fb_size = size,
		.line_length = 1080 * 4 + 16, .xsize = 1080, .ysize = 2400,
		.bpix = VIDEO_BPP32, .format = VIDEO_X8R8G8B8 };
	assert(mock_priv.fb); memset(mock_priv.fb, 0xa5, size);
	/* Allocation failure must not change stdio, touch FB or leave a shadow. */
	fail_alloc = 1; xb_menu_begin(6);
	assert(!drawing && !canvas.pixels && !syncs && !damages);
	assert(!strcmp(mock_out, "serial,vidconsole,usbacm"));
	assert(!strcmp(mock_err, "serial,vidconsole,usbacm"));
	fail_env = 1; xb_menu_begin(6);
	assert(!drawing && !canvas.pixels && !syncs && !damages);
	assert(!strcmp(mock_out, "serial,vidconsole,usbacm"));
	xb_menu_begin(6);
	assert(drawing && canvas.pixels != mock_priv.fb);
	assert(!strcmp(mock_out, "serial,usbacm"));
	assert(!strcmp(mock_err, "serial,usbacm"));
	assert(!strcmp(env_get("stdin"), "serial,button-kbd,usbacm"));
	memcpy(snapshot, mock_priv.fb, size);
	xb_menu_frame(0, 6);
	for (int i = 0; i < 5; i++) xb_menu_entry(i, titles[i], 0, 6);
	/* A complete frame must be composed before the first visible pixel changes. */
	assert(!memcmp(snapshot, mock_priv.fb, size) && !syncs);
	xb_menu_entry(5, titles[5], 0, 6);
	assert(syncs == 1 && damages == 1);
	assert(last_damage.x == 0 && last_damage.y == 0 && last_damage.height == 2400);
	fresh = front; fresh.pixels = reference;
	for (int old = 0, active = 1; active < 6; old = active++) {
		struct xb_region a = xb_canvas_entry_region(&canvas, old, 6);
		struct xb_region b = xb_canvas_entry_region(&canvas, active, 6);
		int before = syncs, before_damage = damages;
		memcpy(snapshot, mock_priv.fb, size);
		xb_menu_frame(active, 6);
		for (int i = 0; i < 5; i++) xb_menu_entry(i, titles[i], active, 6);
		assert(!memcmp(snapshot, mock_priv.fb, size));
		xb_menu_entry(5, titles[5], active, 6);
		assert(syncs == before + 1 && damages == before_damage + 2);
		for (int y = 0; y < 2400; y++) for (int x = 0; x < 1080; x++)
			if (!inside(a, x, y) && !inside(b, x, y))
				assert(!memcmp(snapshot + y * front.stride + x * 4,
					front.pixels + y * front.stride + x * 4, 4));
		memcpy(reference, snapshot, size);
		xb_canvas_frame(&fresh, active, 6);
		for (int i = 0; i < 6; i++) xb_canvas_entry(&fresh, i, titles[i], active, 6);
		assert(!memcmp(reference, mock_priv.fb, size));
	}
	int before = syncs;
	render(5); assert(syncs == before); /* Identical selection needs no flush. */
	xb_menu_countdown(15); assert(syncs == before + 1);
	xb_menu_countdown(15); assert(syncs == before + 1);
	xb_menu_countdown(-1); assert(syncs == before + 2);
	memcpy(snapshot, mock_priv.fb, size);
	xb_menu_countdown(14);
	struct xb_region timer = xb_canvas_countdown_region(&canvas);
	assert(last_damage.y == timer.y && last_damage.height == timer.height);
	for (int y = 0; y < timer.y; y++)
		assert(!memcmp(snapshot + y * front.stride, front.pixels + y * front.stride, front.stride));
	xb_menu_end("1. Android");
	assert(!drawing && !canvas.pixels);
	assert(!strcmp(mock_out, "serial,vidconsole,usbacm"));
	assert(!strcmp(mock_err, "serial,vidconsole,usbacm"));
	assert(xb_menu_result("AVAILABLE SYSTEMS", "Android: XeinOS", "Linux: Arch Linux ARM", 1));
	assert(drawing); memcpy(snapshot, mock_priv.fb, size); before = syncs;
	xb_menu_result_end(); assert(!drawing && !canvas.pixels && syncs == before);
	assert(!memcmp(snapshot, mock_priv.fb, size));
	assert(!strcmp(mock_out, "serial,vidconsole,usbacm"));
	/* Begin/end again verifies allocation and saved stdio lifecycle. */
	xb_menu_begin(6); render(0); xb_menu_end("2. Linux");
	for (int y = 0; y < 2400; y++) for (size_t x = 1080 * 4; x < front.stride; x++)
		assert(front.pixels[y * front.stride + x] == 0xa5);
	free(mock_priv.fb); free(snapshot); free(reference);
	puts("offscreen composition, two-region/one-flush selection, timer and fallback: PASS");
	return 0;
}
