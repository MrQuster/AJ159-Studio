"""Actual GTK update workflow with fake Polkit/helper. Never executes a process."""
import sys,threading,traceback
from unittest.mock import patch
from gi.repository import GLib
import aj159_studio as s
import app_install,app_updates
import test_app_updates as fixtures

def run():
    errors=[];steps=[];old=s.Studio
    fixture=fixtures.Updates();fixture.setUp();release=app_updates.latest(fixture.opener)
    gate=threading.Event();calls=[]
    def install(r,base,progress):
        calls.append(r.tag)
        for stage in ('checking','downloading','verifying','installing'):
            progress({'stage':stage,**({'received_bytes':1,'total_bytes':2} if stage=='downloading' else {})})
        assert gate.wait(5)
        progress({'stage':'complete'})
        return app_install.Result(True,r.tag[1:]+'-'+str(r.pkgrel),'confirmed',True,0)
    class Flow(old):
        def __init__(self,sim):
            super().__init__(sim);self.win.show_all();GLib.timeout_add(200,self.step,self.start)
        def step(self,f):
            try:f()
            except BaseException:
                errors.append(traceback.format_exc());gate.set();self.request_exit()
            return False
        def later(self,f):GLib.timeout_add(200,self.step,f)
        def start(self):
            self.navigate('updates');self.app_release=release;self.refresh();assert not self.can_install_update();steps.append('demo blocks install')
            self.simulation_instance=False;self.mode='live' # test only; all actual backend and process calls forbidden
            self.auto_enabled=True;self.schedule_auto(1500);assert self.can_install_update()
            self.install_app_update();self.later(self.inflight)
        def inflight(self):
            assert self.update_running and self.busy and self.poll_id is None and not self.auto_enabled and not self.live
            assert self.update_stage=='installing' and self.progress_widget is not None
            steps.append('install phase pauses hardware')
            gate.set();self.later(self.completed)
        def completed(self):
            if self.busy:self.later(self.completed);return
            assert self.update_success and self.restart_required and not self.update_running
            assert self.update_pulse_id is None and self.poll_id is None and not self.can_install_update()
            self.install_app_update();assert len(calls)==1
            steps.append('success requires restart and blocks repeat')
            self.request_exit()
    try:
        with patch.object(app_install,'available',return_value=True),patch.object(app_install,'install_release',side_effect=install),patch.object(s,'cli',side_effect=AssertionError('Physical CLI forbidden')),patch.object(s,'probe_receiver',side_effect=AssertionError('Unexpected polling during update')):
            s.Studio=Flow;r=s.main(['--simulate'])
    finally:s.Studio=old
    if r or errors or len(steps)!=3:print(steps,errors,file=sys.stderr);return 1
    print('GTK update mock:', '; '.join(steps));return 0
if __name__=='__main__':sys.exit(run())
