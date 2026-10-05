"""Exercise the real pinned EROFS TAR merge and raw metadata verifier."""
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tarfile
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'scripts'))
import verify_vendor_erofs as vendor


class VendorErofsTests(unittest.TestCase):
    def test_crc32c_erofs_convention(self):
        self.assertEqual(vendor.crc32c(b'123456789'), 0x1cf96d7c)

    def test_oversize_rejected_before_read_or_hash(self):
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp); (p/'old').write_bytes(b'not an image')
            with (p/'new').open('wb') as f: f.truncate(1 << 41)
            with self.assertRaisesRegex(ValueError, 'partition cap'):
                vendor.verify(p/'old', p/'new', p/'report')

    def test_real_tar_merge_preserves_ancestors_and_content(self):
        native = ROOT / 'artifacts/android-silent-soundtrigger/sound_trigger.primary.xboot_silent.so'
        if not native.exists() or not (vendor.TOOLS/'mkfs.erofs').exists():
            self.skipTest('Build silent HAL and pinned EROFS tools first')
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp)
            # Exercise metadata, unusual ownership, symlink and binary file
            # preservation; production shared-root restoration is also checked
            # against the full 2206-entry verified vendor image.
            with tarfile.open(p/'base.tar', 'w', format=tarfile.PAX_FORMAT) as t:
                for name in ('.', 'lib', 'lib/hw', 'etc'):
                    item = tarfile.TarInfo(name); item.type=tarfile.DIRTYPE
                    item.mode=0o755; item.uid=0; item.gid=2000; item.mtime=123456
                    item.pax_headers={'LIBARCHIVE.xattr.security.selinux': vendor.erofs_tar_base64(b'u:object_r:vendor_file:s0')} if name != '.' else {}
                    t.addfile(item)
                import io
                for name in ('etc/old.conf', 'lib/hw/old.so'):
                    data=b'old bytes must survive\n'; item=tarfile.TarInfo(name)
                    item.size=len(data); item.mode=0o640; item.uid=123; item.gid=456; item.mtime=987654
                    item.pax_headers={'LIBARCHIVE.xattr.security.selinux': vendor.erofs_tar_base64(b'u:object_r:vendor_file:s0')}
                    t.addfile(item, io.BytesIO(data))
                item=tarfile.TarInfo('etc/link'); item.type=tarfile.SYMTYPE
                item.linkname='old.conf'; item.mode=0o777; item.uid=4; item.gid=5; item.mtime=765432
                t.addfile(item)
            def mkfs(*args):
                subprocess.run([str(vendor.TOOLS/'mkfs.erofs'), *map(str,args)], check=True,
                               stdout=subprocess.PIPE, stderr=subprocess.PIPE)
            mkfs('--tar=f', '-E', 'force-inode-extended', '-x0', '-z', 'lz4hc,9', p/'base.img', p/'base.tar')
            # Original cap includes AVB padding in production.
            with (p/'base.img').open('r+b') as f: f.truncate(2*1024*1024)
            shutil.copyfile(p/'base.img', p/'new.img')
            # Truncate to filesystem block count before incremental (AVB erase equivalent).
            fs=vendor.Erofs(p/'new.img'); size=fs.u32(1060)*fs.block;fs.close()
            with (p/'new.img').open('r+b') as f:f.truncate(size)
            vendor.make_addition_tar(p/'base.img',native,p/'add.tar')
            mkfs('--incremental=data','--tar=f','-z','lz4hc,9',p/'new.img',p/'add.tar')
            report=vendor.verify(p/'base.img',p/'new.img',p/'report')
            self.assertTrue(report['verified'])
            self.assertEqual(report['added'],[vendor.HAL_PATH])
            self.assertEqual(report['changed_original_metadata_or_data'],[])
            # Inline PAX labels survive exactly, including the custom encoder.
            baseline=json.loads((p/'report/original-vendor-inventory.json').read_text())
            updated=json.loads((p/'report/updated-vendor-inventory.json').read_text())
            for name in ('/', '/lib', '/lib/hw', '/etc/old.conf', '/etc/link'):
                self.assertEqual(baseline[name]['xattrs'], updated[name]['xattrs'])


if __name__ == '__main__': unittest.main()
