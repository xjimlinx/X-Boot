"""Deterministic PMIC key fixes for the OP8 U-Boot control tree and driver."""
import struct
import libfdt

GPIO = '/soc@0/spmi@c440000/pmic@0/gpio@c000'
PON_RESIN = '/soc@0/spmi@c440000/pmic@0/pon@800/resin'


def replace_once(source, before, after):
    if source.count(before) != 1:
        raise ValueError('pinned PMIC keys patch anchor changed')
    return source.replace(before, after)


def patch_spmi_single_byte(source):
    """SPMI BC encodes length minus one; the U-Boot API transfers one byte."""
    for expression in ['(opc << 27) | (sid << 20) | (pid << 12) | (off << 4) | 1',
                       '(opc << 27) | (off << 4) | 1']:
        source = replace_once(source, '\treturn ' + expression + ';',
                              '\t/* Byte count is len - 1: zero for a single-byte transfer. */\n'
                              '\treturn ' + expression.removesuffix(' | 1') + ';')
    return source


def patch_spmi_read_timeout(source):
    """Bound only read-channel completion polling; keep writes unchanged."""
    source = replace_once(source, '#include <linux/errno.h>\n',
                          '#include <linux/errno.h>\n#include <linux/delay.h>\n') if '#include <linux/errno.h>\n' in source else replace_once(
        source, '#include <errno.h>\n', '#include <errno.h>\n#include <linux/delay.h>\n')
    start = source.index('static int msm_spmi_read(')
    end = source.index('static struct dm_spmi_ops msm_spmi_ops', start)
    body = source[start:end]
    body = replace_once(body, '\tuint32_t reg = 0;\n',
                        '\tuint32_t reg = 0;\n\tunsigned int tries;\n')
    body = replace_once(body, '\treg = 0;\n\twhile (!reg) {\n'
                        '\t\treg = readl(priv->spmi_obs + ch_offset + SPMI_REG_STATUS);\n\t}\n',
                        '\treg = 0;\n\tfor (tries = 0; tries < 1000; tries++) {\n'
                        '\t\treg = readl(priv->spmi_obs + ch_offset + SPMI_REG_STATUS);\n'
                        '\t\tif (reg)\n\t\t\tbreak;\n\t\tudelay(1);\n\t}\n'
                        '\tif (!reg)\n\t\treturn -ETIMEDOUT;\n')
    return source[:start] + body + source[end:]


def patch_spmi_v5_owner(source):
    """Use Linux's v5 peripheral owner table offset; leave v7 unchanged."""
    return replace_once(source,
        '\tuint32_t cnfg = readl(priv->spmi_cnfg + ARB_CHANNEL_OFFSET(i));',
        '\t/* v5 owner table starts at 0x700; v7 starts at zero. */\n'
        '\tuint32_t cnfg = readl(priv->spmi_cnfg +\n'
        '\t\t\t       (priv->arb_ver == V5 ? 0x700 : 0) + ARB_CHANNEL_OFFSET(i));')


def patch_spmi_write_timeout(source):
    """Bound writes and block further I/O after an indeterminate transaction."""
    source = replace_once(source, '\tu32 arb_ver;\n',
                          '\tu32 arb_ver;\n\tbool bus_stuck; /* requires controller recovery */\n')
    start = source.index('static int msm_spmi_write(')
    end = source.index('static int msm_spmi_read(', start)
    body = source[start:end]
    body = replace_once(body, '\tuint32_t reg = 0;\n',
                        '\tuint32_t reg = 0;\n\tunsigned int tries;\n')
    body = replace_once(body, '\tif (usid >= SPMI_MAX_SLAVES)\n',
                        '\tif (priv->bus_stuck)\n\t\treturn -EIO;\n\n'
                        '\tif (usid >= SPMI_MAX_SLAVES)\n')
    body = replace_once(body, '\treg = 0;\n\twhile (!reg) {\n'
                        '\t\treg = readl(priv->spmi_chnls + ch_offset +\n'
                        '\t\t\t    SPMI_REG_STATUS);\n\t}\n',
                        '\treg = 0;\n\tfor (tries = 0; tries < 1000; tries++) {\n'
                        '\t\treg = readl(priv->spmi_chnls + ch_offset + SPMI_REG_STATUS);\n'
                        '\t\tif (reg)\n\t\t\tbreak;\n\t\tudelay(1);\n\t}\n'
                        '\tif (!reg) {\n\t\tpriv->bus_stuck = true;\n\t\treturn -ETIMEDOUT;\n\t}\n')
    source = source[:start] + body + source[end:]
    start = source.index('static int msm_spmi_read(')
    end = source.index('static struct dm_spmi_ops msm_spmi_ops', start)
    body = source[start:end]
    body = replace_once(body, '\tif (usid >= SPMI_MAX_SLAVES)\n',
                        '\tif (priv->bus_stuck)\n\t\treturn -EIO;\n\n'
                        '\tif (usid >= SPMI_MAX_SLAVES)\n')
    body = replace_once(body, '\tif (!reg)\n\t\treturn -ETIMEDOUT;\n',
                        '\tif (!reg) {\n\t\tpriv->bus_stuck = true;\n\t\treturn -ETIMEDOUT;\n\t}\n')
    return source[:start] + body + source[end:]


def patch_pmic_keys(source):
    """Apply after build.patch_pmic_gpio; configure input from explicit DT state."""
    source = replace_once(source,
        '\tplat->lv_mv_type = val == REG_SUBTYPE_GPIO_LV ||\n\t\t\t   val == REG_SUBTYPE_GPIO_MV;\n', '')
    source = replace_once(source,
        '\t{ "output-low", PIN_CONFIG_OUTPUT, 0 },',
        '\t{ "output-low", PIN_CONFIG_OUTPUT, 0 },\n'
        '\t{ "power-source", PIN_CONFIG_POWER_SOURCE, 0 },\n'
        '\t{ "bias-pull-up", PIN_CONFIG_BIAS_PULL_UP, 1 },\n'
        '\t{ "input-enable", PIN_CONFIG_INPUT_ENABLE, 1 },')
    source = replace_once(source,
        '\t/* We only support configuring the pin as an output, either low or high */\n'
        '\treturn _qcom_gpio_set_direction(dev, selector, false,\n'
        '\t\t\t\t\tparam == PIN_CONFIG_OUTPUT_ENABLE);',
        '''	struct qcom_pmic_gpio_data *plat = dev_get_plat(dev);
	u32 base = plat->pid + REG_OFFSET(selector);
	int ret;

	if (selector >= plat->pin_count)
		return -EINVAL;
	switch (param) {
	case PIN_CONFIG_POWER_SOURCE:
		/* PM8150 GPIO1 is LV; GPIO6/7 are MV. Inspect this pin itself. */
		ret = qcom_gpio_power_sources(dev, selector);
		if (ret < 0)
			return ret;
		if (arg >= (unsigned)ret)
			return -EINVAL;
		return pmic_reg_write(plat->pmic, base + REG_DIG_VIN_CTL, arg);
	case PIN_CONFIG_BIAS_PULL_UP:
		/* Kernel PMIC_GPIO_PULL_UP_30 = 0 (REG_DIG_PULL_CTL). */
		return pmic_reg_write(plat->pmic, base + REG_DIG_PULL_CTL, 0);
	case PIN_CONFIG_INPUT_ENABLE:
		if (!arg)
			return -ENOTSUPP;
		/* Normal GPIO input, never a firmware DTEST route. */
		ret = pmic_reg_write(plat->pmic, base + 0x43, 0);
		if (ret)
			return ret;
		return _qcom_gpio_set_direction(dev, selector, true, 0);
	case PIN_CONFIG_OUTPUT:
	case PIN_CONFIG_OUTPUT_ENABLE:
		return _qcom_gpio_set_direction(dev, selector, false,
					       param == PIN_CONFIG_OUTPUT_ENABLE);
	default:
		return -ENOTSUPP;
	}''')
    source = replace_once(source,
        'static int qcom_pmic_pinctrl_generic_pinmux_set_mux(struct udevice *dev, unsigned int selector,\n'
        '\t\t\t\t\t\t    unsigned int func_selector)\n{\n\treturn 0;\n}',
        '''static int qcom_pmic_pinctrl_generic_pinmux_set_mux(struct udevice *dev, unsigned int selector,
						    unsigned int func_selector)
{
	struct qcom_pmic_gpio_data *plat = dev_get_plat(dev);
	u32 base = plat->pid + REG_OFFSET(selector);

	if (func_selector || selector >= plat->pin_count)
		return -EINVAL;
	/* "normal" must actively remove a previous peripheral function. */
	if (plat->lv_mv_type)
		return pmic_clrsetbits(plat->pmic, base + REG_LV_MV_OUTPUT_CTL, 0xf, 0);
	return pmic_clrsetbits(plat->pmic, base + REG_CTL, 0x0e, 0);
}''')
    helpers = """static int qcom_gpio_is_lv_mv(struct udevice *dev, unsigned offset)
{
	struct qcom_pmic_gpio_data *plat = dev_get_plat(dev);
	int subtype = pmic_reg_read(plat->pmic,
		plat->pid + REG_OFFSET(offset) + REG_SUBTYPE);

	if (subtype < 0)
		return subtype;
	switch (subtype) {
	case REG_SUBTYPE_GPIO_4CH:
	case REG_SUBTYPE_GPIOC_4CH:
	case REG_SUBTYPE_GPIO_8CH:
	case REG_SUBTYPE_GPIOC_8CH:
		return 0;
	case REG_SUBTYPE_GPIO_LV:
	case REG_SUBTYPE_GPIO_MV:
	case REG_SUBTYPE_GPIO_LV_VIN2:
	case REG_SUBTYPE_GPIO_MV_VIN3:
		return 1;
	default:
		return -ENXIO;
	}
}

static int qcom_gpio_power_sources(struct udevice *dev, unsigned offset)
{
	struct qcom_pmic_gpio_data *plat = dev_get_plat(dev);
	int subtype = pmic_reg_read(plat->pmic,
		plat->pid + REG_OFFSET(offset) + REG_SUBTYPE);

	if (subtype < 0)
		return subtype;
	switch (subtype) {
	case REG_SUBTYPE_GPIO_LV:
		return 1;
	case REG_SUBTYPE_GPIO_MV:
	case REG_SUBTYPE_GPIO_LV_VIN2:
		return 2;
	case REG_SUBTYPE_GPIO_MV_VIN3:
		return 3;
	case REG_SUBTYPE_GPIO_4CH:
	case REG_SUBTYPE_GPIOC_4CH:
		return 4;
	case REG_SUBTYPE_GPIO_8CH:
	case REG_SUBTYPE_GPIOC_8CH:
		return 8;
	default:
		return -ENXIO;
	}
}

"""
    helpers += """static int qcom_gpio_apply_input_state(struct udevice *dev, unsigned offset)
{
	struct qcom_pmic_gpio_data *plat = dev_get_plat(dev);
	u32 base = plat->pid + REG_OFFSET(offset), vin;
	ofnode state;
	char name[16];
	int sources, ret, readback;

	snprintf(name, sizeof(name), "gpio%u", offset + 1);
	ofnode_for_each_subnode(state, dev_ofnode(dev)) {
		if (ofnode_stringlist_search(state, "pins", name) < 0 ||
		    !ofnode_read_bool(state, "input-enable"))
			continue;
		/* Direction input runs after disabling EN_CTL. Apply explicitly here
		 * as device_probe ignores an earlier default-pinctrl failure. */
		ret = ofnode_read_u32(state, "power-source", &vin);
		if (!ret) {
			sources = qcom_gpio_power_sources(dev, offset);
			if (sources < 0)
				return sources;
			if (vin >= (unsigned)sources)
				return -EINVAL;
			ret = pmic_reg_write(plat->pmic, base + REG_DIG_VIN_CTL, vin);
			if (ret)
				return ret;
			readback = pmic_reg_read(plat->pmic, base + REG_DIG_VIN_CTL);
			printf("X-Boot PMIC input %s: VIN requested=%u readback=%d\\n",
			       name, vin, readback);
			if (readback < 0)
				return readback;
			if ((unsigned)(readback & 7) != vin)
				return -EIO;
		} else if (ret != -EINVAL && ret != -ENOENT) {
			return ret;
		}
		if (ofnode_read_bool(state, "bias-pull-up")) {
			ret = pmic_reg_write(plat->pmic, base + REG_DIG_PULL_CTL, 0);
			if (ret)
				return ret;
		}
		return pmic_reg_write(plat->pmic, base + 0x43, 0);
	}
	return 0;
}

"""
    source = replace_once(source,
        "\tret = _qcom_gpio_set_direction(dev, offset, input, value);",
        "\tif (input) {\n\t\tret = qcom_gpio_apply_input_state(dev, offset);\n"
        "\t\tif (ret)\n\t\t\treturn ret;\n\t}\n\n"
        "\tret = _qcom_gpio_set_direction(dev, offset, input, value);")
    source = replace_once(source, "/* dev can be the GPIO or pinctrl device */", helpers +
                          "/* dev can be the GPIO or pinctrl device */")
    # Never apply GPIO1's bank-wide subtype to the other PMIC pads. The
    # hardware readback shows GPIO1=LV (0x10), volume pins=MV (0x11).
    for name, offset_name in [("_qcom_gpio_set_direction", "offset"),
                              ("qcom_gpio_get_function", "offset"),
                              ("qcom_gpio_set_value", "offset"),
                              ("qcom_pmic_pinctrl_generic_pinmux_set_mux", "selector")]:
        start = source.index("static int " + name + "(")
        end = source.index("\n}\n", start) + 3
        body = source[start:end]
        if body.count("if (plat->lv_mv_type)") < 1:
            raise ValueError("pinned per-pin GPIO subtype patch anchor changed")
        brace = body.index("{\n") + 2
        body = (body[:brace] + "\tint lv_mv_type = qcom_gpio_is_lv_mv(dev, " + offset_name + ");\n" +
                body[brace:])
        # All local declarations end before the first blank line in this driver.
        declarations = body.index("\n\n", brace)
        body = body[:declarations] + "\n\n\tif (lv_mv_type < 0)\n\t\treturn lv_mv_type;" + body[declarations:]
        body = body.replace("if (plat->lv_mv_type)", "if (lv_mv_type)")
        body = body.replace("if (plat->lv_mv_type && !input)", "if (lv_mv_type && !input)")
        source = source[:start] + body + source[end:]
    return source


def new_phandle(f):
    largest = 0
    offset = 0
    depth = 0
    while offset >= 0 and depth >= 0:
        value = f.getprop(offset, 'phandle', quiet=(libfdt.NOTFOUND,))
        if not isinstance(value, int):
            largest = max(largest, struct.unpack('>I', bytes(value))[0])
        offset, depth = f.next_node(offset, depth)
    if largest >= 0xfffffffe:
        raise ValueError('no free DT phandle')
    return largest + 1


def set_keys_control_tree(f, use_pon_down=False):
    """One source per physical volume key; touch U-Boot control DTB only."""
    # The GPIO button driver does not skip disabled child nodes; when choosing
    # PON down, delete the duplicate GPIO child rather than setting status.
    if use_pon_down:
        f.del_node(f.path_offset('/gpio-keys/vol-down'))
        f.setprop_str(f.path_offset(PON_RESIN), 'status', 'okay')
    else:
        f.setprop_str(f.path_offset(PON_RESIN), 'status', 'disabled')
    for name, pin in [('up', 6), ('down', 7)]:
        if use_pon_down and name == 'down':
            continue
        state_path = f'{GPIO}/vol-{name}-n-state'
        state = f.path_offset(state_path)
        f.setprop_str(state, 'pins', f'gpio{pin}')
        f.setprop_str(f.path_offset(state_path), 'function', 'normal')
        f.setprop(f.path_offset(state_path), 'power-source', struct.pack('>I', 1))
        f.setprop(f.path_offset(state_path), 'input-enable', b'')
        f.setprop(f.path_offset(state_path), 'bias-pull-up', b'')
        value = f.getprop(f.path_offset(state_path), 'phandle', quiet=(libfdt.NOTFOUND,))
        handle = new_phandle(f) if isinstance(value, int) else struct.unpack('>I', bytes(value))[0]
        f.setprop(f.path_offset(state_path), 'phandle', struct.pack('>I', handle))
        button_path = f'/gpio-keys/vol-{name}'
        f.setprop_str(f.path_offset(button_path), 'pinctrl-names', 'default')
        f.setprop(f.path_offset(button_path), 'pinctrl-0', struct.pack('>I', handle))
