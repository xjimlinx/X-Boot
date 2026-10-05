#!/usr/bin/env python3
"""Create temporary XeinOS trial images using the silent primary audio stub.

Host-only: original partition images remain unchanged. The diagnostic ramdisk
property is consumed by first-stage init and selects audio.primary.default.so.
"""
import hashlib
import json
from pathlib import Path
import posixpath
import subprocess

from formats import align, boot_v2, newc_entries

ROOT = Path(__file__).resolve().parents[1]


def main():
    profile = json.loads((ROOT / "configs/local-op8-xeinos.json").read_text())
    spec = profile["android"]["boot"]
    original = (ROOT / spec["path"]).resolve().read_bytes()
    if hashlib.sha256(original).hexdigest() != spec["sha256"]:
        raise ValueError("Original XeinOS boot input changed")
    boot = boot_v2(original)
    raw = subprocess.run(["lz4", "-d", "-c"], input=boot["ramdisk"],
                         capture_output=True, check=True).stdout
    entries = list(newc_entries(raw))
    if any(posixpath.normpath(name) == "system/etc/ramdisk/build.prop"
           for name, _, _ in entries):
        raise ValueError("Diagnostic properties already present")
    props = b"ro.hardware.audio.primary=default\n"
    directory = [900001, 0o40755, 0, 0, 2, 0, 0, 0, 0, 0, 0, 0, 0]
    regular = [900002, 0o100644, 0, 0, 1, 0, 0, 0, 0, 0, 0, 0, 0]
    names = {posixpath.normpath(name) for name, _, _ in entries}
    additions = []
    for name in ("system", "system/etc", "system/etc/ramdisk"):
        if name not in names:
            additions.append((name, list(directory), b""))
            directory[0] += 1
    additions.append(("system/etc/ramdisk/build.prop", regular, props))
    if entries[-1][0] != "TRAILER!!!":
        raise ValueError("Missing CPIO trailer")
    ordered = entries[:-1] + additions + entries[-1:]
    result = bytearray()
    for name, saved_fields, data in ordered:
        fields = list(saved_fields)
        fields[6], fields[11] = len(data), len(name.encode()) + 1
        result += b"070701" + b"".join(f"{v:08x}".encode() for v in fields)
        result += name.encode() + b"\0"
        result += bytes(align(len(result)) - len(result))
        result += data
        result += bytes(align(len(result)) - len(result))
    result += bytes(align(len(result), 512) - len(result))
    readback = {name: (fields, data) for name, fields, data in newc_entries(result)}
    for name, fields, data in entries:
        if readback[name] != (fields, data):
            raise ValueError("Original ramdisk entry changed: " + name)
    compressed = subprocess.run(["lz4", "-l", "-c"], input=result,
                                capture_output=True, check=True).stdout
    if subprocess.run(["lz4", "-d", "-c"], input=compressed,
                      capture_output=True, check=True).stdout != result:
        raise ValueError("LZ4 round trip failed")
    out = ROOT / "artifacts/op8-xeinos-silent"
    out.mkdir(parents=True, exist_ok=True)
    ramdisk = out / "diagnostic-ramdisk.lz4"
    ramdisk.write_bytes(compressed)
    # Use original boot header/addresses/cmdline, replacing only ramdisk size,
    # payload placement and legacy SHA-1 digest via the official packer.
    for name in ("kernel", "dtb"):
        (out / (name + ".bin")).write_bytes(boot[name])
    subprocess.run(["unpack_bootimg", "--boot_img", str((ROOT / spec["path"]).resolve()),
                    "--out", str(out / "original-unpacked"), "--format", "mkbootimg"],
                   capture_output=True, text=True, check=True)
    # Build using header values from the original to avoid modifying layout.
    import struct
    kernel_addr, ramdisk_addr, tags_addr = (struct.unpack_from("<I", original, n)[0]
                                          for n in (12, 20, 32))
    dtb_addr = struct.unpack_from("<Q", original, 1652)[0]
    if struct.unpack_from("<I", original, 1632)[0]:
        raise ValueError("Unexpected recovery DTBO payload in original boot")
    os_version = struct.unpack_from("<I", original, 44)[0]
    version, patch = os_version >> 11, os_version & 0x7ff
    command = ["mkbootimg", "--header_version", "2", "--pagesize", str(boot["page_size"]),
               "--base", "0", "--kernel_offset", hex(kernel_addr),
               "--ramdisk_offset", hex(ramdisk_addr), "--tags_offset", hex(tags_addr),
               "--second_offset", "0", "--dtb_offset", hex(dtb_addr),
               "--board", original[48:64].split(b"\0", 1)[0].decode(),
               "--cmdline", boot["cmdline"], "--kernel", str(out / "kernel.bin"),
               "--ramdisk", str(ramdisk), "--dtb", str(out / "dtb.bin"),
               "--output", str(out / "xeinos-baseline-silent.img")]
    if os_version:
        command += ["--os_version", f"{version >> 14}.{(version >> 7) & 127}.{version & 127}",
                    "--os_patch_level", f"{2000 + (patch >> 4):04d}-{patch & 15:02d}"]
    subprocess.run(command, check=True)
    baseline = boot_v2((out / "xeinos-baseline-silent.img").read_bytes())
    for name in ("kernel", "dtb", "cmdline", "page_size"):
        if baseline[name] != boot[name]:
            raise ValueError("Baseline changed: " + name)
    if baseline["ramdisk"] != compressed:
        raise ValueError("Baseline ramdisk mismatch")
    profile["android"]["ramdisk"] = {"path": str(ramdisk.relative_to(ROOT)),
                                      "sha256": hashlib.sha256(compressed).hexdigest()}
    (ROOT / "configs/local-op8-xeinos-silent.json").write_text(
        json.dumps(profile, indent=2) + "\n")
    (out / "silent-trial-check.json").write_text(json.dumps({
        "original_boot_sha256": spec["sha256"], "original_cpio_entries_unchanged": True,
        "diagnostic_property": props.decode().strip(), "lz4_round_trip": True,
        "baseline_kernel_dtb_cmdline_unchanged": True, "device_operations": False,
        "temporary_only": True}, indent=2) + "\n")
    print("Temporary silent baseline and X-Boot profile prepared; original boot unchanged")


if __name__ == "__main__":
    main()
