"""Protect the unresolved OP8 P0 page from X-Boot LMB allocations."""

def patch_lmb_p0(source):
    anchor = 'int lmb_init(void)\n{'
    if source.count(anchor) != 1:
        raise ValueError('pinned LMB init anchor changed')
    helper = '''/* OP8 P0: allocator exclusion only, not an ownership or root-cause claim. */
static int xboot_reserve_op8_p0(void)
{
    const phys_addr_t base = 0xa1e00000ULL;
    const phys_size_t size = 0x1000;
    struct lmb_region *rgn = lmb.used_mem.data;
    int i;

    if (!IS_ENABLED(CONFIG_CMD_XBOOT) || !gd->fdt_blob ||
        fdt_node_check_compatible(gd->fdt_blob, 0, "oneplus,instantnoodle"))
        return 0;
    /* Keep any existing reservation and its attributes, including no-map. */
    for (i = 0; i < lmb.used_mem.count; ++i)
        if (rgn[i].base <= base && rgn[i].size >= size &&
            base - rgn[i].base <= rgn[i].size - size)
            return 0;
    /* Partial overlap or allocation failure must fail initialization closed. */
    return lmb_reserve(base, size, LMB_NOOVERWRITE);
}

'''
    source = source.replace(anchor, helper + anchor)
    anchor = '\telse if (xpl_phase() == PHASE_BOARD_R)\n\t\tlmb_reserve_common((void *)gd->fdt_blob);\n\n\treturn 0;'
    if source.count(anchor) != 1:
        raise ValueError('pinned LMB reservation anchor changed')
    return source.replace(anchor, '\telse if (xpl_phase() == PHASE_BOARD_R) {\n'
        '\t\tlmb_reserve_common((void *)gd->fdt_blob);\n'
        '\t\tret = xboot_reserve_op8_p0();\n'
        '\t\tif (ret)\n\t\t\treturn ret;\n\t}\n\n\treturn 0;')
