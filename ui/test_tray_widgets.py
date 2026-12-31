"""Real GTK visibility and shutdown smoke. Fake tray, backend always rejected.

Run in an existing display or isolated Xvfb; no actual USB, no real profile edits.
"""
import sys, threading, traceback
from unittest.mock import patch
import gi
gi.require_version('Gtk','3.0')
from gi.repository import GLib
import aj159_studio as s
import studio_tray

class FakeTray:
    available_default=True
    instances=[]
    def __init__(self,on_show,on_exit,on_available,icon,connection=None):
        self.available=self.available_default;self.stopped=False;self.on_show=on_show;self.on_exit=on_exit;self.changed=on_available
        self.instances.append(self)
    def stop(self):self.stopped=True

def run():
    errors=[];stages=[];original=s.Studio
    class Lifecycle(original):
        def __init__(self,sim):
            super().__init__(sim);self.gate=threading.Event()
            GLib.timeout_add(200,self.guard,self.start)
        def guard(self,f):
            try:f()
            except BaseException:
                errors.append(traceback.format_exc());self.gate.set()
                self.request_exit()
            return False
        def later(self,f):GLib.timeout_add(100,self.guard,f)
        def start(self):
            assert self.win.get_visible() and self.tray_ready
            self.win.close();self.later(self.hide1)
        def hide1(self):
            assert self.hidden and not self.win.get_visible() and not self.closed
            stages.append('close hides');self.tray.on_show();self.later(self.open1)
        def open1(self):
            assert not self.hidden and self.win.get_visible()
            stages.append('tray restores');self.win.close();self.later(self.hide2)
        def hide2(self):
            assert self.hidden and not self.win.get_visible()
            self.application.activate();self.later(self.activate_restore)
        def activate_restore(self):
            assert not self.hidden and self.win.get_visible()
            stages.append('activation restores');self.win.close();self.later(self.host_loss)
        def host_loss(self):
            assert self.hidden and not self.win.get_visible()
            self.tray.available=False;self.tray.changed(False);self.later(self.exit_busy)
        def exit_busy(self):
            assert not self.hidden and self.win.get_visible()
            # Artificial pending work and timer; no HID paths or CLI invoked.
            stages.append('host loss restores')
            self.mode='live';self.auto_enabled=True;self.schedule_auto(1000);assert self.poll_id is not None
            self.busywork(lambda:self.gate.wait(2),lambda *_:errors.append('finish callback should not run during exit'))
            assert self.busy
            self.tray.on_exit()
            assert self.exiting and not self.closed and self.poll_id is None and self.worker is not None
            self.busywork(lambda:errors.append('work after exit'),lambda *_:None)
            stages.append('exit cancels timers and waits for worker')
            GLib.timeout_add(50,lambda:(self.gate.set(),False)[1])
        def close(self,*a):
            assert self.worker is None and not self.busy
            stages.append('worker joined before close')
            super().close(*a)
    class NoTray(original):
        def __init__(self,sim):
            super().__init__(sim);GLib.timeout_add(200,self.finish)
        def finish(self):
            if self.tray_ready:errors.append('fake watcher unexpectedly available')
            self.win.close();return False
        def close(self,*a):
            stages.append('no tray exits')
            super().close(*a)
    class PreferenceOff(original):
        def __init__(self,sim):
            super().__init__(sim);GLib.timeout_add(200,self.finish)
        def finish(self):
            self.hide_on_close=False;self.win.close();return False
        def close(self,*a):
            stages.append('disabled preference exits')
            super().close(*a)
    try:
        with patch.object(studio_tray,'Tray',FakeTray),patch.object(s,'cli',side_effect=AssertionError('Physical CLI forbidden')),patch.object(s,'probe_receiver',side_effect=AssertionError('Probe after shutdown forbidden')):
            s.Studio=Lifecycle;FakeTray.available_default=True
            assert s.main(['--simulate'])==0
            s.Studio=NoTray;FakeTray.available_default=False
            assert s.main(['--simulate'])==0
            s.Studio=PreferenceOff;FakeTray.available_default=True
            assert s.main(['--simulate'])==0
    finally:s.Studio=original
    if errors or len(stages)!=8 or not all(t.stopped for t in FakeTray.instances):
        print(stages,errors,file=sys.stderr);return 1
    print('GTK tray lifecycle:', '; '.join(stages));return 0
if __name__=='__main__':sys.exit(run())
