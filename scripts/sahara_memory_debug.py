# SPDX-License-Identifier: GPL-2.0-or-later
"""Bounded Sahara64 RAM-debug reader; no image upload, Firehose, reset or storage.

Protocol reference: https://github.com/bkerler/edl/blob/master/edlclient/Library/sahara.py
This small implementation is independent and uses Linux usbfs + Python stdlib.
"""
import ctypes,hashlib,os,struct
from pathlib import Path
MAX_READ=1024*1024
MAX_TABLE=65536
DEFAULT_FILES=('OCIMEM.BIN','PMIC_PON.BIN','RST_STAT.BIN','FSM_STS.BIN','FSM_CTRL.BIN','PMON_HIS.BIN','CD_STRCT.BIN')

def parse_table(data):
    if not data or len(data)>MAX_TABLE or len(data)%64:
        raise ValueError('Invalid MEM_DEBUG64 table length')
    result=[];names=set()
    for offset in range(0,len(data),64):
        typ,addr,size,name,file=struct.unpack_from('<QQQ20s20s',data,offset)
        name=name.split(b'\0')[0].decode('ascii','replace')
        raw=file.split(b'\0')[0]
        file=raw.decode('ascii','strict')
        if (not file or file in ('.','..') or any(c in file for c in ('/','\\',':')) or
            any(ord(c)<32 or ord(c)>126 for c in file) or file in names or
            not size or addr>2**64-size):
            raise ValueError('Invalid/duplicate region name or address extent')
        names.add(file)
        result.append(dict(type=typ,address=addr,length=size,name=name,file=file))
    return result

def usb_targets(sys_root=Path('/sys/bus/usb/devices'),dev_root=Path('/dev/bus/usb'),serial=None):
    result=[]
    for node in sys_root.glob('*'):
        try:
            if ((node/'idVendor').read_text().strip(),(node/'idProduct').read_text().strip())!=('05c6','900e'):continue
            bus=int((node/'busnum').read_text());dev=int((node/'devnum').read_text())
            raw_serial=(node/'serial').read_bytes() if (node/'serial').exists() else b''
            if serial is not None and raw_serial.strip()!=serial.encode('ascii'):continue
            identity={'port':node.name,'bus':bus,'device':dev,'vid':'05c6','pid':'900e',
                      'serial_sha256':hashlib.sha256(raw_serial).hexdigest(),'sys_ctime_ns':node.stat().st_ctime_ns}
            result.append((identity,dev_root/f'{bus:03}'/f'{dev:03}'))
        except FileNotFoundError:continue
    return result

class Bulk(ctypes.Structure):
    _fields_=[('endpoint',ctypes.c_uint),('length',ctypes.c_uint),('timeout',ctypes.c_uint),('data',ctypes.c_void_p)]

class Usbfs:
    """Claims only the already enumerated crashdump interface; never USB reset."""
    def __init__(self,device,before_claim=None):
        if ctypes.sizeof(Bulk)!=24:raise RuntimeError('This adapter requires Linux 64-bit usbfs ABI')
        self.libc=ctypes.CDLL(None,use_errno=True)
        self.fd=os.open(device,os.O_RDWR|os.O_CLOEXEC);self.claimed=False
        try:
            if before_claim is not None and not before_claim():
                raise RuntimeError('USB identity changed before interface claim')
            self._ioctl(0x8004550f,ctypes.c_uint(0));self.claimed=True
        except BaseException:os.close(self.fd);raise
    def _ioctl(self,request,arg):
        n=self.libc.ioctl(self.fd,ctypes.c_ulong(request),ctypes.byref(arg))
        if n<0:raise OSError(ctypes.get_errno(),os.strerror(ctypes.get_errno()))
        return n
    def _bulk(self,endpoint,data):
        buffer=ctypes.create_string_buffer(data) if isinstance(data,int) else ctypes.create_string_buffer(data,len(data))
        n=self._ioctl(0xc0185502,Bulk(endpoint,len(buffer),3000,ctypes.cast(buffer,ctypes.c_void_p)))
        return buffer.raw[:n] if endpoint&128 else n
    def read(self,size):return self._bulk(0x81,size)
    def write(self,data):
        if self._bulk(1,data)!=len(data):raise IOError('Short Sahara read-command transfer')
    def close(self):
        try:
            if self.claimed:self._ioctl(0x80045510,ctypes.c_uint(0))
        finally:os.close(self.fd)

class Sahara64:
    def __init__(self,transport):self.transport=transport
    def memory(self,address,size):
        if not 0<size<=MAX_READ or not 0<=address<=2**64-size:
            raise ValueError('Invalid bounded memory-debug read')
        self.transport.write(struct.pack('<IIQQ',0x11,24,address,size))
        data=bytearray()
        while len(data)<size:
            chunk=self.transport.read(min(size-len(data),MAX_READ)+512)
            if not chunk or len(data)+len(chunk)>size:raise IOError('Memory response length mismatch')
            data.extend(chunk)
        return bytes(data)
    def start(self):
        packet=self.transport.read(4096)
        def header(p):
            if len(p)<8:raise ValueError('Short Sahara header')
            cmd,size=struct.unpack_from('<II',p)
            if size!=len(p):raise ValueError('Sahara packet size mismatch')
            return cmd
        cmd=header(packet)
        if cmd==1:
            if len(packet)!=48:raise ValueError('Unexpected HELLO size')
            _,_,version,minimum,_,mode=struct.unpack_from('<6I',packet)
            if mode!=2 or version<2 or minimum>2:raise ValueError('Refuse upload/non-memory-debug mode')
            self.transport.write(struct.pack('<12I',2,48,2,1,0,2,0,0,0,0,0,0))
            packet=self.transport.read(4096);cmd=header(packet)
        if cmd!=16 or len(packet)!=24:raise ValueError('Expected MEM_DEBUG64; no mode switch/reset will be sent')
        address,size=struct.unpack_from('<QQ',packet,8)
        if not 0<size<=MAX_TABLE or size%64:raise ValueError('Invalid debug table extent')
        table=self.memory(address,size);parse_table(table)
        return table
    def region(self,record,offset=0,size=None):
        size=record['length']-offset if size is None else size
        if offset<0 or size<=0 or offset>record['length']-size:
            raise ValueError('Read outside advertised debug region')
        return self.memory(record['address']+offset,size)
