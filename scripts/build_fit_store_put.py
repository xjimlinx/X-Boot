#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-or-later
"""Build the portable file publisher with pinned upstream libfdt. No device I/O."""
import argparse
import hashlib
import json
from pathlib import Path
import subprocess

ROOT = Path(__file__).resolve().parents[1]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--out', type=Path, required=True)
    args = parser.parse_args()
    out = args.out.resolve()
    if not out.is_relative_to(ROOT) or out == ROOT:
        raise ValueError('output must stay inside X-Boot')
    out.mkdir(parents=True, exist_ok=False)
    source = ROOT / 'external/u-boot'
    lock = json.loads((ROOT / 'upstream.lock.json').read_text())['u-boot']
    head = subprocess.check_output(['git', '-C', str(source), 'rev-parse', 'HEAD'], text=True).strip()
    if head != lock['commit'] or subprocess.check_output(
            ['git', '-C', str(source), 'diff', '--', 'scripts/dtc/libfdt']):
        raise ValueError('libfdt must match the pinned upstream')
    lib = source / 'scripts/dtc/libfdt'
    files = [lib / name for name in ('fdt.c', 'fdt_ro.c')]
    command = ['aarch64-linux-gnu-gcc', '-std=gnu11', '-O2', '-Wall', '-Wextra',
               '-Werror', '-static', '-no-pie', '-I', str(lib),
               str(ROOT / 'tools/fit_store_put.c'), *map(str, files),
               '-o', str(out / 'fit-store-put')]
    subprocess.run(command, check=True)
    digest = lambda p: hashlib.sha256(p.read_bytes()).hexdigest()
    (out / 'manifest.json').write_text(json.dumps({'libfdt_commit': head,
        'sources': {str(p.relative_to(ROOT)): digest(p) for p in
                    [ROOT / 'tools/fit_store_put.c', *files]},
        'binary_sha256': digest(out / 'fit-store-put'), 'command': command,
        'scope': 'atomic file publisher; no mount or partition API'}, indent=2) + '\n')
    print(out / 'fit-store-put')


if __name__ == '__main__':
    main()
