/* Exercise the actual stop helper with a pending-event-dependent controller. */
#include <assert.h>
#include <errno.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
typedef uint32_t u32;
#define CONFIG_IS_ENABLED(x) 1
#define DWC3_GUSB2PHYCFG(n) 0
#define DWC3_DCTL 1
#define DWC3_DSTS 2
#define DWC3_GEVNTCOUNT(n) (3+(n))
#define DWC3_GEVNTCOUNT_MASK 0xffff
#define DWC3_EVENT_PENDING 1
#define DWC3_GUSB2PHYCFG_SUSPHY (1u<<6)
#define DWC3_GUSB2PHYCFG_ENBLSLPM (1u<<8)
#define DWC3_DCTL_RUN_STOP (1u<<31)
#define DWC3_DCTL_KEEP_CONNECT (1u<<19)
#define DWC3_DSTS_DEVCTRLHLT (1u<<22)
#define DWC3_ENDPOINTS_NUM 4
#define DWC3_DEPCMD_ENDTRANSFER 8
#define DWC3_DEPCMD_HIPRI_FORCERM (1u<<11)
#define DWC3_DEPCMD_CMDIOC (1u<<8)
#define DWC3_DEPCMD_PARAM(n) ((n)<<16)
#define DWC3_EP_BUSY 1
#define EP0_SETUP_PHASE 0
struct dwc3_ep { unsigned resource_index, flags; } ep;
struct dwc3_gadget_ep_cmd_params { u32 x[3]; };
struct dwc3_event_buffer { unsigned lpos, length, count, flags; } event;
static struct dwc3_event_buffer *events[1]={&event};
struct dwc3 { u32 *regs; struct dwc3_ep *eps[4]; unsigned ep0state; bool pullups_connected; unsigned num_event_buffers; struct dwc3_event_buffer **ev_buffs; };
static unsigned commands, polls, writes, delayed, pending;
static bool fail_command, fail_halt, stuck_ep0;
static u32 regs[4];
static u32 dwc3_readl(u32 *base, unsigned off) { return base[off]; }
static void dwc3_writel(u32 *base, unsigned off, u32 value) {
    ++writes;
    if (off==DWC3_DCTL) {
        assert(commands==1 && !ep.resource_index); /* EndTransfer before Stop. */
        assert(!(base[0]&(DWC3_GUSB2PHYCFG_SUSPHY|DWC3_GUSB2PHYCFG_ENBLSLPM)));
        assert(!(value&(DWC3_DCTL_RUN_STOP|DWC3_DCTL_KEEP_CONNECT)));
        pending=3; regs[3]=12; /* Halt cannot complete until the event ring is drained. */
    }
    if (off==DWC3_GEVNTCOUNT(0)) {
        assert(value==12 && pending==3);
        pending=0; base[3]=0;
        if (!fail_halt) base[2]|=DWC3_DSTS_DEVCTRLHLT;
        return;
    }
    base[off]=value;
}
static void dwc3_gadget_uboot_handle_interrupt(struct dwc3 *dwc) {
    ++polls;
    if (!stuck_ep0) dwc->ep0state=EP0_SETUP_PHASE;
    if (pending) --pending;
    if (!pending && !(regs[1]&DWC3_DCTL_RUN_STOP) && !fail_halt)
        regs[2]|=DWC3_DSTS_DEVCTRLHLT;
}
static int dwc3_send_gadget_ep_cmd(struct dwc3 *dwc, unsigned num, u32 cmd,
                                  struct dwc3_gadget_ep_cmd_params *params) {
    (void)dwc;
    assert(num==2 && cmd==(DWC3_DEPCMD_ENDTRANSFER|DWC3_DEPCMD_HIPRI_FORCERM|
           DWC3_DEPCMD_CMDIOC|DWC3_DEPCMD_PARAM(5)));
    assert(!params->x[0] && !params->x[1] && !params->x[2]);
    assert(regs[1]&DWC3_DCTL_RUN_STOP);
    ++commands;
    return fail_command ? -EIO : 0;
}
static void udelay(unsigned n) { delayed+=n; }
#include "../src/xboot_dwc3_halt.h"
static struct dwc3 fresh(void) {
    commands=polls=writes=delayed=pending=0;
    fail_command=fail_halt=stuck_ep0=false;
    regs[0]=DWC3_GUSB2PHYCFG_SUSPHY|DWC3_GUSB2PHYCFG_ENBLSLPM|0x1000;
    regs[1]=DWC3_DCTL_RUN_STOP|DWC3_DCTL_KEEP_CONNECT|0xa00; regs[2]=regs[3]=0;
    event=(struct dwc3_event_buffer){60,64,0,DWC3_EVENT_PENDING};
    ep=(struct dwc3_ep){5,DWC3_EP_BUSY};
    return (struct dwc3){regs,{NULL,NULL,&ep,NULL},1,true,1,events};
}
int main(void) {
    struct dwc3 dwc=fresh();
    assert(xboot_dwc3_gadget_halt(&dwc)==0);
    assert(commands==1 && polls==1 && !pending && !dwc.pullups_connected);
    assert(event.lpos==8 && !event.count && !event.flags); /* Retiring ring wraps. */
    assert(regs[0]==(DWC3_GUSB2PHYCFG_SUSPHY|DWC3_GUSB2PHYCFG_ENBLSLPM|0x1000));
    assert(regs[1]==0xa00 && (regs[2]&DWC3_DSTS_DEVCTRLHLT));
    dwc=fresh(); fail_command=true;
    assert(xboot_dwc3_gadget_halt(&dwc)==-EIO);
    assert(commands==1 && !writes && ep.resource_index==5 && dwc.pullups_connected);
    dwc=fresh(); stuck_ep0=true;
    assert(xboot_dwc3_gadget_halt(&dwc)==-EBUSY && !commands && !writes && delayed<500001);
    dwc=fresh(); fail_halt=true;
    assert(xboot_dwc3_gadget_halt(&dwc)==-ETIMEDOUT);
    assert(dwc.pullups_connected && delayed<2000200 && regs[0]==0x1140);
    dwc=fresh(); event.length=8;
    assert(xboot_dwc3_gadget_halt(&dwc)==-EIO && pending==3 && dwc.pullups_connected);
    puts("DWC3 stop: EP0 completion, checked EndTransfer, event-dependent halt, bounded failures passed");
}
