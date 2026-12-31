import json
import struct
import tempfile
import unittest
from datetime import datetime
from pathlib import Path
from PIL import Image
import aj159_dock as dock

class DockTest(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.base=Path(self.tmp.name)
        self.p=self.base/'still.png'
        self.a=Image.new('RGB',(128,128))
        self.a.putpixel((1,2),(255,0,0));self.a.putpixel((2,3),(0,0,255))
        self.a.save(self.p)
    def animated(self,n=2,durations=None):
        p=self.base/'animated.gif'; fr=[]
        for i in range(n):
            im=Image.new('P',(128,128),0)
            im.putpalette(bytes((0,0,0,255,0,0,0,0,255))+bytes(759))
            im.putpixel((1+i,2),1); im.putpixel((2+i,3),2); fr.append(im)
        fr[0].save(p,save_all=True,append_images=fr[1:],disposal=2,background=0,optimize=False,duration=durations or [30]*n,loop=3)
        return p
    def test_clock(self):
        self.assertEqual(dock.clock_report(datetime(2026,5,18,16,34,25)),bytes.fromhex('00 28 00 00 00 00 00 00 d7 07 ea 05 12 10 22 19')+bytes(49))
    def test_bad_clock(self):
        with self.assertRaises(ValueError): dock.clock_report(datetime(1900,1,1))
    def test_telemetry(self):
        self.assertEqual(dock.battery_poll_report(),bytes.fromhex('00 f7')+bytes(63))
        d=bytes.fromhex('05 00 00 64 01 01 01 02')
        self.assertEqual(dock.battery_percent(d),100)
        self.assertEqual(dock.battery_percent(d[1:],normalized=True),100)
        for invalid in (d[1:], b'\x05', bytes(8), bytes.fromhex('05 00 00 00 00 00 00 00'),bytes.fromhex('05 01 00 64 01 01 01 02'),d[:3]+b'\xfe'+d[4:]):
            self.assertIsNone(dock.battery_percent(invalid))
    def test_colmajor565(self):
        self.assertEqual(dock._frame_pixels(self.a,(1,2,3,4)),bytes.fromhex('f800 0000 0000 001f'))
        self.a.putpixel((1,3),(0,255,0));self.a.putpixel((2,2),(255,255,255))
        self.assertEqual(dock._frame_pixels(self.a,(1,2,3,4)),bytes.fromhex('f800 07e0 ffff 001f'))
    def test_plan(self):
        h,stream,m=dock._plan(self.p,5)
        self.assertEqual(h[:20],bytes.fromhex('00 a5 04 01 00 08 00 00 4d 01 02 03 04 00 00 00 00 00 00 00'))
        c=list(stream()); self.assertEqual(len(c),1)
        self.assertEqual(c[0][:17],bytes.fromhex('00 25 04 01 00 00 00 08 cd f8 00 00 00 00 00 00 1f'))
    def test_animation(self):
        h,stream,m=dock._plan(self.animated(durations=[30,70]),1)
        self.assertEqual((h[2],h[3],h[4],h[5]),(0,2,50,12))
        c=list(stream());self.assertEqual([(x[2],x[3],x[4]) for x in c],[(0,2,50),(1,2,50)])
        self.assertEqual(c[0][5:7],c[1][5:7])
        self.assertEqual(m['rect'],(1,2,4,4))
    def test_static_full(self):
        Image.new('RGB',(128,128),(120,130,140)).save(self.p)
        h,stream,_=dock._plan(self.p,1);c=list(stream())
        self.assertEqual(len(c),586); self.assertEqual(c[-1][5:8],bytes((73,2,8)))
        self.assertEqual(h[5:7],bytes((0,128))); self.assertEqual(h[9:13],bytes((0,0,128,128)))
    def test_no_ack(self):
        m=dock.simulate_transfer(self.p,ready=False)
        self.assertEqual(m['data_packets'],0);self.assertEqual(m['status'],'not-ready')
    def test_simulation(self):
        m=dock.simulate_transfer(self.animated())
        self.assertEqual(m['status'],'simulated');self.assertEqual(m['real_bytes_sent'],0);self.assertEqual(m['data_packets'],2)
    def test_identity_gate(self):
        good=dock._DockFixture(2350,True);meta=dock._transfer(good,self.p,3)
        self.assertEqual(meta['model_id'],2350)
        for bad in (1770,3347,0):
            fake=dock._DockFixture(bad,True)
            with self.assertRaises(ValueError): dock._transfer(fake,self.p,1)
            self.assertEqual((fake.packets,fake.attempts),(0,0))
        mis=dock._DockFixture(1759,True);mis.target=(0x3151,0x5008,0x300,2,0xffff,2,64)
        with self.assertRaises(ValueError):dock._transfer(mis,self.p,1)
        self.assertEqual(mis.attempts,0)
    def test_no_wrong_reply(self):
        for bad in (b'',bytes(65),bytes((0,0xa5,4))+bytes(62)):
            fake=dock._DockFixture(1759,True,ack=bad)
            with self.assertRaises(ValueError): dock._transfer(fake,self.p,1)
            self.assertEqual(fake.packets,0)
    def test_no_retry_partial_or_reconnect(self):
        fake=dock._DockFixture(1759,True,fail_at=1)
        with self.assertRaises(ConnectionError): dock._transfer(fake,self.animated(),1)
        self.assertEqual((fake.packets,fake.attempts),(1,1))
        class Replug(dock._DockFixture):
            def announce(self,h):
                self.open_token=object()
                return super().announce(h)
        other=Replug(1759,True)
        with self.assertRaises(ConnectionError): dock._transfer(other,self.p,1)
        self.assertEqual(other.packets,0)
    def test_bounded_timeout(self):
        fake=dock._DockFixture(1759,False)
        self.assertEqual(dock._transfer(fake,self.p,1)['status'],'not-ready')
        self.assertEqual((fake.attempts,fake.elapsed,fake.packets),(10,1000,0))
    def test_prepare(self):
        p=self.animated(durations=[30,70]);out=self.base/'dock.gif';meta=dock.prepare_media(p,out)
        self.assertEqual(meta['scope'],'local-preview')
        with Image.open(out) as im:
            self.assertEqual(im.size,(128,128));self.assertEqual(im.info['loop'],3);self.assertEqual(im.n_frames,2)
            for i,d in enumerate((30,70)):
                im.seek(i);self.assertEqual(im.info['duration'],d)
                self.assertEqual(im.convert('RGB').getpixel((1+i,2)),(255,0,0))
                self.assertEqual(im.convert('RGB').getpixel((0,0)),(0,0,0))
        with self.assertRaises(FileExistsError): dock.prepare_media(p,out)
        self.assertEqual(list(self.base.glob('.aj159-*')),[])
    def test_static_preview(self):
        f=self.base/'thumb.gif';dock.prepare_media(self.p,f)
        with Image.open(f) as im:self.assertEqual(im.n_frames,1)
    def test_aspect(self):
        Image.new('RGBA',(200,100),(255,0,0,255)).save(self.p)
        frames,meta=dock._load_media(self.p)
        self.assertEqual(frames[0].getbbox(),(0,32,128,96));self.assertEqual(meta['source_width'],200)
    def test_native_picture_cli(self):
        import shutil
        if not shutil.which("aj159ctl"):
            self.skipTest("native backend not on PATH")
        for model in (1759,2350):
            d=dock.upload_media(None,self.animated(),model,simulate=True)
            self.assertEqual((d["mode"],d["operation"],d["frames"],d["data_packets"]),("simulated","simulated",2,2))
        d=dock.upload_media(None,self.p,1759,slot=5,simulate=True)
        self.assertEqual((d["frames"],d["data_packets"]),(1,1))
        with self.assertRaises(ValueError):dock.upload_media("/dev/hidraw1",self.p,1770)
        with self.assertRaises(ValueError):dock.upload_media("/dev/sda",self.p,1759)
    def test_bad_inputs(self):
        with self.assertRaises(ValueError): dock._plan(self.p,0)
        with self.assertRaises(ValueError): dock._plan(self.animated(),2)
        with self.assertRaises(ValueError): dock._plan(self.animated(durations=[1000,1000]),1)
        with self.assertRaises(ValueError): dock._plan(self.animated(21),1)
        with self.assertRaises(ValueError): dock.prepare_media(self.p,self.base/'test.png')
        with self.assertRaises(ValueError): dock.inspect_media(self.base)
        Image.new('RGB',(1,1)).save(self.p)
        with self.assertRaises(ValueError): dock._plan(self.p,1)
if __name__=='__main__':unittest.main()
