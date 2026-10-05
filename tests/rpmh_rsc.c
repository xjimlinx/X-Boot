/* Actual RSC MMIO, command programming, trigger and completion code. */
#include <assert.h>
#include <stdint.h>
#include <stdbool.h>
#include <errno.h>
#include <stdio.h>
#include <string.h>
typedef uint32_t u32;
#define __iomem
#define BIT(n) (1u << (n))
#define GENMASK(h,l) ((~0u >> (31-(h))) & (~0u << (l)))
#define USEC_PER_SEC 1000000UL
#define RPMH_ACTIVE_ONLY_STATE 2
#define ACTIVE_TCS 0
#define IS_ERR(p) ((uintptr_t)(p)>(uintptr_t)-4096)
#define PTR_ERR(p) ((int)(intptr_t)(p))
#define ERR_PTR(n) ((void *)(intptr_t)(n))
#define debug(...) do {} while (0)
#define log_err printf
#define pr_err printf
struct tcs_cmd { u32 addr,data,wait; };
struct tcs_request { int state;u32 wait_for_compl,num_cmds;struct tcs_cmd *cmds; };
struct tcs_group { int type,num_tcs,ncpt;u32 offset;const struct tcs_request *req[3]; };
struct rsc_drv { const char *name;void *tcs_base;u32 *regs;struct tcs_group tcs[4];unsigned long tcs_in_use[1]; };
#define BITS_PER_LONG (8*sizeof(unsigned long))
#define BIT_MASK(n) (1ul << ((n)%BITS_PER_LONG))
#define BIT_WORD(n) ((n)/BITS_PER_LONG)
/* ACTUAL_UBOOT_GENERIC_BITOPS */
static bool test_bit(int n,unsigned long *b) { return !!(*b&(1ul<<n)); }
/* ACTUAL_RSC_CONSTANTS */
static u32 memory[2048];
static unsigned long waited;
static unsigned polls;
static bool active, complete=true, stuck_control;
static void udelay(unsigned us) { waited+=us; }
static unsigned offset(void *p) { assert((u32*)p>=memory && (u32*)p<memory+2048);return (char*)p-(char*)memory; }
static u32 readl_relaxed(void *p)
{
    unsigned o=offset(p);
    if (o==rpmh_rsc_reg_offset_ver_2_7[RSC_DRV_IRQ_STATUS] && active) {
        if (++polls>=3 && complete) memory[o/4]|=BIT(4);
    }
    if (stuck_control && o==672*4+0x14) return 0;
    return memory[o/4];
}
static u32 readl(void *p) { return readl_relaxed(p); }
static void writel_relaxed(u32 value,void *p)
{
    unsigned o=offset(p);
    if (o==rpmh_rsc_reg_offset_ver_2_7[RSC_DRV_IRQ_CLEAR]) {
        memory[rpmh_rsc_reg_offset_ver_2_7[RSC_DRV_IRQ_STATUS]/4]&=~value;return;
    }
    if (o>=672 && o<672*5) {
        unsigned tcs=o/672;
        assert(tcs==4); /* No poll-loop index may become a TCS ID. */
    }
    memory[o/4]=value;
    if (o==672*4+0x14) active=!!(value&TCS_AMC_MODE_TRIGGER);
}
static void writel(u32 value,void *p) { writel_relaxed(value,p); }
/* ACTUAL_RSC_FUNCTIONS */
static void fresh(struct rsc_drv *drv)
{
    memset(memory,0,sizeof(memory));memset(drv,0,sizeof(*drv));
    drv->name="mock-rsc";drv->tcs_base=memory;drv->regs=rpmh_rsc_reg_offset_ver_2_7;
    drv->tcs[0]=(struct tcs_group){.offset=4,.num_tcs=3,.ncpt=16};
    waited=polls=0;active=stuck_control=false;complete=true;
}
int main(void)
{
    struct rsc_drv drv;struct tcs_cmd cmd={.addr=0x12340,.data=3};
    struct tcs_request request={.state=2,.wait_for_compl=1,.num_cmds=1,.cmds=&cmd};
    fresh(&drv);
    assert(!rpmh_rsc_send_data(&drv,&request));
    assert(polls==3 && waited==2 && !active && !drv.tcs_in_use[0]);
    assert(memory[(672*4+0x34)/4]==cmd.addr); /* Address is never cleared by hardware. */
    assert(memory[(672*4+0x30)/4]&CMD_MSGID_RESP_REQ);
    assert(!memory[(672*4+0x1c)/4] && !drv.tcs[0].req[0]);
    assert(!rpmh_rsc_send_data(&drv,&request)); /* Sequential votes reuse same TCS. */
    fresh(&drv);complete=false;
    assert(rpmh_rsc_send_data(&drv,&request)==-ETIMEDOUT && waited==USEC_PER_SEC);
    assert(test_bit(4,drv.tcs_in_use) && !drv.tcs[0].req[0]);
    assert(rpmh_rsc_send_data(&drv,&request)==-EBUSY); /* Never overwrite timeout. */
    fresh(&drv);stuck_control=true;
    assert(rpmh_rsc_send_data(&drv,&request)==-ETIMEDOUT && waited==USEC_PER_SEC);
    fresh(&drv);drv.tcs[0].num_tcs=0;assert(rpmh_rsc_send_data(&drv,&request)==-EINVAL);
    fresh(&drv);request.num_cmds=17;assert(rpmh_rsc_send_data(&drv,&request)==-EINVAL);
    puts("Actual RSC TCS4/MMIO/IRQ ACK/timeout/busy/request-size tests passed");
    return 0;
}
