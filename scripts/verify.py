#!/usr/bin/env python3
"""Compare the generated container with AOSP tools and verify output hashes."""
import argparse
import hashlib
import json
from pathlib import Path
import subprocess

from formats import boot_v2

ROOT = Path(__file__).resolve().parents[1]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=ROOT / "artifacts/op8",
                        help="packaged output directory inside X-Boot")
    args = parser.parse_args()
    out = args.output.resolve()
    if not out.is_relative_to(ROOT):
        raise ValueError("output must stay inside X-Boot")
    image = (out / "xboot-op8-experimental.img").read_bytes()
    parts = boot_v2(image)
    for name in ("kernel", "ramdisk", "dtb"):
        (out / f"outer-{name}.bin").write_bytes(parts[name])
    command = ["mkbootimg", "--header_version", "2", "--pagesize", "4096", "--base", "0",
        "--kernel_offset", "0x8000", "--ramdisk_offset", "0x1000000", "--second_offset", "0",
        "--tags_offset", "0x100", "--dtb_offset", "0x1f00000", "--board", "X-Boot",
        "--kernel", str(out / "outer-kernel.bin"), "--ramdisk", str(out / "outer-ramdisk.bin"),
        "--dtb", str(out / "outer-dtb.bin"), "--cmdline", parts["cmdline"],
        "--output", str(out / "aosp-reference.img")]
    if parts["os_version"]:
        version, patch = parts["os_version"] >> 11, parts["os_version"] & 0x7ff
        command += ["--os_version", f"{version >> 14}.{(version >> 7) & 127}.{version & 127}",
                    "--os_patch_level", f"{2000 + (patch >> 4):04d}-{patch & 15:02d}"]
    subprocess.run(command, check=True)
    if (out / "aosp-reference.img").read_bytes() != image:
        raise ValueError("AOSP mkbootimg byte comparison failed")
    subprocess.run(["unpack_bootimg", "--boot_img", str(out / "xboot-op8-experimental.img"),
        "--out", str(out / "aosp-readback")], check=True, stdout=subprocess.DEVNULL)
    for name in ("kernel", "ramdisk", "dtb"):
        if (out / "aosp-readback" / name).read_bytes() != parts[name]:
            raise ValueError(f"AOSP unpack mismatch: {name}")
    for line in (out / "SHA256SUMS").read_text().splitlines():
        expected, name = line.split("  ")
        path = (out / name).resolve()
        if not path.is_relative_to(out) or hashlib.sha256(path.read_bytes()).hexdigest() != expected:
            raise ValueError("output SHA256SUMS mismatch")
    result = {"mkbootimg_exact_match": True, "unpack_payloads_match": True,
              "output_checksums_match": True, "image_sha256": hashlib.sha256(image).hexdigest(),
              "device_operations": False}
    (out / "aosp-verification.json").write_text(json.dumps(result, indent=2) + "\n")
    print("AOSP mkbootimg, unpack_bootimg and SHA256SUMS: PASS")


if __name__ == "__main__":
    main()
