/* SPDX-License-Identifier: GPL-2.0-or-later */
#include <dm.h>
#include <env.h>
#include <malloc.h>
#include <video.h>
#include <asm/global_data.h>
#include <linux/libfdt.h>
#include <linux/string.h>
#include "xboot_menu.h"
#include "xboot_menu_canvas.h"
#include "xboot_settings.h"
#include "xboot_state.h"

/* Optional theme baked from the design tool (tools/bake_theme.py). */
#if defined(__has_include)
# if __has_include("xboot_theme_generated.h")
#  include "xboot_theme_generated.h"
#  define XB_HAVE_BUILTIN_THEME 1
# endif
#endif

#if CONFIG_IS_ENABLED(VIDEO)
DECLARE_GLOBAL_DATA_PTR;

/* Show the A/B slot and unlock state the ABL put in /chosen bootargs. */
static const char *slot_status(void)
{
	static char buf[96];
	const char *args = NULL;
	const char *slot = NULL, *state = NULL;
	int chosen = fdt_path_offset(gd->fdt_blob, "/chosen");

	if (chosen >= 0) {
		int len;
		const void *p = fdt_getprop(gd->fdt_blob, chosen, "bootargs", &len);
		if (p && len > 0 && memchr(p, 0, len)) args = p;
	}
	if (args) {
		const char *t = args;
		while (t && *t) {
			if (!strncmp(t, "androidboot.slot_suffix=", 24))
				slot = t + 24;
			else if (!strncmp(t, "androidboot.verifiedbootstate=", 30))
				state = t + 30;
			t = strchr(t, ' ');
			if (t) t++;
		}
	}
	/* Each value ends at a space; snprintf's return may exceed the buffer. */
	snprintf(buf, sizeof(buf), "SLOT %.*s  STATE %.*s",
		 (int)(slot ? strcspn(slot, " ") : 1), slot ? slot : "?",
		 (int)(state ? strcspn(state, " ") : 1), state ? state : "?");
	return buf;
}

static struct udevice *display;
static struct xb_canvas canvas, front;
static char *saved_stdout, *saved_stderr;
static bool drawing;
static int remaining = -2;
static int previous = -1, selected, entry_count;
static bool full_frame, frame_ready;
static struct xb_menu_theme adapted_theme;

/* Preserve every transport token; never change stdin or select a new device. */
static char *without_vidconsole(const char *value)
{
	const char *start, *end;
	char *out, *p;
	size_t n;

	if (!value) return NULL;
	out = malloc(strlen(value) + 1);
	if (!out) return NULL;
	p = out;
	for (start = value; *start; start = *end ? end + 1 : end) {
		end = strchr(start, ',');
		if (!end) end = start + strlen(start);
		n = end - start;
		if (n == 10 && !strncmp(start, "vidconsole", n)) continue;
		if (!n) continue;
		if (p != out) *p++ = ',';
		memcpy(p, start, n); p += n;
	}
	*p = 0;
	/* An empty output list would silence all diagnostics: use text fallback. */
	if (!*out) { free(out); return NULL; }
	return out;
}

static void sync_frame(void)
{
	int y;
	size_t row = canvas.width * (canvas.format == XB_RGB565 ? 2 : 4);
	for (y = 0; y < canvas.height; y++)
		memcpy(front.pixels + y * front.stride, canvas.pixels + y * canvas.stride, row);
	video_damage(display, 0, 0, front.width, front.height);
	video_sync(display, true);
}

/* Publish completed pixels, never the intermediate clear/draw operations. */
static void publish_region(struct xb_region r)
{
	int y, bpp = canvas.format == XB_RGB565 ? 2 : 4;
	int right = r.x + r.width, bottom = r.y + r.height;
	if (r.x < 0) r.x = 0;
	if (r.y < 0) r.y = 0;
	if (right > canvas.width) right = canvas.width;
	if (bottom > canvas.height) bottom = canvas.height;
	if (right <= r.x || bottom <= r.y) return;
	for (y = r.y; y < bottom; y++)
		memcpy(front.pixels + y * front.stride + r.x * bpp,
		       canvas.pixels + y * canvas.stride + r.x * bpp, (right - r.x) * bpp);
	video_damage(display, r.x, r.y, right - r.x, bottom - r.y);
}

void xb_menu_begin(int count)
{
	struct video_priv *priv;
	char *out, *err;
	const char *vout, *verr;

	if (drawing || count < 2 || count > XB_MAX_ENTRIES ||
	    env_get_yesno("xboot_graphics") == 0 ||
	    uclass_first_device_err(UCLASS_VIDEO, &display)) return;
	priv = dev_get_uclass_priv(display);
	if (priv->rot || priv->fb_size <= 0 || priv->line_length <= 0) return;
	/* Console rotation does not rotate direct FB writes. */
	canvas = (struct xb_canvas) {
		.pixels = priv->fb, .size = priv->fb_size, .stride = priv->line_length,
		.width = priv->xsize, .height = priv->ysize,
		.menu_count = count,
		.default_linux = !xb_settings_active() && xb_settings_default_index(),
	};
	if (priv->bpix == VIDEO_BPP16) canvas.format = XB_RGB565;
	else if (priv->bpix == VIDEO_BPP32) {
		switch (priv->format) {
		case VIDEO_X8R8G8B8: canvas.format = XB_XRGB8888; break;
		case VIDEO_X8B8G8R8: canvas.format = XB_XBGR8888; break;
		case VIDEO_RGBA8888: canvas.format = XB_RGBA8888; break;
		case VIDEO_X2R10G10B10: canvas.format = XB_RGB101010; break;
		default: return;
		}
	} else return;
	if (!xb_canvas_valid(&canvas)) return;
	front = canvas;
	canvas.size = canvas.stride * canvas.height;
	canvas.pixels = malloc(canvas.size);
	/* Leave the text menu and all transports intact if shadow allocation fails. */
	if (!canvas.pixels) return;
	vout = env_get("stdout"); verr = env_get("stderr");
	out = without_vidconsole(vout); err = without_vidconsole(verr);
	if (!out || !err) { free(out); free(err); free(canvas.pixels); canvas.pixels = NULL; return; }
	saved_stdout = strdup(vout); saved_stderr = strdup(verr);
	if (!saved_stdout || !saved_stderr) {
		free(saved_stdout); free(saved_stderr); free(out); free(err);
		saved_stdout = NULL; saved_stderr = NULL;
		free(canvas.pixels); canvas.pixels = NULL; return;
	}
	if (env_set("stdout", out) || env_set("stderr", err)) {
		env_set("stdout", saved_stdout); env_set("stderr", saved_stderr);
		free(saved_stdout); free(saved_stderr);
		saved_stdout = NULL; saved_stderr = NULL;
		free(canvas.pixels); canvas.pixels = NULL;
	} else {
		drawing = true; remaining = -2; previous = -1;
		entry_count = count; frame_ready = false;
		xb_canvas_set_status(xb_settings_active() ? (xb_state_dirty() ? "SETTINGS - NOT SAVED" :
			xb_state_available() ? "SETTINGS - SAVED" : "SETTINGS - SESSION ONLY / RAM") : slot_status());
#ifdef XB_HAVE_BUILTIN_THEME
		canvas.theme = &xb_builtin_theme;
		if (xb_settings_active() || count != (int)XB_BUILTIN_ENTRY_COUNT) {
			adapted_theme = xb_builtin_theme;
			memset(adapted_theme.heights, 0, sizeof(adapted_theme.heights));
			canvas.theme = &adapted_theme;
		}
#endif
		if (xb_settings_active()) {
			if (canvas.theme) adapted_theme = *canvas.theme;
			else memset(&adapted_theme, 0, sizeof(adapted_theme));
			adapted_theme.str[XB_STR_HEADER_LEFT] = "BOOT SETTINGS";
			adapted_theme.str[XB_STR_HEADER_RIGHT] = "SESSION ONLY";
			canvas.theme = &adapted_theme;
		}
	}
	free(out); free(err);
}

void xb_menu_frame(int active, int count)
{
	if (drawing) {
		selected = active;
		full_frame = !frame_ready || entry_count != count;
		entry_count = count;
		if (full_frame) {
			xb_canvas_frame(&canvas, active, count);
			if (remaining != -2) xb_canvas_countdown(&canvas, remaining);
		}
	}
}

void xb_menu_entry(int index, const char *title, int active, int count)
{
	if (!drawing) return;
	if (full_frame || (previous != selected && (index == previous || index == selected))) {
		if (xb_settings_active()) {
			const char *name = title && title[0] && title[1] == '.' ? title + 3 : title;
			if (index == count - 1) name = "0 OR ESC - BACK TO BOOT MENU";
			xb_canvas_entry_custom(&canvas, index, name, NULL, active, count,
					       index == count - 1 ? XB_ROLE_EXIT : XB_ROLE_SETTINGS);
		} else {
#ifdef XB_HAVE_BUILTIN_THEME
		if (count == (int)XB_BUILTIN_ENTRY_COUNT && index < (int)XB_BUILTIN_ENTRY_COUNT)
			xb_canvas_entry_custom(&canvas, index, xb_builtin_entries[index].name,
					       xb_builtin_entries[index].sub, active, count,
					       (enum xb_menu_role)xb_builtin_entries[index].role);
		else
#endif
			xb_canvas_entry(&canvas, index, title, active, count);
		}
	}
	if (index == count - 1) {
		if (full_frame) sync_frame();
		else if (previous != selected) {
			publish_region(xb_canvas_entry_region(&canvas, previous, count));
			publish_region(xb_canvas_entry_region(&canvas, selected, count));
			video_sync(display, true);
		}
		previous = selected; frame_ready = true;
	}
}

void xb_menu_result_end(void)
{
	if (!drawing) return;
	env_set("stdout", saved_stdout); env_set("stderr", saved_stderr);
	free(saved_stdout); free(saved_stderr);
	saved_stdout = NULL; saved_stderr = NULL;
	free(canvas.pixels); canvas.pixels = NULL;
	drawing = false; frame_ready = false;
}

void xb_menu_end(const char *title)
{
	if (!drawing) return;
	/* Run after bootmenu's terminal cleanup; compose transition offscreen. */
	if (!xb_settings_active()) {
		xb_canvas_transition(&canvas, title);
		sync_frame();
	}
	xb_menu_result_end();
}

void xb_menu_countdown(int seconds)
{
	if (remaining == seconds) return;
	remaining = seconds;
	if (!drawing || !frame_ready) return;
	xb_canvas_countdown(&canvas, seconds);
	publish_region(xb_canvas_countdown_region(&canvas));
	video_sync(display, true);
}

int xb_menu_result(const char *title, const char *line1, const char *line2, int success)
{
	if (!drawing) xb_menu_begin(6);
	if (!drawing) return 0;
	xb_canvas_result(&canvas, title, line1, line2, success);
	sync_frame(); frame_ready = false;
	return 1;
}
#else
void xb_menu_begin(int count) { (void)count; }
void xb_menu_frame(int active, int count) { (void)active; (void)count; }
void xb_menu_entry(int index, const char *title, int active, int count)
{ (void)index; (void)title; (void)active; (void)count; }
void xb_menu_end(const char *title) { (void)title; }
void xb_menu_countdown(int seconds) { (void)seconds; }
int xb_menu_result(const char *title, const char *line1, const char *line2, int success)
{ (void)title; (void)line1; (void)line2; (void)success; return 0; }
void xb_menu_result_end(void) { }
#endif
