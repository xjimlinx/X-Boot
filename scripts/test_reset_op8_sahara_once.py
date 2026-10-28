#!/usr/bin/env python3
"""Host checks for reset artifact gating and single ADB reboot behavior."""
import hashlib
import json
from pathlib import Path
import subprocess
import tempfile
from unittest.mock import patch

import reset_op8_sahara_once as reset

with tempfile.TemporaryDirectory(prefix='op8-sahara-reset-') as tmp:
    resume = Path(tmp)/'crashdump-export'
    resume.mkdir()
    files = []
    for name in reset.DEFAULT_FILES:
        data = name.encode()
        (resume/name).write_bytes(data)
        files.append({'file': name, 'bytes': len(data), 'sha256': hashlib.sha256(data).hexdigest()})
    (resume/'result.private.json').write_text(json.dumps({'complete':True, 'missing':[], 'files':files}))
    reset.verify_bundle(resume, set())
    (resume/reset.DEFAULT_FILES[0]).write_bytes(b'wrong')
    try:
        reset.verify_bundle(resume, set())
    except ValueError:
        pass
    else:
        raise AssertionError('Changed crash artifact accepted')

calls=[]
def fake_run(cmd, **kwargs):
    calls.append(cmd)
    if cmd[:2] == ['fastboot','devices']:
        value = '' if sum(x[:2]==['fastboot','devices'] for x in calls)==1 else 'abc\tfastboot\n'
        return subprocess.CompletedProcess(cmd,0,value,'')
    if cmd[:2] == ['adb','devices']:
        return subprocess.CompletedProcess(cmd,0,'List of devices attached\nabc\tdevice\n','')
    if 'getprop' in cmd:
        return subprocess.CompletedProcess(cmd,0,'instantnoodle\n','')
    if 'reboot' in cmd:
        raise subprocess.TimeoutExpired(cmd,20)
    if 'getvar' in cmd:
        return subprocess.CompletedProcess(cmd,0,'','product: kona\n')
    raise AssertionError(cmd)
with patch.object(reset.subprocess,'run',side_effect=fake_run), patch.object(reset.time,'sleep'):
    assert reset.return_fastboot('abc') == 'fastboot confirmed'
assert sum('reboot' in command for command in calls)==1
print('PASS artifact integrity and exactly one ADB reboot despite timeout')
