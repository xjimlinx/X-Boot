"""Real EXT4 metadata/allowlist/failed-capacity checks; never contact a device."""
import json
from pathlib import Path
import shutil
import stat
import subprocess
import sys
import tempfile
import unittest
import zipfile
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'scripts'))
import build_system_ext_apps as apps
import ext4_app_inventory as ext


class SystemExtAppsTests(unittest.TestCase):
    def test_camera_cli_requires_both_pins_before_output(self):
        with tempfile.TemporaryDirectory(dir=ROOT / 'artifacts', prefix='camera-cli-test-') as tmp:
            output = Path(tmp) / 'never-created'
            args = ['build_system_ext_apps.py', '--base', '/missing/base', '--base-sha256', '0' * 64,
                    '--settings', '/missing/settings', '--settings-sha256', '0' * 64,
                    '--launcher', '/missing/launcher', '--launcher-sha256', '0' * 64,
                    '--out', str(output)]
            for extra in (['--camera', '/missing/camera'], ['--camera-sha256', '0' * 64]):
                with patch.object(sys, 'argv', args + extra):
                    with self.assertRaisesRegex(ValueError, 'supplied together'):
                        apps.main()
                self.assertFalse(output.exists())

    def test_real_signed_camera_apk_identity_and_permissions(self):
        # Public Android build testkey only. These tiny host APKs never deploy;
        # the placeholder dex exists to exercise ZIP/manifest/signature checks.
        aosp = ROOT.parent / 'AOSP-OP8'
        framework = aosp / 'out/target/product/instantnoodle/system/framework/framework-res.apk'
        keydir = aosp / 'build/target/product/security'
        with tempfile.TemporaryDirectory(dir=ROOT / 'artifacts', prefix='camera-identity-test-') as tmp:
            p = Path(tmp)
            def fixture(label, package=apps.CAMERA_PACKAGE, permissions=('android.permission.CAMERA',), shared=''):
                d = p / label; d.mkdir()
                manifest = d / 'AndroidManifest.xml'
                manifest.write_text('<manifest xmlns:android="http://schemas.android.com/apk/res/android" package="' + package + '" ' + shared + '>'
                                    + ''.join('<uses-permission android:name="' + x + '"/>' for x in permissions)
                                    + '<application android:label="Fixture"/></manifest>')
                unsigned = d / 'unsigned.apk'
                apps.run(p, apps.TOOLS / 'aapt2', 'link', '-I', framework, '--manifest', manifest,
                         '--min-sdk-version', '28', '--target-sdk-version', '35', '-o', unsigned)
                with zipfile.ZipFile(unsigned, 'a') as archive:
                    archive.writestr('classes.dex', b'dex\n035\0host-only-fixture')
                signed = d / 'signed.apk'
                apps.run(p, apps.TOOLS / 'apksigner', 'sign', '--key', keydir / 'testkey.pk8',
                         '--cert', keydir / 'testkey.x509.pem', '--out', signed, unsigned)
                return signed
            good = fixture('good')
            identity = apps.camera_identity(p, good)
            self.assertEqual(identity['permissions'], ['android.permission.CAMERA'])
            self.assertTrue(identity['signer_sha256'])
            for label, kwargs, error in (
                    ('wrong-package', {'package': 'org.other.camera'}, 'package identity'),
                    ('microphone', {'permissions': ('android.permission.CAMERA', 'android.permission.RECORD_AUDIO')}, 'exactly CAMERA'),
                    ('shared', {'shared': 'android:sharedUserId="android.uid.system"'}, 'shared UID'),
                    ('missing', {'permissions': ()}, 'exactly CAMERA')):
                with self.assertRaisesRegex(ValueError, error):
                    apps.camera_identity(p, fixture(label, **kwargs))
            with self.assertRaises(subprocess.CalledProcessError):
                apps.camera_identity(p, p / 'good/unsigned.apk')

    def test_camera_permission_variant_rejected(self):
        with self.assertRaisesRegex(ValueError, 'variants'):
            apps.validate_camera_manifest("package: name='org.xeinos.camera'", '  E: uses-permission-sdk-23 (line=2)')

    def test_unknown_precompile_fail_closed(self):
        with self.assertRaisesRegex(ValueError, 'Unknown precompiled'):
            apps.deletion_plan({'/priv-app/Settings/oat/arm64/unrelated.bin': {'mode': stat.S_IFREG, 'nlink': 1}})

    def test_real_apksigner_output_formats(self):
        digest = 'c8' * 32
        self.assertEqual(apps.signer_digests('Signer #1 certificate SHA-256 digest: ' + digest + '\n'), [digest])
        self.assertEqual(apps.signer_digests('V3.0 Signer: certificate SHA-256 digest: ' + digest + '\n'), [digest])
        self.assertEqual(apps.signer_digests('Signer #1 certificate SHA-256 digest: invalid'), [])

    def test_debugfs_unsafe_name_fail_closed(self):
        for bad in ('a\nb', 'a"b', 'a\\b', 'a\0b'):
            with self.assertRaises(ValueError):
                ext.quote(bad)

    def test_real_avb_parameters_and_fec_parity(self):
        with tempfile.TemporaryDirectory(dir=ROOT / 'artifacts', prefix='ext4-avb-test-') as tmp:
            p = Path(tmp); image = p / 'system_ext_a.img'
            with image.open('wb') as stream:
                stream.truncate(4 * 1024 * 1024)
            subprocess.run([str(apps.TOOLS / 'mke2fs'), '-q', '-t', 'ext4', '-b', '4096',
                            '-O', '^64bit,^metadata_csum,^has_journal', str(image)], check=True,
                           stdout=subprocess.PIPE, stderr=subprocess.PIPE)
            apps.run(p, sys.executable, apps.AVBTOOL, 'add_hashtree_footer', '--image', image,
                     '--partition_name', 'system_ext', '--partition_size', 8 * 1024 * 1024,
                     '--salt', 'ab' * 32, '--hash_algorithm', 'sha256', '--fec_num_roots', 2, '--internal_release_string', 'avbtool 1.4.0')
            params = apps.avb_parameters(image)
            self.assertEqual(params['partition_size'], 8 * 1024 * 1024)
            self.assertEqual(params['salt'], 'ab' * 32)
            self.assertEqual(params['release_string'], 'avbtool 1.4.0')
            proof = apps.verify_fec(image, p)
            self.assertTrue(proof['verified']); self.assertEqual(proof['roots'], 2)
            with image.open('r+b') as stream:
                stream.seek(proof['offset']); first = stream.read(1)
                stream.seek(proof['offset']); stream.write(bytes([first[0] ^ 1]))
            with self.assertRaisesRegex(ValueError, 'FEC parity does not match'):
                apps.verify_fec(image, p)

    def test_real_ext4_only_apps_and_named_precompile_change(self):
        with tempfile.TemporaryDirectory(dir=ROOT / 'artifacts', prefix='ext4-apps-test-') as tmp:
            p = Path(tmp); image = p / 'base.img'
            with image.open('wb') as f:
                f.truncate(12 * 1024 * 1024)
            subprocess.run([str(apps.TOOLS / 'mke2fs'), '-q', '-t', 'ext4', '-b', '4096',
                            '-O', '^64bit,^metadata_csum,^has_journal', str(image)], check=True,
                           stdout=subprocess.PIPE, stderr=subprocess.PIPE)
            (p / 'old').write_bytes(b'Original APK payload\n' * 99)
            (p / 'unchanged').write_bytes(bytes(range(256)) * 17)
            (p / 'label').write_bytes(b'u:object_r:system_file:s0\0')
            dirs = ('/priv-app', '/priv-app/Settings', '/priv-app/Settings/oat',
                    '/priv-app/Settings/oat/arm64', '/priv-app/Launcher3QuickStep', '/etc',
                    '/app', apps.TEMPLATE_DIR)
            commands = ['mkdir ' + ext.quote(d) for d in dirs]
            for target in apps.TARGETS:
                commands += ['write ' + ext.quote(p / 'old') + ' ' + ext.quote(target),
                             'ea_set -f ' + ext.quote(p / 'label') + ' ' + ext.quote(target) + ' security.selinux',
                             'set_inode_field ' + ext.quote(target) + ' uid 42',
                             'set_inode_field ' + ext.quote(target) + ' gid 43',
                             'set_inode_field ' + ext.quote(target) + ' mtime @1234567890',
                             'set_inode_field ' + ext.quote(target) + ' mtime_extra 493827156']
            commands += ['write ' + ext.quote(p / 'old') + ' /priv-app/Settings/oat/arm64/Settings.vdex',
                         'write ' + ext.quote(p / 'old') + ' ' + ext.quote(apps.TEMPLATE_APK),
                         'set_inode_field /app mode 040755',
                         'set_inode_field ' + ext.quote(apps.TEMPLATE_DIR) + ' mode 040755',
                         'set_inode_field ' + ext.quote(apps.TEMPLATE_APK) + ' mode 0100644',
                         'ea_set -f ' + ext.quote(p / 'label') + ' ' + ext.quote(apps.TEMPLATE_DIR) + ' security.selinux',
                         'ea_set -f ' + ext.quote(p / 'label') + ' ' + ext.quote(apps.TEMPLATE_APK) + ' security.selinux',
                         'write ' + ext.quote(p / 'unchanged') + ' /etc/untouched',
                         'ln /etc/untouched /etc/hardlink',
                         'set_inode_field /etc/untouched links_count 2',
                         'symlink /etc/symlink untouched']
            ext.debugfs(image, commands, p, 'create', write=True)
            old = ext.inventory(image, p, 'old')
            replacements = {}
            for index, target in enumerate(apps.TARGETS):
                f = p / ('new-' + str(index)); f.write_bytes((b'New APK payload' + bytes([index])) * 555)
                replacements[target] = f
            candidate = p / 'candidate.img'; shutil.copyfile(image, candidate)
            removals = apps.deletion_plan(old)
            self.assertEqual(removals, ['/priv-app/Settings/oat/arm64/Settings.vdex'])
            info = apps.mutate_ext4(candidate, old, replacements, removals, p, candidate.stat().st_size)
            subprocess.run([str(apps.TOOLS / 'e2fsck'), '-fn', str(candidate)], check=True,
                           stdout=subprocess.PIPE, stderr=subprocess.PIPE)
            new = ext.inventory(candidate, p, 'new')
            proof = apps.verify_inventory(old, new, replacements, removals)
            self.assertTrue(proof['verified']); self.assertTrue(proof['hardlink_topology_preserved'])
            self.assertFalse(info['logical_partition_resized'])
            self.assertEqual(proof['content_changes'], sorted(apps.TARGETS))
            # Real addition: only fixed paths and /app nlink+1 are permitted;
            # all old unaffected inode IDs, metadata and contents are checked.
            camera = p / 'camera.apk'; camera.write_bytes(b'host-camera' * 900)
            additions = {apps.CAMERA_APK: camera}
            with_camera = p / 'camera.img'; shutil.copyfile(image, with_camera)
            with patch.object(apps, 'run', wraps=apps.run) as calls:
                camera_info = apps.mutate_ext4(with_camera, old, replacements, removals, p,
                                              image.stat().st_size, additions)
                self.assertFalse(any('resize2fs' in str(arg) for c in calls.call_args_list for arg in c.args))
            subprocess.run([str(apps.TOOLS / 'e2fsck'), '-fn', str(with_camera)], check=True,
                           stdout=subprocess.PIPE, stderr=subprocess.PIPE)
            camera_inventory = ext.inventory(with_camera, p, 'camera')
            camera_proof = apps.verify_inventory(old, camera_inventory, replacements, removals, additions)
            self.assertEqual(camera_proof['added'], [apps.CAMERA_DIR, apps.CAMERA_APK])
            self.assertEqual(camera_inventory['/app']['nlink'], old['/app']['nlink'] + 1)
            self.assertEqual(camera_inventory['/app']['size'], old['/app']['size'])
            self.assertEqual(camera_info['before']['block_count'], camera_info['after']['block_count'])
            keep_launcher = dict(replacements)
            launcher_path = '/priv-app/Launcher3QuickStep/Launcher3QuickStep.apk'
            keep_launcher[launcher_path] = p / 'old'
            settings_only = p / 'settings-and-camera.img'; shutil.copyfile(image, settings_only)
            kept_info = apps.mutate_ext4(settings_only, old, keep_launcher, removals, p,
                                       image.stat().st_size, additions)
            subprocess.run([str(apps.TOOLS / 'e2fsck'), '-fn', str(settings_only)], check=True,
                           stdout=subprocess.PIPE, stderr=subprocess.PIPE)
            kept_inventory = ext.inventory(settings_only, p, 'settings-and-camera')
            self.assertEqual(kept_inventory[launcher_path], old[launcher_path])
            self.assertEqual(kept_info['unchanged_apks_not_reallocated'], [launcher_path])
            apps.verify_inventory(old, kept_inventory, keep_launcher, removals, additions)
            for path, field, value in (('/etc/untouched', 'nid', old['/etc/untouched']['nid'] + 1),
                                       ('/app', 'nlink', old['/app']['nlink']),
                                       ('/app', 'nlink', old['/app']['nlink'] + 2),
                                       ('/app', 'size', old['/app']['size'] + 4096),
                                       (apps.CAMERA_APK, 'mode', stat.S_IFREG | 0o600)):
                damaged = json.loads(json.dumps(camera_inventory)); damaged[path][field] = value
                with self.assertRaisesRegex(ValueError, 'Unexpected filesystem'):
                    apps.verify_inventory(old, damaged, replacements, removals, additions)
            damaged = json.loads(json.dumps(camera_inventory))
            damaged['/app/Unauthorized'] = dict(damaged[apps.CAMERA_DIR])
            with self.assertRaisesRegex(ValueError, 'Unexpected filesystem'):
                apps.verify_inventory(old, damaged, replacements, removals, additions)
            for bad in ({'/priv-app/XeinCamera/XeinCamera.apk': camera}, {'/app/Other/Other.apk': camera}):
                untouched = p / 'bad-allowlist.img'; shutil.copyfile(image, untouched)
                before_sha = apps.sha(untouched)
                with self.assertRaisesRegex(ValueError, 'allowlist'):
                    apps.mutate_ext4(untouched, old, replacements, removals, p, image.stat().st_size, bad)
                self.assertEqual(apps.sha(untouched), before_sha)
            untrusted = json.loads(json.dumps(old)); untrusted[apps.TEMPLATE_APK]['uid'] = 1000
            with self.assertRaisesRegex(ValueError, 'Untrusted new-app'):
                apps.camera_addition_plan(untrusted, additions)
            huge_camera = p / 'huge-camera.apk'; huge_camera.write_bytes(b'x' * (20 * 1024 * 1024))
            fail_camera = p / 'fail-camera.img'; shutil.copyfile(image, fail_camera)
            with patch.object(apps, 'run', wraps=apps.run) as calls:
                with self.assertRaisesRegex(ValueError, 'filesystem growth prohibited'):
                    apps.mutate_ext4(fail_camera, old, replacements, removals, p, 32 * 1024 * 1024,
                                     {apps.CAMERA_APK: huge_camera})
                self.assertFalse(any('resize2fs' in str(arg) for c in calls.call_args_list for arg in c.args))
            failed_inventory = ext.inventory(fail_camera, p, 'failed-camera')
            self.assertNotIn(apps.CAMERA_DIR, failed_inventory)
            self.assertEqual(failed_inventory['/etc/untouched'], old['/etc/untouched'])
            # Exercise bounded filesystem growth inside existing partition
            # space, including real resize2fs and full inode preservation.
            grown = p / 'grown.img'; shutil.copyfile(image, grown)
            bigger = p / 'bigger'; bigger.write_bytes(b'x' * (13 * 1024 * 1024))
            growing = dict(replacements); growing[next(iter(growing))] = bigger
            growth = apps.mutate_ext4(grown, old, growing, removals, p, 16 * 1024 * 1024)
            self.assertTrue(growth['filesystem_grown_within_existing_partition'])
            self.assertEqual(growth['before']['uuid'], growth['after']['uuid'])
            subprocess.run([str(apps.TOOLS / 'e2fsck'), '-fn', str(grown)], check=True,
                           stdout=subprocess.PIPE, stderr=subprocess.PIPE)
            apps.verify_inventory(old, ext.inventory(grown, p, 'grown'), growing, removals)
            # Deliberate invisible metadata regression is rejected.
            damaged = json.loads(json.dumps(new))
            damaged['/etc/untouched']['times']['ctime']['extra_raw'] += 4
            with self.assertRaisesRegex(ValueError, 'Unexpected filesystem'):
                apps.verify_inventory(old, damaged, replacements, removals)
            # Capacity check happens before either replacement write, while
            # the original input hash remains untouched.
            source_sha = apps.sha(image)
            huge = p / 'huge'; huge.write_bytes(b'x' * (candidate.stat().st_size + 4096))
            failure = p / 'fail.img'; shutil.copyfile(image, failure)
            bad = dict(replacements); bad[next(iter(bad))] = huge
            with self.assertRaisesRegex(ValueError, 'before writing any APK'):
                apps.mutate_ext4(failure, old, bad, removals, p, image.stat().st_size)
            self.assertEqual(apps.sha(image), source_sha)


if __name__ == '__main__':
    unittest.main()
