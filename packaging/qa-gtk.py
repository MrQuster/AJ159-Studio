#!/usr/bin/env python3
"""Independent GTK acceptance, no writes/queries to a device, installer, or network.

Pass the source or an installed /usr/share/aj159-studio directory. Run inside
a headless compositor/X server, e.g. GDK_BACKEND=wayland python ux_acceptance.py DIR.
Layout is measured after each navigation and a real GLib event loop; local image
import and RGB565 simulation run as implemented. Device boundaries are mocks.
"""
import argparse, contextlib, os, sys, tempfile, time, unittest
from pathlib import Path
from unittest.mock import patch
parser=argparse.ArgumentParser(description=__doc__)
parser.add_argument('root',type=Path); parser.add_argument('--layout-only',action='store_true')
parser.add_argument('--strict-layout',action='store_true')
args=parser.parse_args()
root=args.root.resolve(); sys.path[:0]=[str(root/'ui'),str(root/'dock')]
import aj159_studio as s, aj159_dock as dock, studio_model as model
import gi
for library,version in [('Gtk','3.0'),('Gdk','3.0'),('GdkPixbuf','2.0')]:gi.require_version(library,version)
from gi.repository import Gdk,GdkPixbuf,Gio,GLib,Gtk
from PIL import Image
s.Gtk,s.Gdk,s.GdkPixbuf,s.GLib,s.Gio=Gtk,Gdk,GdkPixbuf,GLib,Gio
def settle(ms=90):
    until=time.monotonic()+ms/1000
    while time.monotonic()<until:
        while Gtk.events_pending():Gtk.main_iteration_do(False)
        time.sleep(.002)
def wait_for_idle(app):
    until=time.monotonic()+8
    while app.busy and time.monotonic()<until:settle(5)
    assert not app.busy,app.message
def descendants(w):
    yield w
    if isinstance(w,Gtk.Container):
        for child in w.get_children():yield from descendants(child)
def safe_fixture():
    unknown=AssertionError('Physical device, GitHub, or real pacman touched in offline acceptance')
    stack=contextlib.ExitStack()
    for obj,name in ((s,'cli'),(s,'probe_receiver'),(s,'write_setting'),(s,'sync_clock'),(model,'cli'),(s.app_install,'available')):
        stack.enter_context(patch.object(obj,name,return_value=False) if name=='available' else patch.object(obj,name,side_effect=unknown))
    return stack
class Acceptance(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        assert Gtk.init_check(None)[0], 'Requires display'
        css=Gtk.CssProvider();css.load_from_path(str(root/'ui/style.css'))
        Gtk.StyleContext.add_provider_for_screen(Gdk.Screen.get_default(),css,Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION)
    def setUp(self):
        self.st=contextlib.ExitStack();self.addCleanup(self.st.close); self.st.enter_context(safe_fixture())
        tmp=Path(self.st.enter_context(tempfile.TemporaryDirectory(prefix='aj159-qa-')));self.tmp=tmp
        self.st.enter_context(patch.dict(os.environ,{'XDG_CONFIG_HOME':str(tmp/'config')}))
        self.app=s.Studio(sim=True);self.app.win.show_all();settle();self.addCleanup(self.app.win.destroy)
    def test_measured_layout_focus(self):
        app=self.app;issues=[]
        for width,height in ((800,600),(1024,640),(1280,720)):
            for item in s.PAGES:
                key=item[0];app.navigate(key);app.win.resize(width,height);settle()
                size=app.win.get_size();minimum,natural=app.win.get_preferred_size()
                if size.width>width+3 or size.height>height+3:
                    issues.append(f'{key} {width}×{height} → {size.width}×{size.height} (minimum {minimum.width}×{minimum.height})')
                sc=[w for w in descendants(app.win) if isinstance(w,Gtk.ScrolledWindow) and w.get_visible()]
                for sw in sc:
                    ha=sw.get_hadjustment()
                    if sw.get_policy()[0]==Gtk.PolicyType.NEVER and ha.get_upper()>ha.get_page_size()+4:
                        issues.append(f'{key} at {width}: horizontal content {ha.get_upper():.0f} > viewport {ha.get_page_size():.0f}, no horizontal scroll')
                self.assertTrue(app.win.child_focus(Gtk.DirectionType.TAB_FORWARD),key)
                self.assertIsNotNone(app.win.get_focus(),key)
            print(f'{width}×{height}: {len(s.PAGES)} pages, keyboard focus',flush=True)
        print('Layout findings:',issues,flush=True)
        if args.strict_layout:self.assertEqual(issues,[])
    @unittest.skipIf(args.layout_only,'layout only')
    def test_navigation_by_click_and_all_settings(self):
        app=self.app
        for key,_,_ in s.PAGES:
            app.menu[key].clicked()
            self.assertEqual(app.page,key)
            self.assertTrue(app.content.get_children())
            self.assertTrue(app.menu[key].get_can_focus(),key)
            labels=' '.join(w.get_text() for w in descendants(app.win) if isinstance(w,Gtk.Label) and w.get_visible())
            self.assertIn('демо',labels.lower(),key)
        app.navigate('sensor')
        for key,value,result in [('dpi',1800,'dpi'),('rate',8000,'rate_hz'),('angle',1,'angle'),('lod',2,'lod'),('debounce',10,'debounce'),('ripple',1,'ripple')]:
            app.apply(key,value)
            self.assertEqual(app.simstate[result],value)
        self.assertIsNone(app.path);self.assertFalse(app.can_upload);self.assertFalse(app.can_sync_clock)
    @unittest.skipIf(args.layout_only,'layout only')
    def test_media_and_identity_approval(self):
        app=self.app; f=self.tmp/'док анимация.gif'
        ims=[Image.new('RGB',(43,27),c) for c in ('#dd1234','#1c64d8')]
        ims[0].save(f,save_all=True,append_images=ims[1:],duration=[60,90],loop=0)
        initial=f.read_bytes(); app.navigate('dock')
        with patch.object(app,'choose',return_value=str(f)):app.import_media();wait_for_idle(app)
        self.assertEqual(app.media_info['frames'],2);self.assertTrue(Path(app.media).is_file());self.assertFalse(app.can_upload)
        # Confirm that the actual GTK preview exposes *two different decoded frames*,
        # not just valid GIF metadata and an enabled action.
        def visible_frame_samples():
            samples=set();iterators={}
            for _ in range(32):
                for w in descendants(app.content):
                    if not isinstance(w,Gtk.Image) or not w.get_visible():continue
                    if w.get_storage_type()==Gtk.ImageType.PIXBUF:
                        buf=w.get_pixbuf()
                    elif w.get_storage_type()==Gtk.ImageType.ANIMATION:
                        animation=w.get_animation()
                        if animation.get_width()!=128 or animation.get_height()!=128:continue
                        if w not in iterators:iterators[w]=animation.get_iter(None)
                        iterator=iterators[w];iterator.advance(None);buf=iterator.get_pixbuf()
                    else:continue
                    if buf is not None and (buf.get_width(),buf.get_height())==(128,128):
                        pos=64*buf.get_rowstride()+64*buf.get_n_channels()
                        samples.add(bytes(buf.get_pixels()[pos:pos+3]))
                settle(12)
            return samples
        observed=visible_frame_samples()
        self.assertTrue({bytes.fromhex('dd1234'),bytes.fromhex('1c64d8')}<=observed,
                        f'Actual GTK preview did not display both source colors: {observed}')
        app.simulate_media();wait_for_idle(app)
        self.assertIn('0 байт',app.message)
        self.assertEqual(len(app.slot_choice.get_model()),1)
        self.assertEqual(f.read_bytes(),initial)
        with patch.object(dock,'upload_media') as upload:
            app.upload_picture();upload.assert_not_called()
            app.mode='live';app.path='/dev/hidraw98765';app.state=None
            for other in (None,{'dock_model_id':1770,'picture_upload':True},{'dock_model_id':1759,'picture_upload':False}):
                app.dock_state=other;app.refresh();self.assertFalse(app.can_upload);app.upload_picture();upload.assert_not_called()
            approved={'dock_model_id':1759,'picture_upload':True};app.dock_state=approved
            app.refresh();self.assertTrue(app.can_upload);self.assertFalse(app.can_sync_clock)
            with patch.object(app,'confirm',return_value=False),patch.object(s,'dock_status') as read:
                app.upload_picture();read.assert_not_called();upload.assert_not_called()
            with patch.object(app,'confirm',return_value=True),patch.object(s,'dock_status',return_value={'dock_model_id':2350,'picture_upload':True}):
                app.upload_picture();wait_for_idle(app);upload.assert_not_called()
            upload.return_value={'operation':'sent_unverified'}
            with patch.object(app,'confirm',return_value=True),patch.object(s,'dock_status',return_value=approved):
                app.upload_picture();wait_for_idle(app)
                upload.assert_called_once_with(app.path,app.media_payload,1759,slot=1,simulate=False)
                self.assertEqual(Path(app.media_payload).read_bytes(),initial, 'upload must use immutable, non-quantized source')
                self.assertIn('экран',app.message.lower())
            self.assertEqual(f.read_bytes(),initial)
    @unittest.skipIf(args.layout_only,'layout only')
    def test_static_photo_and_five_slots(self):
        app=self.app; app.navigate('dock')
        photo=self.tmp/'my photo.jpg';Image.new('RGB',(27,63),'#54a668').save(photo)
        with patch.object(app,'choose',return_value=str(photo)):app.import_media();wait_for_idle(app)
        self.assertEqual(app.media_info['frames'],1)
        self.assertTrue(app.slot_choice.set_active_id('5'))
        with Image.open(app.media) as im:self.assertEqual((im.size,im.n_frames),((128,128),1))
    @unittest.skipIf(args.layout_only,'layout only')
    def test_unsupported_animation_is_view_only(self):
        app=self.app;app.navigate('dock')
        media=self.tmp/'long.gif';frames=[Image.new('RGB',(31,20),(i*7,50,91)) for i in range(21)]
        frames[0].save(media,save_all=True,append_images=frames[1:],duration=40)
        with patch.object(app,'choose',return_value=str(media)):app.import_media();wait_for_idle(app)
        self.assertTrue(app.media);self.assertTrue(app.media_info.get('transfer_error'))
        app.mode='live';app.path='/dev/hidraw98765';app.dock_state=dict(dock_model_id=2350,picture_upload=True)
        app.refresh()
        with patch.object(app,'confirm') as confirm,patch.object(dock,'upload_media') as physical:
            app.upload_picture();confirm.assert_not_called();physical.assert_not_called()
if __name__=='__main__':unittest.main(argv=[sys.argv[0]],verbosity=2)
