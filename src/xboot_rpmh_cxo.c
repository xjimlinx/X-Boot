// SPDX-License-Identifier: GPL-2.0-or-later
/* SM8250's two CXO references: Linux clk-rpmh bi_tcxo_div2, xo.lvl vote3.
 * U-Boot changes only ACTIVE state. Retain the shared XO vote at handoff;
 * a blind OFF would discard ABL's pre-existing APPS reference clock vote. */
#include <clk-uclass.h>
#include <clk.h>
#include <dm.h>
#include <soc/qcom/cmd-db.h>
#include <soc/qcom/rpmh.h>
#include <dt-bindings/clock/qcom,rpmh.h>

struct xb_rpmh_cxo {
	u32 address;
	unsigned users[2];
	ulong rate;
	bool voted;
};

static int xb_cxo_enable(struct clk *clk)
{
	struct xb_rpmh_cxo *priv = dev_get_priv(clk->dev);
	struct tcs_cmd cmd = { .addr = priv->address, .data = 3, .wait = 1 };
	int ret;

	if (clk->id > RPMH_CXO_CLK_A)
		return -ENOTSUPP;
	if (priv->users[clk->id] == ~0u)
		return -EOVERFLOW;
	if (!priv->voted) {
		ret = rpmh_write(clk->dev, RPMH_ACTIVE_ONLY_STATE, &cmd, 1);
		if (ret) {
			printf("X-Boot RPMh CXO: xo.lvl vote3 failed (%d)\n", ret);
			return ret;
		}
		priv->voted = true;
	}
	priv->users[clk->id]++;
	return 0;
}

static int xb_cxo_disable(struct clk *clk)
{
	struct xb_rpmh_cxo *priv = dev_get_priv(clk->dev);

	if (clk->id > RPMH_CXO_CLK_A)
		return -ENOTSUPP;
	if (priv->users[clk->id])
		priv->users[clk->id]--;
	return 0;
}

static ulong xb_cxo_get_rate(struct clk *clk)
{
	struct xb_rpmh_cxo *priv = dev_get_priv(clk->dev);

	return clk->id <= RPMH_CXO_CLK_A ? priv->rate : (ulong)-ENOTSUPP;
}

static int xb_cxo_request(struct clk *clk)
{
	return clk->id <= RPMH_CXO_CLK_A ? 0 : -ENOTSUPP;
}

static int xb_cxo_probe(struct udevice *dev)
{
	struct xb_rpmh_cxo *priv = dev_get_priv(dev);
	struct clk parent;
	ulong rate;
	int ret;

	priv->address = cmd_db_read_addr("xo.lvl");
	if (!priv->address)
		return -ENODEV;
	ret = clk_get_by_name(dev, "xo", &parent);
	if (ret)
		return ret;
	rate = clk_get_rate(&parent);
	if (IS_ERR_VALUE(rate) || !rate)
		return IS_ERR_VALUE(rate) ? (long)rate : -EINVAL;
	priv->rate = rate / 2;
	return 0;
}

static const struct clk_ops xb_cxo_ops = {
	.request = xb_cxo_request,
	.enable = xb_cxo_enable,
	.disable = xb_cxo_disable,
	.get_rate = xb_cxo_get_rate,
};

static const struct udevice_id xb_cxo_ids[] = {
	{ .compatible = "qcom,sm8250-rpmh-clk" }, { }
};

U_BOOT_DRIVER(xboot_rpmh_cxo) = {
	.name = "xboot-rpmh-cxo", .id = UCLASS_CLK,
	.of_match = xb_cxo_ids, .ops = &xb_cxo_ops,
	.probe = xb_cxo_probe, .priv_auto = sizeof(struct xb_rpmh_cxo),
	.flags = DM_FLAG_DEFAULT_PD_CTRL_OFF,
};
