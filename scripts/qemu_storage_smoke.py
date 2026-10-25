#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-or-later
"""Read synthetic GPT FIT stores and hand off ARM64 fixtures. No phone access."""
import argparse
import binascii
import json
import os
from pathlib import Path
import select
import struct
import subprocess
import time
import uuid

import libfdt
import qemu_smoke

ROOT = Path(__file__).resolve().parents[1]
ANDROID_UUID = "11111111-2222-4333-8444-555555555555"
LINUX_UUID = "66666666-7777-4888-8999-aaaaaaaaaaaa"
ADDR = 0x48000000


def packed(f):
    f.pack()
    return bytes(f.as_bytearray())


def selector(blob, bindings):
    f = libfdt.Fdt(blob)
    f.resize(len(blob) + 4096)
    stores = f.add_subnode(0, "xboot-stores")
    for role, value in bindings.items():
        stores = f.path_offset("/xboot-stores")
        node = f.add_subnode(stores, role)
        for key, item in (value.items() if isinstance(value, dict) else {"partuuid": value}.items()):
            node = f.path_offset('/xboot-stores/' + role)
            f.setprop_str(node, key, item)
    return packed(f)


def independent(blob, role):
    f = libfdt.Fdt(blob)
    f.resize(len(blob) + 1024)
    other = "android" if role == "linux" else "linux"
    f.del_node(f.path_offset(f"/configurations/{other}"))
    for kind in ("kernel", "ramdisk", "fdt"):
        f.del_node(f.path_offset(f"/images/{other}-{kind}"))
    node = f.path_offset(f"/configurations/{role}")
    args = f.getprop(node, "xboot,bootargs").as_str()
    f.setprop_str(node, "xboot,bootargs", args + " xboot.source=store")
    return packed(f)


def disk(path, entries, sector=512, part_mib=1):
    """Sparse synthetic disk with primary/backup GPT; never open a block device."""
    if path.exists():
        raise ValueError("refuse to overwrite an existing fixture")
    blocks = 64 * 1024 * 1024 // sector
    table = bytearray(128 * 128)
    table_blocks = len(table) // sector
    for i, (role, partuuid, blob, name) in enumerate(entries):
        start, count = (i * part_mib + 1) * 1024 * 1024 // sector, part_mib * 1024 * 1024 // sector
        if len(blob) > count * sector:
            raise ValueError("fixture exceeds its partition")
        struct.pack_into("<16s16sQQQ72s", table, i * 128,
            uuid.UUID("0fc63daf-8483-4772-8e79-3d69d8477de4").bytes_le,
            uuid.UUID(partuuid).bytes_le, start, start + count - 1, 0,
            name.encode("utf-16-le"))
    def header(current, backup, location):
        h = bytearray(sector)
        struct.pack_into("<8sIIIIQQQQ16sQIII", h, 0, b"EFI PART", 0x10000,
            92, 0, 0, current, backup, 2 + table_blocks,
            blocks - table_blocks - 2,
            uuid.UUID("01234567-89ab-4cde-8fab-0123456789ab").bytes_le,
            location, 128, 128, binascii.crc32(table))
        struct.pack_into("<I", h, 16, binascii.crc32(h[:92]))
        return h
    with path.open("xb") as f:
        f.truncate(blocks * sector)
        mbr = bytearray(sector)
        struct.pack_into("<B3sB3sII", mbr, 446, 0, b"\x00\x02\x00", 0xee,
                         b"\xff\xff\xff", 1, blocks - 1)
        mbr[510:512] = b"\x55\xaa"
        f.write(mbr)
        f.seek(sector); f.write(header(1, blocks - 1, 2)); f.write(table)
        f.seek((blocks - 1 - table_blocks) * sector); f.write(table)
        f.write(header(blocks - 1, 1, blocks - 1 - table_blocks))
        for i, (_, _, blob, _) in enumerate(entries):
            f.seek((i * part_mib + 1) * 1024 * 1024); f.write(blob)


def exercise(build, out, name, bundle, disk_path, commands, expected, forbidden=(), sector=512):
    selector_path = out / (name + ".itb")
    selector_path.write_bytes(bundle)
    cmd = ["qemu-system-aarch64", "-M", "virt", "-cpu", "cortex-a72", "-m", "1024",
           "-nographic", "-monitor", "none", "-nic", "none", "-bios", str(build / "u-boot.bin"),
           "-device", f"loader,file={selector_path},addr={ADDR:#x}"]
    if disk_path:
        cmd += ["-drive", f"if=none,file={disk_path},format=raw,id=store,readonly=on",
                "-device", f"virtio-blk-device,drive=store,logical_block_size={sector},physical_block_size={sector}"]
    proc = subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    data = bytearray()
    def wait(needle, begin=0):
        deadline = time.monotonic() + 30
        while needle not in data[begin:]:
            if time.monotonic() >= deadline or proc.poll() is not None:
                raise RuntimeError(f"{name}: did not see {needle!r}")
            readable, _, _ = select.select([proc.stdout], [], [], .2)
            if readable:
                chunk = os.read(proc.stdout.fileno(), 65536)
                if not chunk:
                    raise RuntimeError(f"{name}: output closed")
                data.extend(chunk)
    try:
        wait(b"X-Boot> ")
        setup = [f"setenv xboot_addr {ADDR:x}", f"setenv xboot_size {len(bundle):x}"]
        for command in setup + commands:
            before = len(data)
            proc.stdin.write(command.encode() + b"\n"); proc.stdin.flush()
            if command.startswith("xboot boot"):
                break
            wait(b"X-Boot> ", before)
        for needle in expected:
            wait(needle.encode())
        for needle in forbidden:
            if needle.encode() in data:
                raise RuntimeError(f"{name}: unexpected {needle}")
        if b"XBOOT-HANDOFF: FAIL" in data or b'Synchronous Abort' in data:
            raise RuntimeError(f"{name}: ARM64 fixture failure")
        print("PASS", name)
    finally:
        proc.terminate()
        try:
            tail, _ = proc.communicate(timeout=3)
        except subprocess.TimeoutExpired:
            proc.kill(); tail, _ = proc.communicate()
        data.extend(tail)
        (out / (name + ".log")).write_bytes(data)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--build", type=Path, default=ROOT / "build/storage-qemu")
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    build, out = args.build.resolve(), args.out.resolve()
    if not build.is_relative_to(ROOT) or not out.is_relative_to(ROOT):
        raise ValueError("keep host fixtures inside X-Boot")
    out.mkdir(parents=True, exist_ok=False)
    qemu_smoke.OUT = out
    qemu_smoke.fixture(mkimage=build / "tools/mkimage")
    bundle = (out / "xboot.itb").read_bytes()
    standalone = {role: independent(bundle, role) for role in ("linux", "android")}
    bind = {"linux": LINUX_UUID, "android": ANDROID_UUID}
    bound = selector(bundle, bind)
    entries = [(role, bind[role], standalone[role], "xboot_" + role) for role in bind]
    good = out / "good.img"; disk(good, entries)
    large = out / "sector4096.img"; disk(large, entries, sector=4096)
    duplicate = out / "duplicate.img"; disk(duplicate, entries + [entries[0]])
    wrong_label = out / "wrong-label.img"; disk(wrong_label, [(*entries[0][:3], "linux_root")])
    corrupt_blob = bytearray(standalone["linux"])
    f = libfdt.Fdt(corrupt_blob)
    payload = bytes(f.getprop(f.path_offset("/images/linux-kernel"), "data"))
    corrupt_blob[corrupt_blob.index(payload) + len(payload) // 2] ^= 0x80
    corrupt = out / "corrupt.img"; disk(corrupt, [("linux", LINUX_UUID, corrupt_blob, "xboot_linux")])
    wrong_role = out / "wrong-role.img"; disk(wrong_role, [("linux", LINUX_UUID, standalone["android"], "xboot_linux")])
    huge_blob = bytearray(standalone["linux"]); struct.pack_into(">I", huge_blob, 4, 0xffffffff)
    huge = out / "huge.img"; disk(huge, [("linux", LINUX_UUID, huge_blob, "xboot_linux")])
    wrong_target = libfdt.Fdt(standalone["linux"]); wrong_target.resize(len(standalone["linux"]) + 128)
    wrong_target.setprop_str(0, "xboot,target", "oneplus,instantnoodlep")
    target = out / "target.img"; disk(target, [("linux", LINUX_UUID, packed(wrong_target), "xboot_linux")])
    slot_tree = libfdt.Fdt(standalone["android"])
    slot_tree.setprop_str(slot_tree.path_offset("/configurations/android"), "xboot,slot", "b")
    slot_image = out / "wrong-slot.img"
    disk(slot_image, [("android", ANDROID_UUID, packed(slot_tree), "xboot_android")])
    trunc_blob = bytearray(standalone["linux"]); struct.pack_into(">I", trunc_blob, 4, 1024 * 1024 + 1)
    trunc_image = out / "extent-overrun.img"
    disk(trunc_image, [("linux", LINUX_UUID, trunc_blob, "xboot_linux")])
    external_tree = libfdt.Fdt(standalone["linux"])
    external_tree.resize(len(standalone["linux"]) + 128)
    external_tree.setprop_u32(external_tree.path_offset("/images/linux-kernel"), "data-position", 0)
    external_image = out / "external-data.img"
    disk(external_image, [("linux", LINUX_UUID, packed(external_tree), "xboot_linux")])
    files = out / 'fs-input/boot/xboot-store'
    files.mkdir(parents=True)
    for role in ('android', 'linux'):
        (files / (role + '.itb')).write_bytes(standalone[role])
    (files / 'corrupt.itb').write_bytes(corrupt_blob)
    fs_image = out / 'ext4.img'
    with fs_image.open('xb') as stream:
        stream.truncate(32 * 1024 * 1024)
    subprocess.run(['mkfs.ext4', '-q', '-F', '-O', '^metadata_csum_seed,^orphan_file',
                    '-d', str(out / 'fs-input'), str(fs_image)], check=True)
    fs_disk = out / 'filesystem.img'
    disk(fs_disk, [('linux', LINUX_UUID, fs_image.read_bytes(), 'xboot-test-store')], part_mib=32)
    file_bindings = {role: {'partuuid': LINUX_UUID, 'partition-label': 'xboot-test-store',
                            'path': '/boot/xboot-store/' + role + '.itb'} for role in bind}
    file_bound = selector(bundle, file_bindings)
    runtime = ["fdt addr ${fdtcontroladdr}",
        'fdt set /chosen bootargs "androidboot.verifiedbootstate=orange androidboot.slot_suffix=_a"']
    cases = [
        ("linux-store", bound, good, ["xboot boot linux"],
         ["independent linux store verified", "xboot.source=store", "XBOOT-HANDOFF: linux PASS"], []),
        ("android-store", bound, good, runtime + ["xboot boot android"],
         ["independent android store verified", "xboot.source=store", "XBOOT-HANDOFF: android PASS"], []),
        ("strict-check", bound, good, runtime + ["xboot store-check linux", "xboot store-check android", "xboot store-check linux"],
         ["independent android store verified", "independent linux store verified"], ["store check failed"]),
        ("unconfigured", bundle, good, ["xboot boot linux"],
         ["XBOOT-HANDOFF: linux PASS"], ["xboot.source=store", "independent linux store verified"]),
        ("malformed-uuid", selector(bundle, {"linux": "bad-uuid"}), good, ["xboot boot linux"],
         ["using embedded fallback", "XBOOT-HANDOFF: linux PASS"], ["xboot.source=store"]),
        ("only-selected-role", selector(bundle, {"linux": LINUX_UUID, "android": "bad-unselected"}), good,
         ["xboot boot linux"], ["independent linux store verified", "xboot.source=store", "XBOOT-HANDOFF: linux PASS"], []),
        ("android-slot-mismatch", bound, slot_image, runtime + ["xboot boot android"],
         ["using embedded fallback", "XBOOT-HANDOFF: android PASS"], ["xboot.source=store"]),
        ('file-linux', file_bound, fs_disk, ['xboot boot linux'],
         ['read FIT file /boot/xboot-store/linux.itb', 'xboot.source=store', 'XBOOT-HANDOFF: linux PASS'], []),
        ('file-android', file_bound, fs_disk, runtime + ['xboot boot android'],
         ['read FIT file /boot/xboot-store/android.itb', 'xboot.source=store', 'XBOOT-HANDOFF: android PASS'], []),
        ('file-repeated-check', file_bound, fs_disk, runtime + ['xboot store-check linux', 'xboot store-check android', 'xboot store-check linux'],
         ['independent linux store verified', 'independent android store verified'], ['store check failed']),
        ('embedded-rescue', file_bound, fs_disk, ['xboot boot-embedded linux'],
         ['XBOOT-HANDOFF: linux PASS'], ['xboot.source=store', 'read FIT file', 'probing UFS']),
        ('file-missing', selector(bundle, {'linux': {**file_bindings['linux'], 'path': '/boot/xboot-store/missing.itb'}}),
         fs_disk, ['xboot boot linux'], ['using embedded fallback', 'XBOOT-HANDOFF: linux PASS'], ['xboot.source=store']),
        ('file-corrupt', selector(bundle, {'linux': {**file_bindings['linux'], 'path': '/boot/xboot-store/corrupt.itb'}}),
         fs_disk, ['xboot boot linux'], ['SHA-256 verification failed', 'using embedded fallback', 'XBOOT-HANDOFF: linux PASS'], ['xboot.source=store']),
        ('file-traversal', selector(bundle, {'linux': {**file_bindings['linux'], 'path': '/boot/../file.itb'}}),
         fs_disk, ['xboot boot linux'], ['using embedded fallback', 'XBOOT-HANDOFF: linux PASS'], ['xboot.source=store']),
    ]
    for name, image in [("missing-store", None), ("duplicate-uuid", duplicate),
                        ("wrong-label", wrong_label), ("corrupt", corrupt), ("wrong-role", wrong_role),
                        ("oversize", huge), ("wrong-target", target),
                        ("extent-overrun", trunc_image), ("external-data", external_image)]:
        cases.append((name, bound, image, ["xboot boot linux"],
                      ["using embedded fallback", "XBOOT-HANDOFF: linux PASS"], ["xboot.source=store"]))
    results = []
    for name, fit, image, commands, expected, forbidden in cases:
        exercise(build, out, name, fit, image, commands, expected, forbidden)
        results.append({"name": name, "passed": True})
    exercise(build, out, "sector4096", bound, large, ["xboot boot linux"],
             ["independent linux store verified", "XBOOT-HANDOFF: linux PASS"], sector=4096)
    results.append({"name": "sector4096", "passed": True})
    (out / "results.json").write_text(json.dumps({"tests": results, "phone_access": False,
        "scope": "ARM64 QEMU virtio/GPT fixtures; no OP8 UFS or real OS validation"}, indent=2) + "\n")


if __name__ == "__main__":
    main()
