"""Host-only tests. No actual compositor, mouse, root, or network required."""
import json
import os
import socket
import struct
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest.mock import patch

import auto_profiles as ap


def binding(profile, enabled=True):
    return {'profile': profile, 'enabled': enabled}


class BindingTests(unittest.TestCase):
    def test_explicit_per_app_opt_in(self):
        k, row = ap.validate_binding('steam_app_730', 'FPS preset')
        self.assertEqual(k, 'steam_app_730')
        self.assertIs(row['enabled'], False)
        self.assertEqual(ap.validate_binding('steam_app_730','FPS preset', True)[1],
                         binding('FPS preset'))

    def test_validation_fail_closed(self):
        for invalid in ('', 'a\n', 'a\x7f', 'x\u202e', 'a'*129, ' A', 'A ', 'io.github.MrQuster.AJ159Studio'):
            with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                ap.validate_binding(invalid, 'Gaming')
        for malformed in ({'x': {'profile':'A'}},
                          {'x': {'profile':'A','enabled':1}},
                          {'x': {'profile':'A','enabled':True,'apply':True}},
                          {'x': {'profile':'../foo','enabled':True}}):
            with self.subTest(malformed=malformed), self.assertRaises(ValueError):
                ap.validate_bindings(malformed)
        self.assertRaises(ValueError, ap.validate_bindings,
                          {str(i):binding('A') for i in range(129)})

    def test_roundtrip_no_persistent_global_enable(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / 'config' / 'auto.json'
            self.assertEqual(ap.load_bindings(path), {})
            values = {'steam_app_730': binding('Игры'), 'org.mozilla.firefox': binding('Browsing', False)}
            self.assertEqual(ap.save_bindings(values, path), values)
            self.assertEqual(ap.load_bindings(path), values)
            self.assertEqual(set(json.loads(path.read_bytes())), {'schema','bindings'})
            self.assertEqual(path.stat().st_mode & 0o777, 0o600)

    def test_corrupt_duplicate_and_symlink_config_unchanged(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / 'auto.json'
            for raw in (b'{"schema":true,"bindings":{}}', b'{"schema":1,"schema":2,"bindings":{}}',
                        b'{"schema":1,"enabled":true,"bindings":{}}', b' '*(ap.MAX_CONFIG+1)):
                path.write_bytes(raw)
                with self.assertRaises(ValueError):
                    ap.load_bindings(path)
                self.assertEqual(path.read_bytes(), raw)
            target=Path(tmp)/'real.json'; target.write_text('sentinel')
            path.unlink(); path.symlink_to(target)
            self.assertRaises(ValueError, ap.save_bindings, {}, path)
            self.assertEqual(target.read_text(), 'sentinel')


class MatcherTests(unittest.TestCase):
    def setUp(self):
        self.m = ap.FocusMatcher({'steam_app_730':binding('FPS'), 'Firefox': binding('Browser'),
                                  'Blender':binding('Work',False)}, debounce=1.0)

    def test_first_focus_stable_then_switch(self):
        self.assertEqual(self.m.observe('steam_app_730', 0).status, 'waiting')
        self.assertIsNone(self.m.observe('steam_app_730', .9).profile)
        self.assertEqual(self.m.observe('steam_app_730', 1).profile, 'FPS')
        self.assertIsNone(self.m.observe('Firefox',1.01).profile)
        self.assertEqual(self.m.observe('Firefox',2.02).profile,'Browser')

    def test_exact_only_disabled_and_no_focus(self):
        for name,start in [('firefox',0),('Firefox-other',2),('steam_app_73',4),
                           ('Blender',6),(None,8)]:
            self.m.observe(name,start)
            s=self.m.observe(name,start+1)
            self.assertEqual(s.status,'no_match')
            self.assertIsNone(s.profile)

    def test_rapid_focus_and_clock_rollback(self):
        for i in range(10):
            n='Firefox' if i%2==0 else 'steam_app_730'
            self.assertIsNone(self.m.observe(n,i/10).profile)
        self.assertEqual(self.m.observe(n,2.0).profile,'FPS')
        self.assertIsNone(self.m.observe(n,.1).profile)

    def test_studio_preserves_last_suggestion_without_calling_it_current(self):
        self.m.observe('Firefox',0)
        self.m.observe('Firefox',1)
        s=self.m.observe('io.github.MrQuster.AJ159Studio',2)
        self.assertEqual(s.profile,'Browser');self.assertTrue(s.retained)
        self.assertEqual(s.app_class,'Firefox')
        s=self.m.observe('Blender',3);self.assertIsNone(s.profile)
        s=self.m.observe('AJ159 Studio',4);self.assertIsNone(s.profile)
        self.assertIsNone(self.m.unavailable().profile)

    def test_unavailable_immediately_discards_old_match(self):
        self.m.observe('Firefox',0)
        self.m.observe('Firefox',1)
        self.assertEqual(self.m.unavailable().status, 'unavailable')
        self.assertIsNone(self.m.observe('Firefox',100).profile)
        self.assertEqual(self.m.observe('Firefox',101).profile,'Browser')


class TransportTests(unittest.TestCase):
    def test_only_class_not_title(self):
        raw=b'{"class":"steam_app_730","title":"PII","pid":99999,"address":"0xabc"}'
        self.assertEqual(ap.parse_focus(raw),'steam_app_730')
        self.assertIsNone(ap.parse_focus(b'{}'))
        self.assertIsNone(ap.parse_focus(b'{"class":""}'))
        for raw in (b'[]',b'{"title":"x"}',b'{"class":4}',b'{"class":"a","class":"b"}',
                    b'{"class":"a\\n"}',b'\xff',b'x'*(ap.MAX_REPLY+1)):
            with self.subTest(raw=raw[:30]), self.assertRaises(ap.FocusUnavailable):
                ap.parse_focus(raw)

    def test_no_foreign_socket_discovery(self):
        for env in ({'XDG_RUNTIME_DIR':'/tmp','HYPRLAND_INSTANCE_SIGNATURE':'../../x'}, {},
                    {'XDG_RUNTIME_DIR':'.','HYPRLAND_INSTANCE_SIGNATURE':'some-instance'}):
            with patch.dict(os.environ,env,clear=True):
                self.assertRaises(ap.FocusUnavailable,ap._socket_path)

    class FakeSocket:
        def __init__(self, *, uid=None, responses=None):
            self.uid = os.getuid() if uid is None else uid
            self.responses = list(responses if responses is not None else
                                  [b'{"class":"Steam","title":"ignored"}', b''])
            self.sent=[]
            self.closed=False
        def __enter__(self):
            return self
        def __exit__(self,*args):
            self.closed=True
        def settimeout(self,timeout):
            if not 0 < timeout <= .65:
                raise AssertionError('deadline')
        def connect(self,path):
            if not path.endswith('mock.sock'):
                raise AssertionError('unexpected path')
        def getsockopt(self,*args):
            return struct.pack('3i',999,self.uid,1000)
        def sendall(self,payload):
            self.sent.append(payload)
        def recv(self,n):
            data=self.responses[0]
            if len(data)<=n:
                return self.responses.pop(0)
            self.responses[0]=data[n:]
            return data[:n]

    def test_only_fixed_read_operation_sent_to_local_fixture(self):
        # Replaced real socket fixture with mocked adapter because the cloud
        # cannot create AF_UNIX sockets. No physical compositor test claimed.
        fake=self.FakeSocket()
        with patch.object(ap,'_socket_path',return_value=Path('/runtime/mock.sock')), \
             patch.object(ap.socket,'socket',return_value=fake) as make:
            self.assertEqual(ap.read_focused_class(),'Steam')
            make.assert_called_once_with(socket.AF_UNIX,socket.SOCK_STREAM)
        self.assertEqual(fake.sent,[b'j/activewindow'])
        self.assertTrue(fake.closed)

    def test_different_peer_refused_before_query(self):
        fake=self.FakeSocket(uid=os.getuid()+1)
        with patch.object(ap,'_socket_path',return_value=Path('/runtime/mock.sock')), \
             patch.object(ap.socket,'socket',return_value=fake):
            self.assertRaises(ap.FocusUnavailable,ap.read_focused_class)
        self.assertEqual(fake.sent,[])
        self.assertTrue(fake.closed)

    def test_wire_response_bounded(self):
        fake=self.FakeSocket(responses=[b'X'*(ap.MAX_REPLY+1)])
        with patch.object(ap,'_socket_path',return_value=Path('/runtime/mock.sock')), \
             patch.object(ap.socket,'socket',return_value=fake):
            self.assertRaises(ap.FocusUnavailable,ap.read_focused_class)
        self.assertTrue(fake.closed)


class MonitorTests(unittest.TestCase):
    def wait_for(self, condition, seconds=2):
        until=time.monotonic()+seconds
        while not condition() and time.monotonic()<until:
            time.sleep(.02)
        self.assertTrue(condition())

    def test_monitor_requires_session_opt_in_and_stops(self):
        calls=[]
        def probe():
            calls.append(1);return 'Game'
        monitor=ap.AutoProfileMonitor(reader=probe,interval=.1,debounce=.5)
        try:
            monitor.configure({'Game':binding('FPS')})
            self.assertFalse(monitor.snapshot().enabled);self.assertEqual(calls,[])
            monitor.enable({'Game':binding('FPS',False)})
            self.wait_for(lambda:monitor.snapshot().status=='no_match')
            monitor.configure({'Game':binding('FPS')})
            self.wait_for(lambda:monitor.snapshot().profile=='FPS')
            monitor.disable()
            n=len(calls);time.sleep(.14)
            self.assertEqual(len(calls),n)
            self.assertFalse(monitor.snapshot().enabled)
            self.assertIsNone(monitor.snapshot().profile)
        finally:
            monitor.disable()

    def test_inflight_reply_invalidated_by_new_binding(self):
        started=threading.Event();release=threading.Event()
        def probe():
            started.set();release.wait(.8);return 'Game'
        m=ap.AutoProfileMonitor(reader=probe,interval=.1,debounce=.5)
        try:
            m.enable({'Game':binding('Removed')})
            self.assertTrue(started.wait(.5))
            m.configure({'Game':binding('Replacement')})
            release.set()
            self.wait_for(lambda:m.snapshot().profile=='Replacement')
        finally:
            release.set();m.disable()

    def test_missing_hyprland_and_recovery(self):
        available=threading.Event()
        def probe():
            if not available.is_set():
                raise ap.FocusUnavailable('no compositor')
            return 'Game'
        m=ap.AutoProfileMonitor(reader=probe,interval=.1,debounce=.5)
        try:
            m.enable({'Game':binding('FPS')})
            self.wait_for(lambda:m.snapshot().status=='unavailable')
            self.assertIsNone(m.snapshot().profile)
            available.set()
            self.wait_for(lambda:m.snapshot().profile=='FPS')
        finally:
            m.disable()


if __name__ == '__main__':
    unittest.main()
