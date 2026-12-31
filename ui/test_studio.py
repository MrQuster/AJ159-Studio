import json, os, tempfile, unittest
from pathlib import Path
from unittest.mock import patch
import studio_model as m
class StudioTests(unittest.TestCase):
 def test_defaults_are_not_aliased(self):
  a=m.checked(m.DEFAULT);a['mapping']['back']='macro';a['macro'].append(['A',50])
  self.assertEqual(m.DEFAULT['mapping']['back'],'default');self.assertEqual(m.DEFAULT['macro'],[])
 def test_boundaries(self):
  for k,v in [('dpi',49),('dpi',42500),('dpi',True),('rate',999),('rate',True),('color','#ABC'),('macro',[['F15',5]]),('macro',[['A',5001]]),('mapping',{})]:
   with self.subTest(k=k,v=v),self.assertRaises(ValueError):m.checked(dict(m.DEFAULT,**{k:v}))
 def test_discovery(self):
  ok=dict(path='/dev/hidraw2',transport='receiver',pid='5007',revision='0300')
  self.assertEqual(m.eligible_devices(dict(ok=True,devices=[{},ok,ok,dict(ok,path='/dev/sda'),dict(ok,path='/dev/hidraw3',revision='0100')])),[ok])
  self.assertEqual(m.eligible_devices(dict(ok=False,devices=[ok])),[])
 def test_storage(self):
  with tempfile.TemporaryDirectory() as tmp:
   path=Path(tmp)/'data/profiles.json'
   profile=m.checked(dict(m.DEFAULT,macro=[['SPACE',85]]));m.save_profile('Игра',profile,path)
   self.assertEqual(m.load_profiles(path),{'Игра':profile});self.assertEqual(path.stat().st_mode&0o777,0o600)
   with self.assertRaises(ValueError):m.save_profile('../x',profile,path)
   path.write_text('bad')
   with self.assertRaises(ValueError):m.save_profile('x',profile,path)
   self.assertEqual(path.read_text(),'bad')
 def test_no_mock_live(self):
  d=dict(ok=True,mode='simulated',transport='receiver',model_id=2349)
  with self.assertRaises(ValueError):m.decode_status(d)
  self.assertEqual(m.decode_status(d,simulated=True),d)
 def test_only_one_setting_readback(self):
  status=dict(ok=True,mode='hardware',transport='receiver',model_id=2349,dock_model_id=1759,profile=1,active_slot=2,dpi=1600,dpi_y=1600)
  path='/dev/hidraw2'
  with patch.object(m,'cli',side_effect=[status,{'ok':True,'mode':'hardware','operation':'applied'},dict(status,dpi=800,dpi_y=800)]) as c:self.assertTrue(m.write_setting(path,'dpi',800,status)[1])
  self.assertEqual([a.args[0] for a in c.call_args_list],[['--device',path,'status'],['--device',path,'set','dpi','800','--apply'],['--device',path,'status']])
  with patch.object(m,'cli',side_effect=[dict(status,model_id=1755)]) as c:
   with self.assertRaises(ValueError):m.write_setting(path,'dpi',800,status)
   self.assertEqual(c.call_count,1)
  with patch.object(m,'cli') as c:
   for key in ['firmware','clock','flash']:
    with self.assertRaises(ValueError):m.write_setting(path,key,1,status)
   c.assert_not_called()
 def test_post_read_is_for_original_profile_slot_receiver_and_both_axes(self):
  path='/dev/hidraw2';state=dict(ok=True,mode='hardware',transport='receiver',model_id=2349,dock_model_id=1759,profile=1,active_slot=2,dpi=1600,dpi_y=1600)
  applied=dict(ok=True,mode='hardware',operation='applied')
  target=dict(state,dpi=800,dpi_y=800)
  cases=[(applied,dict(target,**changes)) for changes in ({'model_id':1755},{'dock_model_id':2350},{'active_slot':3},{'profile':2},{'dpi_y':1600},{'dpi_y':None})]
  cases.extend([(dict(applied,operation='preview'),target),(dict(applied,mode='simulated'),target)])
  for answer,after in cases:
   with self.subTest(answer=answer,after=after),patch.object(m,'cli',side_effect=[state,answer,after]) as c:
    self.assertFalse(m.write_setting(path,'dpi',800,state)[1]);self.assertEqual(c.call_count,3)
  with patch.object(m,'cli',side_effect=[dict(state,dock_model_id=2350)]) as c:
   with self.assertRaises(ValueError):m.write_setting(path,'dpi',800,state)
   self.assertEqual(c.call_count,1)
 def test_advanced_whitelist_readback(self):
  path='/dev/hidraw2';state=dict(ok=True,mode='hardware',transport='receiver',model_id=2349,dock_model_id=1759,profile=1,active_slot=2,lod=0,angle=1,debounce=4,ripple=0)
  for key,value in [('lod',2),('angle',0),('debounce',10),('ripple',1)]:
   with patch.object(m,'cli',side_effect=[state,{'ok':True,'mode':'hardware','operation':'applied'},dict(state,**{key:value})]) as c:
    self.assertTrue(m.write_setting(path,key,value,state)[1])
    self.assertEqual(c.call_args_list[1].args[0],['--device',path,'set',key,str(value),'--apply'])
  with patch.object(m,'cli') as c:
   for key,val in [('lod',3),('angle',True),('debounce',1),('ripple',2)]:
    with self.assertRaises(ValueError):m.write_setting(path,key,val,state)
   with self.assertRaises(ValueError):m.write_setting(path,'lod',1,dict(state,lod=None))
   c.assert_not_called()
  with patch.object(m,'cli',return_value=dict(state,lod=None)) as c:
   with self.assertRaises(ValueError):m.write_setting(path,'lod',1,state)
   self.assertEqual(c.call_count,1)
 def test_clock_explicit_no_readback(self):
  from datetime import datetime
  s=dict(ok=True,mode='hardware',model_id=2349,transport='receiver',dock_model_id=1759,clock_write=True)
  with patch.object(m,'cli',side_effect=[s,dict(ok=True,mode='hardware',operation='sent_unverified')]) as c:
   self.assertEqual(m.sync_clock('/dev/hidraw1',s,datetime(2026,12,31,10,11,12)),'2026-12-31T10:11:12')
   self.assertEqual(c.call_args.args[0],['--device','/dev/hidraw1','set','clock','2026-12-31T10:11:12','--apply'])
  with patch.object(m,'cli') as c:
   with self.assertRaises(ValueError):m.sync_clock('/tmp/name',s)
   with self.assertRaises(ValueError):m.sync_clock('/dev/hidraw1',dict(s,dock_model_id=2350,clock_write=False))
   with self.assertRaises(ValueError):m.sync_clock('/dev/hidraw1',dict(s,dock_model_id=2350,clock_write=True))
   c.assert_not_called()
  with patch.object(m,'cli',return_value=dict(s,dock_model_id=2350,clock_write=False)) as c:
   with self.assertRaises(ValueError):m.sync_clock('/dev/hidraw1',s)
   self.assertEqual(c.call_count,1)
 def test_integration_local_gif(self):
  import sys
  sys.path.insert(0,str(Path(__file__).resolve().parent.parent/'dock'))
  try:
   from PIL import Image
   from aj159_dock import prepare_media,simulate_transfer
  except ImportError:self.skipTest('Pillow/dock component required')
  with tempfile.TemporaryDirectory() as root:
   src=Path(root)/'src.gif'; out=Path(root)/'next.gif'
   fs=[Image.new('RGB',(21,15),color) for color in ('red','blue')]
   fs[0].save(src,format='GIF',save_all=True,append_images=fs[1:],duration=[40,80],loop=0)
   self.assertEqual(prepare_media(src,out)['frames'],2)
   with Image.open(out) as f:self.assertEqual(f.size,(128,128));self.assertEqual(f.n_frames,2)
   self.assertEqual(simulate_transfer(out)['real_bytes_sent'],0)
if __name__=='__main__':unittest.main()
