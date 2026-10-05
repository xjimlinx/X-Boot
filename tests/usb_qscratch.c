/* Execute the actual QSCRATCH restore helper against fake MMIO. */
#include <assert.h>
#include <stdint.h>
#include <stdbool.h>
#include <stdio.h>
#include <string.h>
typedef uint32_t u32;
#define BIT(x) (1U << (x))
#define QSCRATCH_GENERAL_CFG 0x08
#define PIPE_UTMI_CLK_SEL BIT(0)
#define PIPE3_PHYSTATUS_SW BIT(3)
#define PIPE_UTMI_CLK_DIS BIT(8)
#define QSCRATCH_HS_PHY_CTRL 0x10
#define UTMI_OTG_VBUS_VALID BIT(20)
#define SW_SESSVLD_SEL BIT(28)
#define QSCRATCH_SS_PHY_CTRL 0x30
#define LANE0_PWR_PRESENT BIT(24)
static uint32_t regs[256];
static unsigned reads, writes;
static u32 readl(void *p) { ++reads; return *(u32 *)p; }
static void clrsetbits_le32(void *p, u32 clear, u32 set) {
    ++writes; *(u32 *)p = (*(u32 *)p & ~clear) | set;
}
/* ACTUAL_QSCRATCH_HELPER */
int main(void) {
    assert(xboot_usb_qscratch_state(false)==0 && !reads && !writes);
    xboot_qscratch.base=regs;
    xboot_qscratch.saved=true;
    xboot_qscratch.general=0;
    xboot_qscratch.hs=BIT(20);
    xboot_qscratch.ss=0;
    regs[2]=BIT(0)|BIT(3)|BIT(6); /* Preserve unrelated bit6. */
    regs[4]=BIT(20)|BIT(28)|BIT(2);
    regs[12]=BIT(24)|BIT(9);
    assert(xboot_usb_qscratch_state(false)==0 && writes==0);
    assert(xboot_usb_qscratch_state(true)==0 && writes==3);
    assert(regs[2]==BIT(6));
    assert(regs[4]==(BIT(20)|BIT(2)));
    assert(regs[12]==BIT(9));
    assert(xboot_usb_qscratch_state(true)==0);
    assert(regs[2]==BIT(6) && regs[4]==(BIT(20)|BIT(2)) && regs[12]==BIT(9));
    puts("USB QSCRATCH read-only/masked restore/idempotence tests passed");
    return 0;
}
