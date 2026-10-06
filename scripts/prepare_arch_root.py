#!/usr/bin/env python3
"""Prepare a separate Arch rootfs offline. No mounts or phone contact."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import tempfile

ROOT = Path(__file__).resolve().parents[1]
OVERLAY = ROOT / 'rootfs/arch-dualboot'
# Sibling checkout; override with OP8_MAINLINE for a different layout.
MAINLINE = Path(os.environ.get('OP8_MAINLINE', ROOT.parent / 'MainlineLinux-OP8'))
DEFAULT_SOURCE = MAINLINE / 'artifacts/arch-rootfs/archlinux-in2010-rootfs.ext4'
DEFAULT_SOURCE_SHA256 = 'f81ace652dc84da55e91b88b4b7eb0eb1f9d59652a0769bf5a5fcc0a61f39764'
DEFAULT_MODULE_MANIFEST = ROOT / 'artifacts/arch-touch-fix/matching-modules-manifest.json'
DEFAULT_MODULE_TREE = ROOT / 'artifacts/arch-touch-fix/fullmodules'
MATCHING_BTF_SHA256 = '5e0bec150a833efbe772b6a393d8382edbbd5d9542f4500e2969711f78d500c3'
MODULE_RELEASE = '7.2.5-op8-mainline'
AUDIO = ['pipewire.service', 'pipewire.socket', 'pipewire-pulse.service',
         'pipewire-pulse.socket', 'pipewire-session-manager.service',
         'wireplumber.service', 'pulseaudio.service', 'pulseaudio.socket',
         'alsa-restore.service', 'alsa-state.service', 'jack.service',
         'jackdbus.service']


def run(args, **kw):
    return subprocess.run([str(a) for a in args], check=True, **kw)


def sha(path):
    h = hashlib.sha256()
    with path.open('rb') as f:
        for block in iter(lambda: f.read(8 << 20), b''):
            h.update(block)
    return h.hexdigest()


def debug(image, command, write=False):
    p = run(['debugfs', *(['-w'] if write else []), '-R', command, image],
            capture_output=True, text=True)
    return p.stdout, p.stderr


def stat(image, path):
    return debug(image, 'stat ' + path)[0]


def mkdir(image, path):
    cur = ''
    for part in Path(path).parts[1:]:
        cur += '/' + part
        if 'Type: directory' not in stat(image, cur):
            debug(image, 'mkdir ' + cur, True)
            assert 'Type: directory' in stat(image, cur), cur
            for field, val in [('uid', '0'), ('gid', '0'), ('mode', '040755')]:
                debug(image, f'set_inode_field {cur} {field} {val}', True)


def remove(image, path):
    if 'Inode:' in stat(image, path):
        debug(image, 'rm ' + path, True)
        assert 'Inode:' not in stat(image, path), path


def install_file(image, source, target, mode=0o644):
    mkdir(image, str(Path(target).parent))
    remove(image, target)
    debug(image, f'write {source} {target}', True)
    for field, val in [('uid', '0'), ('gid', '0'), ('mode', f'0{0o100000 | mode:o}')]:
        debug(image, f'set_inode_field {target} {field} {val}', True)
    assert 'Type: regular' in stat(image, target), target


def link(image, path, target, parents_root_owned=True):
    if parents_root_owned:
        mkdir(image, str(Path(path).parent))
    remove(image, path)
    debug(image, f'symlink {path} {target}', True)
    s = stat(image, path)
    assert 'Type: symlink' in s and target in s, path


def matching_modules(manifest_path, tree):
    """Validate the complete locked public module tree before copying a rootfs."""
    manifest_path, tree = manifest_path.resolve(), tree.resolve()
    assert tree.is_relative_to(ROOT / 'artifacts'), 'Use an independent X-Boot module tree'
    m = json.loads(manifest_path.read_text())
    assert m['release'] == MODULE_RELEASE
    assert m['running_btf_sha256_parent_confirmed'] == MATCHING_BTF_SHA256
    assert m['production_allocated_and_btf_sections_all_match'] is True
    assert m['depmod_exit'] == 0 and m['no_build_or_source_symlinks'] is True
    locked = {}
    prefix = 'lib/modules/' + MODULE_RELEASE + '/'
    for e in m['files']:
        path = e['path']
        assert isinstance(path, str) and re.fullmatch(r'[A-Za-z0-9_./+-]+', path)
        assert path.startswith(prefix) and all(p not in ('', '.', '..') for p in path.split('/'))
        assert path not in locked, 'Duplicate module file'
        f = tree / path
        assert f.is_file() and not f.is_symlink() and f.resolve().is_relative_to(tree)
        assert f.stat().st_size == e['bytes'] and sha(f) == e['sha256'], path
        locked[path] = e
    actual = set()
    for p in tree.rglob('*'):
        assert not p.is_symlink(), 'No source/build links are allowed'
        if p.is_file():
            actual.add(p.relative_to(tree).as_posix())
    assert actual == set(locked), 'Extra or missing module-tree files'
    modules = [p for p in locked if p.endswith('.ko.zst')]
    assert len(modules) == m['module_count'] and not any(p.endswith('.ko') for p in locked)
    for name in ('modules.dep', 'modules.dep.bin', 'modules.alias', 'modules.alias.bin',
                 'modules.order', 'modules.builtin', 'modules.builtin.modinfo'):
        assert prefix + name in locked, name
    return m, locked


def image_tree(image, base):
    """List only the public module subtree, without following symlinks."""
    found = {}
    if 'Type: directory' not in stat(image, base):
        return found
    def visit(directory):
        output = debug(image, 'ls -p ' + directory)[0]
        for line in output.splitlines():
            fields = line.split('/')
            if len(fields) < 7 or not fields[1].isdigit():
                continue
            name = fields[5]
            if name in ('.', '..'):
                continue
            assert re.fullmatch(r'[A-Za-z0-9_.+-]+', name), 'Unexpected module filename'
            target = directory + '/' + name
            mode = int(fields[2], 8)
            found[target] = mode
            if mode & 0o170000 == 0o040000:
                visit(target)
    visit(base)
    return found


def install_matching_modules(image, tree, locked, tmp):
    """Replace one release inside our ext4 copy; preserve every other root path."""
    target = '/usr/lib/modules/' + MODULE_RELEASE
    old = image_tree(image, target)
    # Remove directories bottom-up. Removing just .ko.zst leaves stale .ko/modules.
    for path, mode in sorted(old.items(), key=lambda e: len(e[0].split('/')), reverse=True):
        command = 'rmdir ' if mode & 0o170000 == 0o040000 else 'rm '
        debug(image, command + path, True)
    assert not image_tree(image, target), 'Old module entries remain'
    for path in sorted(locked):
        dest = '/usr/' + path
        install_file(image, tree / path, dest)
    expected = {'/usr/' + path for path in locked}
    installed = image_tree(image, target)
    actual = {p for p, mode in installed.items() if mode & 0o170000 != 0o040000}
    assert actual == expected, 'Module tree has missing or stale files'
    for index, path in enumerate(sorted(locked)):
        dumped = tmp / ('module-verify-' + str(index))
        debug(image, f'dump /usr/{path} {dumped}')
        assert dumped.is_file() and sha(dumped) == locked[path]['sha256'], path
        dumped.unlink()
    return {'exact_module_tree_and_depmod_indexes': True,
            'old_release_entries_removed': True,
            'no_uncompressed_or_source_link_residue': True}


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument('--source', type=Path, default=DEFAULT_SOURCE)
    ap.add_argument('--source-sha256', default=DEFAULT_SOURCE_SHA256)
    ap.add_argument('--output', type=Path, default=ROOT / 'artifacts/arch-dualboot')
    ap.add_argument('--modules-manifest', type=Path, default=DEFAULT_MODULE_MANIFEST)
    ap.add_argument('--modules-tree', type=Path, default=DEFAULT_MODULE_TREE)
    args = ap.parse_args()
    src = args.source.resolve()
    out = args.output.resolve()
    assert out.is_relative_to(ROOT / 'artifacts'), 'Output must stay in X-Boot/artifacts'
    assert src.is_file() and src.stat().st_size == 6 * (1 << 30), 'Expected 6GiB input'
    module_manifest, module_files = matching_modules(args.modules_manifest, args.modules_tree)
    out.mkdir(parents=True, exist_ok=True)
    image = out / 'archlinux-xboot-root.ext4'
    sparse = out / 'archlinux-xboot-root.sparse.img'
    if image.exists() or sparse.exists():
        raise SystemExit('Output already exists; choose a new output directory, never overwrite history')
    source_hash = sha(src)
    assert source_hash == args.source_sha256, 'Input differs from the reviewed rootfs'
    source_stat = src.stat()
    # cp reflink provides an independent COW image; sparse fallback avoids inflating holes.
    run(['cp', '--reflink=auto', '--sparse=always', src, image])
    image.chmod(0o600)
    run(['tune2fs', '-L', 'xboot-linux-root', image], capture_output=True)
    # Verify sensitive credential files by inode metadata only, without dumping them.
    credential_stats = {p: stat(image, p) for p in ['/etc/shadow', '/etc/gshadow']}
    passwd = debug(image, 'cat /etc/passwd')[0]
    homes = sorted({line.split(':')[5] for line in passwd.splitlines()
                    if len(line.split(':')) == 7 and
                    (line.split(':')[5].startswith('/home/') or line.split(':')[5] == '/root')})
    masks = []
    with tempfile.TemporaryDirectory(prefix='xboot-rootfs-', dir=out) as tmp:
        td = Path(tmp)
        module_checks = install_matching_modules(image, args.modules_tree.resolve(), module_files, td)
        data = {
            '/etc/xboot-root': 'oneplus,instantnoodle\n',
            '/etc/fstab': 'LABEL=xboot-linux-root / ext4 defaults,noatime 0 1\n',
        }
        for target, text in data.items():
            f = td / Path(target).name
            f.write_text(text)
            install_file(image, f, target)
        files = {
            'xboot-grow-root': ('/usr/local/sbin/xboot-grow-root', 0o755),
            'xboot-grow-root.service': ('/etc/systemd/system/xboot-grow-root.service', 0o644),
            'xboot-usb-debug': ('/usr/local/sbin/xboot-usb-debug', 0o755),
            'xboot-usb-debug.service': ('/etc/systemd/system/xboot-usb-debug.service', 0o644),
            '70-xboot-usb-debug.rules': ('/etc/udev/rules.d/70-xboot-usb-debug.rules', 0o644),
            '30-xboot-usb-console.conf': ('/etc/systemd/system/serial-getty@ttyGS0.service.d/30-xboot-usb-console.conf', 0o644),
            'SILENT-ROOTFS.txt': ('/usr/share/doc/xboot/SILENT-ROOTFS.txt', 0o644),
        }
        for name, (target, mode) in files.items():
            install_file(image, OVERLAY / name, target, mode)
        for name in ['op8-mark-slot-successful.timer', 'op8-mark-slot-successful.service', 'op8-grow-root.service']:
            path = '/etc/systemd/system/' + name
            link(image, path, '/dev/null')
            masks.append(path)
        remove(image, '/etc/systemd/system/timers.target.wants/op8-mark-slot-successful.timer')
        remove(image, '/etc/systemd/system/multi-user.target.wants/op8-grow-root.service')
        remove(image, '/var/lib/op8-root-grown')
        mkdir(image, '/var/lib/xboot')
        remove(image, '/var/lib/xboot/root-grown')
        for base in ['/etc/systemd/system', '/etc/systemd/user']:
            for name in AUDIO:
                path = base + '/' + name
                link(image, path, '/dev/null')
                masks.append(path)
        for home in homes:
            # Direct per-user masks take precedence over both packaged and global units.
            base = home + '/.config/systemd/user'
            owner = re.search(r'User:\s+(\d+)\s+Group:\s+(\d+)', stat(image, home))
            assert owner, home
            for directory in [home + '/.config', home + '/.config/systemd', base]:
                existed = 'Type: directory' in stat(image, directory)
                mkdir(image, directory)
                if not existed:
                    for field, value in [('uid', owner[1]), ('gid', owner[2])]:
                        debug(image, f'set_inode_field {directory} {field} {value}', True)
            for name in AUDIO:
                path = base + '/' + name
                link(image, path, '/dev/null')
                masks.append(path)
        for unit in ['xboot-grow-root.service', 'xboot-usb-debug.service']:
            link(image, '/etc/systemd/system/multi-user.target.wants/' + unit, '../' + unit)
        link(image, '/etc/systemd/system/multi-user.target.wants/sshd.service', '/usr/lib/systemd/system/sshd.service')
        link(image, '/etc/systemd/system/getty.target.wants/serial-getty@ttyGS0.service', '/usr/lib/systemd/system/serial-getty@.service')
    checks = {
        **module_checks,
        'root_label': 'Filesystem volume name:   xboot-linux-root' in run(['tune2fs', '-l', image], capture_output=True, text=True).stdout,
        'root_marker': debug(image, 'cat /etc/xboot-root')[0].strip() == 'oneplus,instantnoodle',
        'fstab_matches': debug(image, 'cat /etc/fstab')[0].strip() == 'LABEL=xboot-linux-root / ext4 defaults,noatime 0 1',
        'all_masks_are_devnull': all('/dev/null' in stat(image, p) and 'Type: symlink' in stat(image, p) for p in masks),
        'new_growth_marker_absent': 'Inode:' not in stat(image, '/var/lib/xboot/root-grown'),
        'credential_inode_metadata_unchanged': all(stat(image, p) == v for p, v in credential_stats.items()),
        'plasma_executable_present': 'Type: regular' in stat(image, '/usr/bin/startplasma-wayland'),
        'sshd_executable_present': 'Type: regular' in stat(image, '/usr/bin/sshd'),
        'resize2fs_executable_present': 'Type: regular' in stat(image, '/usr/bin/resize2fs'),
    }
    assert all(checks.values()), checks
    # debugfs changes can leave aggregate counters stale. Repair only our copy,
    # then require an independent read-only clean pass before creating sparse.
    repair = subprocess.run(['e2fsck', '-f', '-y', image], capture_output=True, text=True)
    (out / 'e2fsck-repair.log').write_text(repair.stdout + repair.stderr)
    assert repair.returncode in (0, 1), 'Offline copy repair failed; do not flash'
    fsck = subprocess.run(['e2fsck', '-f', '-n', image], capture_output=True, text=True)
    fsck_text = fsck.stdout + fsck.stderr
    (out / 'e2fsck.log').write_text(fsck_text)
    assert fsck.returncode == 0 and not re.search(r'wrong|Fix\?|WARNING|UNEXPECTED INCONSISTENCY', fsck_text), 'Filesystem is not clean; do not flash'
    assert all(stat(image, p) == v for p, v in credential_stats.items())
    run(['img2simg', image, sparse])
    sparse.chmod(0o600)
    source_after = sha(src)
    assert source_after == source_hash and src.stat().st_mtime_ns == source_stat.st_mtime_ns
    manifest = {
        'scope': 'host-only independent rootfs image; no phone operations, no kernel changes',
        'source': {'path': str(src), 'bytes': src.stat().st_size, 'sha256': source_hash, 'unchanged_after': source_after == source_hash},
        'raw': {'path': str(image), 'bytes': image.stat().st_size, 'sha256': sha(image)},
        'sparse': {'path': str(sparse), 'bytes': sparse.stat().st_size, 'sha256': sha(sparse)},
        'label': 'xboot-linux-root', 'root_marker': 'oneplus,instantnoodle',
        'target_partition': 'linux_root', 'target_partition_bytes': 118004645888,
        'target_partuuid': '61761b39-dd93-4ef7-b5f4-4efbcd9e38e7',
        'automatic_growth': 'self root only; ext4, exact label, PARTLABEL, PARTUUID and partition byte size',
        'audio_masks': masks, 'credentials_changed': False,
        'credential_reference': 'Keep original private INITIAL-*-PASSWORD.txt in read-only MainlineLinux-OP8/artifacts/arch-rootfs; not copied into git',
        'overlay_sha256': {p.name: sha(p) for p in sorted(OVERLAY.iterdir()) if p.is_file()},
        'matching_modules': {'manifest_path': str(args.modules_manifest.resolve()),
                             'manifest_sha256': sha(args.modules_manifest.resolve()),
                             'tree': str(args.modules_tree.resolve()),
                             'release': MODULE_RELEASE,
                             'running_btf_sha256': MATCHING_BTF_SHA256,
                             'module_count': module_manifest['module_count']},
        'checks': checks, 'e2fsck_repair_returncode': repair.returncode,
        'e2fsck_returncode': fsck.returncode,
        'hardware_boot_tested': False,
    }
    (out / 'manifest.json').write_text(json.dumps(manifest, indent=2) + '\n')
    (out / 'SUCCESS').write_text('Offline checks PASS; hardware boot not tested.\n')
    print(json.dumps({'output': str(out), 'checks': checks, 'source_unchanged': True}))


if __name__ == '__main__':
    main()
