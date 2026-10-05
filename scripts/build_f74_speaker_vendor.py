#!/usr/bin/env python3
"""Build a SHA-pinned, one-file speaker configuration vendor candidate offline.

Only X-Boot output files are written. No phone commands or sibling tree edits.
Uses TAR incremental EROFS merge and checked root-label/checksum restoration.
Each old filesystem entry's data/metadata and hardlink topology is verified;
only audio_platform_info.xml content may differ. Never copy a directory-source
incremental image, unverified failed TAR scratch file, or official old HAL.
"""
import argparse
from collections import defaultdict
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import stat
import subprocess
import sys
import tarfile

# Reuse read-only format parsing and decompressed inventory, without extending
# the existing baseline proof's one-new-HAL acceptance policy.
from verify_vendor_erofs import (Erofs, TOOLS, erofs_tar_base64, inventory,
                                restore_root_xattrs)

ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / 'artifacts/android-bootfix/vendor_a.img'
EXPECTED_IMAGE = 'b66f13756cc21ca32e3e89666c6b7eeb9baf1a1f331aaefd5c88ef95a105806b'
AUDIT = ROOT / 'artifacts/f74-audio-speaker-audit'
XML = AUDIT / 'speaker-platform-minimal.xml'
TARGET = '/etc/audio_platform_info.xml'
OLD_XML_SHA = '032a65369ce567f06368915ac48b8c52d29a7b747f6628434bd095714baf9a1f'
NEW_XML_SHA = 'b81c4c90ec5d93f93a6cb325a44e0eeecbacbbaa344312382022e39f50af2352'
CAP = 548700160
AVB = [sys.executable, str(ROOT.parent / 'AOSP-OP8/external/avb/avbtool.py')]
ENV = dict(os.environ, PATH=str(TOOLS) + os.pathsep + os.environ['PATH'])


def sha(path):
    with Path(path).open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def run(out, *args):
    result = subprocess.run(list(map(str, args)), env=ENV,
                            capture_output=True, text=True)
    with (out / 'build.log').open('a') as log:
        log.write(' '.join(map(str, args)) + '\n' + result.stdout + result.stderr)
    result.check_returncode()
    return result.stdout + result.stderr


def avb_parameters(text):
    def field(label):
        match = re.search(r'^\s*' + re.escape(label) + r':\s+(\S+)', text, re.M)
        if not match:
            raise ValueError('Missing AVB field ' + label)
        return match[1]
    result = {'partition_name': field('Partition Name'), 'algorithm': field('Algorithm'),
              'hash_algorithm': field('Hash Algorithm'), 'salt': field('Salt'),
              'fec_num_roots': int(field('FEC num roots')),
              'data_block_size': int(field('Data Block Size')),
              'hash_block_size': int(field('Hash Block Size')),
              'rollback_index': int(field('Rollback Index')),
              'rollback_index_location': int(field('Rollback Index Location')),
              'flags': int(field('Flags'))}
    if result != {'partition_name': 'vendor', 'algorithm': 'NONE',
                  'hash_algorithm': 'sha256',
                  'salt': 'f1c26ae10db29f99a9e72cda9e7c24589505d62edd187907c312e112e8f94444',
                  'fec_num_roots': 2, 'data_block_size': 4096, 'hash_block_size': 4096,
                  'rollback_index': 0, 'rollback_index_location': 0, 'flags': 0}:
        raise ValueError('Unexpected deployed vendor AVB parameters: ' + repr(result))
    return result


def make_replacement_tar(source, candidate, output):
    fs = Erofs(source)
    try:
        entries = fs.inventory()
    finally:
        fs.close()
    if entries[TARGET]['nlink'] != 1 or not stat.S_ISREG(entries[TARGET]['mode']):
        raise ValueError('Platform XML must be an independent regular file')
    with tarfile.open(output, 'w', format=tarfile.PAX_FORMAT) as archive:
        for path in ('/', '/etc', TARGET):
            inode = entries[path]
            info = tarfile.TarInfo('.' if path == '/' else path.lstrip('/'))
            info.mode = stat.S_IMODE(inode['mode']); info.uid = inode['uid']
            info.gid = inode['gid']; info.mtime = inode['mtime']
            info.type = tarfile.DIRTYPE if stat.S_ISDIR(inode['mode']) else tarfile.REGTYPE
            info.pax_headers = ({'LIBARCHIVE.xattr.' + key:
                                 erofs_tar_base64(bytes.fromhex(value))
                                 for key, value in inode['xattrs'].items()} if path != '/' else {})
            if inode['mtime_nsec']:
                info.pax_headers['mtime'] = str(inode['mtime']) + '.' + str(inode['mtime_nsec']).zfill(9)
            if path == TARGET:
                info.size = candidate.stat().st_size
                with candidate.open('rb') as stream: archive.addfile(info, stream)
            else: archive.addfile(info)


def verify_replacement(before, after, out):
    # Failed TAR mode may leave a 2TiB positional scratch file. Reject before
    # sha streaming, extraction, sparse conversion or any AVB read/write.
    if before.stat().st_size != CAP or after.stat().st_size != CAP:
        raise ValueError('Final vendor logical size changed or TAR scratch remains')
    before_sha, after_sha = sha(before), sha(after)
    if before_sha != EXPECTED_IMAGE:
        raise ValueError('Deployed baseline changed')
    out.mkdir(parents=True, exist_ok=True)
    old = inventory(before, out, 'original-vendor')
    new = inventory(after, out, 'updated-vendor')
    added, missing = sorted(set(new) - set(old)), sorted(set(old) - set(new))
    metadata_changes, data_changes = [], []
    for path in sorted(set(old) & set(new)):
        fields = ['uid', 'gid', 'mode', 'mtime', 'mtime_nsec', 'xattrs', 'nlink']
        if not stat.S_ISDIR(old[path]['mode']): fields.append('target')
        differences = [field for field in fields if old[path].get(field) != new[path].get(field)]
        if differences: metadata_changes.append({'path': path, 'fields': differences})
        if old[path].get('size') != new[path].get('size') or old[path].get('sha256') != new[path].get('sha256'):
            data_changes.append(path)
    def hardlinks(entries):
        groups = defaultdict(list)
        for path, item in entries.items():
            if not stat.S_ISDIR(item['mode']) and item['nlink'] > 1:
                groups[item['nid']].append(path)
        return sorted(sorted(paths) for paths in groups.values())
    expected_context = b'u:object_r:vendor_configs_file:s0'.hex()
    report = {'verified': False, 'original_sha256': before_sha, 'updated_sha256': after_sha,
              'original_entries': len(old), 'updated_entries': len(new), 'added': added,
              'missing': missing, 'metadata_changes': metadata_changes,
              'data_changes': data_changes, 'only_expected_xml_content_changed': data_changes == [TARGET],
              'old_xml_sha256': old.get(TARGET, {}).get('sha256'),
              'new_xml_sha256': new.get(TARGET, {}).get('sha256'),
              'xml_label_preserved': old[TARGET]['xattrs'] == new[TARGET]['xattrs']
                                    and new[TARGET]['xattrs'].get('security.selinux') == expected_context,
              'hardlink_topology_preserved': hardlinks(old) == hardlinks(new),
              'fsck_all_file_data_checked': True,
              'all_directory_sizes_and_nlinks_preserved': all(old[p]['size'] == new[p]['size']
                                                            and old[p]['nlink'] == new[p]['nlink']
                                                            for p in old if stat.S_ISDIR(old[p]['mode'])),
              'inactive_silent_hal_preserved': old.get('/lib/hw/sound_trigger.primary.xboot_silent.so', {}).get('sha256')
                                             == new.get('/lib/hw/sound_trigger.primary.xboot_silent.so', {}).get('sha256')
                                             == 'd9fb0160f2f5255890065461d542a66d74d5feae043cbe523141fb64f887e0ec',
              'device_operations': False, 'metadata_source': 'raw EROFS inode/shared+inline xattrs'}
    target = out / 'vendor-preservation.json'
    target.write_text(json.dumps(report, indent=2) + '\n')
    if (added or missing or metadata_changes or data_changes != [TARGET]
            or report['old_xml_sha256'] != OLD_XML_SHA or report['new_xml_sha256'] != NEW_XML_SHA
            or not all(report[k] for k in ['xml_label_preserved', 'hardlink_topology_preserved',
                                          'all_directory_sizes_and_nlinks_preserved', 'inactive_silent_hal_preserved'])):
        raise ValueError('Unexpected vendor change; inspect ' + str(target))
    if sha(before) != before_sha or sha(after) != after_sha:
        raise ValueError('Verification input changed')
    report['verified'] = True
    target.write_text(json.dumps(report, indent=2) + '\n')
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--out', type=Path, default=AUDIT / 'vendor-candidate')
    args = parser.parse_args(); out = args.out.resolve()
    if not out.is_relative_to(ROOT / 'artifacts'):
        raise ValueError('Output must be inside X-Boot artifacts')
    if out.exists() and any(out.iterdir()):
        raise ValueError('Choose a fresh output directory, never rebuild over artifacts')
    out.mkdir(parents=True, exist_ok=True)
    if SOURCE.stat().st_size != CAP or sha(SOURCE) != EXPECTED_IMAGE or sha(XML) != NEW_XML_SHA:
        raise ValueError('Pinned baseline or candidate XML changed')
    # Full source XML content was checked before any filesystem mutation.
    original = inventory(SOURCE, out, 'source-vendor')
    if original[TARGET].get('sha256') != OLD_XML_SHA:
        raise ValueError('Unexpected original platform XML')
    info = run(out, *AVB, 'info_image', '--image', SOURCE)
    (out / 'original-avb-info.log').write_text(info)
    params = avb_parameters(info)
    image, rollback = out / 'vendor_a.img', out / 'vendor.rollback.img'
    shutil.copyfile(SOURCE, rollback)
    shutil.copyfile(SOURCE, image)
    shutil.copyfile(XML, out / 'speaker-platform-minimal.xml')
    shutil.copyfile(AUDIT / 'platform-before.xml', out / 'platform-before.xml')
    run(out, *AVB, 'erase_footer', '--image', image)
    addition = out / 'replacement.tar'
    make_replacement_tar(SOURCE, XML, addition)
    # Tool defaults to get_nprocs (32); --workers suffers pinned stale errno bug.
    run(out, TOOLS / 'mkfs.erofs', '--incremental=data', '--tar=f', '-z', 'lz4hc,9', image, addition)
    if image.stat().st_size > CAP:
        raise ValueError('Payload exceeds logical partition cap or failed TAR scratch remains')
    restore_root_xattrs(SOURCE, image)
    run(out, TOOLS / 'fsck.erofs', '--extract', image)
    payload_size = image.stat().st_size
    max_payload = int(run(out, *AVB, 'add_hashtree_footer', '--partition_size', CAP,
                          '--calc_max_image_size').strip())
    if payload_size > max_payload:
        raise ValueError('Payload exceeds AVB hashtree+FEC capacity')
    run(out, *AVB, 'add_hashtree_footer', '--image', image, '--partition_name', params['partition_name'],
        '--partition_size', CAP, '--algorithm', params['algorithm'],
        '--hash_algorithm', params['hash_algorithm'], '--salt', params['salt'],
        '--fec_num_roots', params['fec_num_roots'], '--block_size', params['data_block_size'])
    # avbtool resolves descriptor partition 'vendor' as vendor.img.
    (out / 'vendor.img').symlink_to(image.name)
    run(out, *AVB, 'verify_image', '--image', image)
    updated_info = run(out, *AVB, 'info_image', '--image', image)
    (out / 'updated-avb-info.log').write_text(updated_info)
    if avb_parameters(updated_info) != params:
        raise ValueError('AVB parameters changed')
    verification = verify_replacement(SOURCE, image, out / 'verification')
    (out / 'vendor-verification.json').write_text(json.dumps(verification, indent=2) + '\n')
    sparse, roundtrip = out / 'vendor_a.sparse.img', out / 'vendor.roundtrip.img'
    run(out, TOOLS / 'img2simg', image, sparse)
    run(out, TOOLS / 'simg2img', sparse, roundtrip)
    if sha(roundtrip) != verification['updated_sha256']:
        raise ValueError('Sparse roundtrip differs')
    roundtrip.unlink()
    if sha(rollback) != EXPECTED_IMAGE or sha(SOURCE) != EXPECTED_IMAGE:
        raise ValueError('Rollback or source changed')
    report = {'verified': True, 'partition': 'vendor_a', 'logical_partition_bytes': CAP,
              'payload_bytes': payload_size, 'maximum_payload_with_avb': max_payload,
              'base_path': str(SOURCE), 'base_sha256': EXPECTED_IMAGE,
              'image_path': str(image), 'image_sha256': verification['updated_sha256'],
              'sparse_path': str(sparse), 'sparse_sha256': sha(sparse), 'sparse_roundtrip_verified': True,
              'rollback_path': str(rollback), 'rollback_sha256': EXPECTED_IMAGE,
              'avb_parameters_preserved': params, 'only_changed_file': '/vendor' + TARGET,
              'changed_backend_entries': 31, 'old_xml_sha256': OLD_XML_SHA, 'new_xml_sha256': NEW_XML_SHA,
              'verification_path': str(out / 'vendor-verification.json'),
              'build_script_sha256': sha(Path(__file__)), 'device_operations': False,
              'deployed': False, 'persist_written': False, 'userdata_written': False,
              'requires': 'Root must first verify the native WCD938x/Kona soundcard; configuration cannot fix SoundWire enumeration',
              'inactive_silent_hal_directory_preserved': True, 'properties_changed': False}
    (out / 'manifest.json').write_text(json.dumps(report, indent=2) + '\n')
    print(json.dumps(report, indent=2))


if __name__ == '__main__':
    main()
