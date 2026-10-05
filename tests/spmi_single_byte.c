/* Actual SPMI driver against a command-decoding PMIC arbiter MMIO model. */
#include <assert.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>
#include <errno.h>
#include <stdbool.h>
typedef uint32_t u32;
typedef uint8_t u8;
typedef uintptr_t phys_addr_t;
#define BIT(n) (1u << (n))
#define GENMASK(h,l) ((~0u >> (31-(h))) & (~0u << (l)))
#define debug(...) do {} while (0)
/* ACTUAL_DRIVER_TYPES */
struct udevice { void *priv; };
static void *dev_get_priv(struct udevice *dev) { return dev->priv; }
static uint8_t pmic[65536];
static uint32_t write_data, read_data;
static unsigned command_bytes, command_offset;
static struct msm_spmi_priv priv;
static void writel(u32 value, uintptr_t address)
{
    unsigned reg=address & 0xff;
    if (reg==SPMI_REG_WDATA) { write_data=value; return; }
    if (reg!=SPMI_REG_CMD0) return;
    unsigned opcode=value >> 27;
    unsigned offset=(value >> 4) & 0xff;
    unsigned pid=priv.arb_ver==V1 ? (value >> 12) & 0xff : 0xc5;
    command_bytes=(value & 7)+1; command_offset=offset;
    assert(command_bytes<=4 && (opcode==0 || opcode==1));
    read_data=0;
    for (unsigned i=0;i<command_bytes;++i) {
        unsigned location=(pid << 8) | ((offset+i)&0xff);
        if (opcode==SPMI_CMD_EXT_REG_WRITE_LONG)
            pmic[location]=(write_data >> (8*i)) & 0xff;
        else
            read_data|=pmic[location] << (8*i);
    }
}
static u32 readl(uintptr_t address)
{
    unsigned reg=address & 0xff;
    if (reg==SPMI_REG_STATUS) return SPMI_STATUS_DONE;
    assert(reg==SPMI_REG_RDATA); return read_data;
}
/* ACTUAL_DRIVER_TRANSFERS */
int main(void)
{
    struct udevice dev={&priv};
    priv.spmi_chnls=0x100000; priv.spmi_obs=0x200000;
    priv.channel_map[0][0xc5]=SPMI_CHANNEL_VALID;
#ifdef EXPECT_EXTRA_BYTE
    priv.arb_ver=V5;
    memset(pmic,0x7e,sizeof(pmic));
    assert(msm_spmi_write(&dev,0,0xc5,0x41,1)==0);
    assert(msm_spmi_write(&dev,0,0xc5,0x40,0)==0);
    assert(command_bytes==2 && pmic[0xc541]==0);
    /* The same pinned old driver also zeros GPIO function's next register. */
    assert(msm_spmi_write(&dev,0,0xc5,0x44,0)==0 && pmic[0xc545]==0);
    assert(msm_spmi_read(&dev,0,0xc5,0x41)==0 && command_bytes==2);
    puts("Pinned old SPMI extra-byte GPIO VIN corruption reproduced");
    return 0;
#endif
    const unsigned versions[]={V1,V2,V5,V7};
    for (unsigned v=0;v<4;++v) {
        priv.arb_ver=versions[v];
        for (unsigned off=0;off<256;++off) {
            memset(pmic,0x7e,sizeof(pmic));
            assert(msm_spmi_write(&dev,0,0xc5,off,0x35)==0);
            assert(command_bytes==1 && command_offset==off);
            assert(pmic[0xc500+off]==0x35);
            assert(pmic[0xc500+((off+1)&0xff)]==0x7e);
            assert(msm_spmi_read(&dev,0,0xc5,off)==0x35);
            assert(command_bytes==1 && command_offset==off);
        }
        /* Reproduce GPIO MODE_CTL followed by VIN: direction preserves VIN1. */
        assert(msm_spmi_write(&dev,0,0xc5,0x41,1)==0);
        assert(msm_spmi_write(&dev,0,0xc5,0x40,0)==0);
        assert(msm_spmi_read(&dev,0,0xc5,0x41)==1);
        priv.channel_map[0][0xc5]|=SPMI_CHANNEL_READ_ONLY;
        assert(msm_spmi_write(&dev,0,0xc5,0x41,0)==-EPERM);
        priv.channel_map[0][0xc5]&=~SPMI_CHANNEL_READ_ONLY;
    }
    puts("SPMI actual command/MMIO single-byte adjacent-register preservation passed");
    return 0;
}
