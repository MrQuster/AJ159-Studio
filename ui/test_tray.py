from pathlib import Path
import unittest,tempfile
from studio_model import load_tray_preference,save_tray_preference
from studio_tray import V,icon_pixels,menu_properties,menu_layout,ITEM_INFO,MENU_INFO
class TrayTests(unittest.TestCase):
 def test_dbus_layout(self):
  out=V('(ia{sv}av)',menu_layout()).unpack()
  self.assertEqual(out[0],0);self.assertEqual(out[1]['children-display'],'submenu');self.assertEqual([x[0] for x in out[2]],[1,2,3]);self.assertEqual(out[2][2][1]['label'],'Выйти полностью');self.assertEqual(V('(ia{sv}av)',menu_layout(0,0)).unpack()[2],[])
 def test_filter(self):
  self.assertEqual(list(menu_properties(1,['label'])),['label']);self.assertEqual(MENU_INFO.name,'com.canonical.dbusmenu');self.assertEqual(ITEM_INFO.name,'org.kde.StatusNotifierItem')
 def test_icon(self):
  ims=icon_pixels(Path(__file__).resolve().parent/'tray.svg');self.assertEqual(len(ims),3)
  for w,h,data in ims:self.assertEqual(len(data),w*h*4)
  self.assertEqual(len(V('a(iiay)',ims).unpack()),3)
 def test_preferences(self):
  with tempfile.TemporaryDirectory() as d:
   p=Path(d)/'studio'/'preferences.json';self.assertTrue(load_tray_preference(p));save_tray_preference(False,p);self.assertFalse(load_tray_preference(p));self.assertEqual(p.stat().st_mode&0o777,0o600)
   with self.assertRaises(ValueError):save_tray_preference('false',p)
   save_tray_preference(True,p);self.assertTrue(load_tray_preference(p))
if __name__=='__main__':unittest.main()
