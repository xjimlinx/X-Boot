"""OP8 USB CDC-ACM boot-console patches, derived from the pinned U-Boot tree."""
import struct


def replace_once(source, before, after):
    if source.count(before) != 1:
        raise ValueError("pinned USB console patch anchor changed")
    return source.replace(before, after)


def patch_usb_acm(source):
    source = replace_once(source, '#include <stdio_dev.h>',
                          '#include <stdio_dev.h>\n#include <time.h>')
    source = replace_once(source, '\tu16 handshake_bits;',
                          '\tu16 handshake_bits;\n\tulong dtr_raised_at;')
    source = replace_once(source,
        'static int acm_setup(struct usb_function *f, const struct usb_ctrlrequest *ctrl)',
        '''static void xboot_acm_set_handshake(struct f_acm *f_acm, u16 bits)
{
	/* tty open asserts DTR before userspace can disable the host's ECHO. */
	if ((bits & ACM_CTRL_DTR) && !(f_acm->handshake_bits & ACM_CTRL_DTR))
		f_acm->dtr_raised_at = get_timer(0);
	f_acm->handshake_bits = bits;
}

static int acm_setup(struct usb_function *f, const struct usb_ctrlrequest *ctrl)''')
    source = replace_once(source, '\t\tf_acm->handshake_bits = w_value;',
                          '\t\txboot_acm_set_handshake(f_acm, w_value);')
    # Upstream waits indefinitely for a terminal. A boot menu must also work
    # with no cable, and survive a host that stops consuming USB IN transfers.
    start = source.index("static void __acm_tx(struct f_acm *f_acm)")
    end = source.index("static int acm_add(struct usb_configuration *c)", start)
    source = source[:start] + '''static void __acm_tx(struct f_acm *f_acm)
{
	int len, ret;

	/* One packet per poll; never wait for a computer or USB completion. */
	dm_usb_gadget_handle_interrupts(f_acm->udc);
	if (!f_acm->connected || !f_acm->req_in || !f_acm->tx_on ||
	    !(f_acm->handshake_bits & ACM_CTRL_DTR) ||
	    get_timer(f_acm->dtr_raised_at) < 50)
		return;
	len = buf_pop(&f_acm->tx_buf, f_acm->req_in->buf, REQ_SIZE_MAX);
	if (!len)
		return;
	f_acm->req_in->length = len;
	/* Set before queue: some controllers complete a transfer immediately. */
	f_acm->tx_on = false;
	ret = usb_ep_queue(f_acm->ep_in, f_acm->req_in, 0);
	if (ret)
		f_acm->tx_on = true;
}

''' + source[end:]
    source = replace_once(source,
        "\tdm_usb_gadget_handle_interrupts(f_acm->udc);\n\n\treturn (f_acm->rx_buf.size > 0);",
        "\tif (!f_acm)\n\t\treturn 0;\n\t__acm_tx(f_acm);\n\n\treturn (f_acm->rx_buf.size > 0);")
    source = replace_once(source,
        "\twhile (!acm_connected(dev)) {\n\t\tif (ctrlc())\n\t\t\treturn -ECANCELED;\n\n\t\tschedule();\n\t}",
        "\t/* Enumeration progresses through stdio polling; no PC is required. */\n\tdm_usb_gadget_handle_interrupts(udc);")
    source = replace_once(source, "\tret = g_dnl_register(\"usb_serial_acm\");\n\tif (ret)\n\t\treturn ret;",
        "\tg_dnl_set_product(\"X-Boot USB command console\");\n\tret = g_dnl_register(\"usb_serial_acm\");\n\tif (ret) {\n\t\tudc_device_put(udc);\n\t\treturn ret;\n\t}")
    source = replace_once(source, "\telse\n\t\treturn -ENODEV;\n\n\t/* Enumeration",
        "\telse {\n\t\tg_dnl_unregister();\n\t\tudc_device_put(udc);\n\t\treturn -ENODEV;\n\t}\n\n\t/* Enumeration")
    source = replace_once(source, "/* STDIO */", """/* STDIO */
static int xboot_acm_stop_result;
static int xboot_acm_start_result;
void xboot_usb_acm_retry(void);
void xboot_usb_acm_retry(void)
{
	xboot_acm_start_result = 0;
}
int xboot_usb_acm_last_start(void);
int xboot_usb_acm_last_start(void)
{
	return xboot_acm_start_result;
}
int xboot_usb_acm_last_stop(void);
int xboot_usb_acm_last_stop(void)
{
	return xboot_acm_stop_result;
}
""")
    source = replace_once(source,
        "static int acm_stdio_stop(struct stdio_dev *dev)\n{\n\tg_dnl_unregister();\n\tg_dnl_clear_detach();\n\tdev->priv = NULL;\n\n\treturn 0;\n}",
        """static int acm_stdio_stop(struct stdio_dev *dev)
{
	struct f_acm *f_acm = stdio_to_acm(dev);
	struct udevice *udc;

	if (!f_acm)
		return xboot_acm_stop_result;
	udc = f_acm->udc;
	/* Clear the stdio pointer before unbind frees the function. */
	dev->priv = NULL;
	g_dnl_unregister();
	g_dnl_clear_detach();
	xboot_acm_stop_result = udc_device_put(udc);
	return xboot_acm_stop_result;
}""")
    source = replace_once(source,
        "\tf_acm->tx_on = true;\n}\n\nstatic void acm_rx_complete",
        "\t(void)ep;\n\t/* Endpoint disable gives requests back with -ESHUTDOWN. */\n"
        "\tf_acm->tx_on = !req->status && f_acm->connected;\n}\n\nstatic void acm_rx_complete")
    source = replace_once(source,
        "\tbuf_push(&f_acm->rx_buf, req->buf, req->actual);\n\n\t/* Queue RX req again */",
        "\t/* Never requeue shutdown/error givebacks: DWC3 is draining the list. */\n"
        "\tif (req->status || !f_acm->connected || xboot_usb_fw_handoff_active())\n\t\treturn;\n\n"
        "\tbuf_push(&f_acm->rx_buf, req->buf, req->actual);\n\n\t/* Queue RX req again */")
    source = replace_once(source,
        "static void acm_disable(struct usb_function *f)\n{\n\tstruct f_acm *f_acm = func_to_acm(f);",
        "static void acm_disable(struct usb_function *f)\n{\n\tstruct f_acm *f_acm = func_to_acm(f);\n\n\tf_acm->connected = false;\n\tf_acm->tx_on = false;\n\tf_acm->handshake_bits = 0;")
    # Console multiplexing may briefly retain the device during a failed boot.
    source = replace_once(source, "\tchar c;\n\n\t/* Wait for a character",
        "\tchar c;\n\n\tif (!f_acm)\n\t\treturn -ENODEV;\n\t/* Wait for a character")
    source = replace_once(source, "\tif (c == '\\n')\n\t\tbuf_push", "\tif (!f_acm)\n\t\treturn;\n\tif (c == '\\n')\n\t\tbuf_push")
    source = replace_once(source, "\twhile (*str) {", "\tif (!f_acm)\n\t\treturn;\n\twhile (*str) {")
    # ACM is optional: an unavailable PHY must not discard the complete mux
    # containing physical keys and the framebuffer. An inactive stdio device
    # safely ignores I/O; its separate status reports the actual USB failure.
    start = source.index('static int acm_stdio_start(')
    end = source.index('\n}\n', start) + 3
    body = source[start:end]
    body = replace_once(body, '\t\tpr_err("USB init failed: %d\\n", ret);\n\t\treturn ret;',
                        '\t\tpr_err("USB init failed: %d\\n", ret);\n'
                        '\t\txboot_acm_start_result = ret;\n\t\treturn 0;')
    body = replace_once(body, '\t\tudc_device_put(udc);\n\t\treturn ret;',
                        '\t\tudc_device_put(udc);\n\t\txboot_acm_start_result = ret;\n\t\treturn 0;')
    body = replace_once(body, '\t\treturn -ENODEV;',
                        '\t\txboot_acm_start_result = -ENODEV;\n\t\treturn 0;')
    body = replace_once(body, '\t/* Enumeration progresses',
                        '\txboot_acm_start_result = 0;\n\t/* Enumeration progresses')
    body = replace_once(body, '\tret = udc_device_get_by_index(0, &udc);',
                        '\t/* Keep a failed optional device inert across menu mux changes. */\n'
                        '\tif (xboot_acm_start_result)\n\t\treturn 0;\n'
                        '\tret = udc_device_get_by_index(0, &udc);')
    source = source[:start] + body + source[end:]
    source = replace_once(source, '#include <time.h>', '#include <time.h>\n#if CONFIG_IS_ENABLED(CMD_XBOOT) && CONFIG_IS_ENABLED(USB_DWC3_GENERIC)\nextern bool xboot_usb_fw_handoff_active(void);\n#else\nstatic bool xboot_usb_fw_handoff_active(void) { return false; }\n#endif')
    source = replace_once(source, '\tdm_usb_gadget_handle_interrupts(f_acm->udc);',
        '\tif (xboot_usb_fw_handoff_active())\n\t\treturn;\n\tdm_usb_gadget_handle_interrupts(f_acm->udc);')
    return source


def set_usb_console_tree(f):
    """Modify U-Boot's control tree only, never the Linux/Android payload DTB."""
    paths = {"glue": "/soc@0/usb@a6f8800", "dwc3": "/soc@0/usb@a6f8800/usb@a600000",
             "hsphy": "/soc@0/phy@88e3000"}
    # Resolve again after each property change; libfdt offsets can shift.
    phandle = bytes(f.getprop(f.path_offset(paths["hsphy"]), "phandle"))
    if len(phandle) != 4 or not struct.unpack(">I", phandle)[0]:
        raise ValueError("OP8 USB2 PHY phandle missing")
    for name in paths:
        f.setprop_str(f.path_offset(paths[name]), "status", "okay")
    f.setprop(f.path_offset(paths["glue"]), "qcom,select-utmi-as-pipe-clk", b"")
    f.setprop_str(f.path_offset(paths["dwc3"]), "dr_mode", "peripheral")
    f.setprop_str(f.path_offset(paths["dwc3"]), "maximum-speed", "high-speed")
    f.setprop(f.path_offset(paths["dwc3"]), "phys", phandle)
    f.setprop_str(f.path_offset(paths["dwc3"]), "phy-names", "usb2-phy")


def patch_dwc3_qscratch(source):
    """Record and restore only the QCOM glue bits changed for the USB console."""
    anchor = 'static void dwc3_qcom_vbus_override_enable(void __iomem *qscratch_base, bool enable)'
    addition = '''#if CONFIG_IS_ENABLED(CMD_XBOOT)
static struct {
	void __iomem *base;
	u32 general, hs, ss;
	bool saved;
} xboot_qscratch;

int xboot_usb_qscratch_state(bool restore);
int xboot_usb_qscratch_state(bool restore)
{
	u32 general, hs, ss;

	if (!xboot_qscratch.saved) {
		puts("X-Boot USB: QSCRATCH snapshot unavailable (controller never configured)\\n");
		return 0;
	}
	general = readl(xboot_qscratch.base + QSCRATCH_GENERAL_CFG);
	hs = readl(xboot_qscratch.base + QSCRATCH_HS_PHY_CTRL);
	ss = readl(xboot_qscratch.base + QSCRATCH_SS_PHY_CTRL);
	printf("X-Boot USB: QSCRATCH saved general=%08x hs=%08x ss=%08x\\n",
	       xboot_qscratch.general, xboot_qscratch.hs, xboot_qscratch.ss);
	printf("X-Boot USB: QSCRATCH current general=%08x hs=%08x ss=%08x\\n",
	       general, hs, ss);
	if (!restore)
		return 0;
	/* The gadget must be stopped before restoring the clock source. */
	clrsetbits_le32(xboot_qscratch.base + QSCRATCH_GENERAL_CFG,
		       PIPE_UTMI_CLK_SEL | PIPE3_PHYSTATUS_SW | PIPE_UTMI_CLK_DIS,
		       xboot_qscratch.general & (PIPE_UTMI_CLK_SEL |
			PIPE3_PHYSTATUS_SW | PIPE_UTMI_CLK_DIS));
	clrsetbits_le32(xboot_qscratch.base + QSCRATCH_HS_PHY_CTRL,
		       UTMI_OTG_VBUS_VALID | SW_SESSVLD_SEL,
		       xboot_qscratch.hs & (UTMI_OTG_VBUS_VALID | SW_SESSVLD_SEL));
	clrsetbits_le32(xboot_qscratch.base + QSCRATCH_SS_PHY_CTRL,
		       LANE0_PWR_PRESENT, xboot_qscratch.ss & LANE0_PWR_PRESENT);
	/* Complete posted writes before the selected kernel uses this controller. */
	readl(xboot_qscratch.base + QSCRATCH_GENERAL_CFG);
	puts("X-Boot USB: QSCRATCH console changes restored\\n");
	return 0;
}
#endif

'''
    source = replace_once(source, anchor, addition + anchor)
    anchor = '\tif (dev_read_bool(dev, "qcom,select-utmi-as-pipe-clk"))\n'
    addition = '''#if CONFIG_IS_ENABLED(CMD_XBOOT)
	/* Snapshot after clocks/reset are ready, before changing the QCOM glue. */
	if (!xboot_qscratch.saved) {
		xboot_qscratch.base = qscratch_base;
		xboot_qscratch.general = readl(qscratch_base + QSCRATCH_GENERAL_CFG);
		xboot_qscratch.hs = readl(qscratch_base + QSCRATCH_HS_PHY_CTRL);
		xboot_qscratch.ss = readl(qscratch_base + QSCRATCH_SS_PHY_CTRL);
		xboot_qscratch.saved = true;
	}
#endif

'''
    source = replace_once(source, anchor, addition + anchor)
    source = replace_once(source, 'static int dwc3_generic_probe(struct udevice *dev,',
        '#if CONFIG_IS_ENABLED(CMD_XBOOT)\n'
        'static void dwc3_qcom_glue_configure(struct udevice *dev, int index,\n'
        '\t\t\t\t     enum usb_dr_mode mode);\n'
        '#endif\n\nstatic int dwc3_generic_probe(struct udevice *dev,')
    # Removing a UDC leaves its parent glue active. Reapply the console mux
    # before PHY/core startup on every child probe, including USB resume.
    source = replace_once(source, '\tdwc3->dev = dev;\n',
        '#if CONFIG_IS_ENABLED(CMD_XBOOT)\n'
        '\tif (device_is_compatible(dev->parent, "qcom,dwc3"))\n'
        '\t\tdwc3_qcom_glue_configure(dev->parent, 0, mode);\n'
        '#endif\n\n\tdwc3->dev = dev;\n')
    return patch_firmware_usb_handoff(source)


def patch_firmware_usb_handoff(source):
    """Opt-in firmware ownership transfer: halt DMA, retain powered USB2 PHY."""
    source = replace_once(source, '#include "gadget.h"', '#include "gadget.h"\n#include <linux/iopoll.h>\n#include <console.h>\n#if CONFIG_IS_ENABLED(CMD_XBOOT)\nstatic bool xboot_fw_usb_hold;\nstatic struct dwc3 *xboot_fw_usb_dwc;\nextern int xboot_dwc3_gadget_halt(struct dwc3 *dwc);\nextern void xboot_usb_fw_mark(u32 code);\n#endif')
    source = replace_once(source, '\treturn 0;\n}\n\nstatic int dwc3_generic_remove',
        '#if CONFIG_IS_ENABLED(CMD_XBOOT)\n'
        '\tif (plat->base == 0x0a600000 && mode == USB_DR_MODE_PERIPHERAL &&\n'
        '\t    device_is_compatible(dev->parent, "qcom,dwc3"))\n'
        '\t\txboot_fw_usb_dwc = dwc3;\n#endif\n'
        '\treturn 0;\n}\n\nstatic int dwc3_generic_remove')
    source = replace_once(source, '\tdwc3_remove(dwc3);',
        '\tdwc3_remove(dwc3);\n#if CONFIG_IS_ENABLED(CMD_XBOOT)\n'
        '\tif (xboot_fw_usb_dwc == dwc3)\n\t\txboot_fw_usb_dwc = NULL;\n#endif')
    source = replace_once(source, '\tdwc3_shutdown_phy(dev, &priv->phys);',
        '#if CONFIG_IS_ENABLED(CMD_XBOOT)\n\tif (!xboot_fw_usb_hold)\n#endif\n\t\tdwc3_shutdown_phy(dev, &priv->phys);')
    source = replace_once(source, 'int dwc3_glue_remove(struct udevice *dev)\n{\n\tstruct dwc3_glue_data *glue = dev_get_plat(dev);',
        'int dwc3_glue_remove(struct udevice *dev)\n{\n\tstruct dwc3_glue_data *glue = dev_get_plat(dev);\n#if CONFIG_IS_ENABLED(CMD_XBOOT)\n\tif (xboot_fw_usb_hold)\n\t\treturn 0; /* Explicit firmware consumer owns retained resources. */\n#endif')
    anchor = 'int xboot_usb_qscratch_state(bool restore)\n{\n\tu32 general, hs, ss;'
    source = replace_once(source, anchor, anchor + '\n\tif (restore && xboot_fw_usb_hold) {\n\t\tputs("X-Boot USB: powered USB2 resources held for firmware; DMA halted\\n");\n\t\treturn 0;\n\t}')
    anchor = 'int xboot_usb_qscratch_state(bool restore);'
    addition = '''bool xboot_usb_fw_handoff_active(void);
bool xboot_usb_fw_handoff_active(void)
{
	return xboot_fw_usb_hold;
}
int xboot_usb_fw_handoff_verify(void);
int xboot_usb_fw_handoff_verify(void)
{
	void __iomem *base = (void __iomem *)0x0a600000UL;
	if (!xboot_fw_usb_hold ||
	    (readl(base + DWC3_DCTL) & DWC3_DCTL_RUN_STOP) ||
	    !(readl(base + DWC3_DSTS) & DWC3_DSTS_DEVCTRLHLT))
		return -EBUSY;
	return 0;
}
int xboot_usb_fw_handoff_prepare(u32 claim[3]);
int xboot_usb_fw_handoff_prepare(u32 claim[3])
{
#if CONFIG_IS_ENABLED(PHY_QCOM_USB_SNPS_FEMTO_V2)
	void __iomem *base = (void __iomem *)0x0a600000UL;
	int ret;
	int xboot_usb_phy_last_stage(void);

	if (!claim || xboot_fw_usb_hold || !xboot_fw_usb_dwc || !xboot_qscratch.saved ||
	    xboot_usb_phy_last_stage() != 9)
		return -EINVAL;
	/* USB console owns this initialized OP8 controller; no unpowered probe. */
	claim[0] = readl(base + DWC3_GUSB2PHYCFG(0));
	claim[1] = readl(base + DWC3_GFLADJ);
	claim[2] = readl(base + DWC3_GSNPSID);
	if ((claim[2] & 0xffff0000) != 0x55330000 &&
	    (claim[2] & 0xffff0000) != 0x33310000)
		return -ENODEV;
	printf("X-Boot USB claim: PHYCFG=%08x GFLADJ=%08x ID=%08x DCTL=%08x DSTS=%08x\\n",
	       claim[0], claim[1], claim[2], readl(base + DWC3_DCTL), readl(base + DWC3_DSTS));
	/* Finish buffered console output before stopping this transport. */
	for (int i = 0; i < 100; i++) { tstc(); udelay(1000); }
	xboot_usb_fw_mark(0xA1);
	/* Freeze console I/O before ending transfers; keep DMA buffers owned even
	 * on a partial stop failure. Never resume/free that uncertain context.
	 */
	xboot_fw_usb_hold = true;
	ret = xboot_dwc3_gadget_halt(xboot_fw_usb_dwc);
	if (ret) {
		printf("X-Boot USB halt failed: ret=%d DCTL=%08x DSTS=%08x events=%08x\\n",
		       ret, readl(base + DWC3_DCTL), readl(base + DWC3_DSTS),
		       readl(base + DWC3_GEVNTCOUNT(0)));
		return ret;
	}
	xboot_usb_fw_mark(0xA2);
	return 0;
#else
	return -ENOSYS;
#endif
}

'''
    return replace_once(source, anchor, addition + anchor)


def patch_dwc3_firmware_gadget(source):
    source = replace_once(source, '#include "gadget.h"',
        '#include "gadget.h"\n#if CONFIG_IS_ENABLED(CMD_XBOOT) && CONFIG_IS_ENABLED(USB_DWC3_GENERIC)\n'
        'extern bool xboot_usb_fw_handoff_active(void);\n#endif')
    anchor = '\tcase DWC3_DEPEVT_XFERNOTREADY:\n'
    source = replace_once(source, anchor, anchor +
        '#if CONFIG_IS_ENABLED(CMD_XBOOT) && CONFIG_IS_ENABLED(USB_DWC3_GENERIC)\n'
        '\t\tif (xboot_usb_fw_handoff_active())\n\t\t\treturn; /* Quiescing: no new data transfer. */\n#endif\n')
    anchor = '\tswitch (event->type) {\n\tcase DWC3_DEVICE_EVENT_DISCONNECT:'
    source = replace_once(source, anchor,
        '#if CONFIG_IS_ENABLED(CMD_XBOOT) && CONFIG_IS_ENABLED(USB_DWC3_GENERIC)\n'
        '\tif (xboot_usb_fw_handoff_active())\n\t\treturn; /* Keep function buffers until proven halt. */\n#endif\n' + anchor)
    return source + '\n#include "xboot_dwc3_halt.h"\n'


def patch_dwc3_firmware_core(source):
    # Upstream remove deliberately restarts the peripheral to suspend its PHY.
    # That is unsafe after this explicit handoff has halted DMA: gadget buffers
    # were already freed, and event buffers are freed next. Preserve the normal
    # path, but never restart a controller whose resources are being transferred.
    source = replace_once(source, 'static void dwc3_gadget_run(struct dwc3 *dwc)',
        '#if CONFIG_IS_ENABLED(CMD_XBOOT) && CONFIG_IS_ENABLED(USB_DWC3_GENERIC)\n'
        'extern bool xboot_usb_fw_handoff_active(void);\n#endif\n\n'
        'static void dwc3_gadget_run(struct dwc3 *dwc)')
    return replace_once(source, '\tdwc3_gadget_run(dwc);',
        '#if CONFIG_IS_ENABLED(CMD_XBOOT) && CONFIG_IS_ENABLED(USB_DWC3_GENERIC)\n'
        '\tif (!xboot_usb_fw_handoff_active())\n#endif\n'
        '\t\tdwc3_gadget_run(dwc);')
