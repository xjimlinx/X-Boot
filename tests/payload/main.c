// SPDX-License-Identifier: GPL-2.0-or-later
/* An ARM64 handoff fixture, not Linux or Android. */
typedef unsigned int u32;
typedef unsigned long u64;
static u32 be32(const unsigned char *p)
{
    return (u32)p[0] << 24 | (u32)p[1] << 16 | (u32)p[2] << 8 | p[3];
}
static u64 be64(const unsigned char *p) { return (u64)be32(p) << 32 | be32(p + 4); }
static int equal(const char *a, const char *b)
{
    while (*a && *a == *b) { a++; b++; }
    return *a == *b;
}
static int contains(const char *s, const char *key)
{
    for (; *s; s++) {
        const char *a = s, *b = key;
        while (*b && *a == *b) { a++; b++; }
        if (!*b) return 1;
    }
    return 0;
}
static void puts_uart(const char *s)
{
    volatile u32 *uart = (volatile u32 *)0x09000000;
    for (; *s; s++) {
        while (uart[6] & (1 << 5)) {}
        uart[0] = *s;
    }
}
void payload_main(const unsigned char *fdt, u64 x1, u64 x2, u64 x3)
{
    const unsigned char *p, *end, *strings;
    const char *args = "";
    u64 rdstart = 0, rdend = 0, sctlr, daif, el;
    int depth = -1, chosen = -99;
    if (x1 || x2 || x3 || ((u64)fdt & 7) || be32(fdt) != 0xd00dfeed) {
        puts_uart("XBOOT-FIXTURE: bad x0-x3 or DT alignment\n"); goto fail;
    }
    __asm__ volatile("mrs %0, CurrentEL" : "=r"(el));
    if (el == 8) __asm__ volatile("mrs %0, sctlr_el2" : "=r"(sctlr));
    else if (el == 4) __asm__ volatile("mrs %0, sctlr_el1" : "=r"(sctlr));
    else { puts_uart("XBOOT-FIXTURE: invalid exception level\n"); goto fail; }
    __asm__ volatile("mrs %0, daif" : "=r"(daif));
    if ((sctlr & 1) || (daif & 0x3c0) != 0x3c0) {
        puts_uart("XBOOT-FIXTURE: bad MMU/interrupt state\n"); goto fail;
    }
    p = fdt + be32(fdt + 8);
    end = p + be32(fdt + 36);
    strings = fdt + be32(fdt + 12);
    while (p < end) {
        u32 tag = be32(p); p += 4;
        if (tag == 1) {
            const char *name = (const char *)p;
            depth++;
            if (depth == 1 && equal(name, "chosen")) chosen = depth;
            while (*p) p++;
            p = (const unsigned char *)(((u64)p + 4) & ~3UL);
        } else if (tag == 2) {
            if (depth == chosen) chosen = -99;
            depth--;
        } else if (tag == 3) {
            u32 len = be32(p), nameoff = be32(p + 4); p += 8;
            const char *name = (const char *)(strings + nameoff);
            if (depth == chosen) {
                if (equal(name, "bootargs")) args = (const char *)p;
                if (equal(name, "linux,initrd-start")) rdstart = len == 8 ? be64(p) : be32(p);
                if (equal(name, "linux,initrd-end")) rdend = len == 8 ? be64(p) : be32(p);
            }
            p += (len + 3) & ~3;
        } else if (tag == 9) break;
        else if (tag != 4) { puts_uart("XBOOT-FIXTURE: bad FDT token\n"); goto fail; }
    }
    if (!rdstart || rdend <= rdstart ||
        !equal((const char *)rdstart, "XBOOT-FIXTURE-RAMDISK")) {
        puts_uart("XBOOT-FIXTURE: bad initrd\n"); goto fail;
    }
    puts_uart("XBOOT-FIXTURE: bootargs="); puts_uart(args); puts_uart("\n");
    if (contains(args, "xboot.test=android") &&
        contains(args, "androidboot.slot_suffix=_a") &&
        contains(args, "androidboot.mode=normal") &&
        !contains(args, "androidboot.mode=recovery")) {
        puts_uart("\nXBOOT-HANDOFF: android PASS\n"); return;
    }
    if (contains(args, "xboot.test=linux")) {
        puts_uart("\nXBOOT-HANDOFF: linux PASS\n"); return;
    }
fail:
    puts_uart("\nXBOOT-HANDOFF: FAIL\n");
}
