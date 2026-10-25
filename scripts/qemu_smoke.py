#!/usr/bin/env python3
"""Exercise the actual ARM64 X-Boot binary and booti handoff in QEMU."""
import gzip
import json
import os
from pathlib import Path
import select
import subprocess
import time

import libfdt
from package import make_fit

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "artifacts/qemu"
ADDR = 0x48000000


def fixture(mkimage=None):
    OUT.mkdir(parents=True, exist_ok=True)
    flags = ["-ffreestanding", "-fno-stack-protector", "-fno-pic", "-fno-builtin", "-O2", "-mgeneral-regs-only", "-mstrict-align"]
    subprocess.run(["aarch64-linux-gnu-gcc", *flags, "-nostdlib", "-static", "-Wl,--build-id=none",
                    "-Wl,-T," + str(ROOT / "tests/payload/link.ld"),
                    str(ROOT / "tests/payload/entry.S"), str(ROOT / "tests/payload/main.c"),
                    "-o", str(OUT / "payload.elf")], check=True)
    subprocess.run(["aarch64-linux-gnu-objcopy", "-O", "binary", str(OUT / "payload.elf"),
                    str(OUT / "Image")], check=True)
    # A minimal OS FDT; U-Boot populates /memory and /chosen at handoff.
    (OUT / "fixture.dts").write_text('''/dts-v1/;
    / { #address-cells = <2>; #size-cells = <2>; compatible = "qemu,virt";
        chosen {}; memory@40000000 { device_type = "memory"; reg = <0 0x40000000 0 0x40000000>; };
    };''')
    subprocess.run(["dtc", "-I", "dts", "-O", "dtb", "-o", str(OUT / "fixture.dtb"),
                    str(OUT / "fixture.dts")], check=True)
    entries = {name: {"kernel": gzip.compress((OUT / "Image").read_bytes(), mtime=0),
                       "ramdisk": b"XBOOT-FIXTURE-RAMDISK\0", "fdt": (OUT / "fixture.dtb").read_bytes(),
                       "bootargs": f"xboot.test={name}", "slot": "a"}
               for name in ("linux", "android")}
    bundle = make_fit(entries, OUT, target="qemu,virt",
                      mkimage=mkimage or ROOT / "build/qemu/tools/mkimage")
    corrupt = bytearray(bundle)
    f = libfdt.Fdt(bundle)
    needle = bytes(f.getprop(f.path_offset("/images/linux-kernel"), "data"))
    pos = bundle.index(needle)
    corrupt[pos + len(needle) // 2] ^= 0x80
    (OUT / "corrupt.itb").write_bytes(corrupt)
    wrong = libfdt.Fdt(bundle)
    wrong.resize(wrong.totalsize() + 128)
    wrong.setprop_str(0, "xboot,target", "oneplus,instantnoodlep")
    wrong.pack()
    (OUT / "wrong-target.itb").write_bytes(wrong.as_bytearray())
    return len(bundle)


def exercise(name, commands, expected, image="xboot.itb", timeout=30):
    proc = subprocess.Popen(["qemu-system-aarch64", "-M", "virt", "-cpu", "cortex-a72",
                             "-m", "1024", "-nographic", "-monitor", "none", "-nic", "none",
                             "-bios", str(ROOT / "build/qemu/u-boot.bin"),
                             "-device", f"loader,file={OUT / image},addr={ADDR:#x}"],
                            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    data = bytearray()
    def wait_for(needle):
        deadline = time.monotonic() + timeout
        while needle not in data:
            if b"XBOOT-HANDOFF: FAIL" in data or b'"Synchronous Abort"' in data:
                raise RuntimeError(f"{name}: fixture/CPU failure; see its log")
            remain = deadline - time.monotonic()
            if remain <= 0 or proc.poll() is not None:
                raise RuntimeError(f"{name}: did not see {needle!r}")
            readable, _, _ = select.select([proc.stdout], [], [], min(remain, 0.2))
            if readable:
                chunk = os.read(proc.stdout.fileno(), 65536)
                if not chunk:
                    raise RuntimeError(f"{name}: QEMU output closed")
                data.extend(chunk)
    try:
        wait_for(b"X-Boot> ")
        for command in commands:
            before = len(data)
            proc.stdin.write(command.encode() + b"\n")
            proc.stdin.flush()
            # Each setup command returns a new prompt; handoff commands do not.
            if command.startswith(("xboot boot", "bootmenu")):
                break
            deadline = time.monotonic() + timeout
            while b"X-Boot> " not in data[before:]:
                if time.monotonic() >= deadline:
                    raise RuntimeError(f"{name}: command prompt timeout")
                readable, _, _ = select.select([proc.stdout], [], [], 0.2)
                if readable:
                    data.extend(os.read(proc.stdout.fileno(), 65536))
        wait_for(expected.encode())
        if b"XBOOT-HANDOFF: FAIL" in data:
            raise RuntimeError("handoff fixture failed")
        print(f"PASS {name}")
    finally:
        proc.terminate()
        try:
            remaining, _ = proc.communicate(timeout=3)
        except subprocess.TimeoutExpired:
            proc.kill()
            remaining, _ = proc.communicate()
        data.extend(remaining)
        (OUT / f"{name}.log").write_bytes(data)


def main():
    size = fixture()
    setup = [f"setenv xboot_addr {ADDR:x}", f"setenv xboot_size {size:x}"]
    runtime = ["fdt addr ${fdtcontroladdr}",
               'fdt set /chosen bootargs "androidboot.verifiedbootstate=orange androidboot.slot_suffix=_a androidboot.mode=recovery"']
    results = []
    cases = [
        ("verify", setup + ["xboot check"], "X-Boot: linux ready", "xboot.itb"),
        ("linux", setup + ["xboot boot linux"], "XBOOT-HANDOFF: linux PASS", "xboot.itb"),
        ("android", setup + runtime + ["xboot boot android"], "XBOOT-HANDOFF: android PASS", "xboot.itb"),
        ("corrupt", setup + ["xboot boot linux"], "SHA-256 verification failed", "corrupt.itb"),
        ("target", setup + ["xboot check"], "bundle target mismatch", "wrong-target.itb"),
        ("truncated", [f"setenv xboot_addr {ADDR:x}", "setenv xboot_size 80", "xboot check"], "invalid or truncated FIT", "xboot.itb"),
        ("slot", setup + ["xboot boot android"], "requires ABL orange state and matching source slot", "xboot.itb"),
        ("wrong-slot", setup + ["fdt addr ${fdtcontroladdr}",
            'fdt set /chosen bootargs "androidboot.verifiedbootstate=orange androidboot.slot_suffix=_b"',
            "xboot boot android"], "matching source slot", "xboot.itb"),
        ("menu", setup + ['setenv bootmenu_0 "X-Boot Linux=xboot boot linux"', "bootmenu 0"],
            "XBOOT-HANDOFF: linux PASS", "xboot.itb"),
        ("missing", setup + ["xboot boot harmony"], "xboot - X-Boot", "xboot.itb"),
    ]
    for name, commands, expected, image in cases:
        exercise(name, commands, expected, image)
        results.append({"name": name, "passed": True})
    (OUT / "results.json").write_text(json.dumps({"tests": results, "phone_access": False,
        "scope": "QEMU virt ARM64 test payload handoff; does not emulate OP8 hardware or real OS startup"}, indent=2) + "\n")


if __name__ == "__main__":
    main()
