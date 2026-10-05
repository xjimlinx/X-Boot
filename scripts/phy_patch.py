"""SNPS Femto USB2 PHY initialization without borrowing ABL's USB state."""
from usb_console import replace_once


def patch_snps_resources(source):
    source = replace_once(source, '#include <reset.h>',
                          '#include <reset.h>\n#include <clk.h>\n#include <power/regulator.h>')
    source = replace_once(source, '\tstruct reset_ctl_bulk resets;',
                          '\tstruct reset_ctl_bulk resets;\n\tstruct clk_bulk clks;\n'
                          '\tstruct udevice *supplies[3];\n\tunsigned supply_owned, clocks_enabled;\n'
                          '\tbool resources_on;')
    source = replace_once(source, '\tbool resources_on;\n};',
                          '''	bool resources_on;
};
/* Stages: 1 reset lookup, 2 clock lookup, 3 supply lookup, 4 supply enable,
 * 5 clock enable, 6 reset assert, 7 reset deassert, 8 MMIO init, 9 ready. */
static int xboot_hsphy_stage, xboot_hsphy_error;
int xboot_usb_phy_last_stage(void);
int xboot_usb_phy_last_error(void);
int xboot_usb_phy_last_stage(void) { return xboot_hsphy_stage; }
int xboot_usb_phy_last_error(void) { return xboot_hsphy_error; }''')
    source = replace_once(source,
                          '\t\t\t\t   REFCLK_SEL_DEFAULT, REFCLK_SEL_MASK);',
                          '\t\t\t\t   REFCLK_SEL_MASK, REFCLK_SEL_DEFAULT);')
    start = source.index('static int qcom_snps_hsphy_power_on(')
    end = source.index('static struct phy_ops qcom_snps_hsphy_phy_ops', start)
    source = source[:start] + '''static const char *const xboot_hsphy_supplies[] = {
	"vdda-pll-supply", "vdda33-supply", "vdda18-supply"
};

static void xboot_hsphy_resources_off(struct qcom_snps_hsphy *priv)
{
	int i;

	while (priv->clocks_enabled)
		clk_disable(&priv->clks.clks[--priv->clocks_enabled]);
	for (i = 2; i >= 0; --i) {
		if (priv->supply_owned & BIT(i))
			regulator_set_enable_if_allowed(priv->supplies[i], false);
	}
	priv->supply_owned = 0;
	priv->resources_on = false;
}

static int qcom_snps_hsphy_power_on(struct phy *phy)
{
	struct qcom_snps_hsphy *priv = dev_get_priv(phy->dev);
	const char *stage = "supply";
	int ret, i;

	if (priv->resources_on)
		return 0;
	xboot_hsphy_stage = 4;
	xboot_hsphy_error = 0;
	for (i = 0; i < 3; ++i) {
		struct dm_regulator_uclass_plat *plat;

		if (!priv->supplies[i])
			continue;
		/* Preserve rails already enabled by another U-Boot consumer. */
		if (regulator_get_enable(priv->supplies[i]) > 0)
			continue;
		plat = dev_get_uclass_plat(priv->supplies[i]);
		if (plat->min_uV > 0 && plat->min_uV == plat->max_uV) {
			ret = regulator_set_value(priv->supplies[i], plat->min_uV);
			if (ret && ret != -ENOSYS)
				goto fail;
		}
		ret = regulator_set_enable_if_allowed(priv->supplies[i], true);
		if (ret)
			goto fail;
		priv->supply_owned |= BIT(i);
	}
	stage = "clock";
	xboot_hsphy_stage = 5;
	for (i = 0; i < priv->clks.count; ++i) {
		ret = clk_enable(&priv->clks.clks[i]);
		if (ret && ret != -ENOSYS)
			goto fail;
		priv->clocks_enabled++;
	}
	stage = "reset assert";
	xboot_hsphy_stage = 6;
	ret = reset_assert_bulk(&priv->resets);
	if (ret)
		goto fail;
	udelay(100);
	stage = "reset deassert";
	xboot_hsphy_stage = 7;
	ret = reset_deassert_bulk(&priv->resets);
	if (ret)
		goto fail;
	udelay(100);
	stage = "register initialization";
	xboot_hsphy_stage = 8;
	ret = qcom_snps_hsphy_usb_init(phy);
	if (ret)
		goto fail;
	priv->resources_on = true;
	xboot_hsphy_stage = 9;
	printf("X-Boot USB PHY: supplies/ref clock/reset initialized (%u clocks)\\n",
	       priv->clocks_enabled);
	return 0;
fail:
	xboot_hsphy_error = ret;
	printf("X-Boot USB PHY: %s failed (%d)\\n", stage, ret);
	xboot_hsphy_resources_off(priv);
	return ret;
}

static int qcom_snps_hsphy_power_off(struct phy *phy)
{
	struct qcom_snps_hsphy *priv = dev_get_priv(phy->dev);
	int ret = reset_assert_bulk(&priv->resets);

	/* Keep clocks and rails alive if the controller cannot be held in reset. */
	if (ret)
		return ret;
	xboot_hsphy_resources_off(priv);
	return 0;
}

static int qcom_snps_hsphy_phy_probe(struct udevice *dev)
{
	struct qcom_snps_hsphy *priv = dev_get_priv(dev);
	int ret, i;

	priv->base = dev_read_addr_ptr(dev);
	if (IS_ERR(priv->base))
		return PTR_ERR(priv->base);
	xboot_hsphy_stage = 1;
	xboot_hsphy_error = 0;
	ret = reset_get_bulk(dev, &priv->resets);
	if (ret) {
		printf("X-Boot USB PHY: reset lookup failed (%d)\\n", ret);
		return xboot_hsphy_error = ret;
	}
	xboot_hsphy_stage = 2;
	ret = clk_get_bulk(dev, &priv->clks);
	if (ret && ret != -ENOENT) {
		printf("X-Boot USB PHY: clock lookup failed (%d)\\n", ret);
		return xboot_hsphy_error = ret;
	}
	xboot_hsphy_stage = 3;
	for (i = 0; i < 3; ++i) {
		/* Other compatible boards may not declare every supply. */
		if (!dev_read_bool(dev, xboot_hsphy_supplies[i]))
			continue;
		ret = device_get_supply_regulator(dev, xboot_hsphy_supplies[i],
						  &priv->supplies[i]);
		if (ret) {
			printf("X-Boot USB PHY: %s lookup failed (%d)\\n",
			       xboot_hsphy_supplies[i], ret);
			return xboot_hsphy_error = ret;
		}
	}
	/* Do not touch/reset PHY registers before its resources are enabled. */
	return 0;
}

''' + source[end:]
    return source
