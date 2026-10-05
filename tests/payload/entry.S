/* SPDX-License-Identifier: GPL-2.0-or-later */
.section .text.entry, "ax"
.global _start
_start:
    b entry
    .long 0
    .quad 0x80000
    .quad image_end - _start
    .quad 8
    .quad 0, 0, 0
    .ascii "ARM\x64"
    .long 0
entry:
    adr x4, stack_top
    mov sp, x4
    bl payload_main
1:  wfi
    b 1b
.section .stack, "aw"
.balign 16
    .space 16384
stack_top:
.global image_end
image_end:
