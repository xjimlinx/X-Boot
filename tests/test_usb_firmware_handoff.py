from pathlib import Path
import subprocess,sys,tempfile,unittest
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'scripts'))
from usb_console import patch_dwc3_qscratch,patch_dwc3_firmware_core
class Handoff(unittest.TestCase):
 def test_actual_stop_helper(self):
  with tempfile.TemporaryDirectory() as tmp:
   binary=Path(tmp)/'test'
   subprocess.run(['cc','-std=gnu11','-Wall','-Wextra','-Werror','-fsanitize=address,undefined','-no-pie',str(ROOT/'tests/usb_dwc3_halt.c'),'-o',str(binary)],check=True)
   subprocess.run([str(binary)],check=True,timeout=5)
 def test_actual_code_lifecycle(self):
  def src(name): return subprocess.check_output(['git','-C',str(ROOT/'external/u-boot'),'show','HEAD:drivers/usb/dwc3/'+name],text=True)
  generic=patch_dwc3_qscratch(src('dwc3-generic.c'))
  a=generic.index('bool xboot_usb_fw_handoff_active(void);')
  b=generic.index('int xboot_usb_qscratch_state(bool restore);',a)
  core=patch_dwc3_firmware_core(src('core.c'))
  c=core.index('static void dwc3_core_exit_mode(')
  d=core.index('#define DWC3_ALIGN_MASK',c)
  harness=(ROOT/'tests/usb_firmware_handoff.c').read_text().replace('/* ACTUAL_HANDOFF */',generic[a:b]).replace('/* ACTUAL_CORE_EXIT */',core[c:d])
  with tempfile.TemporaryDirectory() as tmp:
   path=Path(tmp)/'test.c';path.write_text(harness);binary=Path(tmp)/'test'
   subprocess.run(['cc','-std=gnu11','-Wall','-Wextra','-Werror','-fsanitize=address,undefined','-no-pie',str(path),'-o',str(binary)],check=True)
   subprocess.run([str(binary)],check=True,timeout=5)
if __name__=='__main__': unittest.main()
