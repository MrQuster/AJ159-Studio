import unittest
from unittest.mock import patch
import studio_model as m
def d(path):return dict(path=path,transport='receiver',pid='5007',revision='0300')
class Connect(unittest.TestCase):
 def test_selection(self):
  self.assertEqual(m.preferred_receiver([d('/dev/hidraw1')],None),'/dev/hidraw1')
  self.assertIsNone(m.preferred_receiver([d('/dev/hidraw1'),d('/dev/hidraw2')],None))
  self.assertEqual(m.preferred_receiver([d('/dev/hidraw1'),d('/dev/hidraw2')],'/dev/hidraw2'),'/dev/hidraw2')
 def test_backoff(self):
  self.assertEqual([m.reconnect_delay(i) for i in range(1,7)],[2000,4000,8000,16000,30000,30000])
  self.assertEqual(m.reconnect_delay(99,True),12000)
 def test_dock_available_mouse_asleep(self):
  path='/dev/hidraw1'
  dock=dict(ok=True,mode='hardware',dock_model_id=1759,picture_upload=True)
  with patch.object(m,'cli',side_effect=[dict(ok=True,devices=[d(path)]),dock,RuntimeError('sleep')]) as c:
   r=m.probe_receiver()
  self.assertEqual(r['dock'],dock);self.assertEqual(r['path'],path);self.assertIsNone(r['state'])
  self.assertEqual([a.args[0] for a in c.call_args_list],[['discover'],['--device',path,'dock-status'],['--device',path,'status']])
 def test_manual_missing_does_not_switch(self):
  with patch.object(m,'cli',return_value=dict(ok=True,devices=[d('/dev/hidraw2')])) as c:
   r=m.probe_receiver('/dev/hidraw1',only_selected=True)
   self.assertIsNone(r['path']);self.assertEqual(c.call_count,1)
if __name__=='__main__':unittest.main()
