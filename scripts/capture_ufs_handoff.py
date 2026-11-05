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


def decode(data, nonce, nop=False):
    expected_size = 512 if nop else SIZE
    if len(data) != expected_size or len(nonce) != 16 or not any(nonce):
        raise ValueError('Invalid report/expected nonce extent')
    version, size, kind, checksum, status, stages, reserved = struct.unpack_from('<IIIIQII', data)
    if (version, size, kind, reserved) != (1, expected_size, 0x32534655 if nop else 0x31534655, 0) or stages & ~(511 if nop else 15):
        raise ValueError('Invalid report header')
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
    verified = status == 0 and stages == (511 if nop else 15) and claim == actual and contract(claim)
    details = {}
    if nop:
        d = struct.unpack_from('<52I', data, 304)
        errors = d[8:13]
        dma = d[24] | d[25] << 32
        nop_evidence = (d[:4] == (1, 5, 0, 0) and d[4] == 1 and (d[5] & 0x3f) == 0x0f and
                        d[6] == 0 and (d[7] & 0xff) == 0 and
                        errors in ((0, 0, 0, 0, 0), (0x80000010, 0, 0, 0, 0)) and
                        d[13:17] == (0, 0x20, 0, 0) and not any(d[17:24]) and
                        dma != 0 and not dma & 4095 and dma <= 0xffffe000 and
                        d[26:28] == (8192, 1) and not any(d[28:]))
        verified = verified and nop_evidence
        details = {'nop_verified': verified, 'diagnostic': d,
                   'dma_address': hex(dma), 'dma_bytes': d[26],
                   'scope': 'consumer-owned NOP only; no SCSI/query or media access'}
    if status == 0 and not verified:
        raise ValueError('Success status without complete ownership evidence')
    return {'record_valid': True, 'ownership_verified': verified, 'stages': stages,
            'status': hex(status), 'claim': claim, 'actual': actual,
            'scope': 'stopped-HCE platform/SMMU observation only; no UFS DMA or media I/O', **details}


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument('--resume', required=True, type=Path)
    ap.add_argument('--serial', required=True)
    ap.add_argument('--trial', required=True, type=Path)
    ap.add_argument('--output', required=True, type=Path)
    ap.add_argument('--nop-probe', action='store_true', help='require the separately bound 512-byte consumer-NOP report')
    args = ap.parse_args(); os.umask(0o077)
    resume, trial, out = (p.resolve() for p in (args.resume, args.trial, args.output))
    if any(not p.is_relative_to(ROOT/'artifacts') for p in (resume, trial, out)) or out.exists():
        raise ValueError('Use existing private inputs and a fresh output under artifacts')
    manifest = json.loads((trial/'manifest.private.json').read_text())
    binding = manifest['firmware_binding']
    if binding.get('ufs-handoff') != 'qcom-sm8250-ufs-power-v1':
        raise ValueError('Not a paired UFS ownership trial')
    if args.nop_probe != (manifest.get('ufs_probe') == 'owned-nop-v1'):
        raise ValueError('Report extent/profile differs from the bound trial')
    size = 512 if args.nop_probe else SIZE
    nonce = bytes.fromhex(binding['probe-nonce'])
    session = json.loads((resume/'session.private.json').read_text())
    table = (resume/'table.bin').read_bytes()
    if hashlib.sha256(table).hexdigest() != session['table_sha256']:
        raise ValueError('Cached debug table changed')
    regions = parse_table(table)
    if not any(r['type'] == 1 and r['address'] <= ADDRESS and
               ADDRESS+size <= r['address']+r['length'] for r in regions):
        raise ValueError('Owned report is outside the declared RAM debug regions')
    targets = usb_targets(serial=args.serial)
    if len(targets) != 1 or targets[0][0] != session['usb_identity']:
        raise ValueError('Crash USB enumeration changed')
    identity, device = targets[0]
    def still_bound():
        return any(i == identity and p == device for i, p in usb_targets(serial=args.serial))
    transport = Usbfs(device, before_claim=still_bound)
    try:
        data = Sahara64(transport).memory(ADDRESS, size)
    finally:
        transport.close()
    out.mkdir(mode=0o700, parents=True)
    (out/'report.private.bin').write_bytes(data)
    result = decode(data, nonce, nop=args.nop_probe)
    (out/'decoded.private.json').write_text(json.dumps(result, indent=2)+'\n')
    print(json.dumps({k: v for k, v in result.items() if k not in ('claim', 'actual', 'diagnostic')}))


if __name__ == '__main__':
    main()
