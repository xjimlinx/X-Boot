/* SPDX-License-Identifier: GPL-2.0-or-later */
ENTRY(_start)
SECTIONS {
    . = 0;
    .text : { *(.text.entry) *(.text*) }
    .rodata : { *(.rodata*) }
    .data : { *(.data*) }
    .stack : { *(.stack) }
    /DISCARD/ : { *(.comment) *(.note*) *(.eh_frame*) }
}
