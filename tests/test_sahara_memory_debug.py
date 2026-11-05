from pathlib import Path
import struct,sys,unittest,tempfile
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT/'scripts'))
from sahara_memory_debug import Sahara64,parse_table,MAX_READ,usb_targets,Usbfs

def entry(name=b'OCIMEM.BIN',address=0x14680000,size=256):
 return struct.pack('<QQQ20s20s',1,address,size,b'diagnostic',name)
class Transport:
 def __init__(self,*reads):self.reads=list(reads);self.commands=[]
 def read(self,size):
  p=self.reads.pop(0);assert len(p)<=size;return p
 def write(self,data):self.commands.append(data)
class Tests(unittest.TestCase):
 def test_explicit_serial_filters_other_phone_and_missing_identity(self):
  with tempfile.TemporaryDirectory() as tmp:
   root=Path(tmp)
   for port,serial in [('3-1','target-test'),('3-2','other-test'),('3-3',None)]:
    node=root/port;node.mkdir()
    for name,value in [('idVendor','05c6'),('idProduct','900e'),('busnum','3'),('devnum',port[-1])]:
     (node/name).write_text(value+'\n')
    if serial is not None:(node/'serial').write_text(serial+'\n')
   self.assertEqual(len(usb_targets(root,root)),3)
   selected=usb_targets(root,root,serial='target-test')
   self.assertEqual(len(selected),1);self.assertEqual(selected[0][0]['port'],'3-1')
   self.assertEqual(usb_targets(root,root,serial='missing-test'),[])
 def test_identity_change_refuses_before_any_interface_ioctl(self):
  with tempfile.NamedTemporaryFile() as tmp:
   # A regular file would fail an ioctl; identity rejection must happen first.
   with self.assertRaisesRegex(RuntimeError,'identity changed'):
    Usbfs(tmp.name,before_claim=lambda:False)
 def test_fresh_memory_debug64(self):
  table=entry();hello=struct.pack('<12I',1,48,2,1,1024,2,0,0,0,0,0,0)
  t=Transport(hello,struct.pack('<IIQQ',16,24,0x123400,64),table)
  self.assertEqual(Sahara64(t).start(),table)
  self.assertEqual([struct.unpack_from('<I',x)[0] for x in t.commands],[2,0x11])
  self.assertEqual(t.commands[1],struct.pack('<IIQQ',0x11,24,0x123400,64))
 def test_direct_memory_debug_packet(self):
  t=Transport(struct.pack('<IIQQ',16,24,0x123400,64),entry())
  Sahara64(t).start();self.assertEqual(len(t.commands),1)
 def test_upload_modes_refuse_without_command(self):
  for mode in (0,1,3):
   t=Transport(struct.pack('<12I',1,48,2,1,1024,mode,0,0,0,0,0,0))
   with self.assertRaises(ValueError):Sahara64(t).start()
   self.assertEqual(t.commands,[])
 def test_bad_packets_refuse_without_command(self):
  for p in (b'',struct.pack('<II',1,48),struct.pack('<II',3,8),struct.pack('<IIQQ',16,24,1,65537)):
   t=Transport(p)
   with self.assertRaises(ValueError):Sahara64(t).start()
   self.assertEqual(t.commands,[])
 def test_oversized_table_never_read(self):
  t=Transport(struct.pack('<IIQQ',16,24,0,MAX_READ))
  with self.assertRaises(ValueError):Sahara64(t).start()
  self.assertEqual(t.commands,[])
 def test_table_rejects_path_and_extent_and_duplicates(self):
  for data in (b'',entry()[:-1],entry()+entry(),entry(b'../bad'),entry(b'..'),entry(b'a\\b'),entry(b'/bad'),entry(b'a:b'),entry(size=0),entry(address=2**64-2,size=4)):
   with self.assertRaises((ValueError,UnicodeError)):parse_table(data)
 def test_memory_partial_packets_and_size_bounds(self):
  t=Transport(b'ab',b'cde');self.assertEqual(Sahara64(t).memory(1,5),b'abcde')
  self.assertEqual(len(t.commands),1)
  for addr,size in ((-1,1),(0,0),(2**64-1,2),(0,MAX_READ+1)):
   t=Transport()
   with self.assertRaises(ValueError):Sahara64(t).memory(addr,size)
   self.assertEqual(t.commands,[])
 def test_bad_read_is_not_retried(self):
  for p in (b'',b'overlong'):
   t=Transport(p)
   with self.assertRaises(IOError):Sahara64(t).memory(0,4)
   self.assertEqual(len(t.commands),1)
 def test_region_read_never_exceeds_declared_range(self):
  region=parse_table(entry(address=0x1000,size=32))[0]
  t=Transport(b'abcd');self.assertEqual(Sahara64(t).region(region,8,4),b'abcd')
  self.assertEqual(t.commands[0],struct.pack('<IIQQ',0x11,24,0x1008,4))
  for off,size in ((-1,1),(32,1),(31,2),(0,33)):
   t=Transport()
   with self.assertRaises(ValueError):Sahara64(t).region(region,off,size)
   self.assertEqual(t.commands,[])
if __name__=='__main__':unittest.main()
