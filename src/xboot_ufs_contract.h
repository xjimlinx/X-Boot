/* SPDX-License-Identifier: BSD-2-Clause */
#ifndef OP8_UFS_CONTRACT_H
#define OP8_UFS_CONTRACT_H

/* Optional, separate 128-byte FDT/HOB contract. Does not change boot ABI4.
 * Power ownership comes from the producer's reviewed lifetime transition;
 * this read-only snapshot cannot acquire resources or authorize arbitrary DMA.
 * Keep the Windows-OP8 consumer copy byte-identical. No platform headers. */
#define OP8_UFS_CELLS 32
typedef struct { unsigned int Cells[OP8_UFS_CELLS]; } OP8_UFS_HANDOFF;
typedef unsigned int (*OP8_UFS_READ32)(unsigned long long Address);

static int Op8UfsContractValid(const OP8_UFS_HANDOFF *s)
{
    const unsigned int *v;
    unsigned int i, b;
    if (!s || sizeof(unsigned int) != 4) return 0;
    v = s->Cells;
    if (v[0] != 1 || v[1] != 7 || v[2] != 0x1d84000 || v[3] != 0x3000 ||
        v[4] != 0x1d87000 || v[5] != 0x1c00 || v[6] != 0x40020000 ||
        v[7] != 0x300 || v[8] != 0x1587031f || v[9] != 0x15000000 ||
        v[10] != 0x4c017e57 || v[11] != 0x6000004a) return 0;
    for (i = 0; i < 2; i++) {
        b = 12 + i * 7;
        if (v[b] != (i ? 0x4e0u : 0xe0u) || v[b+1] >= 87 ||
            v[b+2] != (0x80000000u | v[b]) || v[b+6] >= 74 ||
            v[b+3] != v[b+6] || v[b+4] != 0x1f000 || v[b+5] != 0xe0)
            return 0;
    }
    if (v[13] == v[20]) return 0;
    for (i = 26; i < OP8_UFS_CELLS; i++) if (v[i]) return 0;
    return 1;
}

/* Caller must already own/retain the HC clocks and PHY, or possess a valid
 * producer claim before touching the HC. Identification precedes every SMMU
 * scan; a masked alias/duplicate is refused before reading a context bank. */
static int Op8UfsCapture(OP8_UFS_READ32 read32, OP8_UFS_HANDOFF *s)
{
    unsigned int i, t, b, matches, selected, smr, mask, sid, s2cr, bank;
    unsigned int *v;
    if (!read32 || !s) return 0;
    v = s->Cells;
    for (i = 0; i < OP8_UFS_CELLS; i++) v[i] = 0;
    v[0] = 1; v[1] = 7; /* stopped HCE, stopped queues, retained platform */
    v[2] = 0x1d84000; v[3] = 0x3000;
    v[4] = 0x1d87000; v[5] = 0x1c00;
    v[6] = read32(0x1d840e4); v[7] = read32(0x1d84008);
    v[8] = read32(0x1d84000); v[9] = 0x15000000;
    v[10] = read32(0x15000020); v[11] = read32(0x15000024);
    if (v[10] != 0x4c017e57 || v[11] != 0x6000004a) return 0;
    for (t = 0; t < 2; t++) {
        sid = t ? 0x4e0 : 0xe0;
        matches = 0; selected = 0;
        for (i = 0; i < 87; i++) {
            smr = read32(0x15000800ULL + i * 4);
            if (!(smr & 0x80000000u)) continue;
            mask = (smr >> 16) & 0x7fff;
            if (((smr & 0x7fff) & ~mask) != (sid & ~mask)) continue;
            if (mask || ++matches != 1 || smr != (0x80000000u | sid)) return 0;
            selected = i;
        }
        if (matches != 1) return 0;
        s2cr = read32(0x15000c00ULL + selected * 4);
        bank = s2cr & 255;
        if (bank >= 74 || s2cr != bank) return 0;
        b = 12 + t * 7;
        v[b] = sid; v[b+1] = selected; v[b+2] = 0x80000000u | sid;
        v[b+3] = s2cr;
        v[b+4] = read32(0x15001000ULL + bank * 4);
        v[b+5] = read32(0x15000000ULL + (128 + bank) * 4096);
        v[b+6] = bank;
    }
    v[26] = read32(0x1d84034); v[27] = read32(0x1d84024);
    v[28] = read32(0x1d84060); v[29] = read32(0x1d84080);
    v[30] = read32(0x1d84058); v[31] = read32(0x1d84078);
    if (read32(0x1d84020)) return 0;
    return Op8UfsContractValid(s);
}

static int Op8UfsContractEqual(const OP8_UFS_HANDOFF *a, const OP8_UFS_HANDOFF *b)
{
    unsigned int i;
    if (!Op8UfsContractValid(a) || !Op8UfsContractValid(b)) return 0;
    for (i = 0; i < OP8_UFS_CELLS; i++) if (a->Cells[i] != b->Cells[i]) return 0;
    return 1;
}
#endif
