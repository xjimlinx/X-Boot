from pathlib import Path
import os
import sys
import unittest
from unittest.mock import patch

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'scripts'))
from op8_device import serial

class Tests(unittest.TestCase):
    def test_target_is_explicit_and_no_device_is_enumerated(self):
        with patch.dict(os.environ,{'OP8_SERIAL':'target-test'},clear=True):
            self.assertEqual(serial(),'target-test')
        for value in (None,'','two phones','target\n','非ASCII'):
            with patch.dict(os.environ,{} if value is None else {'OP8_SERIAL':value},clear=True):
                with self.assertRaises(SystemExit):serial()

if __name__=='__main__':unittest.main()
