"""Original media vs preview, conservative packet readiness and explicit offline adaptation."""
import sys,tempfile,unittest
from pathlib import Path
from PIL import Image
from aj159_studio import adapt_dock_animation,prepare_dock_asset
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'dock'))
import aj159_dock as dock
class MediaWorkflow(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
        self.root=Path(self.tmp.name)
    def gif(self,count,ms):
        src=self.root/'original.gif'
        frames=[Image.new('RGB',(32,32),((i*31+13)%255,(i*47+1)%255,(i*29+3)%255)) for i in range(count)]
        frames[0].save(src,save_all=True,append_images=frames[1:],duration=ms,loop=0)
        return src
    def test_jpeg_preserved_independently_of_preview_and_path(self):
        src=self.root/'photo.jpg';Image.new('RGB',(225,164),'coral').save(src)
        original=src.read_bytes();directory,payload,preview,info=prepare_dock_asset(src,self.root,dock)
        self.assertEqual(Path(payload).read_bytes(),original);self.assertNotIn('transfer_error',info)
        self.assertEqual(Path(preview).read_bytes()[:3],b'GIF')
        src.write_bytes(b'selected path subsequently replaced')
        self.assertEqual(Path(payload).read_bytes(),original)
    def test_explicit_offline_adapt_and_keep_original(self):
        for count,delay in [(26,90),(2,800)]:
            with self.subTest(count=count,delay=delay):
                src=self.gif(count,delay);original=src.read_bytes()
                _,payload,preview,info=prepare_dock_asset(src,self.root,dock)
                self.assertTrue(info['can_adapt']);self.assertIn('transfer_error',info)
                _,adapted,view,a=adapt_dock_animation(preview,self.root,dock)
                self.assertNotIn('transfer_error',a);self.assertEqual(a['adapted_from'],count)
                sim=dock.simulate_transfer(adapted);self.assertEqual(sim['real_bytes_sent'],0)
                self.assertLessEqual(sim['frames'],20);self.assertLessEqual(sim['mean_delay_ms'],250)
                self.assertEqual(Path(payload).read_bytes(),original);self.assertEqual(src.read_bytes(),original)
    def test_black_asset_not_silently_changed(self):
        src=self.root/'black.png';Image.new('RGB',(128,128)).save(src)
        info=prepare_dock_asset(src,self.root,dock)[3]
        self.assertIn('transfer_error',info);self.assertNotIn('can_adapt',info)
if __name__=='__main__':unittest.main()
