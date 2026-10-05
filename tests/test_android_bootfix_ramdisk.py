"""Host-only exact-byte ramdisk splice regression tests."""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
from formats import align, newc_entries
from prepare_android_bootfix_ramdisk import append_property, TARGET, SOUND_PROPERTY


def entry(name, payload, mode=0o100644):
    fields = [17, mode, 123, 456, 1, 987654, len(payload), 8, 9, 10, 11,
              len(name.encode()) + 1, 0]
    raw = b'070701' + b''.join(f'{value:08X}'.encode() for value in fields)
    raw += name.encode() + b'\0'
    raw += b'N' * (align(len(raw)) - len(raw))
    raw += payload
    return raw + b'D' * (align(len(raw)) - len(raw))


def archive(prop, mode=0o100644):
    return (entry('before', b'abc') + entry(TARGET, prop, mode)
            + entry('after', b'xyz') + entry('TRAILER!!!', b'') + bytes(16))


class RamdiskTest(unittest.TestCase):
    def test_raw_entries_metadata_and_prefix_retained(self):
        prop = b'# existing settings\nro.hardware.audio.primary=default\n'
        raw = archive(prop)
        updated, checks = append_property(raw)
        items = list(newc_entries(updated))
        self.assertEqual(items[1][2], prop + SOUND_PROPERTY)
        self.assertEqual(checks['untouched_raw_entry_chunks'], 3)
        self.assertEqual(updated[:len(entry('before', b'abc'))], entry('before', b'abc'))
        self.assertTrue(updated.endswith(entry('after', b'xyz')
                                         + entry('TRAILER!!!', b'') + bytes(16)))
        self.assertEqual(append_property(raw)[0], updated)

    def test_missing_newline_is_added(self):
        updated, _ = append_property(archive(b'ro.hardware.audio.primary=default'))
        self.assertEqual(list(newc_entries(updated))[1][2],
                         b'ro.hardware.audio.primary=default\n' + SOUND_PROPERTY)

    def test_existing_sound_trigger_is_rejected(self):
        with self.assertRaises(ValueError):
            append_property(archive(b'ro.hardware.audio.primary=default\n' + SOUND_PROPERTY))

    def test_wrong_primary_and_nonregular_target_rejected(self):
        with self.assertRaises(ValueError):
            append_property(archive(b'ro.hardware.audio.primary=qcom\n'))
        with self.assertRaises(ValueError):
            append_property(archive(b'ro.hardware.audio.primary=default\n', 0o120777))


if __name__ == '__main__':
    unittest.main()
