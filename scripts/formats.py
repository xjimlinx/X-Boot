"""Bounded Android v2, ARM64 Image, DTB/DTBO and newc readers."""
import gzip
import io
import posixpath
import struct

import libfdt

MAX_IMAGE = 96 * 1024 * 1024


def align(value, size=4):
    return (value + size - 1) // size * size


def extent(data, offset, size):
    if offset < 0 or size < 0 or offset > len(data) or size > len(data) - offset:
        raise ValueError("truncated or out-of-range payload")
    return data[offset:offset + size]


def ungzip(data):
    with gzip.GzipFile(fileobj=io.BytesIO(data)) as stream:
        raw = stream.read(MAX_IMAGE + 1)
    if len(raw) > MAX_IMAGE:
        raise ValueError("decompressed payload exceeds 96 MiB")
    return raw


def arm64_image(data):
    compressed = data.startswith(b"\x1f\x8b")
    raw = ungzip(data) if compressed else data
    if len(raw) < 64 or raw[56:60] != b"ARM\x64":
        raise ValueError("kernel is not an ARM64 Image or gzip Image")
    offset, size, flags = struct.unpack_from("<QQQ", raw, 8)
    if not size or size > MAX_IMAGE or len(raw) > size or flags & 1:
        raise ValueError("unsupported ARM64 size/endianness")
    if offset > 2 * 1024 * 1024 or offset % 4096:
        raise ValueError("unsupported ARM64 text_offset")
    if not flags & 8:
        raise ValueError("ARM64 Image must support placement away from the RAM base (flags bit 3)")
    return raw, {"raw_bytes": len(raw), "image_size": size, "text_offset": offset,
                 "flags": flags, "compression": "gzip" if compressed else "none"}


def boot_v2(data):
    extent(data, 0, 1660)
    if data[:8] != b"ANDROID!":
        raise ValueError("missing Android boot magic")
    page, version = struct.unpack_from("<II", data, 36)
    if version != 2:
        raise ValueError(f"OP8 requires header v2; found {version}")
    if page not in (2048, 4096, 8192, 16384):
        raise ValueError("invalid Android page size")
    header_size = struct.unpack_from("<I", data, 1644)[0]
    if header_size != 1660:
        raise ValueError("invalid v2 header_size")
    kernel_size = struct.unpack_from("<I", data, 8)[0]
    ramdisk_size = struct.unpack_from("<I", data, 16)[0]
    second_size = struct.unpack_from("<I", data, 24)[0]
    recovery_size, recovery_offset = struct.unpack_from("<IQ", data, 1632)
    dtb_size = struct.unpack_from("<I", data, 1648)[0]
    if not kernel_size or not dtb_size or second_size:
        raise ValueError("missing kernel/DTB or unsupported second-stage payload")
    off = page
    kernel = extent(data, off, kernel_size)
    off += align(kernel_size, page)
    ramdisk = extent(data, off, ramdisk_size)
    off += align(ramdisk_size, page)
    if recovery_size:
        if recovery_offset != off:
            raise ValueError("inconsistent recovery DTBO offset")
        extent(data, off, recovery_size)
        off += align(recovery_size, page)
    dtb = extent(data, off, dtb_size)
    args = (data[64:576] + data[608:1632]).split(b"\0", 1)[0].decode("ascii")
    return {"kernel": kernel, "ramdisk": ramdisk, "dtb": dtb,
            "cmdline": args, "page_size": page,
            "os_version": struct.unpack_from("<I", data, 44)[0],
            "payload_end": off + align(dtb_size, page)}


def dtb(data):
    extent(data, 0, 40)
    magic, total = struct.unpack_from(">II", data)
    if magic != 0xD00DFEED or total > 2 * 1024 * 1024:
        raise ValueError("invalid DTB magic/size")
    blob = bytearray(extent(data, 0, total))
    if libfdt.fdt_check_full(blob, len(blob)):
        raise ValueError("malformed DTB")
    return libfdt.Fdt(blob)


def dt_entries(data):
    """Accept concatenated FDTs or Android big-endian DT tables."""
    extent(data, 0, 8)
    magic = struct.unpack_from(">I", data)[0]
    if magic == 0xD7B7AB1E:
        extent(data, 0, 32)
        _, total, hdr, esize, count, entry_off, page, version = struct.unpack_from(">8I", data)
        if total > len(data) or hdr != 32 or esize != 32 or version != 0 or not count:
            raise ValueError("unsupported Android DT table header")
        if entry_off < hdr or count > 1024:
            raise ValueError("invalid Android DT entry range")
        extent(data[:total], entry_off, count * esize)
        result = []
        for i in range(count):
            size, off = struct.unpack_from(">II", data, entry_off + i * esize)
            if off < entry_off + count * esize:
                raise ValueError("DT payload overlaps its table")
            blob = extent(data[:total], off, size)
            tree = dtb(blob)
            if tree.totalsize() != size:
                raise ValueError("DT table size mismatch")
            result.append(blob)
        return result
    result, off = [], 0
    while off < len(data):
        # Vendor boot images sometimes include final zero padding.
        if not any(data[off:]):
            break
        tree = dtb(data[off:])
        size = tree.totalsize()
        result.append(data[off:off + size])
        off += size
    if not result:
        raise ValueError("empty DTB collection")
    return result


def newc_entries(data):
    off = 0
    seen = set()
    while True:
        head = extent(data, off, 110)
        if head[:6] != b"070701":
            raise ValueError("only newc cpio is supported")
        fields = [int(head[6 + i * 8:14 + i * 8], 16) for i in range(13)]
        size, namesize = fields[6], fields[11]
        if namesize < 1 or namesize > 4096:
            raise ValueError("invalid cpio filename size")
        name_raw = extent(data, off + 110, namesize)
        if name_raw[-1] != 0:
            raise ValueError("unterminated cpio filename")
        name = name_raw[:-1].decode()
        if not name or "\0" in name or ".." in name.split("/") or name.startswith("/"):
            raise ValueError("unsafe cpio filename")
        canonical = posixpath.normpath(name)
        if canonical in seen:
            raise ValueError("duplicate cpio filename")
        seen.add(canonical)
        start = align(off + 110 + namesize)
        payload = extent(data, start, size)
        yield name, fields, payload
        off = align(start + size)
        if name == "TRAILER!!!":
            if any(data[off:]):
                raise ValueError("unsupported concatenated cpio archives")
            return


def replace_init(data, script):
    raw = ungzip(data)
    result = bytearray()
    found = False
    for name, fields, payload in newc_entries(raw):
        if posixpath.normpath(name) == "init":
            if found or fields[1] & 0o170000 != 0o100000 or fields[4] != 1:
                raise ValueError("init must be one regular file without hard links")
            found = True
            payload = script
            fields[1] = 0o100755
        fields[5] = 0  # reproducible mtime
        fields[6] = len(payload)
        result += b"070701" + b"".join(f"{v:08x}".encode() for v in fields)
        result += name.encode() + b"\0"
        result += bytes(align(len(result)) - len(result))
        result += payload
        result += bytes(align(len(result)) - len(result))
    if not found:
        raise ValueError("ramdisk lacks /init")
    return gzip.compress(result, mtime=0)


def make_boot_v2(kernel, ramdisk, device_tree, os_version=0):
    """Match OP8's existing mkbootimg v2 offsets; no AVB footer/signing."""
    if not kernel or not device_tree:
        raise ValueError("missing boot payload")
    if not isinstance(os_version, int) or not 0 <= os_version <= 0xffffffff:
        raise ValueError("invalid encoded boot OS version")
    page = 4096
    header = bytearray(page)
    header[:8] = b"ANDROID!"
    struct.pack_into("<10I", header, 8, len(kernel), 0x8000, len(ramdisk), 0x1000000,
                     0, 0, 0x100, page, 2, os_version)
    header[48:54] = b"X-Boot"
    command = b"androidboot.hardware=qcom androidboot.usbcontroller=a600000.dwc3 panic=0"
    header[64:64 + len(command)] = command
    import hashlib
    digest = hashlib.sha1()
    for payload in (kernel, ramdisk, b"", b"", device_tree):
        digest.update(payload)
        digest.update(struct.pack("<I", len(payload)))
    header[576:596] = digest.digest()
    struct.pack_into("<IQIIQ", header, 1632, 0, 0, 1660, len(device_tree), 0x1F00000)
    image = bytes(header)
    for blob in (kernel, ramdisk, device_tree):
        image += blob + bytes(align(len(blob), page) - len(blob))
    if len(image) >= MAX_IMAGE:
        raise ValueError("bundle exceeds OP8's 96 MiB boot capacity")
    parsed = boot_v2(image)
    if (parsed["kernel"], parsed["ramdisk"], parsed["dtb"]) != (kernel, ramdisk, device_tree):
        raise ValueError("boot image round-trip failed")
    return image
