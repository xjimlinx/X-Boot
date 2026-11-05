/* SPDX-License-Identifier: GPL-2.0-or-later */
#include <assert.h>
#include <errno.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>
/* UFSHCI_REGISTERS */
typedef uintptr_t dma_addr_t;
struct response { struct { uint32_t dword_0; } header; };
struct ufs_hba { unsigned int regs[64]; void *utrdl, *ucdl;
                struct response *ucd_rsp_ptr; };
#define lower_32_bits(x) ((uint32_t)(x))
#define upper_32_bits(x) ((uint32_t)((uint64_t)(x) >> 32))
#define be32_to_cpu(x) (x)
#define UPIU_TRANSACTION_NOP_IN 0x20
#define TASK_TAG 0
#define UPIU_HEADER_DWORD(a,b,c,d) (((uint32_t)(a)<<24)|((b)<<16)|((c)<<8)|(d))
#define DEV_CMD_TYPE_NOP 7
#define NOP_OUT_TIMEOUT 999
enum fault { NONE, TIMEOUT, WRONG_REPLY, WRONG_TAG, STUCK_DB, ERROR_IS };
static enum fault fault;
static unsigned int commands, writes, configured, barriers;
static unsigned int ufshcd_readl(struct ufs_hba *h, unsigned int r)
{ assert(r < sizeof(h->regs) && r % 4 == 0); return h->regs[r / 4]; }
static void ufshcd_writel(struct ufs_hba *h, unsigned int v, unsigned int r)
{
    assert(r == REG_UTP_TRANSFER_REQ_LIST_BASE_L ||
           r == REG_UTP_TRANSFER_REQ_LIST_BASE_H ||
           r == REG_UTP_TRANSFER_REQ_LIST_RUN_STOP);
    if (r == REG_UTP_TRANSFER_REQ_LIST_RUN_STOP && v) assert(barriers == 1);
    writes++; h->regs[r / 4] = v;
}
static void wmb(void) { barriers++; }
static void ufshcd_host_memory_configure(struct ufs_hba *h)
{ assert(h->utrdl && h->ucdl); configured++; }
static int ufshcd_exec_dev_cmd(struct ufs_hba *h, int type, int timeout)
{
    assert(type == DEV_CMD_TYPE_NOP && timeout == NOP_OUT_TIMEOUT);
    assert(configured == 1 && writes == 3 && barriers == 1);
    assert(h->regs[REG_UTP_TRANSFER_REQ_LIST_RUN_STOP / 4] == 1);
    assert(!h->regs[REG_UTP_TASK_REQ_LIST_RUN_STOP / 4]);
    assert(!h->regs[REG_INTERRUPT_ENABLE / 4]);
    commands++;
    h->ucd_rsp_ptr->header.dword_0 = UPIU_HEADER_DWORD(UPIU_TRANSACTION_NOP_IN, 0, 0, TASK_TAG);
    if (fault == WRONG_REPLY) h->ucd_rsp_ptr->header.dword_0 ^= 0x16000000;
    if (fault == WRONG_TAG) h->ucd_rsp_ptr->header.dword_0 |= 1;
    if (fault == STUCK_DB) h->regs[REG_UTP_TRANSFER_REQ_DOOR_BELL / 4] = 1;
    if (fault == ERROR_IS) h->regs[REG_INTERRUPT_STATUS / 4] = 4;
    return fault == TIMEOUT ? -ETIMEDOUT : 0;
}
/* ACTUAL_NOP_WRAPPER */
static void init(struct ufs_hba *h, struct response *r)
{
    memset(h, 0, sizeof(*h)); memset(r, 0, sizeof(*r));
    h->utrdl = (void *)(uintptr_t)0x10000000;
    h->ucdl = (void *)(uintptr_t)0x10004000;
    h->ucd_rsp_ptr = r;
    h->regs[REG_CONTROLLER_ENABLE / 4] = 1;
    h->regs[REG_CONTROLLER_STATUS / 4] = 0x0f;
    commands = writes = configured = barriers = 0; fault = NONE;
}
int main(void)
{
    struct ufs_hba h; struct response r;
    for (enum fault f = NONE; f <= ERROR_IS; f++) {
        init(&h, &r); fault = f;
        assert(xboot_ufs_verify_nop(&h) == (f == NONE ? 0 : f == TIMEOUT ? -ETIMEDOUT : -EIO));
        assert(commands == 1 && writes == 4);
        assert(!h.regs[REG_UTP_TRANSFER_REQ_LIST_RUN_STOP / 4]);
    }
    init(&h, &r); h.utrdl = NULL;
    assert(xboot_ufs_verify_nop(&h) == -EIO && !writes && !commands);
    init(&h, &r); h.regs[REG_UTP_TASK_REQ_LIST_RUN_STOP / 4] = 1;
    assert(xboot_ufs_verify_nop(&h) == -EIO && !writes && !commands);
    init(&h, &r); h.regs[REG_INTERRUPT_STATUS / 4] = 4;
    assert(xboot_ufs_verify_nop(&h) == -EIO && !writes && !commands);
    puts("PASS actual NOP wrapper: original buffers, exact reply and failure paths");
}
