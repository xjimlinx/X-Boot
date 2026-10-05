#!/usr/bin/env python3
"""Create OP8 X-Boot FIT and header-v2 image, entirely offline."""
import argparse
import gzip
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess

import libfdt
from formats import arm64_image, boot_v2, dtb, dt_entries, make_boot_v2, replace_init
from usb_console import set_usb_console_tree
from keys_patch import set_keys_control_tree

ROOT = Path(__file__).resolve().parents[1]


def sha(data):
    return hashlib.sha256(data).hexdigest()


def read_input(spec, records):
    path = (ROOT / spec["path"]).resolve()
    if not path.is_file():
        raise ValueError(f"missing input: {path}")
    data = path.read_bytes()
    actual = sha(data)
    if actual != spec["sha256"]:
        raise ValueError(f"input changed: {path} (SHA-256 {actual})")
    records.append({"path": str(path), "sha256": actual, "bytes": len(data)})
    return data


def op8_tree(blob):
    f = dtb(blob)
    compatibles = f.getprop(0, "compatible").as_stringlist()
    if "oneplus,instantnoodle" not in compatibles or "qcom,sm8250" not in compatibles:
        raise ValueError("Linux/control DTB must identify OnePlus 8 instantnoodle + SM8250")
    return f


def control_tree(blob, usb_console=False, configure_keys=True):
    f = op8_tree(blob)
    before = bytes(f.getprop(f.path_offset("/memory"), "reg"))
    # ABL must fill the memory banks at runtime; never freeze a phone's RAM map.
    if (bytes(f.getprop(0, "#address-cells")) != b"\x00\x00\x00\x02" or
            bytes(f.getprop(0, "#size-cells")) != b"\x00\x00\x00\x02" or
            len(before) != 16 or not any(before[:8]) or any(before[8:])):
        raise ValueError("expected a template DTB with zero-sized /memory")
    f.resize(f.totalsize() + 65536)
    fb = f.path_offset("/chosen/framebuffer@9c000000")
    f.setprop_str(fb, "status", "okay")
    chosen = f.path_offset("/chosen")
    for prop in ("linux,initrd-start", "linux,initrd-end", "bootargs", "kaslr-seed", "rng-seed"):
        f.delprop(chosen, prop, quiet=(libfdt.NOTFOUND,))
    f.setprop_str(0, "model", "X-Boot / OnePlus 8 (experimental)")
    symbols = f.path_offset("/__symbols__", quiet=(libfdt.NOTFOUND,))
    if symbols < 0:
        symbols = f.add_subnode(0, "__symbols__")
    f.setprop_str(symbols, "cont_splash", "/reserved-memory/framebuffer@9c000000")
    if usb_console:
        set_usb_console_tree(f)
    if configure_keys:
        set_keys_control_tree(f)
    f.pack()
    return bytes(f.as_bytearray())


def android_tree(boot, spec, records, out):
    entries = dt_entries(boot["dtb"])
    index = spec["dtb_index"]
    if not isinstance(index, int) or index < 0 or index >= len(entries):
        raise ValueError("Android DTB index outside boot image collection")
    base = out / "android-base.dtb"
    base.write_bytes(entries[index])
    overlays = []
    if "dtbo" in spec:
        tables = dt_entries(read_input(spec["dtbo"], records))
        indexes = spec["dtbo_indexes"]
        if not indexes:
            raise ValueError("DTBO requires an explicit nonempty index list")
        for number, index in enumerate(indexes):
            if not isinstance(index, int) or index < 0 or index >= len(tables):
                raise ValueError("Android DTBO index outside table")
            path = out / f"android-overlay-{number}.dtbo"
            path.write_bytes(tables[index])
            overlays.append(path)
    merged = out / "android-merged.dtb"
    if overlays:
        subprocess.run(["fdtoverlay", "-i", str(base), "-o", str(merged), *map(str, overlays)], check=True)
        blob = merged.read_bytes()
    else:
        blob = base.read_bytes()
    f = dtb(blob)
    compatibles = f.getprop(0, "compatible").as_stringlist()
    # This vendor tree is generic Kona. Identity relies on the explicit,
    # hash-pinned OP8 profile and historical ABL dtb_idx/dtbo_idx evidence.
    if "qcom,kona" not in compatibles or spec.get("project") != "19821":
        raise ValueError("Android profile must explicitly identify OP8 project19821/Kona")
    f.resize(f.totalsize() + 65536)
    f.setprop(0, "compatible", b"oneplus,instantnoodle\0qcom,sm8250\0" + bytes(f.getprop(0, "compatible")))
    chosen = f.path_offset("/chosen", quiet=(libfdt.NOTFOUND,))
    if chosen >= 0:
        for prop in ("linux,initrd-start", "linux,initrd-end", "bootargs", "kaslr-seed", "rng-seed"):
            f.delprop(chosen, prop, quiet=(libfdt.NOTFOUND,))
    f.pack()
    return bytes(f.as_bytearray())


def quote(value):
    # JSON quoting is valid DTS string quoting for the ASCII strings we permit.
    if any(ord(c) < 32 or ord(c) > 126 for c in value):
        raise ValueError("DTS strings must be printable ASCII")
    return json.dumps(value)


def make_fit(entries, out, target="oneplus,instantnoodle", mkimage=None):
    images, configs = [], []
    for name, entry in entries.items():
        if name not in ("linux", "android"):
            raise ValueError("unsupported OS entry")
        args = entry["bootargs"]
        if len(args) >= 2048:
            raise ValueError("bootargs too long")
        for kind, kind_type in (("kernel", "kernel"), ("ramdisk", "ramdisk"), ("fdt", "flat_dt")):
            data = entry[kind]
            (out / f"{name}-{kind}.bin").write_bytes(data)
            compression = "gzip" if kind == "kernel" and data.startswith(b"\x1f\x8b") else "none"
            images.append(f'''{name}-{kind} {{
                description = "X-Boot {name} {kind}";
                data = /incbin/("{name}-{kind}.bin");
                type = "{kind_type}"; arch = "arm64"; os = "linux";
                compression = "{compression}";
                hash-1 {{ algo = "sha256"; }};
            }};''')
        slot = f'xboot,slot = {quote(entry["slot"])};' if name == "android" else ""
        configs.append(f'''{name} {{
            description = "X-Boot {name}"; xboot,os = "{name}";
            xboot,bootargs = {quote(args)}; {slot}
            kernel = "{name}-kernel"; ramdisk = "{name}-ramdisk"; fdt = "{name}-fdt";
        }};''')
    its = f'''/dts-v1/;
    / {{ description = "X-Boot multi-OS bundle"; #address-cells = <2>;
        xboot,target = {quote(target)};
        images {{ {"\n".join(images)} }};
        configurations {{ {"\n".join(configs)} }};
    }};
    '''
    (out / "xboot.its").write_text(its)
    mkimage = mkimage or ROOT / "build/op8/tools/mkimage"
    environment = dict(os.environ, SOURCE_DATE_EPOCH="1790956800")
    subprocess.run([str(mkimage), "-f", "xboot.its", "xboot.itb"], cwd=out, env=environment,
                   check=True, stdout=subprocess.DEVNULL)
    bundle = (out / "xboot.itb").read_bytes()
    # Independently verify mkimage's embedded bytes and hashes.
    fit = dtb_fit(bundle)
    for name, entry in entries.items():
        for kind in ("kernel", "ramdisk", "fdt"):
            node = fit.path_offset(f"/images/{name}-{kind}")
            payload = bytes(fit.getprop(node, "data"))
            digest = bytes(fit.getprop(fit.path_offset(f"/images/{name}-{kind}/hash-1"), "value"))
            if payload != entry[kind] or digest != hashlib.sha256(payload).digest():
                raise ValueError("FIT round-trip or hash mismatch")
    return bundle


def dtb_fit(blob):
    if libfdt.fdt_check_full(bytearray(blob), len(blob)):
        raise ValueError("invalid FIT structure")
    return libfdt.Fdt(blob)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--profile", type=Path, required=True)
    parser.add_argument("--output", type=Path, default=ROOT / "artifacts/op8")
    parser.add_argument("--uboot", type=Path, default=ROOT / "build/op8/u-boot-nodtb.bin",
                        help="Use a separately recorded U-Boot binary for isolated trials")
    args = parser.parse_args()
    profile = json.loads(args.profile.read_text())
    if profile.get("target") != "oneplus,instantnoodle":
        raise ValueError("profile is not for OnePlus 8")
    out = args.output.resolve()
    if not out.is_relative_to(ROOT):
        raise ValueError("output must stay inside X-Boot")
    out.mkdir(parents=True, exist_ok=True)
    inputs = []
    linux = profile["linux"]
    linux_kernel = read_input(linux["kernel"], inputs)
    _, linux_info = arm64_image(linux_kernel)
    linux_dtb = read_input(linux["dtb"], inputs)
    op8_tree(linux_dtb)
    linux_rd = replace_init(read_input(linux["ramdisk"], inputs), (ROOT / "initramfs/init").read_bytes())
    if any(token.startswith(("root=", "op8.arch=")) for token in linux["bootargs"].split()):
        raise ValueError("Linux args must use explicit xboot.root=PARTUUID, never legacy root selection")
    if sum(token.startswith("xboot.root=") for token in linux["bootargs"].split()) > 1:
        raise ValueError("duplicate Linux root selector")
    for token in linux["bootargs"].split():
        if token.startswith("xboot.root=") and not re.fullmatch(
                r"xboot.root=PARTUUID=[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}", token):
            raise ValueError("invalid Linux PARTUUID")
    linux_payload_dtb = linux_dtb
    if linux.get("silent"):
        # The SM8250 sound-card driver is built into this matching kernel.
        # Disable its card only in this local diagnostic payload, not upstream.
        silent = op8_tree(linux_dtb)
        silent.resize(silent.totalsize() + 4096)
        sound = silent.path_offset("/sound", quiet=(libfdt.NOTFOUND,))
        if sound < 0:
            raise ValueError("Cannot enforce silent Linux: sound card node missing")
        silent.setprop_str(sound, "status", "disabled")
        silent.pack()
        linux_payload_dtb = bytes(silent.as_bytearray())
    entries = {"linux": {"kernel": linux_kernel, "ramdisk": linux_rd, "fdt": linux_payload_dtb,
                         "bootargs": linux["bootargs"]}}
    kernel_info = {"linux": linux_info}
    if "android" in profile:
        android = profile["android"]
        if android["slot"] not in ("a", "b"):
            raise ValueError("invalid Android slot")
        boot = boot_v2(read_input(android["boot"], inputs))
        android_kernel = read_input(android["kernel"], inputs) if "kernel" in android else boot["kernel"]
        raw, info = arm64_image(android_kernel)
        kernel_info["android"] = info
        # A saved boot header can contain mode=normal; remove runtime fields
        # only when using its default command line. Explicit overrides must
        # not spoof firmware security or select a different slot.
        runtime_keys = ("androidboot.slot_suffix=", "androidboot.mode=", "androidboot.verifiedbootstate=")
        android_args = android.get("bootargs", " ".join(t for t in boot["cmdline"].split()
                                                       if not t.startswith(runtime_keys)))
        if any(t.startswith(("androidboot.slot_suffix=", "androidboot.mode=", "androidboot.verifiedbootstate="))
               for t in android_args.split()):
            raise ValueError("Android runtime security/mode/slot values must come from ABL")
        android_ramdisk = read_input(android["ramdisk"], inputs) if "ramdisk" in android else boot["ramdisk"]
        entries["android"] = {"kernel": gzip.compress(raw, mtime=0), "ramdisk": android_ramdisk,
                              "fdt": android_tree(boot, android, inputs, out),
                              "bootargs": android_args, "slot": android["slot"]}
    bundle = make_fit(entries, out)
    control = control_tree(linux_dtb, usb_console=profile.get("usb_console", False))
    (out / "instantnoodle-xboot.dtb").write_bytes(control)
    uboot_path = args.uboot.resolve()
    uboot = uboot_path.read_bytes()
    inputs.append({"path": str(uboot_path), "sha256": sha(uboot), "bytes": len(uboot)})
    arm64_image(uboot)
    shell = profile.get("abl_shell", "control")
    if shell == "android":
        if "android" not in profile:
            raise ValueError("Android ABL shell requires an Android boot input")
        # Use the complete unmodified vendor collection so ABL can select its
        # normal index and apply the installed DTBO. U-Boot finds the private
        # control tree at _end and imports runtime metadata before relocation.
        internal = libfdt.Fdt(control)
        internal.resize(len(control) + 65536)
        control = bytes(internal.as_bytearray())
        (out / "instantnoodle-xboot.dtb").write_bytes(control)
        outer_kernel = uboot + control
        outer_dtb = boot["dtb"]
        arm64_image(outer_kernel)
    elif shell == "control":
        outer_kernel, outer_dtb = uboot, control
    else:
        raise ValueError("unsupported ABL shell")
    (out / "abl-shell.dtb").write_bytes(outer_dtb)
    # ABL passes this header's OS/patch versions to Keymaster before U-Boot
    # runs. Preserve the Android input exactly; zero can reject its data keys.
    boot_os_version = boot["os_version"] if "android" in profile else 0
    image = make_boot_v2(gzip.compress(outer_kernel, mtime=0), bundle, outer_dtb,
                         os_version=boot_os_version)
    (out / "xboot-op8-experimental.img").write_bytes(image)
    manifest = {"brand": "X-Boot", "version": "0.1", "target": profile["target"],
                "upstream": json.loads((ROOT / "upstream.lock.json").read_text()),
                "profile_sha256": sha(args.profile.read_bytes()), "inputs": inputs,
                "entries": list(entries), "kernels": kernel_info,
                "android_dtb_selection": profile.get("android", {}).get("dtb_index"),
                "android_dtbo_selection": profile.get("android", {}).get("dtbo_indexes"),
                "linux_root_configured": "xboot.root=PARTUUID=" in linux["bootargs"],
                "image_sha256": sha(image), "image_bytes": len(image), "fit_sha256": sha(bundle),
                "bootloader_sha256": sha(uboot), "control_dtb_sha256": sha(control),
                "abl_shell": shell, "abl_dtb_sha256": sha(outer_dtb),
                "embedded_control_dtb": shell == "android",
                "boot_header_os_version": boot_os_version,
                "validation": "host build, structural checks and payload SHA-256 round-trip only",
                "hardware_tested": False, "avb_footer": False, "device_operations": False}
    (out / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n")
    (out / "SHA256SUMS").write_text("".join(f"{sha((out / name).read_bytes())}  {name}\n" for name in
          ("xboot-op8-experimental.img", "xboot.itb", "instantnoodle-xboot.dtb")))
    print(json.dumps(manifest, indent=2))


if __name__ == "__main__":
    main()
