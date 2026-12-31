"""Tray battery guards, timestamps, native ARGB pixels and opt-in persistence."""
from copy import deepcopy
from pathlib import Path
import json,tempfile,unittest
from studio_battery import BatteryCache,battery_pixels,load_battery_preference,save_battery_preference

PATH='/dev/hidraw7'
STATE=dict(ok=True,mode='hardware',transport='receiver',model_id=1755,dock_model_id=1759,battery_pct=81)

class BatteryTests(unittest.TestCase):
 def setUp(self):
    self.t=100;self.cache=BatteryCache(clock=lambda:self.t)
 def obs(self,state=STATE,path=PATH,**kwargs):
    self.cache.observe(state,path=path,**kwargs);return self.cache.view()
 def test_exact_current_value_and_refresh_age(self):
    for pct in (0,1,19,20,99,100):
        v=self.obs(dict(STATE,battery_pct=pct))
        self.assertEqual(v.icon_key,'fresh-'+str(pct));self.assertIn(str(pct)+' %',v.text)
        self.t+=12;self.assertEqual(v.icon_key,self.cache.view().icon_key);self.assertIn('10 с назад',self.cache.view().text)
    self.t+=40;v=self.cache.view()
    self.assertEqual(v.icon_key,'unknown');self.assertIn('100 %',v.text);self.assertIn('Последний',v.text)
    self.t+=60;self.assertIn('мин.',self.cache.view().text)
    self.assertEqual(self.obs(STATE).icon_key,'fresh-81')
 def test_demo_never_shows_sample(self):
    self.obs();v=self.obs(dict(STATE,battery_pct=73),demo=True)
    self.assertEqual(v.icon_key,'unknown');self.assertNotIn('73',v.text);self.assertNotIn('81',v.text)
 def test_mode_toggle_never_resurrects_cache(self):
    self.obs();v=self.obs(enabled=False)
    self.assertIsNone(v.icon_key);self.assertNotIn('81',v.text)
    v=self.obs(None,enabled=True);self.assertEqual(v.icon_key,'unknown');self.assertNotIn('81',v.text)
 def test_loss_of_connection_and_paths(self):
    self.obs();v=self.obs(None,connected=False)
    self.assertNotIn('81',v.text);self.assertEqual(v.icon_key,'unknown')
    for bad in (None,'/dev/hidraw３','/tmp/hidraw7','/dev/hidraw7/x','/dev/hidraw', '/dev/hidraw'+'9'*99):
        self.obs();self.assertNotIn('81',self.obs(None,path=bad).text)
    self.obs();self.assertNotIn('81',self.obs(None,path='/dev/hidraw8').text)
 def test_failed_read_is_stale_only_for_same_receiver(self):
    self.obs();self.t+=3;v=self.obs(None)
    self.assertIn('Последний заряд: 81 %',v.text);self.assertEqual(v.icon_key,'unknown')
    self.assertIn('81 %',self.obs(dict(STATE,battery_pct=None)).text)
    v=self.obs(dict(STATE,dock_model_id=2350,battery_pct=None))
    self.assertNotIn('81',v.text);self.assertIn('ожидается чтение',v.text)
 def test_no_confusing_simulated_or_untrusted_target(self):
    for obj in ({'mode':'simulated'},{'ok':False},{'transport':'wired'},{'model_id':1754},{'dock_model_id':1770},{'model_id':1755.0},{}):
        self.obs()
        d=dict(STATE,**obj) if obj else {}
        v=self.obs(d)
        self.assertEqual(v.icon_key,'unknown')
        self.assertNotIn('81',v.text)
 def test_bad_battery_numbers_are_not_measurements(self):
    for bad in (-1,101,50.0,'88',True,False,None,{},float('nan')):
        self.cache.clear();v=self.obs(dict(STATE,battery_pct=bad))
        self.assertEqual(v.icon_key,'unknown')
        self.assertNotIn('%',v.text)
 def test_icon_variants_exact_argb(self):
    # Confirm sizes, byte lengths, alpha corners, visible geometry and distinct
    # bitmaps for visually confusable/multi-digit values (0≠8; 99≠100; stale≠0).
    variants=['fresh-0','fresh-8','fresh-10','fresh-99','fresh-100','unknown']
    result=[battery_pixels(v) for v in variants]
    for icons in result:
      self.assertEqual([(w,h,len(buf)) for w,h,buf in icons],[(16,16,1024),(22,22,1936),(32,32,4096)])
      for w,h,buf in icons:
        self.assertEqual(buf[:4],b'\0'*4);self.assertEqual(buf[-4:],b'\0'*4)
        self.assertIn(255,buf[::4]);self.assertIn(0,buf[::4])
    for n in range(3):self.assertEqual(len({x[n][2] for x in result}),len(variants))
    self.assertEqual(battery_pixels(None),[])
 def test_opt_in_pref_atomic_validation(self):
    with tempfile.TemporaryDirectory() as temp:
        path=Path(temp)/'etc/battery-tray.json';self.assertFalse(load_battery_preference(path))
        save_battery_preference(True,path);self.assertTrue(load_battery_preference(path))
        self.assertEqual(path.stat().st_mode&0o777,0o600)
        with self.assertRaises(ValueError):save_battery_preference('true',path)
        self.assertTrue(load_battery_preference(path))
        save_battery_preference(False,path);self.assertFalse(load_battery_preference(path))
        path.write_text(json.dumps({'schema':1,'show_battery':1}))
        with self.assertRaises(ValueError):load_battery_preference(path)

if __name__=='__main__':unittest.main()
