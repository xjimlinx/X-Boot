#!/usr/bin/env python3
"""Boot the packaged real Linux kernel/initramfs on QEMU virt, without a disk."""
import hashlib
import json
from pathlib import Path
import subprocess

import libfdt

from package import make_fit
import qemu_smoke

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "artifacts/qemu-linux"


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    op8 = ROOT / "artifacts/op8"
    if not (op8 / "linux-kernel.bin").is_file():
        raise ValueError("package the OP8 bundle first")
    subprocess.run(["qemu-system-aarch64", "-M", f"virt,dumpdtb={OUT / 'virt.dtb'}",
                    "-cpu", "cortex-a72", "-m", "1024", "-nographic", "-nic", "none"],
                   check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    # This phone kernel's AMBA discovery faults on QEMU's optional GPIO/RTC.
    # Neither device is needed for an initramfs handoff test. Disable them in
    # the simulator-only FDT; the OP8 DTB and kernel are left untouched.
    f = libfdt.Fdt((OUT / "virt.dtb").read_bytes())
    f.resize(f.totalsize() + 4096)
    for node in ("/pl061@9030000", "/pl031@9010000"):
        offset = f.path_offset(node, quiet=(libfdt.NOTFOUND,))
        if offset >= 0:
            f.setprop_str(offset, "status", "disabled")
    f.pack()
    (OUT / "virt-minimal.dtb").write_bytes(f.as_bytearray())
    entries = {"linux": {"kernel": (op8 / "linux-kernel.bin").read_bytes(),
                         "ramdisk": (op8 / "linux-ramdisk.bin").read_bytes(),
                         "fdt": (OUT / "virt-minimal.dtb").read_bytes(),
                         "bootargs": "console=ttyAMA0 earlycon=pl011,0x9000000 rdinit=/init panic=0"}}
    bundle = make_fit(entries, OUT, target="qemu,virt", mkimage=ROOT / "build/qemu/tools/mkimage")
    qemu_smoke.OUT = OUT
    qemu_smoke.exercise("real-linux", [f"setenv xboot_addr {qemu_smoke.ADDR:x}",
        f"setenv xboot_size {len(bundle):x}", "xboot boot linux"],
        "No valid dedicated Linux PARTUUID configured; storage stays unmounted", timeout=45)
    log = (OUT / "real-linux.log").read_text()
    if "Run /init as init process" not in log or "Linux version 7.2.5-op8-mainline" not in log:
        raise ValueError("real Linux did not reach the expected PID 1")
    (OUT / "results.json").write_text(json.dumps({"passed": True,
        "kernel_sha256": hashlib.sha256(entries["linux"]["kernel"]).hexdigest(),
        "initramfs_sha256": hashlib.sha256(entries["linux"]["ramdisk"]).hexdigest(),
        "scope": "Real Linux 7.2.5 kernel and X-Boot PID 1 on QEMU virt; GPIO/RTC disabled; no root disk attached",
        "phone_access": False, "op8_hardware_tested": False}, indent=2) + "\n")


if __name__ == "__main__":
    main()
