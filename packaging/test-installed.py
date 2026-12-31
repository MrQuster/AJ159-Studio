#!/usr/bin/env python3
"""Safe smoke for the actual installed CLI entrypoints, without USB, network or a display."""
from pathlib import Path
import argparse, subprocess, json,os,tempfile
ap=argparse.ArgumentParser(description=__doc__);ap.add_argument('--bindir',type=Path,default=Path('/usr/bin'));binpath=ap.parse_args().bindir
def run(argv,expect=0):
    ret=subprocess.run(list(map(str,argv)),capture_output=True,text=True,timeout=8)
    if ret.returncode!=expect:raise AssertionError((argv,ret.returncode,ret.stdout,ret.stderr))
    return ret
def cmd(n,*args,rc=0):return run([binpath/n,*args],expect=rc)
def js(n,*args,rc=0):return json.loads(cmd(n,*args,rc=rc).stdout)
j=js('aj159ctl','--simulate','status');assert j['ok'] and j['mode']=='simulated'
for key,val,reply in [('dpi','2450','dpi'),('rate','8000','rate_hz'),('lod','2','lod'),('angle','1','angle'),('debounce','8','debounce'),('ripple','1','ripple')]:
    assert js('aj159ctl','--simulate','set',key,val)['operation']=='preview'
    jr=js('aj159ctl','--simulate','set',key,val,'--apply');assert jr['operation']=='applied' and jr[reply]==int(val)
for args in [('--simulate','set','rate','7999','--apply'),('--simulate','flash','file.bin'),('--simulate','--device','/dev/hidraw0','status')]:
    assert js('aj159ctl',*args,rc=1)['ok'] is False
assert js('aj159ctl','--simulate','dock-status')['picture_upload'] is True
from PIL import Image
os.environ['PATH']=str(binpath)+':'+os.environ['PATH']
with tempfile.TemporaryDirectory() as t:
    f=Path(t)/'sample.gif';fr=[Image.new('RGB',(128,128),color) for color in ('red','green')]
    fr[0].save(f,save_all=True,append_images=fr[1:],duration=50)
    j=js('aj159-dock','upload',f,'--model','1759','--simulate')
    assert j['operation']=='simulated' and j['frames']==2 and j['data_packets']==1172
j=js('aj159ctl','--simulate','set','clock','2026-12-31T13:15:30','--apply'); assert j['operation']=='sent_unverified'
cmd('aj159-studio','--self-test'); assert '--simulate' in cmd('aj159-studio','--help').stdout
js('aj159-dock','capabilities')
for target in ('dock','mouse'):
    v=js('aj159-update','status','--target',target,'--json');assert v['can_flash'] is False and v['device_io'] is False
    cmd('aj159-update','flash','--target',target,rc=2)
print("Installed program smoke OK (no USB device used)")
