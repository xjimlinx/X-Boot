/* SPDX-License-Identifier: GPL-2.0-or-later */
#include <assert.h>
#include <errno.h>
#include <stdbool.h>
#include <stdio.h>
#include <string.h>
struct driver { const char *name; };
struct udevice { const struct driver *driver; };
static const struct driver driver = { "qcom_wdt" };
static struct udevice dev = { &driver };
#define UCLASS_WDT 1
#define CMD_RET_FAILURE 1
static int missing_wdt, missing_pmic, reads, writes, expired, stops, resumed;
static int read_error, write_error, mismatch, stop_error, expire_error;
static int watchdog_stops, watchdog_stop_error, waits;
static bool xb_reset_pending;
static unsigned int spare;
static int uclass_first_device(int id, struct udevice **out)
{ (void)id; *out = missing_wdt ? NULL : &dev; return 0; }
static int uclass_next_device(struct udevice **out) { *out = NULL; return 0; }
static struct udevice *xb_pon_pmic(void) { return missing_pmic ? NULL : &dev; }
static int pmic_reg_read(struct udevice *d, unsigned int reg)
{
	(void)d; assert(reg == 0x88f); reads++;
	if (read_error) return -EIO;
	return (reads % 2 == 0 && mismatch) ? (int)(spare ^ 2) : (int)spare;
}
static int pmic_reg_write(struct udevice *d, unsigned int reg, unsigned int val)
{
	(void)d; assert(reg == 0x88f); writes++;
	if (write_error) return -EIO;
	spare = val; return 0;
}
static int xb_usb_stop(void) { stops++; return stop_error; }
static void xb_usb_resume(void) { resumed++; }
static int wdt_start(struct udevice *d, unsigned long long timeout, unsigned long flags)
{
	assert(d == &dev && timeout == 128 && !flags); assert(stops == 1);
	expired++; return expire_error;
}
static int wdt_stop(struct udevice *d)
{ assert(d == &dev); watchdog_stops++; return watchdog_stop_error; }
static void __udelay(unsigned int us) { assert(us == 200000); waits++; }
static void udelay(unsigned int us) { (void)us; }
/* NATIVE_REBOOT */
static void reset(void)
{
	missing_wdt = missing_pmic = reads = writes = expired = stops = resumed = 0;
	read_error = write_error = mismatch = stop_error = expire_error = 0;
	watchdog_stops = watchdog_stop_error = waits = 0;
	xb_reset_pending = false;
	spare = 0x41;
}
int main(void)
{
	unsigned int previous = ~0U;
	reset(); assert(!xb_pon_spare(XB_PON_MODE_BOOTLOADER << XB_PON_REASON_SHIFT, &previous));
	assert(spare == 5 && previous == 0x40); /* preserve bit 0 */
	reset(); assert(!xb_pon_spare(XB_PON_MODE_RECOVERY << XB_PON_REASON_SHIFT, NULL));
	assert(spare == 3);
	reset(); missing_wdt = 1;
	assert(xb_vendor_reboot("fastboot", 2) == CMD_RET_FAILURE);
	assert(!reads && !writes && !stops && !expired);
	reset(); stop_error = -EIO;
	assert(xb_vendor_reboot("fastboot", 2) == CMD_RET_FAILURE);
	assert(!reads && !writes && !expired && resumed == 1);
	reset(); read_error = -EIO;
	assert(xb_vendor_reboot("fastboot", 2) == CMD_RET_FAILURE);
	assert(!writes && !expired && resumed == 1); /* no rollback without a snapshot */
	reset(); write_error = -EIO;
	assert(xb_vendor_reboot("fastboot", 2) == CMD_RET_FAILURE && !expired && spare == 0x41);
	reset(); mismatch = 1;
	assert(xb_vendor_reboot("recovery", 1) == CMD_RET_FAILURE && !expired && spare == 0x41);
	for (int mode = 1; mode <= 2; mode++) for (int error = 0; error >= -1; error--) {
		reset(); expire_error = error;
		assert(xb_vendor_reboot(mode == 1 ? "recovery" : "fastboot", mode) == CMD_RET_FAILURE);
		assert(expired == 1 && resumed == 1 && spare == 0x41);
		assert(watchdog_stops == 1 && waits == (error == 0));
		assert(!xb_reset_pending);
	}
	reset(); watchdog_stop_error = -EIO;
	assert(xb_vendor_reboot("fastboot", 2) == CMD_RET_FAILURE);
	assert(expired == 1 && watchdog_stops == 1 && waits == 1);
	assert(xb_reset_pending && !resumed && spare == 5);
	reset(); missing_pmic = 1;
	assert(xb_vendor_reboot("fastboot", 2) == CMD_RET_FAILURE && !writes && !expired);
	puts("vendor reset: bounded unserviced wait, confirmed stop, rollback, uncertain-stop guard: PASS");
	return 0;
}
