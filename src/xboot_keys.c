// SPDX-License-Identifier: GPL-2.0-or-later
/* Read-only key/PMIC diagnostics; no GPIO mode, pull or power writes. */
#include <command.h>
#include <dm.h>
#include <dm/device-internal.h>
#include <dm/uclass.h>
#include <dm/uclass-internal.h>
#include <dm/ofnode.h>
#include <button.h>
#include <power/pmic.h>
#include "xboot_keys.h"

#if CONFIG_IS_ENABLED(DM_PMIC) && CONFIG_IS_ENABLED(BUTTON)
static void xb_key_registers(struct udevice *pmic, const char *name,
			     unsigned base)
{
	static const unsigned offsets[] = { 0x04, 0x05, 0x08, 0x10,
					   0x40, 0x41, 0x42, 0x43, 0x44, 0x45, 0x46 };
	unsigned i;
	int value;

	printf("X-Boot keys: %s base=%04x", name, base);
	for (i = 0; i < ARRAY_SIZE(offsets); ++i) {
		value = pmic_reg_read(pmic, base + offsets[i]);
		if (value < 0)
			printf(" %02x=error(%d)", offsets[i], value);
		else
			printf(" %02x=%02x", offsets[i], value);
	}
	puts("\n");
}

static void xb_key_gpio_tree(void)
{
	struct udevice *dev;
	ofnode node, state;
	char path[192];
	u32 vin;
	int ret;

	for (uclass_find_first_device(UCLASS_GPIO, &dev); dev;
	     uclass_find_next_device(&dev)) {
		if (strcmp(dev->driver->name, "qcom_pmic_gpio"))
			continue;
		node = dev_ofnode(dev);
		ret = ofnode_get_path(node, path, sizeof(path));
		printf("X-Boot keys: GPIO device=%s active=%d live=%d path=%s\n",
		       dev->name, device_active(dev), ofnode_is_np(node),
		       ret ? "unavailable" : path);
		ofnode_for_each_subnode(state, node) {
			const char *pins = ofnode_read_string(state, "pins");

			ret = ofnode_read_u32(state, "power-source", &vin);
			printf("X-Boot keys: input-state=%s pins=%s input=%d pullup=%d vin-ret=%d vin=%u match6=%d match7=%d\n",
			       ofnode_get_name(state), pins ? pins : "absent",
			       ofnode_read_bool(state, "input-enable"),
			       ofnode_read_bool(state, "bias-pull-up"), ret, ret ? 0 : vin,
			       ofnode_stringlist_search(state, "pins", "gpio6"),
			       ofnode_stringlist_search(state, "pins", "gpio7"));
		}
	}
}
#endif

int xb_keys_dump(void)
{
#if CONFIG_IS_ENABLED(DM_PMIC) && CONFIG_IS_ENABLED(BUTTON)
	struct udevice *dev, *pmic;
	ofnode node;
	int ret;

	puts("X-Boot keys: read-only diagnostic; logical GPIO active-low, PON active-high\n");
	xb_key_gpio_tree();
	for (uclass_find_first_device(UCLASS_BUTTON, &dev); dev;
	     uclass_find_next_device(&dev)) {
		struct button_uc_plat *plat = dev_get_uclass_plat(dev);

		if (!plat->label)
			continue;
		printf("X-Boot keys: label=%s node=%s driver=%s active=%d",
		       plat->label, dev->name, dev->driver->name, device_active(dev));
		if (device_active(dev))
			printf(" code=%d state=%d", button_get_code(dev), button_get_state(dev));
		else
			puts(" state=unavailable (not reprobed by read-only diagnostic)");
		puts("\n");
	}
	node = ofnode_path("/soc@0/spmi@c440000/pmic@0");
	ret = uclass_find_device_by_ofnode(UCLASS_PMIC, node, &pmic);
	if (ret || !device_active(pmic)) {
		printf("X-Boot keys: PMIC0 unavailable lookup=%d; no register reads\n", ret);
		return CMD_RET_FAILURE;
	}
	/* Read each pin's subtype, not just the driver's first-GPIO subtype. */
	xb_key_registers(pmic, "PON", 0x0800);
	xb_key_registers(pmic, "GPIO1/reference", 0xc000);
	xb_key_registers(pmic, "GPIO6/volume-up", 0xc500);
	xb_key_registers(pmic, "GPIO7/volume-down", 0xc600);
	puts("X-Boot keys: expected GPIO6/7 input: 40=00 41=01 42=00 43=00 46.bit7=1\n"
	     "X-Boot keys: released GPIO RT_STS.bit0=1; pressed=0; PON RESIN.bit1=pressed\n");
	return CMD_RET_SUCCESS;
#else
	puts("X-Boot keys: PMIC/button diagnostics unavailable on this target\n");
	return CMD_RET_FAILURE;
#endif
}
