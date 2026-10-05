#!/usr/bin/env python3
"""Read-only EXT4 inventory through pinned Android debugfs; writes audit files only."""
from collections import defaultdict
import json
import os
from pathlib import Path
import re
import shutil
import stat
import subprocess
import tempfile

from verify_vendor_erofs import TOOLS, sha


# Fields restored after allocation. Inode number, size and link count are
# structural: never forge those values when creating a new directory/file.
RESTORED_FIELDS = ('uid', 'gid', 'mode', 'times', 'xattrs', 'project', 'flags',
                   'generation', 'version', 'extra_isize')


def trusted_app_templates(entries, directory, apk):
    """Require the existing non-privileged, root-owned system_file templates."""
    label = b'u:object_r:system_file:s0\0'.hex()
    for path, mode, links in ((directory, stat.S_IFDIR | 0o755, 2),
                             (apk, stat.S_IFREG | 0o644, 1)):
        item = entries.get(path, {})
        if (item.get('mode') != mode or item.get('nlink') != links
                or item.get('uid') != 0 or item.get('gid') != 0
                or item.get('xattrs') != {'security.selinux': label}):
            raise ValueError('Untrusted new-app metadata template: ' + path)
    return {directory: entries[directory], apk: entries[apk]}


def quote(value):
    value = str(value)
    if any(c in value for c in ('\n', '\r', '\0', '"', '\\')):
        raise ValueError('Unsafe debugfs argument: ' + repr(value))
    return '"' + value + '"'


def debugfs(image, commands, out, label, write=False):
    command_file = out / (label + '.commands')
    command_file.write_text('\n'.join(commands) + '\n')
    cmd = [str(TOOLS / 'debugfs')]
    if write:
        cmd.append('-w')
    cmd += ['-f', str(command_file), str(image)]
    result = subprocess.run(cmd, text=True, capture_output=True)
    (out / (label + '.log')).write_text(result.stdout + result.stderr)
    result.check_returncode()
    # debugfs returns status 0 for many command errors, so inspect output too.
    errors = ('File not found', 'while ', 'Usage:', 'usage:', 'Could not',
              'No free space', 'No space left', 'Unknown request', 'Command not found',
              'short read', 'Invalid argument', 'Input/output error', 'EXT2 directory corrupted')
    if any(e in result.stderr for e in errors):
        raise ValueError('debugfs command failed: ' + result.stderr)
    parts = re.split(r'^debugfs: ', result.stdout, flags=re.M)[1:]
    if len(parts) != len(commands):
        raise ValueError('Unexpected debugfs command transcript')
    output = []
    for command, part in zip(commands, parts):
        first, _, data = part.partition('\n')
        if first != command:
            raise ValueError('debugfs transcript command mismatch')
        output.append(data)
    return output


def parse_stat(text, directory_mode=None):
    def take(pattern, base=10):
        m = re.search(pattern, text)
        if not m:
            raise ValueError('Missing EXT4 stat field: ' + pattern + '\n' + text)
        return int(m[1], base)
    kind = re.search(r'^Inode: \d+\s+Type: (\S+)', text)[1]
    kinds = {'regular': stat.S_IFREG, 'directory': stat.S_IFDIR, 'symlink': stat.S_IFLNK}
    if kind not in kinds:
        raise ValueError('Unsupported EXT4 inode type: ' + kind)
    result = {
        'nid': take(r'^Inode: (\d+)'), 'mode': kinds[kind] | take(r'Mode:\s+(\d+)', 8),
        'uid': take(r'User:\s+(\d+)'), 'gid': take(r'Group:\s+(\d+)'),
        'project': take(r'Project:\s+(\d+)'), 'size': take(r'Size:\s+(\d+)'),
        'nlink': take(r'Links:\s+(\d+)'), 'flags': take(r'Flags: 0x([0-9a-f]+)', 16),
        'generation': take(r'Generation:\s+(\d+)'),
        'version': re.search(r'Version: (0x[0-9a-f]+:(?:0x)?[0-9a-f]+)', text)[1],
        'extra_isize': take(r'Size of extra inode fields: (\d+)'), 'times': {}, 'xattrs': {},
    }
    for name in ('atime', 'ctime', 'mtime', 'crtime'):
        m = re.search(r'^\s*' + name + r': 0x([0-9a-f]+):([0-9a-f]+)', text, re.M)
        if not m:
            raise ValueError('Missing complete EXT4 timestamp ' + name)
        result['times'][name] = {'seconds_raw': int(m[1], 16), 'extra_raw': int(m[2], 16)}
    if directory_mode is not None and result['mode'] != directory_mode:
        raise ValueError('Directory entry and stat modes disagree')
    return result


def inventory(image, out, label):
    out = Path(out); out.mkdir(parents=True, exist_ok=True)
    with Path(image).open('rb') as f:
        f.seek(1080)
        if f.read(2) != b'\x53\xef':
            raise ValueError('Not a raw EXT4 image')
    paths = {'/': None}; todo = ['/']; wave = 0
    while todo:
        batch = sorted(todo); todo = []; wave += 1
        listings = debugfs(image, ['ls -p ' + quote(p) for p in batch], out, label + '-ls-' + str(wave))
        for parent, listing in zip(batch, listings):
            for line in listing.splitlines():
                if not line or line == '/0/000000/0/0//0/':
                    continue
                match = re.fullmatch(r'/(\d+)/(\d+)/(\d+)/(\d+)/([^/]+)/([0-9]*)/', line)
                if not match:
                    raise ValueError('Unexpected EXT4 ls record: ' + repr(line))
                name = match[5]
                if name in ('.', '..'):
                    continue
                quote(name)
                path = parent.rstrip('/') + '/' + name
                if path in paths:
                    raise ValueError('Duplicate EXT4 path')
                mode = int(match[2], 8); paths[path] = mode
                if stat.S_ISDIR(mode):
                    todo.append(path)
    ordered = sorted(paths)
    stats = debugfs(image, ['stat ' + quote(p) for p in ordered], out, label + '-stat')
    entries = {p: parse_stat(s, paths[p]) for p, s in zip(ordered, stats)}
    xattrs = []; requests = []
    with tempfile.TemporaryDirectory(prefix=label + '-data-', dir=out) as tmp:
        temp = Path(tmp)
        dumps = [(p, temp / ('data-' + str(i))) for i, p in enumerate(ordered)
                 if stat.S_ISREG(entries[p]['mode']) or (stat.S_ISLNK(entries[p]['mode'])
                     and 'Fast link dest:' not in stats[i])]
        debugfs(image, ['dump ' + quote(p) + ' ' + quote(dest) for p, dest in dumps], out, label + '-dump')
        dumped = dict(dumps)
        for index, (path, text) in enumerate(zip(ordered, stats)):
            inode = entries[path]
            if stat.S_ISREG(inode['mode']):
                file = dumped[path]
                if file.stat().st_size != inode['size']:
                    raise ValueError('EXT4 extracted size mismatch: ' + path)
                inode['sha256'] = sha(file)
            elif stat.S_ISLNK(inode['mode']):
                fast = re.search(r'^Fast link dest: "(.*)"$', text, re.M)
                if fast:
                    inode['target'] = fast[1]
                else:
                    inode['target'] = os.fsdecode(dumped[path].read_bytes())
                if len(os.fsencode(inode['target'])) != inode['size']:
                    raise ValueError('EXT4 symlink length mismatch')
            for attr, length in re.findall(r'^  (\S+) \((\d+)\) =', text, re.M):
                dest = temp / ('xattr-' + str(len(xattrs)))
                xattrs.append((path, attr, int(length), dest))
                requests.append('ea_get -f ' + quote(dest) + ' ' + quote(path) + ' ' + quote(attr))
        if requests:
            debugfs(image, requests, out, label + '-xattrs')
        for path, attr, length, dest in xattrs:
            value = dest.read_bytes()
            if len(value) != length:
                raise ValueError('EXT4 xattr length mismatch')
            entries[path]['xattrs'][attr] = value.hex()
    (out / (label + '-inventory.json')).write_text(json.dumps(entries, sort_keys=True, indent=2) + '\n')
    return entries


def restore_commands(path, inode, out):
    commands = []
    for field, value in (('mode', inode['mode']), ('uid', inode['uid']), ('gid', inode['gid']),
                         ('projid', inode['project']), ('generation', inode['generation']),
                         ('extra_isize', inode['extra_isize']), ('flags', inode['flags'])):
        commands.append('set_inode_field ' + quote(path) + ' ' + field + ' ' + str(value))
    hi, lo = map(lambda x: int(x, 16), inode['version'].split(':'))
    commands += ['set_inode_field ' + quote(path) + ' version_hi ' + str(hi),
                 'set_inode_field ' + quote(path) + ' version_lo ' + str(lo)]
    for name, value in inode['times'].items():
        commands.append('set_inode_field ' + quote(path) + ' ' + name + ' @' + str(value['seconds_raw']))
        commands.append('set_inode_field ' + quote(path) + ' ' + name + '_extra ' + str(value['extra_raw']))
    for name, value in inode['xattrs'].items():
        dest = out / ('restore-xattr-' + str(len(list(out.glob('restore-xattr-*')))))
        dest.write_bytes(bytes.fromhex(value))
        commands.append('ea_set -f ' + quote(dest) + ' ' + quote(path) + ' ' + quote(name))
    return commands
