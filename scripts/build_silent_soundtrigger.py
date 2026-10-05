#!/usr/bin/env python3
"""Build diagnostic-only ARM32 SoundTrigger 1.3 with pinned AOSP ABI/Bionic.

No AOSP source edits, device operations or hardware fallback. The output must
only accompany ro.hardware.audio.primary=default in a silent trial profile.
The actual codec/SoundWire EPROBE_DEFER remains an independent unresolved issue.
"""
import argparse
import hashlib
import json
from pathlib import Path
import re
import struct
import subprocess
import time

ROOT = Path(__file__).resolve().parents[1]


def header_flags(aosp):
    return [item for path in (
        "hardware/libhardware/include", "system/media/audio/include",
        "system/core/libsystem/include", "system/core/libcutils/include",
    ) for item in ("-isystem", str(aosp / path))]


def build(aosp, out):
    started = time.monotonic()
    config = aosp / "build/soong/cc/config/global.go"
    version = re.search(r'ClangDefaultVersion\s*=\s*"([^"]+)"', config.read_text()).group(1)
    clang_root = aosp / "prebuilts/clang/host/linux-x86" / version
    clang = clang_root / "bin/clang"
    libc = aosp / "out/soong/.intermediates/bionic/libc/libc/android_vendor_arm_armv8-a_shared/libc.so"
    if not libc.is_file():
        raise FileNotFoundError("Built ARM32 vendor Bionic required: " + str(libc))
    blob = libc.read_bytes()
    if blob[:7] != b"\x7fELF\x01\x01\x01" or struct.unpack_from("<H", blob, 18)[0] != 40:
        raise ValueError("Bionic input must be little-endian ELF32 ARM")
    out.mkdir(parents=True, exist_ok=True)
    target = out / "sound_trigger.primary.xboot_silent.so"
    source = ROOT / "android/bootfix/sound_trigger_silent.c"
    flags = [str(clang), "--target=armv7a-linux-androideabi35", "-march=armv7-a", "-mthumb",
             "-std=gnu11", "-O2", "-Wall", "-Wextra", "-Werror", "-fPIC",
             "-fvisibility=hidden", "-ffreestanding", "-fno-builtin", "-fno-stack-protector",
             "-D__ANDROID_VENDOR__", "-nostdlib", "-shared", "-fuse-ld=lld",
             "-Wl,--no-undefined,-z,relro,-z,now,--build-id=sha1",
             "-Wl,-soname,sound_trigger.primary.xboot_silent.so"]
    for path in ("bionic/libc/include", "bionic/libc/kernel/uapi",
                 "bionic/libc/kernel/uapi/asm-arm", "bionic/libc/kernel/android"):
        flags += ["-isystem", str(aosp / path)]
    command = flags + header_flags(aosp) + [str(source), str(libc), "-o", str(target)]
    subprocess.run(command, check=True)
    readelf = clang_root / "bin/llvm-readelf"
    dynamic = subprocess.check_output([str(readelf), "-d", str(target)], text=True)
    symbols = subprocess.check_output([str(readelf), "--dyn-syms", str(target)], text=True)
    needed = re.findall(r"\(NEEDED\).*\[([^]]+)\]", dynamic)
    undefined = sorted(set(re.findall(r"\bUND[ \t]+(\S+)", symbols)))
    imports = {name.split("@")[0] for name in undefined}
    if needed != ["libc.so"] or not imports <= {"calloc", "free", "memset", "memcpy", "strcmp", "__aeabi_memcpy4"}:
        raise ValueError("Unexpected runtime dependency: " + repr((needed, undefined)))
    if not re.search(r"GLOBAL\s+DEFAULT\s+\d+\s+HMI\b", symbols):
        raise ValueError("HAL HMI is not publicly exported")
    product = target.read_bytes()
    if product[:7] != b"\x7fELF\x01\x01\x01" or struct.unpack_from("<H", product, 18)[0] != 40:
        raise ValueError("HAL must be ELF32 ARM")
    headers = [aosp / path for path in ("hardware/libhardware/include/hardware/sound_trigger.h",
        "hardware/libhardware/include/hardware/hardware.h", "system/media/audio/include/system/sound_trigger.h")]
    report = {"diagnostic_only": True, "voice_wakeup_supported": False,
        "hardware_io": False, "codec_fixed": False, "real_codec_status": "EPROBE_DEFER unresolved",
        "device_operations": False, "module_api": "1.0", "device_api": "1.3",
        "architecture": "ELF32 ARM little-endian", "clang_version": version,
        "clang_sha256": hashlib.sha256(clang.read_bytes()).hexdigest(),
        "libc_sha256": hashlib.sha256(blob).hexdigest(),
        "header_sha256": {str(p.relative_to(aosp)): hashlib.sha256(p.read_bytes()).hexdigest() for p in headers},
        "source_sha256": hashlib.sha256(source.read_bytes()).hexdigest(),
        "output_sha256": hashlib.sha256(product).hexdigest(), "needed": needed,
        "undefined_symbols": undefined, "undefined_resolution": "linked against built ARM32 vendor Bionic with --no-undefined",
        "command": command, "elapsed_seconds": round(time.monotonic() - started, 3)}
    (out / "build.json").write_text(json.dumps(report, indent=2) + "\n")
    print(json.dumps({"output": str(target), "elapsed_seconds": report["elapsed_seconds"],
                      "needed": needed, "undefined_symbols": undefined}))
    return report


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--aosp-root", type=Path, default=ROOT.parent / "AOSP-OP8")
    parser.add_argument("--out", type=Path, default=ROOT / "artifacts/android-silent-soundtrigger")
    args = parser.parse_args()
    build(args.aosp_root.resolve(), args.out.resolve())
