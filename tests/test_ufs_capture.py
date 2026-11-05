"""Reject stale, corrupt or inconsistent ownership reports before claiming pass."""
import importlib.util
from pathlib import Path
import struct
import unittest
import zlib

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location('ufs_report', ROOT/'scripts/capture_ufs_handoff.py')
import sys
sys.path.insert(0, str(ROOT/'scripts'))
report = importlib.util.module_from_spec(spec); spec.loader.exec_module(report)


def fixture(status=0, stages=15):
    c = [1, 7, 0x1d84000, 0x3000, 0x1d87000, 0x1c00, 0x40020000,
         0x300, 0x1587031f, 0x15000000, 0x4c017e57, 0x6000004a,
         0xe0, 3, 0x800000e0, 3, 0x1f000, 0xe0, 3,
         0x4e0, 2, 0x800004e0, 2, 0x1f000, 0xe0, 2, 0, 0, 0, 0, 0, 0]
    data = bytearray(struct.pack('<IIIIQII', 1, 304, 0x31534655, 0, status, stages, 0) +
                     bytes(range(16)) + struct.pack('<64I', *(c+c)))
    return seal(data)


def seal(data):
    struct.pack_into('<I', data, 12, 0)
    digest = 2166136261
    for byte in data:
        digest = ((digest ^ byte)*16777619) & 0xffffffff
    struct.pack_into('<I', data, 12, digest)
    return data

def owned_fixture(read=False):
    data=fixture(); data.extend(bytes(208))
    struct.pack_into('<II',data,4,512,0x32534655);struct.pack_into('<I',data,24,511)
    d=[1,5,0,0,1,0x10f,0,0]+[0]*5+[0,0x20,0,0]+[0]*7+[0x98000000,0,8192,1]+[0]*24
    struct.pack_into('<52I',data,304,*d)
    if read:
        data.extend(bytes(512));struct.pack_into('<II',data,4,1024,0x33534655);struct.pack_into('<I',data,24,8191)
        struct.pack_into('<I',data,304+26*4,12288)
        h=bytearray(4096);h[:8]=b'EFI PART';struct.pack_into('<II',h,8,0x10000,92)
        struct.pack_into('<QQ',h,24,1,9999);crc=zlib.crc32(h[:92]);struct.pack_into('<I',h,16,crc)
        r=[2,1,0,0,4096,1,10,4096,9999,0,zlib.crc32(h),1,crc,crc,0x28,0,0x02000021,0,0,0]+[0]*108
        r[72:86]=[1,2,1,0,0,0x81000036,0x100,0,0x105,0,0,0,0,1]
        struct.pack_into('<128I',data,512,*r);data[640:768]=h[:128];struct.pack_into('>II',data,768,9999,4096)
    return seal(data)


class UfsReportTest(unittest.TestCase):
    def test_kernel_owner_is_explicit_and_p0_dma_is_refused(self):
        data=owned_fixture(read=True);struct.pack_into('<I',data,8,0x314b4655);seal(data)
        self.assertEqual(report.decode(data,bytes(range(16)),nop=True,read=True,kernel=True)['owner'],'windows-kernel')
        with self.assertRaises(ValueError):report.decode(data,bytes(range(16)),nop=True,read=True)
        with self.assertRaises(ValueError):report.decode(owned_fixture(read=True),bytes(range(16)),nop=True,read=True,kernel=True)
        for dma in (0xa1dfe000,0xa1dff000,0xa1e00000):
            bad=bytearray(data);struct.pack_into('<I',bad,304+24*4,dma)
            with self.assertRaises(ValueError):report.decode(seal(bad),bytes(range(16)),nop=True,read=True,kernel=True)
        bad=bytearray(data);struct.pack_into('<Q',bad,16,0xc0000185);struct.pack_into('<I',bad,24,63)
        self.assertFalse(report.decode(seal(bad),bytes(range(16)),nop=True,read=True,kernel=True)['read_verified'])

    def test_nop_requires_new_kind_all_stages_actual_response_and_stopped_release(self):
        data=owned_fixture()
        self.assertTrue(report.decode(data,bytes(range(16)),nop=True)['nop_verified'])
        with self.assertRaises(ValueError):report.decode(data,bytes(range(16)))
        for index in (0,1,2,3,4,5,6,7,8,13,14,15,16,17,18,19,20,21,22,23,24,25,26,27,28,51):
            bad=bytearray(data);bad[304+4*index]^=1
            with self.assertRaises(ValueError):report.decode(seal(bad),bytes(range(16)),nop=True)
        for stages in (15,31,63,127,255):
            bad=bytearray(data);struct.pack_into('<I',bad,24,stages)
            with self.assertRaises(ValueError):report.decode(seal(bad),bytes(range(16)),nop=True)
        bad=bytearray(data);struct.pack_into('<Q',bad,16,0x8000000000000007)
        self.assertFalse(report.decode(seal(bad),bytes(range(16)),nop=True)['nop_verified'])

    def test_read_requires_geometry_exact_scsi_response_gpt_crc_and_bound_extent(self):
        data=owned_fixture(read=True)
        r=report.decode(data,bytes(range(16)),nop=True,read=True)
        self.assertTrue(r['read_verified']);self.assertEqual((r['last_lba'],r['block_size']),(9999,4096))
        # GOOD status may still carry a bounded sense segment. The portable
        # parser admits this; its contents are diagnostic, not another status.
        with_sense=bytearray(data);struct.pack_into('<I',with_sense,512+3*4,18)
        struct.pack_into('<I',with_sense,512+18*4,0x14000000)
        with_sense[592:610]=bytes(range(18))
        self.assertTrue(report.decode(seal(with_sense),bytes(range(16)),nop=True,read=True)['read_verified'])
        for index in (610,639):
            bad=bytearray(with_sense);bad[index]=1
            with self.assertRaises(ValueError):report.decode(seal(bad),bytes(range(16)),nop=True,read=True)
        for kwargs in ({},{'nop':True},{'read':True}):
            with self.assertRaises(ValueError):report.decode(data,bytes(range(16)),**kwargs)
        for index in [0,1,2,3,4,5,6,7,8,9,11,12,13,14,15,16,17,18,19,20,28,32,34,35,36,37,38,40,64,65,72,74,75,76,77,78,79,80,81,82,83,84,85,86,127]:
            bad=bytearray(data);bad[512+4*index]^=1
            with self.assertRaises(ValueError):report.decode(seal(bad),bytes(range(16)),nop=True,read=True)
        for count in (0,1,302):
            bad=bytearray(data);struct.pack_into('<I',bad,512+73*4,count)
            with self.assertRaises(ValueError):report.decode(seal(bad),bytes(range(16)),nop=True,read=True)
        for stages in (511,1023,2047,4095):
            bad=bytearray(data);struct.pack_into('<I',bad,24,stages)
            with self.assertRaises(ValueError):report.decode(seal(bad),bytes(range(16)),nop=True,read=True)

    def test_valid_pass_and_explicit_failed_stage(self):
        self.assertTrue(report.decode(fixture(), bytes(range(16)))['ownership_verified'])
        self.assertFalse(report.decode(fixture(0x8000000000000006, 3), bytes(range(16)))['ownership_verified'])

    def test_wrong_nonce_corruption_and_inconsistent_success(self):
        good = fixture()
        for data, nonce in ((good, bytes(range(1, 17))), (good[:-1], bytes(range(16)))):
            with self.assertRaises(ValueError): report.decode(data, nonce)
        for i in (0, 12, 31, 32, 48, 303):
            bad = bytearray(good); bad[i] ^= 1
            with self.assertRaises(ValueError): report.decode(bad, bytes(range(16)))
        with self.assertRaises(ValueError): report.decode(fixture(0, 7), bytes(range(16)))
        bad = bytearray(good); bad[176+26*4] = 1
        with self.assertRaises(ValueError): report.decode(seal(bad), bytes(range(16)))
        # Equal records still cannot manufacture a running-HCE/aliased claim.
        bad = bytearray(good); bad[48+26*4] = bad[176+26*4] = 1
        with self.assertRaises(ValueError): report.decode(seal(bad), bytes(range(16)))


if __name__ == '__main__': unittest.main()
