/* SPDX-License-Identifier: GPL-2.0-or-later */
#include <assert.h>
#include <errno.h>
#include <stdio.h>
#include <string.h>
/* UFSHCI_REGISTERS */
struct ufs_hba { unsigned int regs[64]; };
static unsigned int writes, delays;
static unsigned int ufshcd_readl(struct ufs_hba *h, unsigned int r) { return h->regs[r/4]; }
static void ufshcd_writel(struct ufs_hba *h, unsigned int v, unsigned int r)
{
    ++writes; h->regs[r/4]=v;
    if (r==REG_CONTROLLER_ENABLE && !v) {
        h->regs[REG_UTP_TRANSFER_REQ_DOOR_BELL/4]=0;
        h->regs[REG_UTP_TASK_REQ_DOOR_BELL/4]=0;
    }
}
static void udelay(unsigned int us) { assert(us==10); ++delays; }
#define CONFIG_XBOOT_UFS_WARM_PROBE 1
#include "xboot_ufs_stop.h"
static void init(struct ufs_hba *h)
{
    memset(h,0,sizeof(*h)); writes=delays=0;
    h->regs[REG_CONTROLLER_ENABLE/4]=1;
    h->regs[REG_CONTROLLER_STATUS/4]=0x10f;
    h->regs[REG_INTERRUPT_ENABLE/4]=1;
    h->regs[REG_UTP_TRANSFER_REQ_LIST_RUN_STOP/4]=1;
    h->regs[REG_UTP_TASK_REQ_LIST_RUN_STOP/4]=1;
}
int main(void)
{
    struct ufs_hba h;
    init(&h); assert(xb_ufs_warm_probe(&h)==0);
    assert(h.regs[REG_CONTROLLER_ENABLE/4]==1 && writes==3 && delays==0);
    init(&h); assert(xb_ufs_stop(&h)==0);
    assert(!h.regs[REG_CONTROLLER_ENABLE/4] && writes==8);
    init(&h); h.regs[REG_UTP_TRANSFER_REQ_DOOR_BELL/4]=1;
    assert(xb_ufs_stop(&h)==-ETIMEDOUT);
    assert(!h.regs[REG_CONTROLLER_ENABLE/4] && delays==1000 && writes==8);
    puts("PASS warm probe and fail-closed cold-stop fallback with fake registers");
}
