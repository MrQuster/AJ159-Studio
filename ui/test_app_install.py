"""No subprocess is invoked. Fake helper stdout simulates progress and races."""
import json,io,unittest
from unittest.mock import Mock
from dataclasses import replace
import app_updates as u
import app_install as i
import test_app_updates as fixtures
def event(stage,**fields):return json.dumps(dict(stage=stage,**fields))+'\n'
def fake(lines,code):
    p=Mock();p.stdout=io.StringIO(''.join(lines));p.wait.return_value=code;return Mock(return_value=p)
class Install(unittest.TestCase):
    def setUp(self):
        t=fixtures.Updates();t.setUp();self.release=u.latest(t.opener)
        self.expected=self.release.tag[1:]+'-'+str(self.release.pkgrel)
        self.lines=[event(k) for k in ('checking','downloading','verifying','installing')]+[event('complete',ok=True,version=self.expected)]
    def run_helper(self,lines,code=0,release=None,allowed=True):
        p=fake(lines,code);seen=[]
        r=i.install_release(release or self.release,'ignored',seen.append,popen=p,availability=lambda _:allowed)
        return r,p,seen
    def test_fixed_privileged_command(self):
        r,p,seen=self.run_helper(self.lines)
        self.assertTrue(r.ok);self.assertTrue(r.restart_required);self.assertEqual(r.version,self.expected)
        args=p.call_args.args[0];self.assertEqual(args,['/usr/bin/pkexec','/usr/lib/aj159-studio/update-helper',self.release.tag,str(self.release.pkgrel)])
        self.assertNotIn('shell',p.call_args.kwargs);self.assertEqual(p.call_args.kwargs['cwd'],'/')
        self.assertEqual([e['stage'] for e in seen],list(i.PHASES));p.return_value.wait.assert_called_once()
    def test_unavailable_or_wrong_release(self):
        for release,allowed in ((self.release,False),(replace(self.release,tag='v0.0.0'),True),(replace(self.release,pkgrel=-1),True),(replace(self.release,tag='--evil'),True),(replace(self.release,latest=False),True)):
            r,p,_=self.run_helper([],release=release,allowed=allowed);self.assertFalse(r.ok);p.assert_not_called()
    def test_cancelled_auth(self):
        for code in (126,127):
            r,p,seen=self.run_helper([],code);self.assertFalse(r.ok);self.assertFalse(r.restart_required);self.assertFalse(seen)
    def test_incomplete_install_requires_restart(self):
        r,p,seen=self.run_helper(self.lines[:4]+[event('error',error='pacman error')],1)
        self.assertFalse(r.ok);self.assertTrue(r.restart_required);self.assertEqual(r.message,'pacman error')
    def test_no_success_without_exact_completion(self):
        for lines,code in ((self.lines,1),(self.lines[:4]+[event('complete',ok=True,version='0.0.0-1')],0),([event('complete',ok=True,version=self.expected)],0)):
            r,*_=self.run_helper(lines,code);self.assertFalse(r.ok);self.assertTrue(r.restart_required)
    def test_download_progress_bounded(self):
        lines=self.lines[:2]+[event('downloading',received_bytes=2,total_bytes=4),event('downloading',received_bytes=9,total_bytes=4)]+self.lines[2:]
        r,p,seen=self.run_helper(lines);self.assertTrue(r.ok);self.assertEqual(seen[2]['received_bytes'],2);self.assertNotIn('received_bytes',seen[3])
    def test_stderr_not_shown_as_progress(self):
        r,p,seen=self.run_helper(['polkit message\n','\x1b[1munknown\n']+self.lines)
        self.assertTrue(r.ok);self.assertEqual(len(seen),5)
if __name__=='__main__':unittest.main()
