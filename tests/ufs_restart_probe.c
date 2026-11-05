/* SPDX-License-Identifier: GPL-2.0-or-later */
#include <assert.h>
#include <errno.h>
#include <stdio.h>
#include <string.h>
/* UFSHCI_REGISTERS */
struct ufs_hba { unsigned int regs[64]; };
enum fault { NONE, HCE_TIMEOUT, UIC_NOT_READY, UIC_TIMEOUT, UIC_ERROR,
             DEVICE_ABSENT, QUEUE_STARTED, BAD_UIC_RESULT, FINAL_STOP_TIMEOUT,
             WRONG_REVISION, WARM_BUSY, INITIAL_STOP_TIMEOUT, PRE_LINK_ERROR, LINE_RESET, LINE_RESET_DL, NOP_ERROR };
static enum fault fault;
static struct ufs_hba *active;
static unsigned int starts, stops, commands, delays, stabilization;

static unsigned int ufshcd_readl(struct ufs_hba *h, unsigned int r)
{
    assert(r % 4 == 0 && r < sizeof(h->regs));
    return h->regs[r / 4];
}
static void ufshcd_writel(struct ufs_hba *h, unsigned int v, unsigned int r)
{
    /* Independently enforce the trial's entire MMIO write surface. */
    switch (r) {
    case REG_INTERRUPT_ENABLE:
    case REG_UTP_TRANSFER_REQ_LIST_RUN_STOP:
    case REG_UTP_TASK_REQ_LIST_RUN_STOP:
        assert(v == 0); h->regs[r / 4] = 0; break;
    case REG_CONTROLLER_ENABLE:
        assert(v <= 1);
        if (v) {
            assert(stops == 1 && starts == 0);
            assert(!h->regs[REG_UTP_TRANSFER_REQ_LIST_RUN_STOP / 4]);
            assert(!h->regs[REG_UTP_TASK_REQ_LIST_RUN_STOP / 4]);
            starts++;
            /* Model the HCE 1->0->1 initialization interval. */
            h->regs[r / 4] = 0;
        } else {
            stops++;
            if ((fault == FINAL_STOP_TIMEOUT && stops == 2) ||
                fault == INITIAL_STOP_TIMEOUT)
                break;
            h->regs[r / 4] = 0;
            h->regs[REG_CONTROLLER_STATUS / 4] = 0;
            h->regs[REG_UTP_TRANSFER_REQ_DOOR_BELL / 4] = 0;
            h->regs[REG_UTP_TASK_REQ_DOOR_BELL / 4] = 0;
        }
        break;
    case REG_INTERRUPT_STATUS: /* Actual W1C semantics. */
        h->regs[r / 4] &= ~v; break;
    case REG_UIC_COMMAND_ARG_1:
    case REG_UIC_COMMAND_ARG_2:
    case REG_UIC_COMMAND_ARG_3:
        assert(v == 0); h->regs[r / 4] = v; break;
    case REG_UIC_COMMAND:
        assert(v == 0x16 && starts == 1 && stabilization == 1);
        assert(h->regs[REG_CONTROLLER_STATUS / 4] & 8);
        assert(!h->regs[REG_INTERRUPT_ENABLE / 4]);
        commands++;
        if (fault != UIC_TIMEOUT) {
            h->regs[REG_INTERRUPT_STATUS / 4] = 0x400;
            h->regs[REG_UIC_COMMAND_ARG_2 / 4] = fault == BAD_UIC_RESULT ? 1 : 0;
            h->regs[REG_CONTROLLER_STATUS / 4] = fault == DEVICE_ABSENT ? 8 : 0x10f;
            if (fault == UIC_ERROR || fault == LINE_RESET || fault == LINE_RESET_DL)
                h->regs[REG_INTERRUPT_STATUS / 4] |= 4;
            if (fault == LINE_RESET || fault == LINE_RESET_DL)
                h->regs[REG_UIC_ERROR_CODE_PHY_ADAPTER_LAYER / 4] = 0x80000010;
            if (fault == LINE_RESET_DL)
                h->regs[REG_UIC_ERROR_CODE_DATA_LINK_LAYER / 4] = 0x80000001;
        }
        break;
    default:
        /* Descriptor bases, doorbells, PHY and vendor registers are forbidden. */
        assert(0);
    }
}
static void udelay(unsigned int us)
{
    assert(us == 10 || us == 1000);
    if (us == 1000) {
        assert(starts == 1); stabilization++;
        if (fault != HCE_TIMEOUT) {
            active->regs[REG_CONTROLLER_ENABLE / 4] = 1;
            active->regs[REG_CONTROLLER_STATUS / 4] = fault == UIC_NOT_READY ? 0 : 8;
        }
        if (fault == QUEUE_STARTED)
            active->regs[REG_UTP_TRANSFER_REQ_LIST_RUN_STOP / 4] = 1;
    } else delays++;
}
#ifdef CONFIG_XBOOT_UFS_QCOM_RESTART_PROBE
static int xb_ufs_restart_pre_link(struct ufs_hba *h)
{
    assert(starts == 1 && stabilization == 1);
    assert(h->regs[REG_CONTROLLER_ENABLE / 4] == 1);
    assert(h->regs[REG_CONTROLLER_STATUS / 4] & 8);
    assert(!h->regs[REG_UTP_TRANSFER_REQ_LIST_RUN_STOP / 4]);
    return fault == PRE_LINK_ERROR ? -EIO : 0;
}
#endif
#ifdef CONFIG_XBOOT_UFS_NOP_RESTART_PROBE
static int xboot_ufs_verify_nop(struct ufs_hba *h)
{
    assert(starts == 1 && commands == 1);
    assert(h->regs[REG_INTERRUPT_STATUS / 4] == 0);
    assert(h->regs[REG_INTERRUPT_ENABLE / 4] == 0);
    assert(h->regs[REG_UTP_TRANSFER_REQ_LIST_RUN_STOP / 4] == 0);
    return fault == NOP_ERROR ? -ETIMEDOUT : 0;
}
#endif
#define CONFIG_XBOOT_UFS_WARM_PROBE 1
#define CONFIG_XBOOT_UFS_GENERIC_RESTART_PROBE 1
#include "xboot_ufs_stop.h"

static void run(enum fault f, int expected, unsigned int expected_starts,
                unsigned int expected_commands)
{
    struct ufs_hba h = {0};
    active = &h; fault = f;
    starts = stops = commands = delays = stabilization = 0;
    h.regs[0xe4 / 4] = f == WRONG_REVISION ? 0x30000000 : 0x40020000;
    h.regs[REG_UFS_VERSION / 4] = 0x300;
    h.regs[REG_CONTROLLER_CAPABILITIES / 4] = 0x1587031f;
    h.regs[REG_CONTROLLER_ENABLE / 4] = 1;
    h.regs[REG_CONTROLLER_STATUS / 4] = 0x10f;
    h.regs[REG_UTP_TRANSFER_REQ_LIST_RUN_STOP / 4] = 1;
    h.regs[REG_UTP_TASK_REQ_LIST_RUN_STOP / 4] = 1;
    h.regs[REG_INTERRUPT_ENABLE / 4] = 0x70ef5;
    if (f == WARM_BUSY) h.regs[REG_UTP_TRANSFER_REQ_DOOR_BELL / 4] = 1;
    assert(xb_ufs_stop(&h) == expected);
    assert(starts == expected_starts && commands == expected_commands);
    assert(!h.regs[REG_CONTROLLER_ENABLE / 4] || f == FINAL_STOP_TIMEOUT ||
           f == INITIAL_STOP_TIMEOUT);
    assert(!h.regs[REG_UTP_TRANSFER_REQ_LIST_RUN_STOP / 4]);
    assert(!h.regs[REG_UTP_TASK_REQ_LIST_RUN_STOP / 4]);
    assert(!h.regs[REG_INTERRUPT_ENABLE / 4]);
    if (f == HCE_TIMEOUT || f == UIC_NOT_READY || f == UIC_TIMEOUT)
        assert(delays == 300000);
    if (f == WARM_BUSY || f == INITIAL_STOP_TIMEOUT || f == FINAL_STOP_TIMEOUT)
        assert(delays == 1000);
}
int main(void)
{
    run(NONE, 0, 1, 1);
    run(HCE_TIMEOUT, -ETIMEDOUT, 1, 0);
    run(UIC_NOT_READY, -ETIMEDOUT, 1, 0);
    run(UIC_TIMEOUT, -ETIMEDOUT, 1, 1);
    run(UIC_ERROR, -EIO, 1, 1);
    run(DEVICE_ABSENT, -EIO, 1, 1);
    run(QUEUE_STARTED, -EIO, 1, 0);
    run(BAD_UIC_RESULT, -EIO, 1, 1);
    run(FINAL_STOP_TIMEOUT, -ETIMEDOUT, 1, 1);
    run(WRONG_REVISION, -EIO, 0, 0);
    run(WARM_BUSY, -ETIMEDOUT, 0, 0);
    run(INITIAL_STOP_TIMEOUT, -ETIMEDOUT, 0, 0);
#ifdef CONFIG_XBOOT_UFS_QCOM_RESTART_PROBE
    run(PRE_LINK_ERROR, -EIO, 1, 0);
#endif
#ifdef CONFIG_XBOOT_UFS_NOP_RESTART_PROBE
    run(LINE_RESET, 0, 1, 1);
    run(LINE_RESET_DL, -EIO, 1, 1);
    run(NOP_ERROR, -ETIMEDOUT, 1, 1);
#else
    run(LINE_RESET, -EIO, 1, 1);
#endif
    puts("PASS bounded standard HCE/link restart, no DMA and full-stop failure paths");
}
