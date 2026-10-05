#!/usr/bin/env python3
"""Inventory EROFS from on-disk metadata and hash decompressed regular files.

Never trusts extracted uid/mode/xattrs (ordinary extraction cannot preserve
these). Uses pinned fsck.erofs only for file data; directory/inode/xattr records
are read directly. Rejects unsupported layouts/features rather than guessing.
Only writes verification artifacts and temporary extraction under --out.
"""
import argparse
from collections import defaultdict
import hashlib
import json
import mmap
import os
from pathlib import Path
import stat
import struct
import subprocess
import tarfile
import tempfile

ROOT = Path(__file__).resolve().parents[1]
TOOLS = ROOT.parent / "AOSP-OP8/out/host/linux-x86/bin"
NATIVE_SHA = "d9fb0160f2f5255890065461d542a66d74d5feae043cbe523141fb64f887e0ec"
HAL_PATH = "/lib/hw/sound_trigger.primary.xboot_silent.so"
PREFIXES = {1: "user.", 2: "system.posix_acl_access", 3: "system.posix_acl_default",
            4: "trusted.", 6: "security."}


def erofs_tar_base64(value):
    # erofs-utils' LIBARCHIVE.xattr decoder consumes low bits first and uses
    # comma for index 63. Standard RFC4648 base64 silently corrupts labels.
    alphabet = "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789+,"
    acc = bits = 0; result = []
    for byte in value:
        acc |= byte << bits; bits += 8
        while bits >= 6:
            result.append(alphabet[acc & 63]); acc >>= 6; bits -= 6
    if bits: result.append(alphabet[acc & 63])
    return "".join(result) + "=" * (-len(result) % 4)


def sha(path):
    with Path(path).open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


class Erofs:
    def __init__(self, path):
        self.file = Path(path).open("rb")
        self.data = mmap.mmap(self.file.fileno(), 0, access=mmap.ACCESS_READ)
        if self.u32(1024) != 0xe0f5e1e2:
            raise ValueError("Not a raw EROFS filesystem")
        self.block = 1 << self.data[1036]
        if self.block < 512 or self.block > 65536:
            raise ValueError("Invalid block size")
        self.root = self.u16(1038)
        self.meta = self.u32(1064) * self.block
        self.xattr = self.u32(1068) * self.block
        self.buildtime = struct.unpack_from("<Q", self.data, 1048)[0]
        self.buildnsec = self.u32(1056)
        if self.data[1115]:
            raise ValueError("Long xattr prefixes need explicit support")
        if self.u16(1110):
            raise ValueError("External EROFS devices are unsupported")

    def close(self):
        self.data.close(); self.file.close()

    def read(self, pos, size):
        if pos < 0 or size < 0 or pos + size > len(self.data):
            raise ValueError("EROFS range outside image")
        return self.data[pos:pos + size]

    def u16(self, pos):
        return struct.unpack("<H", self.read(pos, 2))[0]

    def u32(self, pos):
        return struct.unpack("<I", self.read(pos, 4))[0]

    def inode(self, nid):
        pos = self.meta + nid * 32
        form, count, mode = struct.unpack("<HHH", self.read(pos, 6))
        if form & ~15:
            raise ValueError("Unknown inode format")
        extended = form & 1
        size = struct.unpack("<Q" if extended else "<I", self.read(pos + 8, 8 if extended else 4))[0]
        uid = self.u32(pos + 24) if extended else self.u16(pos + 24)
        gid = self.u32(pos + 28) if extended else self.u16(pos + 26)
        mtime = struct.unpack("<Q", self.read(pos + 32, 8))[0] if extended else self.buildtime
        nsec = self.u32(pos + 40) if extended else self.buildnsec
        ino_size = 64 if extended else 32
        xsize = 12 + (count - 1) * 4 if count else 0
        attrs = {}
        def entry(at):
            length, index, val_size = struct.unpack("<BBH", self.read(at, 4))
            if index not in PREFIXES:
                raise ValueError("Unknown xattr prefix index " + str(index))
            name = PREFIXES[index] + os.fsdecode(self.read(at + 4, length))
            if name in attrs:
                raise ValueError("Duplicate xattr " + name)
            attrs[name] = self.read(at + 4 + length, val_size).hex()
            return (4 + length + val_size + 3) & ~3
        if xsize:
            body = pos + ino_size
            shared = self.read(body + 4, 1)[0]
            cursor = body + 12
            for _ in range(shared):
                entry(self.xattr + self.u32(cursor) * 4)
                cursor += 4
            while cursor < body + xsize:
                if not any(self.read(cursor, body + xsize - cursor)):
                    break
                cursor += entry(cursor)
            if cursor > body + xsize:
                raise ValueError("Xattrs exceed inode body")
        return {"nid": nid, "pos": pos, "inode_size": ino_size, "xattr_size": xsize,
                "layout": (form >> 1) & 7, "size": size, "raw": self.u32(pos + 16),
                "uid": uid, "gid": gid, "mode": mode, "mtime": mtime, "mtime_nsec": nsec,
                "nlink": self.u32(pos + 44) if extended else self.u16(pos + 6), "xattrs": attrs}

    def flat(self, inode):
        if inode["layout"] not in (0, 2):
            raise ValueError("Directory/symlink needs flat layout")
        size = inode["size"]
        tail = size % self.block if inode["layout"] == 2 else 0
        result = self.read(inode["raw"] * self.block, size - tail) if size != tail else b""
        if tail:
            result += self.read(inode["pos"] + inode["inode_size"] + inode["xattr_size"], tail)
        return result

    def inventory(self):
        entries = {}
        def visit(path, nid, ancestors):
            if path in entries or nid in ancestors:
                raise ValueError("Duplicate path or cyclic directory")
            inode = self.inode(nid)
            entries[path] = inode
            if stat.S_ISLNK(inode["mode"]):
                inode["target"] = os.fsdecode(self.flat(inode))
            elif stat.S_ISDIR(inode["mode"]):
                blob = self.flat(inode)
                for start in range(0, len(blob), self.block):
                    block = blob[start:start + self.block]
                    if len(block) < 12:
                        raise ValueError("Truncated directory")
                    first = struct.unpack_from("<H", block, 8)[0]
                    if first % 12 or first > len(block):
                        raise ValueError("Invalid directory name offset")
                    count = first // 12
                    for index in range(count):
                        child, off, _, _ = struct.unpack_from("<QHBB", block, index * 12)
                        end = struct.unpack_from("<H", block, (index + 1) * 12 + 8)[0] if index + 1 < count else len(block)
                        if off < first or end < off or end > len(block):
                            raise ValueError("Invalid directory entry")
                        name = os.fsdecode(block[off:end].rstrip(b"\0"))
                        if name in (".", ".."): continue
                        if not name or "/" in name or "\0" in name:
                            raise ValueError("Unsafe directory entry")
                        visit(path.rstrip("/") + "/" + name, child, ancestors | {nid})
        visit("/", self.root, set())
        return entries


def inventory(image, out, label):
    fs = Erofs(image)
    try:
        entries = fs.inventory()
    finally:
        fs.close()
    with tempfile.TemporaryDirectory(prefix=label + "-extract-", dir=out) as tmp:
        extracted = Path(tmp)
        subprocess.run([str(TOOLS / "fsck.erofs"), "--extract=" + tmp, "--no-preserve", str(image)],
                       check=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        paths = set()
        for directory, dirs, files in os.walk(extracted, followlinks=False):
            paths.add("/" if Path(directory) == extracted else "/" + str(Path(directory).relative_to(extracted)))
            for name in dirs + files:
                paths.add("/" + str((Path(directory) / name).relative_to(extracted)))
        if paths != set(entries):
            raise ValueError("Metadata/extraction path mismatch: " + repr(sorted(paths ^ set(entries))))
        for path, inode in entries.items():
            file = extracted / path.lstrip("/")
            if stat.S_ISREG(inode["mode"]):
                if file.stat().st_size != inode["size"]:
                    raise ValueError("Extracted file size mismatch: " + path)
                inode["sha256"] = sha(file)
            elif stat.S_ISLNK(inode["mode"]):
                if os.readlink(file) != inode["target"]:
                    raise ValueError("Symlink extraction mismatch: " + path)
    (out / (label + "-inventory.json")).write_text(json.dumps(entries, sort_keys=True, indent=2) + "\n")
    return entries


def make_addition_tar(base_image, native, target):
    """Tar merge uses original ancestor metadata; a directory source does not merge."""
    fs = Erofs(base_image)
    try:
        entries = fs.inventory()
    finally:
        fs.close()
    if HAL_PATH in entries or sha(native) != NATIVE_SHA:
        raise ValueError("New HAL already exists or its verified source changed")
    with tarfile.open(target, "w", format=tarfile.PAX_FORMAT) as archive:
        for path in ("/", "/lib", "/lib/hw"):
            inode = entries[path]
            info = tarfile.TarInfo("." if path == "/" else path.lstrip("/"))
            info.type = tarfile.DIRTYPE; info.mode = stat.S_IMODE(inode["mode"])
            info.uid = inode["uid"]; info.gid = inode["gid"]; info.mtime = inode["mtime"]
            info.pax_headers = {"LIBARCHIVE.xattr." + key: erofs_tar_base64(bytes.fromhex(value))
                                for key, value in inode["xattrs"].items()} if path != "/" else {}
            if inode["mtime_nsec"]:
                info.pax_headers["mtime"] = str(inode["mtime"]) + "." + str(inode["mtime_nsec"]).zfill(9)
            archive.addfile(info)
        info = tarfile.TarInfo(HAL_PATH.lstrip("/")); info.mode = 0o644
        info.uid = info.gid = 0; info.size = Path(native).stat().st_size
        info.pax_headers = {"LIBARCHIVE.xattr.security.selinux": erofs_tar_base64(b"u:object_r:vendor_file:s0")}
        with Path(native).open("rb") as source:
            archive.addfile(info, source)



def crc32c(data):
    """EROFS uses initial ~0 and no final XOR (Castagnoli polynomial)."""
    crc = 0xffffffff
    for byte in data:
        crc ^= byte
        for _ in range(8):
            crc = (crc >> 1) ^ (0x82f63b78 if crc & 1 else 0)
    return crc


def restore_root_xattrs(original, updated):
    """Preserve the original compact shared root body after TAR root merge.

    Root inode has a fixed historical footprint. Re-encoding its one shared
    label as an inline PAX xattr grows 16 to 40 bytes and cannot fit. TAR keeps
    the original 16-byte allocation; restore that body and refresh SB checksum
    if this root is inside the checksum's first-block region.
    """
    old, new = Erofs(original), Erofs(updated)
    try:
        a, b = old.inode(old.root), new.inode(new.root)
        if (old.block != new.block or old.meta != new.meta or old.xattr != new.xattr
                or a["xattr_size"] != 16 or b["xattr_size"] != 16
                or a["pos"] != b["pos"] or a["inode_size"] != b["inode_size"]
                or b["xattrs"]):
            raise ValueError("Unsupported root xattr merge layout")
        offset = b["pos"] + b["inode_size"]
        body = old.read(a["pos"] + a["inode_size"], 16)
        # Exactly one shared reference; verify its table entry stayed intact.
        if body[4] != 1:
            raise ValueError("Root body is not one shared xattr")
        sid = struct.unpack_from("<I", body, 12)[0]
        at = old.xattr + sid * 4
        length, _, value_size = struct.unpack("<BBH", old.read(at, 4))
        entry_size = (4 + length + value_size + 3) & ~3
        if old.read(at, entry_size) != new.read(at, entry_size):
            raise ValueError("Original root shared xattr table changed")
        block = new.block
        has_checksum = bool(new.u32(1032) & 1)
    finally:
        old.close(); new.close()
    with Path(updated).open("r+b") as stream:
        stream.seek(offset); stream.write(body)
        if has_checksum and offset < block:
            stream.seek(1024); region = bytearray(stream.read(block - 1024))
            struct.pack_into("<I", region, 4, 0)
            checksum = crc32c(region)
            stream.seek(1028); stream.write(struct.pack("<I", checksum))
    old, new = Erofs(original), Erofs(updated)
    try:
        if old.inode(old.root)["xattrs"] != new.inode(new.root)["xattrs"]:
            raise ValueError("Restored root xattrs mismatch")
    finally:
        old.close(); new.close()


def verify(before, after, out):
    out = Path(out); out.mkdir(parents=True, exist_ok=True)
    if Path(after).stat().st_size > Path(before).stat().st_size:
        raise ValueError("Updated EROFS exceeds original partition cap (failed TAR scratch?)")
    original_sha, updated_sha = sha(before), sha(after)
    old = inventory(before, out, "original-vendor")
    new = inventory(after, out, "updated-vendor")
    missing, added = sorted(set(old) - set(new)), sorted(set(new) - set(old))
    changes = []
    for path in sorted(set(old) & set(new)):
        fields = ["mode", "uid", "gid", "xattrs", "mtime", "mtime_nsec"]
        if not stat.S_ISDIR(old[path]["mode"]): fields += ["size", "nlink", "target", "sha256"]
        differing = [key for key in fields if old[path].get(key) != new[path].get(key)]
        if differing: changes.append({"path": path, "fields": differing})
    def hardlinks(entries):
        groups = defaultdict(list)
        for path, inode in entries.items():
            if not stat.S_ISDIR(inode["mode"]) and inode["nlink"] > 1:
                groups[inode["nid"]].append(path)
        return sorted(sorted(paths) for paths in groups.values())
    hal = new.get(HAL_PATH, {})
    expected_label = b"u:object_r:vendor_file:s0".hex()
    native_ok = (hal.get("sha256") == NATIVE_SHA and hal.get("mode") == (stat.S_IFREG | 0o644)
                 and hal.get("uid") == hal.get("gid") == 0
                 and hal.get("xattrs", {}).get("security.selinux") in (expected_label, expected_label + "00"))
    report = {"verified": False, "original_sha256": original_sha, "updated_sha256": updated_sha,
              "original_entries": len(old), "updated_entries": len(new), "missing": missing,
              "added": added, "changed_original_metadata_or_data": changes,
              "hardlink_topology_preserved": hardlinks(old) == hardlinks({p: i for p, i in new.items() if p in old}),
              "native_hal_verified": native_ok, "native_hal_sha256": hal.get("sha256"),
              "fsck_all_file_data_checked": True, "metadata_source": "raw EROFS inodes/inline and shared xattrs",
              "device_operations": False}
    (out / "vendor-preservation.json").write_text(json.dumps(report, indent=2) + "\n")
    if missing or added != [HAL_PATH] or changes or not native_ok or not report["hardlink_topology_preserved"]:
        raise ValueError("Vendor preservation failed; inspect " + str(out / "vendor-preservation.json"))
    if sha(before) != original_sha or sha(after) != updated_sha:
        raise ValueError("Vendor input changed during verification")
    report["verified"] = True
    (out / "vendor-preservation.json").write_text(json.dumps(report, indent=2) + "\n")
    return report


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("original", type=Path); parser.add_argument("updated", type=Path)
    parser.add_argument("--out", type=Path, default=ROOT / "artifacts/android-bootfix/vendor-verification")
    args = parser.parse_args()
    print(json.dumps(verify(args.original, args.updated, args.out), indent=2))
