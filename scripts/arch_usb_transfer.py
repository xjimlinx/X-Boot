#!/usr/bin/env python3
"""Transfer a host artifact to the active Arch root shell over its USB tty."""
import argparse,base64,hashlib,os,pathlib,select,time
from usb_terminal import open_port,send
p=argparse.ArgumentParser();p.add_argument('input',type=pathlib.Path);p.add_argument('--remote',default='/tmp/xboot-transfer.tar.zst');p.add_argument('--port',default='/dev/ttyACM0');a=p.parse_args()
if not a.remote.startswith('/tmp/xboot-') or any(c not in '/._-abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789' for c in a.remote):raise SystemExit('Restricted temporary destination required')
b=a.input.read_bytes();data=base64.encodebytes(b);sha=hashlib.sha256(b).hexdigest();fd=open_port(a.port)
def rd(sec):
 end=time.monotonic()+sec;buf=bytearray()
 while time.monotonic()<end:
  if select.select([fd],[],[],.2)[0]:
   x=os.read(fd,65536)
   if not x:break
   buf.extend(x)
 return bytes(buf)
rd(.3)
command=f"stty -echo; printf '\\nXBOOT_RX_READY\\n'; head -c {len(data)} > {a.remote}.b64; stty echo; base64 -d {a.remote}.b64 > {a.remote}; sha256sum {a.remote}; printf '\\nXBOOT_RX_DONE\\n'\r"
send(fd,command.encode());ready=rd(1)
if b'\r\nXBOOT_RX_READY\r\n' not in ready and b'\nXBOOT_RX_READY\n' not in ready:raise SystemExit('No receiving shell ready: '+repr(ready))
for offset in range(0,len(data),2048):send(fd,data[offset:offset+2048])
answer=rd(8);os.close(fd)
if sha.encode() not in answer or b'XBOOT_RX_DONE' not in answer:raise SystemExit('Transfer failed: '+repr(answer))
print(f'Verified USB transfer: {len(b)} bytes, SHA-256 {sha}')
