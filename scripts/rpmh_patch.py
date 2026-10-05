"""Real OP8 USB RPMh providers and synchronous, bounded RSC completion."""
from usb_console import replace_once


def patch_pm8150_usb_supplies(source):
    return replace_once(source,
        'static const struct rpmh_vreg_init_data pm8150_vreg_data[] = {\n',
        'static const struct rpmh_vreg_init_data pm8150_vreg_data[] = {\n'
        '\tRPMH_VREG("ldo2",   "ldo%s2",  &pmic5_pldo,    "vdd-l2-l10"),\n'
        '\tRPMH_VREG("ldo5",   "ldo%s5",  &pmic5_nldo,    "vdd-l3-l4-l5-l18"),\n'
        '\tRPMH_VREG("ldo12",  "ldo%s12", &pmic5_pldo_lv, "vdd-l7-l12-l14-l15"),\n')


def patch_rpmh_clock_stub(source):
    return replace_once(source, '\t{ .compatible = "qcom,sm8250-rpmh-clk" },\n', '')


def patch_rpmh_sync(source):
    return replace_once(source, '\tret = __rpmh_write(dev, state, &rpm_msg);',
                        '\t/* rpmh_write is synchronous, including every command ACK. */\n'
                        '\trpm_msg.msg.wait_for_compl = 1;\n'
                        '\tret = __rpmh_write(dev, state, &rpm_msg);')


def patch_rpmh_rsc(source):
    source = replace_once(source, 'static void write_tcs_reg_sync(', 'static int write_tcs_reg_sync(')
    source = replace_once(source, '\t\tif (readl(tcs_reg_addr(drv, reg, tcs_id)) == data)\n\t\t\treturn;',
                          '\t\tif (readl(tcs_reg_addr(drv, reg, tcs_id)) == data)\n\t\t\treturn 0;')
    anchor = '\tpr_err("%s: error writing %#x to %d:%#x\\n", drv->name,\n\t       data, tcs_id, reg);\n}'
    source = replace_once(source, anchor, anchor[:-2] + '\n\treturn -ETIMEDOUT;\n}')
    source = replace_once(source, '\tu32 cmd_msgid = CMD_MSGID_LEN | CMD_MSGID_WRITE;',
                          '\tu32 cmd_msgid = CMD_MSGID_LEN | CMD_MSGID_WRITE |\n'
                          '\t\t(msg->wait_for_compl ? CMD_MSGID_RESP_REQ : 0);')
    start = source.index('static void __tcs_set_trigger(')
    end = source.index('\n}\n', start) + 3
    body = source[start:end].replace('static void', 'static int', 1)
    body = body.replace('\tu32 enable;', '\tu32 enable;\n\tint ret;')
    body = body.replace('write_tcs_reg_sync(drv, reg, tcs_id, enable);',
                        'ret = write_tcs_reg_sync(drv, reg, tcs_id, enable);\n'
                        '\tif (ret)\n\t\treturn ret;')
    body = body.replace('\t\tret = write_tcs_reg_sync(drv, reg, tcs_id, enable);\n\tif (ret)\n\t\treturn ret;',
                        '\t\tret = write_tcs_reg_sync(drv, reg, tcs_id, enable);\n\t\tif (ret)\n\t\t\treturn ret;')
    body = body[:-2] + '\treturn 0;\n}\n'
    source = source[:start] + body + source[end:]
    start = source.index('int rpmh_rsc_send_data(')
    end = source.index('\n}\n', start) + 3
    source = source[:start] + '''int rpmh_rsc_send_data(struct rsc_drv *drv, const struct tcs_request *msg)
{
	struct tcs_group *tcs = get_tcs_for_msg(drv, msg);
	int tcs_id, elapsed, ret;
	u32 irq_bit;

	if (IS_ERR(tcs))
		return PTR_ERR(tcs);
	if (!tcs->num_tcs || !msg->num_cmds || msg->num_cmds > tcs->ncpt)
		return -EINVAL;
	tcs_id = tcs->offset;
	if (tcs_id >= 32 || test_bit(tcs_id, drv->tcs_in_use))
		return -EBUSY;
	irq_bit = BIT(tcs_id);
	ret = __tcs_set_trigger(drv, tcs_id, false);
	if (ret)
		return ret;
	/* Clear stale completion before issuing commands to this exact TCS. */
	writel_relaxed(irq_bit, drv->tcs_base + drv->regs[RSC_DRV_IRQ_CLEAR]);
	write_tcs_reg(drv, drv->regs[RSC_DRV_CMD_ENABLE], tcs_id, 0);
	tcs->req[0] = msg;
	generic_set_bit(tcs_id, drv->tcs_in_use);
	__tcs_buffer_write(drv, tcs_id, 0, msg);
	ret = __tcs_set_trigger(drv, tcs_id, true);
	if (ret)
		goto unfinished;
	for (elapsed = 0; elapsed < USEC_PER_SEC; ++elapsed) {
		if (readl_relaxed(drv->tcs_base + drv->regs[RSC_DRV_IRQ_STATUS]) & irq_bit)
			break;
		udelay(1);
	}
	if (elapsed == USEC_PER_SEC) {
		printf("X-Boot RPMh: TCS%d resource=%08x ACK timeout status=%08x\\n",
		       tcs_id, msg->cmds[0].addr,
		       read_tcs_cmd(drv, drv->regs[RSC_DRV_CMD_STATUS], tcs_id, 0));
		ret = -ETIMEDOUT;
		goto unfinished;
	}
	/* Same reclamation sequence as Linux's tcs_tx_done interrupt handler. */
	ret = __tcs_set_trigger(drv, tcs_id, false);
	if (ret)
		goto unfinished;
	write_tcs_reg(drv, drv->regs[RSC_DRV_CMD_ENABLE], tcs_id, 0);
	writel_relaxed(irq_bit, drv->tcs_base + drv->regs[RSC_DRV_IRQ_CLEAR]);
	generic_clear_bit(tcs_id, drv->tcs_in_use);
	tcs->req[0] = NULL;
	return 0;
unfinished:
	/* Keep the TCS busy: do not overwrite an uncompleted hardware request.
	 * Drop its stack pointer since no interrupt handler is installed here. */
	tcs->req[0] = NULL;
	return ret;
}
''' + source[end:]
    return source
