#!/usr/bin/env python3
"""Offline, SHA-locked Settings/Launcher and optional XeinCamera EXT4 rebuild.

Writes only fresh X-Boot artifacts. No device commands, Soong or sibling writes.
Uses a private raw image copy and original inode metadata, never a directory repack.
"""
import argparse
from collections import defaultdict
import importlib.util
import json
import os
from pathlib import Path, PurePosixPath
import re
import shutil
import stat
import subprocess
import sys
import zipfile
import uuid

from verify_vendor_erofs import TOOLS, sha
from ext4_app_inventory import (debugfs, inventory, quote, restore_commands,
                               RESTORED_FIELDS, trusted_app_templates)
import struct

ROOT = Path(__file__).resolve().parents[1]
AVBTOOL = ROOT.parent / 'AOSP-OP8/external/avb/avbtool.py'
TARGETS = {
    '/priv-app/Settings/Settings.apk': 'com.android.settings',
    '/priv-app/Launcher3QuickStep/Launcher3QuickStep.apk': 'com.android.launcher3',
}
ARCHES = ('arm', 'arm64', 'x86', 'x86_64')
CAMERA_DIR = '/app/XeinCamera'
CAMERA_APK = CAMERA_DIR + '/XeinCamera.apk'
CAMERA_PACKAGE = 'org.xeinos.camera'
TEMPLATE_DIR = '/app/OP8ServiceSettings'
TEMPLATE_APK = TEMPLATE_DIR + '/OP8ServiceSettings.apk'


def camera_addition_plan(original, additions):
    """Only one new, non-privileged APK and its direct /app child directory."""
    if not additions:
        return {}
    if set(additions) != {CAMERA_APK}:
        raise ValueError('Camera addition exceeds exact new-app allowlist')
    if CAMERA_DIR in original or any(p.startswith(CAMERA_DIR + '/') for p in original):
        raise ValueError('Camera addition must not replace an existing application')
    parent = original.get('/app', {})
    if parent.get('mode') != stat.S_IFDIR | 0o755 or parent.get('uid') != 0 or parent.get('gid') != 0:
        raise ValueError('Untrusted /app parent directory')
    templates = trusted_app_templates(original, TEMPLATE_DIR, TEMPLATE_APK)
    return {CAMERA_DIR: templates[TEMPLATE_DIR], CAMERA_APK: templates[TEMPLATE_APK]}


def run(out, *args):
    env = dict(os.environ, PATH=str(TOOLS) + os.pathsep + os.environ.get('PATH', ''))
    proc = subprocess.run(list(map(str, args)), env=env, text=True, capture_output=True)
    with (out / 'build.log').open('a') as f:
        f.write(json.dumps(list(map(str, args))) + '\n' + proc.stdout + proc.stderr)
    proc.check_returncode()
    return proc.stdout + proc.stderr


def load_avb():
    spec = importlib.util.spec_from_file_location('system_ext_avbtool', AVBTOOL)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def avb_parameters(path):
    avb = load_avb()
    image = avb.ImageHandler(str(path), read_only=True)
    try:
        footer, header, descriptors, capacity = avb.Avb()._parse_image(image)
    finally:
        image._image.close()
    if (footer is None or header.algorithm_type != 0 or header.public_key_size
            or header.public_key_metadata_size or len(descriptors) != 1
            or not isinstance(descriptors[0], avb.AvbHashtreeDescriptor)):
        raise ValueError('Requires existing unsigned AVB footer with exactly one hashtree descriptor; signing/chains/extra descriptors are not guessed')
    desc = descriptors[0]
    if (desc.partition_name != 'system_ext' or desc.data_block_size != desc.hash_block_size
            or desc.dm_verity_version != 1 or desc.flags not in (0, 1)
            or desc.hash_algorithm != 'sha256' or not desc.salt):
        raise ValueError('Unsupported system_ext AVB layout')
    return {
        'partition_size': capacity, 'partition_name': desc.partition_name,
        'algorithm': 'NONE', 'hash_algorithm': desc.hash_algorithm,
        'salt': desc.salt.hex(), 'fec_num_roots': desc.fec_num_roots,
        'block_size': desc.data_block_size, 'rollback_index': header.rollback_index,
        'rollback_index_location': header.rollback_index_location, 'flags': header.flags,
        'descriptor_flags': desc.flags, 'release_string': header.release_string,
    }


def deletion_plan(entries):
    """Only named precompiled files corresponding to the two replaced APKs."""
    allowed = set()
    for target in TARGETS:
        p = PurePosixPath(target)
        for arch in ARCHES:
            for suffix in ('odex', 'vdex', 'art'):
                allowed.add(str(p.parent / 'oat' / arch / (p.stem + '.' + suffix)))
    existing = sorted(set(entries) & allowed)
    for path in existing:
        if not stat.S_ISREG(entries[path]['mode']) or entries[path]['nlink'] != 1:
            raise ValueError('Precompiled removal must be an independent regular file: ' + path)
    # Fail closed if a matching app oat tree contains another file format/name.
    for target in TARGETS:
        prefix = str(PurePosixPath(target).parent / 'oat') + '/'
        unknown = [p for p, i in entries.items() if p.startswith(prefix)
                   and not stat.S_ISDIR(i['mode']) and p not in allowed]
        if unknown:
            raise ValueError('Unknown precompiled files require explicit review: ' + repr(unknown))
    return existing


def hardlinks(entries):
    groups = defaultdict(list)
    for path, item in entries.items():
        if not stat.S_ISDIR(item['mode']) and item['nlink'] > 1:
            groups[item['nid']].append(path)
    return sorted(sorted(paths) for paths in groups.values())


def verify_inventory(old, new, replacements, deletions, additions=None):
    additions = additions or {}
    templates = camera_addition_plan(old, additions)
    added = sorted(set(new) - set(old))
    missing = sorted(set(old) - set(new))
    metadata, content, directory_sizes = [], [], []
    changed_replacements = {p for p, f in replacements.items() if old[p]['sha256'] != sha(f)}
    affected_dirs = {str(PurePosixPath(p).parent) for p in deletions}
    parent_structure_ok = True
    if additions:
        old_children = {p for p, i in old.items() if str(PurePosixPath(p).parent) == '/app' and stat.S_ISDIR(i['mode'])}
        new_children = {p for p, i in new.items() if str(PurePosixPath(p).parent) == '/app' and stat.S_ISDIR(i['mode'])}
        parent_structure_ok = (new_children - old_children == {CAMERA_DIR}
                               and not old_children - new_children
                               and new.get('/app', {}).get('nlink') == old['/app']['nlink'] + 1
                               and new.get('/app', {}).get('size') == old['/app']['size'])
    for path in sorted(set(old) & set(new)):
        fields = list(RESTORED_FIELDS) + ['nlink', 'target']
        if path not in changed_replacements:
            fields.append('nid')
        changed = [k for k in fields if old[path].get(k) != new[path].get(k)]
        if additions and path == '/app' and 'nlink' in changed:
            # This exception is derived from the exact new direct child dir,
            # not a blanket directory metadata bypass. All other fields and
            # /app's allocated directory size must still match.
            if parent_structure_ok:
                changed.remove('nlink')
        if changed:
            metadata.append({'path': path, 'fields': changed})
        if stat.S_ISDIR(old[path]['mode']):
            if old[path]['size'] != new[path]['size']:
                directory_sizes.append(path)
        elif any(old[path].get(k) != new[path].get(k) for k in ('size', 'sha256')):
            content.append(path)
    expected_changed = sorted(changed_replacements)
    new_metadata = []
    for path, template in templates.items():
        item = new.get(path, {})
        bad = [k for k in RESTORED_FIELDS if item.get(k) != template.get(k)]
        expected_links = 2 if path == CAMERA_DIR else 1
        if item.get('nlink') != expected_links:
            bad.append('nlink')
        if path == CAMERA_DIR and item.get('size') != template['size']:
            bad.append('size')
        if path == CAMERA_APK and (item.get('sha256') != sha(additions[path]) or item.get('size') != additions[path].stat().st_size):
            bad.append('content')
        if bad:
            new_metadata.append({'path': path, 'fields': bad})
    report = {'verified': False, 'added': added, 'removed': missing,
              'allowed_removed_precompiled_files': deletions,
              'metadata_changes': metadata, 'content_changes': content,
              'new_app_metadata_errors': new_metadata,
              'allowed_additions': sorted(templates),
              'added_apk_sha256': {p: sha(f) for p, f in additions.items()},
              'parent_link_count_delta': 1 if additions else 0,
              'parent_structure_verified': parent_structure_ok,
              'directory_size_changes': directory_sizes,
              'hardlink_topology_preserved': hardlinks(old) == hardlinks(new),
              'replaced_apk_sha256': {p: sha(f) for p, f in replacements.items()},
              'fsck_all_file_data_checked': True,
              'original_entries': len(old), 'updated_entries': len(new)}
    if (added != sorted(templates) or missing != deletions or metadata or new_metadata or not parent_structure_ok or content != expected_changed
            or not set(directory_sizes).issubset(affected_dirs)
            or not report['hardlink_topology_preserved']
            or any(new[p]['sha256'] != sha(f) for p, f in replacements.items())):
        raise ValueError('Unexpected filesystem change: ' + json.dumps(report))
    report['verified'] = True
    return report


def signer_digests(text):
    # Android apksigner has both legacy numbered and new scheme-labelled
    # print-certs output. Exit status has already checked the real signature.
    return sorted(set(re.findall(
        r'^(?:Signer #\d+|V\d+(?:\.\d+)? Signer):? certificate SHA-256 digest: ([0-9a-fA-F]{64})$',
        text, re.M)))


def validate_camera_manifest(badging, tree):
    """Fail closed on shared UID, permission declarations and unexpected grants."""
    package = re.search(r"^package: name='([^']+)'", badging, re.M)
    if not package or package[1] != CAMERA_PACKAGE:
        raise ValueError('Camera package identity must be exactly ' + CAMERA_PACKAGE)
    android_ns = r'(?:android:|http://schemas\.android\.com/apk/res/android:)'
    if re.search(r'^\s*A: ' + android_ns + r'sharedUser(?:Id|Label|MaxSdkVersion)\b', tree, re.M):
        raise ValueError('Camera must not request a shared UID')
    elements = []
    for line in tree.splitlines():
        node = re.match(r'^(\s*)E: ([^\s(]+)', line)
        if node:
            elements.append([len(node[1]), node[2], []])
        elif elements and re.match(r'^\s*A:', line):
            elements[-1][2].append(line)
    permissions = []
    for _, name, attrs in elements:
        if name in ('permission', 'permission-group', 'permission-tree'):
            raise ValueError('Camera must not define permissions')
        if name.startswith('uses-permission'):
            if name != 'uses-permission':
                raise ValueError('Camera permission variants are not allowed')
            values = [m[1] for attr in attrs if (m := re.search(r'A: ' + android_ns + r'name(?:\([^)]*\))?="([^"]+)"', attr))]
            if len(values) != 1:
                raise ValueError('Cannot resolve Camera permission name')
            permissions.extend(values)
    if permissions != ['android.permission.CAMERA']:
        raise ValueError('Camera permissions must be exactly CAMERA: ' + repr(permissions))
    return {'package': package[1], 'permissions': permissions, 'shared_uid': None}


def camera_identity(out, candidate):
    with zipfile.ZipFile(candidate) as apk:
        if not {'AndroidManifest.xml', 'classes.dex'}.issubset(apk.namelist()) or apk.testzip():
            raise ValueError('Camera APK ZIP/manifest/dex validation failed')
    badging = run(out, TOOLS / 'aapt2', 'dump', 'badging', candidate)
    tree = run(out, TOOLS / 'aapt2', 'dump', 'xmltree', candidate, '--file', 'AndroidManifest.xml')
    identity = validate_camera_manifest(badging, tree)
    certs = run(out, TOOLS / 'apksigner', 'verify', '--print-certs', candidate)
    digests = signer_digests(certs)
    if not digests:
        raise ValueError('Camera APK valid signer required')
    return dict(identity, path=str(candidate), sha256=sha(candidate), signer_sha256=digests)


def apk_identity(out, image, target, candidate):
    """Verify package identity and original signer using real Android host tools."""
    with zipfile.ZipFile(candidate) as apk:
        if 'AndroidManifest.xml' not in apk.namelist() or 'classes.dex' not in apk.namelist():
            raise ValueError('APK missing manifest or dex: ' + str(candidate))
        broken = apk.testzip()
        if broken:
            raise ValueError('APK ZIP CRC failed: ' + broken)
    extracted = out / ('original-' + PurePosixPath(target).stem + '.apk')
    debugfs(image, ['dump ' + quote(target) + ' ' + quote(extracted)], out, 'original-' + PurePosixPath(target).stem)
    results = []
    for apk in (extracted, candidate):
        badging = run(out, TOOLS / 'aapt2', 'dump', 'badging', apk)
        package = re.search(r"^package: name='([^']+)'", badging, re.M)
        certs = run(out, TOOLS / 'apksigner', 'verify', '--print-certs', apk)
        digests = signer_digests(certs)
        if not package or package[1] != TARGETS[target] or not digests:
            raise ValueError('APK package/signer validation failed: ' + str(apk))
        results.append({'path': str(apk), 'sha256': sha(apk), 'package': package[1], 'signer_sha256': digests})
    if results[0]['signer_sha256'] != results[1]['signer_sha256']:
        raise ValueError('APK signer differs from deployed app: ' + target)
    return {'original': results[0], 'replacement': results[1]}


def filesystem_geometry(image):
    with Path(image).open('rb') as stream:
        stream.seek(1024); sb = stream.read(1024)
    if sb[56:58] != b'\x53\xef':
        raise ValueError('Requires raw EXT4 filesystem')
    incompat = struct.unpack_from('<I', sb, 96)[0]
    if incompat & 0x80:
        raise ValueError('64-bit EXT4 geometry requires explicit support')
    block = 1024 << struct.unpack_from('<I', sb, 24)[0]
    blocks = struct.unpack_from('<I', sb, 4)[0]
    free = struct.unpack_from('<I', sb, 12)[0]
    return {'uuid': str(uuid.UUID(bytes=sb[104:120])),
            'block_size': block, 'block_count': blocks, 'free_blocks': free,
            'filesystem_bytes': block * blocks}


def mutate_ext4(image, original, replacements, deletions, out, max_payload, additions=None):
    additions = additions or {}
    templates = camera_addition_plan(original, additions)
    before = filesystem_geometry(image)
    if image.stat().st_size != before['filesystem_bytes']:
        raise ValueError('AVB-erased image size disagrees with EXT4 geometry')
    if set(replacements) != set(TARGETS) or deletions != deletion_plan(original):
        raise ValueError('Mutation exceeds exact app/removal allowlist')
    for path in list(replacements) + deletions:
        if not stat.S_ISREG(original[path]['mode']) or original[path]['nlink'] != 1:
            raise ValueError('May only replace/remove independent regular files')
    changed_replacements = {p: f for p, f in replacements.items() if original[p]['sha256'] != sha(f)}
    # Free both originals first. Capacity failure only touches this private
    # candidate, never the immutable source or preserved rollback.
    removals = sorted(list(changed_replacements) + deletions)
    if removals:
        debugfs(image, ['rm ' + quote(p) for p in removals], out, 'remove-old-apps', write=True)
    released = filesystem_geometry(image)
    # Conservative upper bound: payload rounded to blocks plus 128 blocks for
    # both files' extent trees/xattrs. Actual ZIP holes can use fewer blocks.
    required = sum((f.stat().st_size + before['block_size'] - 1) // before['block_size']
                   for f in list(changed_replacements.values()) + list(additions.values())) + 128 + (1 if additions else 0)
    grew = False
    if released['free_blocks'] < required:
        if additions:
            raise ValueError('Camera mode requires existing free blocks, before writing any APK; filesystem growth prohibited')
        max_blocks = max_payload // before['block_size']
        if released['free_blocks'] + max_blocks - released['block_count'] < required:
            raise ValueError('New APKs exceed unchanged logical partition capacity, before writing any APK')
        run(out, TOOLS / 'resize2fs', image, str(max_blocks))
        grew = True
    ready = filesystem_geometry(image)
    if ready['free_blocks'] < required or ready['filesystem_bytes'] > max_payload:
        raise ValueError('Insufficient verified free blocks before APK writes')
    writes = ['mkdir ' + quote(CAMERA_DIR)] if additions else []
    writes += ['write ' + quote(file) + ' ' + quote(path) for path, file in sorted((changed_replacements | additions).items())]
    if writes:
        debugfs(image, writes, out, 'write-new-apps', write=True)
    restore = []
    parents = {str(PurePosixPath(p).parent) for p in list(changed_replacements) + deletions}
    for path in sorted(set(changed_replacements) | parents):
        restore.extend(restore_commands(path, original[path], out))
    if additions:
        restore.extend(restore_commands('/app', original['/app'], out))
        for path, template in templates.items():
            restore.extend(restore_commands(path, template, out))
    if restore:
        debugfs(image, restore, out, 'restore-app-metadata', write=True)
    after = filesystem_geometry(image)
    if after['uuid'] != before['uuid'] or after['block_size'] != before['block_size']:
        raise ValueError('EXT4 UUID or block size changed')
    if additions and after['block_count'] != before['block_count']:
        raise ValueError('Camera mode must preserve original filesystem size')
    return {'before': before, 'after_removal': released, 'before_write': ready,
            'after': after, 'conservative_required_blocks': required,
            'filesystem_grown_within_existing_partition': grew,
            'unchanged_apks_not_reallocated': sorted(set(replacements) - set(changed_replacements)),
            'logical_partition_resized': False}


def verify_fec(image, out):
    """avbtool verifies the hash tree but not parity; re-encode exact FEC input."""
    avb = load_avb(); handler = avb.ImageHandler(str(image), read_only=True)
    try:
        _, _, descriptors, _ = avb.Avb()._parse_image(handler)
    finally:
        handler._image.close()
    desc = descriptors[0]
    if not desc.fec_num_roots:
        return {'present': False, 'verified': True}
    prefix, encoded = out / 'fec-input.img', out / 'fec-encoded.bin'
    with Path(image).open('rb') as source, prefix.open('wb') as dest:
        remaining = desc.fec_offset
        while remaining:
            chunk = source.read(min(remaining, 1024 * 1024))
            if not chunk:
                raise ValueError('FEC input truncated')
            dest.write(chunk); remaining -= len(chunk)
        stored = source.read(desc.fec_size)
    run(out, TOOLS / 'fec', '--encode', '--roots', desc.fec_num_roots, prefix, encoded)
    result = encoded.read_bytes()
    footer_size = struct.calcsize(avb.FEC_FOOTER_FORMAT)
    footer = struct.unpack(avb.FEC_FOOTER_FORMAT, result[-footer_size:])
    if footer[0] != avb.FEC_MAGIC or footer[3] != desc.fec_num_roots or footer[4] != desc.fec_size:
        raise ValueError('FEC footer differs from descriptor')
    if stored != result[:desc.fec_size]:
        raise ValueError('FEC parity does not match re-encoding of payload plus hash tree')
    report = {'present': True, 'verified': True, 'roots': desc.fec_num_roots,
              'offset': desc.fec_offset, 'bytes': desc.fec_size,
              'method': 'Re-encode bytes [0,fec_offset), compare every stored parity byte'}
    prefix.unlink(); encoded.unlink()
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ('base', 'settings', 'launcher', 'out'):
        parser.add_argument('--' + name, type=Path, required=True)
    for name in ('base', 'settings', 'launcher'):
        parser.add_argument('--' + name + '-sha256', required=True)
    parser.add_argument('--camera', type=Path, help='Optional new org.xeinos.camera APK; fixed /app/XeinCamera path')
    parser.add_argument('--camera-sha256', help='Mandatory SHA lock when --camera is used')
    parser.add_argument('--inspect-only', action='store_true', help='Audit source/APKs and removal plan without building')
    args = parser.parse_args()
    if bool(args.camera) != bool(args.camera_sha256):
        raise ValueError('--camera and --camera-sha256 must be supplied together')
    out = args.out.resolve()
    if not out.is_relative_to(ROOT / 'artifacts') or out.exists():
        raise ValueError('Choose a fresh output directory inside X-Boot artifacts')
    inputs = {name: getattr(args, name).resolve() for name in ('base', 'settings', 'launcher')}
    if args.camera:
        inputs['camera'] = args.camera.resolve()
    pins = {name: getattr(args, name + '_sha256') for name in inputs}
    for name, file in inputs.items():
        if not re.fullmatch('[0-9a-f]{64}', pins[name]) or sha(file) != pins[name]:
            raise ValueError('Input SHA mismatch: ' + name)
    out.mkdir(parents=True)
    tool_hashes = {str(TOOLS / t): sha(TOOLS / t) for t in ('debugfs', 'e2fsck', 'resize2fs', 'img2simg', 'simg2img', 'fec', 'aapt2', 'apksigner')}
    tool_hashes[str(AVBTOOL)] = sha(AVBTOOL)
    avb = [sys.executable, AVBTOOL]
    raw = out / 'system_ext.rollback.img'
    with inputs['base'].open('rb') as f:
        sparse_source = f.read(4) == bytes.fromhex('3aff26ed')
    if sparse_source:
        run(out, TOOLS / 'simg2img', inputs['base'], raw)
    else:
        shutil.copyfile(inputs['base'], raw)
    if not sparse_source and sha(raw) != pins['base']:
        raise ValueError('Base changed while copying')
    params = avb_parameters(raw)
    info = run(out, *avb, 'info_image', '--image', raw)
    (out / 'original-avb-info.log').write_text(info)
    # Both baseline and final candidates must pass hashtree and actual FEC
    # parity checks. The alias resolves the descriptor partition name.
    (out / 'system_ext.img').symlink_to(raw.name)
    run(out, *avb, 'verify_image', '--image', raw)
    original_fec = verify_fec(raw, out)
    run(out, TOOLS / 'e2fsck', '-fn', raw)
    original = inventory(raw, out, 'original-system_ext')
    deletions = deletion_plan(original)
    replacements = {}
    for target, name in zip(TARGETS, ('settings', 'launcher')):
        staged = out / (PurePosixPath(target).name)
        shutil.copyfile(inputs[name], staged)
        if sha(staged) != pins[name]:
            raise ValueError('APK changed while copying: ' + name)
        replacements[target] = staged
    identities = {p: apk_identity(out, raw, p, f) for p, f in replacements.items()}
    additions = {}
    addition_identities = {}
    if args.camera:
        staged_camera = out / 'XeinCamera.apk'
        shutil.copyfile(inputs['camera'], staged_camera)
        if sha(staged_camera) != pins['camera']:
            raise ValueError('APK changed while copying: camera')
        additions[CAMERA_APK] = staged_camera
        camera_addition_plan(original, additions)
        addition_identities[CAMERA_APK] = camera_identity(out, staged_camera)
    plan = {'input_paths': {n: str(p) for n, p in inputs.items()}, 'input_sha256': pins,
            'base_raw_sha256': sha(raw), 'base_was_sparse': sparse_source,
            'avb_parameters': params, 'replacements': identities, 'allowed_deletions': deletions,
            'original_fec_parity': original_fec,
            'new_app_identities': addition_identities,
            'allowed_additions': [CAMERA_DIR, CAMERA_APK] if additions else [],
            'new_app_metadata_templates': {CAMERA_DIR: TEMPLATE_DIR, CAMERA_APK: TEMPLATE_APK} if additions else {},
            'camera_mode_filesystem_growth_prohibited': bool(additions),
            'allowed_parent_nlink_delta': {'/app': 1} if additions else {},
            'tool_sha256': tool_hashes, 'script_sha256': sha(Path(__file__)),
            'inventory_parser_sha256': sha(Path(__file__).with_name('ext4_app_inventory.py')),
            'shared_sha_helper_sha256': sha(Path(__file__).with_name('verify_vendor_erofs.py')),
            'byte_reproducible': False,
            'byte_reproducibility_note': 'debugfs/resize2fs superblock write times vary; all app/content/inode metadata is explicitly audited',
            'device_operations': False, 'deployed': False}
    (out / 'plan.json').write_text(json.dumps(plan, indent=2) + '\n')
    if args.inspect_only:
        if any(sha(file) != pins[name] for name, file in inputs.items()):
            raise ValueError('Input changed during inspection')
        print(json.dumps(plan, indent=2)); return
    image = out / 'system_ext_a.img'
    shutil.copyfile(raw, image)
    run(out, *avb, 'erase_footer', '--image', image)
    capacity = params['partition_size']
    max_payload = int(run(out, *avb, 'add_hashtree_footer', '--partition_size', capacity,
                          '--fec_num_roots', params['fec_num_roots'], '--block_size', params['block_size'],
                          '--calc_max_image_size').strip())
    fs_report = mutate_ext4(image, original, replacements, deletions, out, max_payload, additions)
    run(out, TOOLS / 'e2fsck', '-fn', image)
    payload = image.stat().st_size
    if payload > max_payload:
        raise ValueError('Insufficient room for payload plus AVB hashtree/FEC')
    command = [*avb, 'add_hashtree_footer', '--image', image]
    for name in ('partition_name', 'algorithm', 'hash_algorithm', 'salt', 'fec_num_roots',
                 'block_size', 'rollback_index', 'rollback_index_location', 'flags', 'release_string'):
        command.extend(['--' + ('internal_release_string' if name == 'release_string' else name), params[name]])
    command.extend(['--partition_size', capacity])
    if params['descriptor_flags']:
        command.append('--do_not_use_ab')
    run(out, *command)
    if image.stat().st_size != capacity or avb_parameters(image) != params:
        raise ValueError('Final size or AVB parameters changed')
    (out / 'system_ext.img').unlink()
    (out / 'system_ext.img').symlink_to(image.name)
    run(out, *avb, 'verify_image', '--image', image)
    fec_report = verify_fec(image, out)
    (out / 'updated-avb-info.log').write_text(run(out, *avb, 'info_image', '--image', image))
    updated = inventory(image, out, 'updated-system_ext')
    verification = verify_inventory(original, updated, replacements, deletions, additions)
    (out / 'preservation.json').write_text(json.dumps(verification, indent=2) + '\n')
    sparse, roundtrip = out / 'system_ext_a.sparse.img', out / 'system_ext.roundtrip.img'
    run(out, TOOLS / 'img2simg', image, sparse)
    run(out, TOOLS / 'simg2img', sparse, roundtrip)
    if sha(image) != sha(roundtrip):
        raise ValueError('Sparse roundtrip differs')
    roundtrip.unlink()
    for name, file in inputs.items():
        if sha(file) != pins[name]:
            raise ValueError('Input changed during build: ' + name)
    if sha(raw) != plan['base_raw_sha256']:
        raise ValueError('Rollback changed')
    manifest = dict(plan, verified=True, partition='system_ext_a', payload_bytes=payload,
                    maximum_payload_bytes=max_payload, filesystem=fs_report, fec_parity=fec_report,
                    image_sha256=sha(image),
                    sparse_sha256=sha(sparse), sparse_roundtrip_verified=True,
                    image_path=str(image), sparse_path=str(sparse), rollback_path=str(raw),
                    only_apks_and_allowed_precompiled_deletions=not bool(additions),
                    only_declared_apps_directories_and_precompiled_deletions=True,
                    camera_new_directory=CAMERA_DIR if additions else None,
                    other_original_inode_ids_preserved=True)
    (out / 'manifest.json').write_text(json.dumps(manifest, indent=2) + '\n')
    print(json.dumps(manifest, indent=2))


if __name__ == '__main__':
    main()
