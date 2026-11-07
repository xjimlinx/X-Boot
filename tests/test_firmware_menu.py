"""Host-only installed-menu admission; not native Windows/device acceptance."""
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'scripts'))
from prepare_firmware_trial import validate_menu_profile

class FirmwareMenuTest(unittest.TestCase):
    def setUp(self):
        self.common=b'menucmd=setenv bootcmd run menucmd; xboot menu\0'
        self.pe=self.common+b'bootmenu_10=Windows / WinPE=xboot firmware; pause\0'
        self.native=self.common+b'bootmenu_10=Windows 11=xboot firmware; pause\0XBOOT_UFS_POWER_HANDOFF_V1\0'
        self.manifest={key:True for key in ('installed_windows_boot','ufs_native_blockio','ufs_runtime_handoff','ufs_power_handoff')}

    def test_explicit_matching_profile(self):
        validate_menu_profile(self.pe,{},True,False)
        validate_menu_profile(self.native,self.manifest,True,True)
        validate_menu_profile(b'console',self.manifest,False,False)

    def test_wrong_target_label_chain_or_autostart(self):
        for binary,manifest,menu,installed in [
            (self.native,self.manifest,False,True),(self.pe,self.manifest,True,True),
            (self.pe,self.manifest,True,False),(self.native,{},True,True),
            (self.native+b'menucmd=sleep 3; xboot firmware\0',self.manifest,True,True)]:
            with self.assertRaises(ValueError):validate_menu_profile(binary,manifest,menu,installed)
        for key in self.manifest:
            manifest=dict(self.manifest);manifest[key]=False
            with self.assertRaises(ValueError):validate_menu_profile(self.native,manifest,True,True)

    def test_build_rejects_incompatible_modes_before_creating_output(self):
        with tempfile.TemporaryDirectory(dir=ROOT/'artifacts') as folder:
            out=Path(folder)/'must-not-exist'
            for args in [('qemu',),('op8','--firmware-autostart'),('op8','--typec-console'),('op8','--ufs-warm-probe')]:
                run=subprocess.run([sys.executable,str(ROOT/'scripts/build.py'),*args,
                    '--installed-windows-menu','--jobs','32','--output',str(out)],capture_output=True,text=True)
                self.assertNotEqual(run.returncode,0)
                self.assertIn('ValueError',run.stderr)
                self.assertFalse(out.exists())

    def test_old_pe_menu_does_not_implicitly_enable_native_handoff(self):
        run=subprocess.run([sys.executable,str(ROOT/'scripts/build.py'),'op8',
            '--firmware-menu','--ufs-power-handoff'],capture_output=True,text=True)
        self.assertNotEqual(run.returncode,0)
        self.assertIn('Power handoff requires',run.stderr)

if __name__=='__main__':unittest.main()
