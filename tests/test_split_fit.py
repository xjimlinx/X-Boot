"""Independent exports keep OS payloads and properties, without store recursion."""
from pathlib import Path
import sys
import unittest

import libfdt

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
from test_repack_xboot import fit
from bind_stores import bind, properties
from repack_xboot import verify_fit
from split_fit import split


class SplitFitTest(unittest.TestCase):
    def test_exports_each_role_preserving_its_configuration_and_payloads(self):
        source = bind(fit(), {'linux': '11111111-2222-4333-8444-555555555555'})
        before = libfdt.Fdt(source)
        for role in ('android', 'linux'):
            result = split(source, role)
            after = libfdt.Fdt(result)
            self.assertEqual(verify_fit(result, roles=(role,))[role], verify_fit(source)[role])
            self.assertEqual(properties(before, before.path_offset('/configurations/' + role)),
                             properties(after, after.path_offset('/configurations/' + role)))
            self.assertEqual(after.getprop(after.path_offset('/configurations'), 'default').as_str(), role)
            self.assertLess(after.path_offset('/xboot-stores', quiet=(libfdt.NOTFOUND,)), 0)
            other = 'linux' if role == 'android' else 'android'
            self.assertLess(after.path_offset('/configurations/' + other, quiet=(libfdt.NOTFOUND,)), 0)

    def test_marker_changes_only_bootargs_and_bad_source_is_rejected(self):
        before = verify_fit(fit())['linux']
        result = verify_fit(split(fit(), 'linux', append_args='xboot.trial=export'), roles=('linux',))['linux']
        self.assertEqual(result['payloads'], before['payloads'])
        self.assertEqual(result['bootargs'], before['bootargs'] + ' xboot.trial=export')
        for source, role, args in ((b'bad', 'linux', ''), (fit(), 'other', ''),
                                   (fit(), 'linux', 'bad\nargument')):
            with self.assertRaises((ValueError, libfdt.FdtException)):
                split(source, role, append_args=args)


if __name__ == '__main__':
    unittest.main()
