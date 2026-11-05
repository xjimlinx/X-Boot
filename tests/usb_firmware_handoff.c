/* Compile the actual handoff and remove code with MMIO/lifecycle spies. */
#include <assert.h>
#include <stdbool.h>
#include <stdint.h>
#include <errno.h>
#include <stdio.h>
typedef uint32_t u32;
#define __iomem
#define CONFIG_IS_ENABLED(x) 1
#define DWC3_GUSB2PHYCFG(n) 0xc200
#define DWC3_GFLADJ 0xc630
#define DWC3_GSNPSID 0xc120
#define DWC3_DCTL 0xc704
#define DWC3_DSTS 0xc70c
#define DWC3_GEVNTCOUNT(n) (0xc40c + 16*(n))
#define DWC3_DCTL_RUN_STOP (1u<<31)
#define DWC3_DSTS_DEVCTRLHLT (1u<<22)
static u32 regs[0x10000/4];
static unsigned reads,writes,stage=9,run_calls,frees;
static bool stop_fails,xboot_fw_usb_hold;
static struct { bool saved; } xboot_qscratch;
struct dwc3 { int dr_mode; } owned;
static struct dwc3 *xboot_fw_usb_dwc;
static u32 readl(void *p) { ++reads; return regs[((uintptr_t)p-0xa600000)/4]; }
static void clrbits_le32(void *p, u32 bits) {
    ++writes; regs[((uintptr_t)p-0xa600000)/4] &= ~bits;
    if (!stop_fails) regs[DWC3_DSTS/4]|=DWC3_DSTS_DEVCTRLHLT;
}
static int xboot_dwc3_gadget_halt(struct dwc3 *dwc) {
    assert(dwc==&owned && xboot_fw_usb_hold);
    clrbits_le32((void *)(uintptr_t)(0xa600000+DWC3_DCTL),DWC3_DCTL_RUN_STOP);
    return stop_fails ? -ETIMEDOUT : 0;
}
#define readl_poll_timeout(p,state,cond,timeout) ((state)=readl(p), (cond)?0:-ETIMEDOUT)
int xboot_usb_phy_last_stage(void) { return stage; }
static void xboot_usb_fw_mark(u32 code) { (void)code; }
static int tstc(void) { return 0; }
static void udelay(unsigned n) { (void)n; }
/* ACTUAL_HANDOFF */
#define USB_DR_MODE_PERIPHERAL 1
#define USB_DR_MODE_HOST 2
#define USB_DR_MODE_OTG 3
#define DWC3_GCTL_PRTCAP_DEVICE 2
static void dwc3_gadget_exit(struct dwc3 *dwc) { (void)dwc; assert(!(regs[DWC3_DCTL/4]&DWC3_DCTL_RUN_STOP)); ++frees; }
static void dwc3_host_exit(struct dwc3 *dwc) { (void)dwc; }
static void dwc3_set_mode(struct dwc3 *dwc,int mode) { (void)dwc; (void)mode; }
static void dwc3_gadget_run(struct dwc3 *dwc) { (void)dwc; ++run_calls; regs[DWC3_DCTL/4] |= DWC3_DCTL_RUN_STOP; }
/* ACTUAL_CORE_EXIT */
int main(void) {
    u32 claims[3];
    struct dwc3 dev={USB_DR_MODE_PERIPHERAL};
    assert(xboot_usb_fw_handoff_prepare(NULL)==-EINVAL && !reads && !writes);
    assert(xboot_usb_fw_handoff_prepare(claims)==-EINVAL && !reads && !writes);
    xboot_qscratch.saved=true; stage=8;
    assert(xboot_usb_fw_handoff_prepare(claims)==-EINVAL && !reads && !writes);
    stage=9;
    assert(xboot_usb_fw_handoff_prepare(claims)==-EINVAL && !reads && !writes);
    xboot_fw_usb_dwc=&owned; regs[DWC3_GSNPSID/4]=0;
    assert(xboot_usb_fw_handoff_prepare(claims)==-ENODEV && !writes);
    regs[DWC3_GSNPSID/4]=0x3331310a;
    regs[DWC3_DCTL/4]=DWC3_DCTL_RUN_STOP; stop_fails=true;
    assert(xboot_usb_fw_handoff_prepare(claims)==-ETIMEDOUT && xboot_fw_usb_hold);
    assert(xboot_usb_fw_handoff_verify()==-EBUSY);
    assert(xboot_usb_fw_handoff_prepare(claims)==-EINVAL); /* Partial stop cannot retry/free. */
    xboot_fw_usb_hold=false; /* Model a fresh boot for the success case. */
    stop_fails=false; regs[DWC3_DCTL/4]=DWC3_DCTL_RUN_STOP;
    regs[DWC3_GUSB2PHYCFG(0)/4]=0x40401448; regs[DWC3_GFLADJ/4]=0x1234;
    assert(xboot_usb_fw_handoff_prepare(claims)==0 && xboot_fw_usb_hold);
    assert(claims[0]==0x40401448 && claims[1]==0x1234 && claims[2]==0x3331310a);
    assert(xboot_usb_fw_handoff_verify()==0);
    dwc3_core_exit_mode(&dev);
    assert(frees==1 && run_calls==0 && xboot_usb_fw_handoff_verify()==0);
    assert(xboot_usb_fw_handoff_prepare(claims)==-EINVAL);
    regs[DWC3_DCTL/4]|=DWC3_DCTL_RUN_STOP;
    assert(xboot_usb_fw_handoff_verify()==-EBUSY);
    regs[DWC3_DCTL/4]=0; xboot_fw_usb_hold=false;
    dwc3_core_exit_mode(&dev); assert(run_calls==1); /* Unchanged ordinary path. */
    puts("USB ownership: precondition/no-MMIO, ID rejection, halt timeout, DMA release ordering, ordinary path passed");
}
