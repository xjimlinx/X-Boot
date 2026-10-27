/* SPDX-License-Identifier: GPL-2.0-or-later */
/* Synthetic ARM64 firmware ABI checker, not UEFI or Windows. */
#define payload_main existing_os_fixture
#include "main.c"
#undef payload_main

static u32 checksum(const unsigned char *p, u64 n)
{
    u32 crc=~0U;
#ifdef FIRMWARE_LARGE_INPUT
    while(n>=8) {
        u64 value=*(const u64 *)p;
        __asm__ volatile("crc32x %w0, %w0, %1":"+r"(crc):"r"(value));
        p+=8;n-=8;
    }
#endif
    for(u64 i=0;i<n;i++) {
        crc^=p[i];
        for(int bit=0;bit<8;bit++)crc=(crc>>1)^((0U-(crc&1))&0xedb88320);
    }
    return ~crc;
}
void payload_main(const unsigned char *fdt,u64 x1,u64 x2,u64 x3)
{
    u64 el,sctlr,daif,start=0,finish=0;u32 expected=0;
    int depth=-1,chosen=-99,abi=0,format=0;const unsigned char *p,*end,*strings;
    if(x1||x2||x3||((u64)fdt&7)||be32(fdt)!=0xd00dfeed)goto fail;
    __asm__ volatile("mrs %0, CurrentEL":"=r"(el));
    if(el==8)__asm__ volatile("mrs %0,sctlr_el2":"=r"(sctlr));
    else if(el==4)__asm__ volatile("mrs %0,sctlr_el1":"=r"(sctlr));else goto fail;
    __asm__ volatile("mrs %0,daif":"=r"(daif));
    if((sctlr&1)||(daif&0x3c0)!=0x3c0)goto fail;
    p=fdt+be32(fdt+8);end=p+be32(fdt+36);strings=fdt+be32(fdt+12);
    while(p<end) {
        u32 tag=be32(p);p+=4;
        if(tag==1) {const char *n=(const char *)p;depth++;if(depth==1&&equal(n,"chosen"))chosen=depth;while(*p)p++;p=(const unsigned char *)(((u64)p+4)&~3UL);}
        else if(tag==2) {if(depth==chosen)chosen=-99;depth--;}
        else if(tag==3) {
            u32 len=be32(p),off=be32(p+4);p+=8;const char *n=(const char *)(strings+off);
            if(depth==chosen) {
                if(equal(n,"linux,initrd-start"))start=len==8?be64(p):be32(p);
                if(equal(n,"linux,initrd-end"))finish=len==8?be64(p):be32(p);
                if(equal(n,"xboot,firmware-abi"))abi=equal((const char *)p,"uefi-arm64-v1");
                if(equal(n,"xboot,payload-format"))format=equal((const char *)p,
#ifdef FIRMWARE_LARGE_INPUT
                    "fat32-v1"
#else
                    "crc32-blob-v1"
#endif
                );
                if(equal(n,"xboot,payload-crc32")&&len==4)expected=be32(p);
                if(equal(n,"bootargs")&&len>1)goto fail;
            }
            p+=(len+3)&~3;
        } else if(tag==9)break;else if(tag!=4)goto fail;
    }
    if(!abi||!format||start<0xc0000000UL||finish<=start||finish-start>
#ifdef FIRMWARE_LARGE_INPUT
       0x30000000UL ||
#else
       0x400000UL ||
#endif
       (u64)fdt<0xc0000000UL||checksum((const unsigned char *)start,finish-start)!=expected)goto fail;
    puts_uart("\nXBOOT-FIRMWARE: PASS x0, ownership, DAIF, MMU and payload CRC\n");return;
fail:puts_uart("\nXBOOT-FIRMWARE: FAIL\n");
}
