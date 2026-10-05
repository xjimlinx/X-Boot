#!/usr/bin/env python3
"""Real small ext4 regression for locked module import; no phone or 6GiB build."""
import copy
import importlib.util
import json
from pathlib import Path
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location('arch_root', ROOT / 'scripts/prepare_arch_root.py')
p = importlib.util.module_from_spec(spec)
spec.loader.exec_module(p)


class ModuleImportTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix='modules-test-', dir=ROOT / 'artifacts')
        self.root = Path(self.tmp.name)
        self.tree = self.root / 'tree'
        self.prefix = 'lib/modules/' + p.MODULE_RELEASE + '/'
        names = ['kernel/test.ko.zst', 'modules.dep', 'modules.dep.bin', 'modules.alias',
                 'modules.alias.bin', 'modules.order', 'modules.builtin', 'modules.builtin.modinfo']
        entries = []
        for name in names:
            f = self.tree / (self.prefix + name)
            f.parent.mkdir(parents=True, exist_ok=True)
            f.write_bytes(('synthetic fixture ' + name).encode())
            entries.append({'path': self.prefix + name, 'bytes': f.stat().st_size, 'sha256': p.sha(f)})
        self.manifest = {'release': p.MODULE_RELEASE,
                         'running_btf_sha256_parent_confirmed': p.MATCHING_BTF_SHA256,
                         'production_allocated_and_btf_sections_all_match': True,
                         'depmod_exit': 0, 'no_build_or_source_symlinks': True,
                         'module_count': 1, 'files': entries}
        self.mp = self.root / 'manifest.json'
        self.write_manifest()

    def tearDown(self):
        self.tmp.cleanup()

    def write_manifest(self):
        self.mp.write_text(json.dumps(self.manifest))

    def test_locked_tree_accepts_and_rejects_changed_bytes(self):
        p.matching_modules(self.mp, self.tree)
        (self.tree / (self.prefix + 'kernel/test.ko.zst')).write_bytes(b'wrong')
        with self.assertRaises(AssertionError):
            p.matching_modules(self.mp, self.tree)

    def test_extra_old_ko_is_rejected(self):
        (self.tree / (self.prefix + 'kernel/old.ko')).write_bytes(b'old')
        with self.assertRaises(AssertionError):
            p.matching_modules(self.mp, self.tree)

    def test_different_btf_is_rejected(self):
        self.manifest['running_btf_sha256_parent_confirmed'] = '0' * 64
        self.write_manifest()
        with self.assertRaises(AssertionError):
            p.matching_modules(self.mp, self.tree)

    def test_traversal_and_symlink_rejected(self):
        original = copy.deepcopy(self.manifest)
        self.manifest['files'][0]['path'] = self.prefix + '../escape.ko.zst'
        self.write_manifest()
        with self.assertRaises(AssertionError):
            p.matching_modules(self.mp, self.tree)
        self.manifest = original
        self.write_manifest()
        (self.tree / (self.prefix + 'build')).symlink_to('/tmp')
        with self.assertRaises(AssertionError):
            p.matching_modules(self.mp, self.tree)

    def test_real_ext4_removes_stale_files_and_preserves_unrelated_inodes(self):
        image = self.root / 'root.ext4'
        with image.open('wb') as f:
            f.truncate(16 << 20)
        subprocess.run(['mkfs.ext4', '-q', '-F', str(image)], check=True,
                       stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
        sample = self.root / 'public-test-data'
        sample.write_text('synthetic credential sentinel\n')
        p.install_file(image, sample, '/etc/shadow', 0o600)
        p.install_file(image, sample, '/usr/lib/modules/other-release/kernel/keep.ko')
        p.install_file(image, sample, '/usr/lib/modules/' + p.MODULE_RELEASE + '/kernel/old.ko')
        p.link(image, '/usr/lib/modules/' + p.MODULE_RELEASE + '/build', '/tmp')
        before = {x: p.stat(image, x) for x in ('/etc/shadow', '/usr/lib/modules/other-release/kernel/keep.ko')}
        _, locked = p.matching_modules(self.mp, self.tree)
        checks = p.install_matching_modules(image, self.tree, locked, self.root)
        self.assertTrue(all(checks.values()))
        self.assertEqual(before, {x: p.stat(image, x) for x in before})
        self.assertNotIn('Inode:', p.stat(image, '/usr/lib/modules/' + p.MODULE_RELEASE + '/kernel/old.ko'))
        self.assertNotIn('Inode:', p.stat(image, '/usr/lib/modules/' + p.MODULE_RELEASE + '/build'))


if __name__ == '__main__':
    unittest.main()
