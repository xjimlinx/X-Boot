#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-or-later
"""Read the bounded UFS ownership/NOP report from a captured, bound 900e session.

One declared RAM read only; no reset, loader, disk or SMMU operations. The
expected nonce comes from this RAM trial's prepared firmware binding.
"""
import argparse
import hashlib
import json
import os
from pathlib import Path
import struct
import zlib
from sahara_memory_debug import Sahara64, Usbfs, parse_table, usb_targets

ROOT = Path(__file__).resolve().parents[1]
ADDRESS, SIZE = 0x98b10000, 304


def contract(c):
    if c[:12] != (1, 7, 0x1d84000, 0x3000, 0x1d87000, 0x1c00,
                  0x40020000, 0x300, 0x1587031f, 0x15000000, 0x4c017e57, 0x6000004a):
        return False
    for i, sid in enumerate((0xe0, 0x4e0)):
        b = 12 + i*7
        if (c[b] != sid or c[b+1] >= 87 or c[b+2] != 0x80000000 | sid or
            c[b+6] >= 74 or c[b+3] != c[b+6] or c[b+4:b+6] != (0x1f000, 0xe0)):
            return False
    return c[13] != c[20] and not any(c[26:])


def decode(data, nonce, nop=False, read=False, kernel=False):
    if kernel and not (nop and read):
        raise ValueError('Kernel report requires explicit NOP and read evidence')
    if read and not nop:
        raise ValueError('Read evidence requires the consumer NOP stages')
    expected_size = 1024 if read else 512 if nop else SIZE
    if len(data) != expected_size or len(nonce) != 16 or not any(nonce):
        raise ValueError('Invalid report/expected nonce extent')
    version, size, kind, checksum, status, stages, reserved = struct.unpack_from('<IIIIQII', data)
    if (version, size, kind, reserved) != (1, expected_size, 0x314b4655 if kernel else 0x33534655 if read else 0x32534655 if nop else 0x31534655, 0) or stages & ~(8191 if read else 511 if nop else 15):
        raise ValueError('Invalid report header')
    if kernel and status > 0xffffffff:
        raise ValueError('Kernel status is a 32-bit NTSTATUS, not an EFI status')
    tagged = bytearray(data); tagged[12:16] = bytes(4)
    digest = 2166136261
    for byte in tagged:
        digest = ((digest ^ byte)*16777619) & 0xffffffff
    if digest != checksum:
        raise ValueError('Report checksum mismatch')
    if data[32:48] != nonce:
        raise ValueError('Stale or wrong-trial report nonce')
    claim = struct.unpack_from('<32I', data, 48)
    actual = struct.unpack_from('<32I', data, 176)
    verified = status == 0 and stages == (8191 if read else 511 if nop else 15) and claim == actual and contract(claim)
    details = {}
    if nop:
        d = struct.unpack_from('<52I', data, 304)
        errors = d[8:13]
        dma = d[24] | d[25] << 32
        nop_evidence = (d[:4] == (1, 5, 0, 0) and d[4] == 1 and (d[5] & 0x3f) == 0x0f and
                        d[6] == 0 and (d[7] & 0xff) == 0 and
                        errors in ((0, 0, 0, 0, 0), (0x80000010, 0, 0, 0, 0)) and
                        d[13:17] == (0, 0x20, 0, 0) and not any(d[17:24]) and
                        dma != 0 and not dma & 4095 and dma <= (0xffffd000 if read else 0xffffe000) and
                        (not kernel or not (dma < 0xa1e01000 and 0xa1e00000 < dma+12288)) and
                        d[26:28] == (12288 if read else 8192, 1) and not any(d[28:]))
        verified = verified and nop_evidence
        details = {'nop_verified': verified, 'diagnostic': d,
                   'dma_address': hex(dma), 'dma_bytes': d[26],
                   'scope': 'consumer-owned NOP only; no SCSI/query or media access'}
    if read:
        r = struct.unpack_from('<128I', data, 512)
        header = bytearray(data[640:768]); crc_header = bytearray(header[:92]); crc_header[16:20] = bytes(4)
        last = r[8] | r[9] << 32
        capacity = data[768:800]
        cap_last = int.from_bytes(capacity[:4 if r[6] == 10 else 8], 'big')
        cap_block = int.from_bytes(capacity[4:8] if r[6] == 10 else capacity[8:12], 'big')
        tag = r[5] + (1 if r[6] == 16 else 0) + 1
        segment = (r[18] >> 24) | ((r[18] >> 16 & 255) << 8)
        sense_valid = (r[3] <= 18 and segment <= 20 and segment != 1 and
                       (not r[3] or segment >= r[3]+2) and not any(data[592+r[3]:640]))
        read_evidence = (r[:3] == (2, 1, 0) and sense_valid and r[4] == 4096 and r[5] in (1, 2) and r[6] in (10, 16) and
                         r[7] == 4096 and 34 <= last < 0xffffffffffffffff and cap_last == last and cap_block == 4096 and
                         r[11] == 1 and r[12] == r[13] == zlib.crc32(crc_header) and
                         r[14:18] == (0x28, 0, 0x21 | tag << 24, 0) and r[18] & 255 == 0 and r[19] == 0 and
                         header[:8] == b'EFI PART' and struct.unpack_from('<III', header, 8) == (0x10000, 92, r[12]) and
                         struct.unpack_from('<IQQ', header, 20) == (0, 1, last) and
                         r[72] == 1 and 2 <= r[73] <= 301 and r[74:77] == (1, 0, 0) and
                         r[77:79] == (0x81000036, 0x100) and r[79] & ~0xff00 == 0 and
                         r[80:86] == (0x105, 0, 0, 0, 0, 1) and not any(r[86:]))
        nop_verified = (stages & 511) == 511 and claim == actual and contract(claim) and nop_evidence
        verified = verified and read_evidence
        details.update({'ownership_verified': nop_verified, 'nop_verified': nop_verified, 'read_verified': verified,
                        'read_diagnostic': r, 'last_lba': last, 'block_size': r[7],
                        'gpt_block_crc32': f'{r[10]:08x}',
                        'scope': 'READ CAPACITY and one LUN0/LBA1 block; no writes or disk publication'})
    if status == 0 and not verified:
        raise ValueError('Success status without complete ownership evidence')
    return {'record_valid': True, 'owner': 'windows-kernel' if kernel else 'uefi', 'ownership_verified': verified, 'stages': stages,
            'status': hex(status), 'claim': claim, 'actual': actual,
            'scope': 'stopped-HCE platform/SMMU observation only; no UFS DMA or media I/O', **details}


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument('--resume', required=True, type=Path)
    ap.add_argument('--serial', required=True)
    ap.add_argument('--trial', required=True, type=Path)
    ap.add_argument('--output', required=True, type=Path)
    ap.add_argument('--nop-probe', action='store_true', help='require the separately bound 512-byte consumer-NOP report')
    ap.add_argument('--kernel-probe',action='store_true',help='read the reserved Windows-kernel report at lease offset 512; requires runtime-lease trial and NOP/read flags')
    ap.add_argument('--read-probe', action='store_true', help='require the separate 1024-byte bounded read report')
    ap.add_argument('--reference', type=Path, help='prior private Linux primary-GPT reference JSON for read comparison')
    args = ap.parse_args(); os.umask(0o077)
    resume, trial, out = (p.resolve() for p in (args.resume, args.trial, args.output))
    if any(not p.is_relative_to(ROOT/'artifacts') for p in (resume, trial, out)) or out.exists():
        raise ValueError('Use existing private inputs and a fresh output under artifacts')
    manifest = json.loads((trial/'manifest.private.json').read_text())
    binding = manifest['firmware_binding']
    if binding.get('ufs-handoff') != 'qcom-sm8250-ufs-power-v1':
        raise ValueError('Not a paired UFS ownership trial')
    if args.read_probe and not args.nop_probe:
        raise ValueError('Read report requires NOP stage verification')
    if args.kernel_probe and not (args.nop_probe and args.read_probe):
        raise ValueError('Kernel report requires both NOP and read stage verification')
    expected_profile = 'windows-runtime-lease-v1' if args.kernel_probe else 'owned-read-v1' if args.read_probe else 'owned-nop-v1' if args.nop_probe else 'handoff-only-v1'
    if manifest.get('ufs_probe', 'handoff-only-v1') != expected_profile:
        raise ValueError('Report extent/profile differs from the bound trial')
    if bool(args.reference) != args.read_probe:
        raise ValueError('Read report requires its prior Linux metadata reference')
    reference = None
    if args.reference:
        path = args.reference.resolve()
        if not path.is_relative_to(ROOT/'artifacts'):
            raise ValueError('Reference must remain in private artifacts')
        reference = json.loads(path.read_text())
    size = 1024 if args.read_probe else 512 if args.nop_probe else SIZE
    address = ADDRESS+512 if args.kernel_probe else ADDRESS
    nonce = bytes.fromhex(binding['probe-nonce'])
    session = json.loads((resume/'session.private.json').read_text())
    table = (resume/'table.bin').read_bytes()
    if hashlib.sha256(table).hexdigest() != session['table_sha256']:
        raise ValueError('Cached debug table changed')
    regions = parse_table(table)
    if not any(r['type'] == 1 and r['address'] <= address and
               address+size <= r['address']+r['length'] for r in regions):
        raise ValueError('Owned report is outside the declared RAM debug regions')
    targets = usb_targets(serial=args.serial)
    if len(targets) != 1 or targets[0][0] != session['usb_identity']:
        raise ValueError('Crash USB enumeration changed')
    identity, device = targets[0]
    def still_bound():
        return any(i == identity and p == device for i, p in usb_targets(serial=args.serial))
    transport = Usbfs(device, before_claim=still_bound)
    try:
        data = Sahara64(transport).memory(address, size)
    finally:
        transport.close()
    out.mkdir(mode=0o700, parents=True)
    (out/'report.private.bin').write_bytes(data)
    result = decode(data, nonce, nop=args.nop_probe, read=args.read_probe, kernel=args.kernel_probe)
    if reference is not None:
        matches = (result.get('read_verified', False) and reference['block_bytes'] == result['block_size'] and
                   reference['last_lba'] == result['last_lba'] and reference['block_crc32'] == result['gpt_block_crc32'] and
                   reference['header_crc_valid'] is True)
        result['linux_reference_matches'] = matches
        if result.get('read_verified') and not matches:
            raise ValueError('Consumer data differs from the prior Linux primary-GPT reference')
    (out/'decoded.private.json').write_text(json.dumps(result, indent=2)+'\n')
    print(json.dumps({k: v for k, v in result.items() if k not in ('claim', 'actual', 'diagnostic', 'read_diagnostic')}))


if __name__ == '__main__':
    main()
