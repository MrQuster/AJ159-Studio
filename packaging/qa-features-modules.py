"""Independent test vectors for 0.3.0 features, all hardware paths replaced."""
import copy,hashlib,json,os,sys,tempfile,threading,time,unittest
from pathlib import Path
from unittest.mock import patch
ROOT=Path(os.environ.get('AJ159_QA_SOURCE', str(Path(__file__).resolve().parent.parent)))
sys.path[:0]=[str(ROOT/'ui'),str(ROOT/'dock')]
import auto_profiles as ap
import dpi_stages as dpi
import studio_battery as bat
import media_library as ml
from PIL import Image

def hardware(stage_pairs=None,active=2):
    pairs=stage_pairs or [[400,400],[800,800],[1200,1200],[1600,1600],[3200,3200],[6400,6400]]
    return dict(ok=True,mode='hardware',transport='receiver',model_id=2349,dock_model_id=1759,profile=1,active_slot=active,dpi=pairs[active][0],dpi_y=pairs[active][1],dpi_stages=pairs,stage_write=True,rate_hz=1000,battery_pct=54)

class Independent(unittest.TestCase):
    def test_dpi_noop_and_changed_hardware_snapshot(self):
        before=hardware()
        with patch.object(dpi,'read_device',return_value=copy.deepcopy(before)),patch.object(dpi,'cli',side_effect=AssertionError('No-op must not send')):
            after,verified=dpi.write_stage('/dev/hidraw99',before,4,3200,3200);self.assertTrue(verified)
        changed=copy.deepcopy(before);changed['dpi_stages'][0][0]=450
        with patch.object(dpi,'read_device',return_value=changed),patch.object(dpi,'cli',side_effect=AssertionError('Stale snapshot must not send')):
            with self.assertRaises(ValueError):dpi.write_stage('/dev/hidraw99',before,4,42000,50)
    def test_dpi_inactive_stage_boundaries_exact_and_unrelated_change(self):
        before=hardware();target=copy.deepcopy(before);target['dpi_stages'][5]=[50,42000]
        with patch.object(dpi,'read_device',side_effect=[before,target]),patch.object(dpi,'cli',return_value={'mode':'hardware','operation':'applied'}) as send:
            _,ok=dpi.write_stage('/dev/hidraw99',before,5,50,42000);self.assertTrue(ok)
            args=send.call_args.args[0];self.assertEqual(args,['--device','/dev/hidraw99','set','dpi-stage','2349:1759:1:2:6:5:6400:6400:50:42000','--apply'])
        target['rate_hz']=2000
        with patch.object(dpi,'read_device',side_effect=[before,target]),patch.object(dpi,'cli',return_value={'mode':'hardware','operation':'applied'}):
            self.assertFalse(dpi.write_stage('/dev/hidraw99',before,5,50,42000)[1])
    def test_focus_matching_invalidation(self):
        matcher=ap.FocusMatcher({'steam_game_1091500':{'profile':'Cyberpunk','enabled':True}},debounce=.5)
        self.assertEqual(matcher.observe('steam_game_1091500',0).status,'waiting')
        self.assertEqual(matcher.observe('steam_game_1091500',.5).profile,'Cyberpunk')
        self.assertTrue(matcher.observe('AJ159 Studio',.6).retained)
        self.assertEqual(matcher.observe('steam_game_10915001',.7).status,'waiting')
        self.assertEqual(matcher.observe('steam_game_10915001',1.2).status,'no_match')
        self.assertEqual(matcher.observe('Steam_game_1091500',1.3).status,'waiting')
        self.assertEqual(matcher.observe('Steam_game_1091500',1.9).status,'no_match')
    def test_focus_disabled_while_pending(self):
        called=threading.Event();release=threading.Event()
        def reader():called.set();release.wait(.4);return 'steam_game_1'
        monitor=ap.AutoProfileMonitor(reader=reader,interval=.1,debounce=.5)
        self.assertFalse(monitor.snapshot().enabled);self.assertFalse(called.is_set())
        monitor.enable({'steam_game_1':{'profile':'Game','enabled':True}});self.assertTrue(called.wait(1))
        t=threading.Thread(target=monitor.disable);t.start();time.sleep(.02);release.set();t.join(1);self.assertFalse(t.is_alive());self.assertEqual(monitor.snapshot().status,'disabled')
    def test_battery_identity_and_freshness_boundaries(self):
        now=[0.0];cache=bat.BatteryCache(clock=lambda:now[0]);s=hardware()
        s['battery_pct']=100;cache.observe(s,path='/dev/hidraw99');self.assertEqual(cache.view().icon_key,'fresh-100')
        now[0]=40;self.assertEqual(cache.view().icon_key,'unknown');self.assertIn('Последний',cache.view().text)
        s['battery_pct']=0;cache.observe(s,path='/dev/hidraw99');self.assertEqual(cache.view().icon_key,'fresh-0')
        s['battery_pct']=True;cache.observe(s,path='/dev/hidraw99');self.assertEqual(cache.view().icon_key,'unknown')
        cache.observe(None,path='/dev/hidraw98');self.assertNotIn('Последний',cache.view().text)
        s['battery_pct']=73;cache.observe(s,path='/dev/hidraw98',demo=True);self.assertEqual(cache.view().icon_key,'unknown');self.assertNotIn('73',cache.view().text)
        cache.observe(None,path=None,enabled=False);self.assertIsNone(cache.view().icon_key)
        for n in ('fresh-0','fresh-100','unknown'):
            self.assertEqual([(w,h,len(buf)) for w,h,buf in bat.battery_pixels(n)],[(16,16,1024),(22,22,1936),(32,32,4096)])
    def test_media_library_original_preserved_and_duplicate_delete(self):
        with tempfile.TemporaryDirectory() as td:
            d=Path(td);original=d/'Исходник.gif';source=Image.new('RGB',(24,24),'#ff9966')
            source.save(original,save_all=True,append_images=[Image.new('RGB',(24,24),'#aabbcc')],duration=100,loop=0)
            old=original.read_bytes();lib=ml.MediaLibrary(d/'library')
            item=lib.import_file(original);self.assertEqual(item.id,hashlib.sha256(old).hexdigest());self.assertEqual(item.frames,2)
            other=d/'Копия.gif';other.write_bytes(old);self.assertEqual(lib.import_file(other).id,item.id);self.assertEqual(len(lib.list_items()),1)
            lib.rename(item.id,'Любимый GIF');lib.set_favorite(item.id,True);self.assertEqual(lib.list_items(True)[0].name,'Любимый GIF')
            self.assertEqual(lib.source_path(item.id).read_bytes(),old)
            with self.assertRaises(ml.MediaLibraryError):lib.delete(item.id,confirmed=False)
            lib.delete(item.id,confirmed=True);self.assertEqual(lib.list_items(),());self.assertEqual(original.read_bytes(),old);self.assertEqual(other.read_bytes(),old)
    def test_media_symlink_and_corrupt_copy_refused(self):
        with tempfile.TemporaryDirectory() as td:
            d=Path(td);im=d/'source.png';Image.new('RGB',(16,16),'#667788').save(im);link=d/'link.png';link.symlink_to(im)
            lib=ml.MediaLibrary(d/'lib')
            with self.assertRaises(ml.MediaLibraryError):lib.import_file(link)
            item=lib.import_file(im);copy_path=lib.source_path(item.id);raw=copy_path.read_bytes()
            copy_path.write_bytes(raw[:-1]+bytes((raw[-1]^1,)))
            with self.assertRaises(ml.MediaLibraryError):lib.source_path(item.id)
            self.assertEqual(im.read_bytes(),raw)
if __name__=='__main__':unittest.main(verbosity=2)

