/* SPDX-License-Identifier: GPL-2.0-or-later */
#include <assert.h>
#include <errno.h>
#include <stdbool.h>
#include <stdio.h>
#define IS_ENABLED(option) 0
#define DM_REMOVE_NORMAL 1
#define DM_REMOVE_NO_PD 2
enum uclass_id { UCLASS_UFS, UCLASS_VIRTIO };
struct driver { int (*remove)(void); };
struct udevice { bool active; struct driver *driver; };
static struct udevice device, *present;
static int remove_error, remove_calls;
static bool held, wanted;
static bool xboot_ufs_fw_active(void) { return held; }
static bool xboot_ufs_fw_wanted(void) { return wanted; }
static int callback(void) { return 0; }
static int uclass_find_first_device(enum uclass_id cls, struct udevice **dev)
{
	assert(cls == UCLASS_UFS);
	*dev = present;
	return 0;
}
static int uclass_find_next_device(struct udevice **dev) { *dev = NULL; return 0; }
static bool device_active(struct udevice *dev) { return dev->active; }
static int device_chld_unbind(struct udevice *dev, void *unused)
{
	(void)dev; (void)unused; return 0;
}
static int device_remove(struct udevice *dev, unsigned int flags)
{
	assert(flags == (DM_REMOVE_NORMAL | (wanted ? DM_REMOVE_NO_PD : 0)));
	remove_calls++;
	if (!remove_error) {
		dev->active = false;
		if (wanted) held = true;
	}
	return remove_error;
}

/* STORAGE_CLOSE */

static void reset(void)
{
	static struct driver driver = { .remove = callback };
	xb_storage_opened = xb_storage_poisoned = held = wanted = false;
	device.active = true;
	device.driver = &driver;
	present = &device;
	remove_calls = remove_error = 0;
}

int main(void)
{
	reset();
	assert(xb_storage_safe());
	assert(!xb_storage_close() && !remove_calls && device.active);
	xb_storage_opened = true;
	assert(!xb_storage_safe());
	assert(!xb_storage_close() && remove_calls == 1 && !device.active);
	assert(xb_storage_safe());
	assert(!xb_storage_close() && remove_calls == 1);
	reset(); xb_storage_opened = true; remove_error = -EIO;
	assert(xb_storage_close() == -EIO && remove_calls == 1 && device.active);
	assert(!xb_storage_safe());
	assert(xb_storage_close() == -EIO && !xb_storage_safe());
	reset(); xb_storage_opened = true; device.driver->remove = NULL;
	assert(xb_storage_close() == -EIO && !remove_calls && !xb_storage_safe());
	device.driver->remove = callback;
	reset(); xb_storage_opened = true; xb_storage_poisoned = true;
	present = NULL; /* failed probe already lost its device-private state */
	assert(xb_storage_close() == -EIO && !xb_storage_safe());
	reset(); xb_storage_opened = true; wanted = true;
	assert(!xb_storage_close() && held && !device.active);
	assert(!xb_storage_safe()); /* Retained platform may not be silently reused. */
	assert(!xb_storage_close() && remove_calls == 1 && !xb_storage_safe());
	puts("PASS actual storage close: no-op, success, missing callback and sticky failure guard");
	return 0;
}
