"""Mock-only privileged update tests. Never invokes host pkexec, pacman or USB."""
import hashlib,io,json,os,stat,tempfile,unittest
from pathlib import Path
from unittest.mock import patch
import types
import root_update as u

def sha(data):return hashlib.sha256(data).hexdigest()
class Fixture:
    def __init__(self):
        self.tag='v0.1.4';self.rev='2';self.want='0.1.4-2';self.name=u.package_name(self.want)
        self.package=b'synthetic archive bytes; do not execute'
        self.manifest=(sha(self.package)+'  '+self.name+'\n').encode()
        def asset(name,b,i):return dict(id=i,name=name,state='uploaded',size=len(b),digest='sha256:'+sha(b),
            url=u.API+'/releases/assets/'+str(i),browser_download_url=u.asset_url(self.tag,name))
        self.info=dict(id=99,tag_name=self.tag,html_url=u.WEB+'/releases/tag/'+self.tag,
             url=u.API+'/releases/99',draft=False,prerelease=False,
             assets=[asset(self.name,self.package,11),asset('SHA256SUMS',self.manifest,12)])
        self.old='0.1.3-1';self.installed=self.old;self.metadata_version=self.want;self.arch='x86_64'
        self.calls=[];self.events=[];self.requests=[];self.installs=0;self.release_reads=0
        self.replacement=None;self.install_error=False;self.wrong_after=False
    def open(self,url):
        self.requests.append(url)
        if url==u.API+'/releases/latest':
            self.release_reads+=1
            data=self.replacement if self.release_reads>1 and self.replacement is not None else self.info
            return io.BytesIO(json.dumps(data).encode())
        if url==u.asset_url(self.tag,self.name):return io.BytesIO(self.package)
        if url==u.asset_url(self.tag,'SHA256SUMS'):return io.BytesIO(self.manifest)
        raise AssertionError(url)
    def query(self,args):
        self.calls.append(args)
        if args==['-Q','aj159-studio']:return 'aj159-studio '+self.installed+'\n'
        if args[0]=='-Qp':return 'aj159-studio '+self.metadata_version+'\n'
        if args[0]=='-Qip':return 'Architecture : '+self.arch+'\nName : aj159-studio\n'
        raise AssertionError(args)
    def installer(self,p):
        assert p.name==self.name and p.read_bytes()==self.package and not p.is_symlink()
        assert stat.S_IMODE(p.stat().st_mode)==0o600 and stat.S_IMODE(p.parent.stat().st_mode)==0o700
        self.installs+=1
        if self.install_error:raise u.UpdateError('mock failed install')
        if not self.wrong_after:self.installed=self.want
    def progress(self,s,**kw):self.events.append((s,kw))
    def run(self,d,tag=None,rev=None):
        return u.install_release(tag or self.tag,rev or self.rev,opener=self.open,query=self.query,
                    installer=self.installer,progress=self.progress,temp_parent=d)

class RootUpdates(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup);self.d=self.tmp.name;self.f=Fixture()
    def reject(self):
        with self.assertRaises(u.UpdateError):self.f.run(self.d)
        self.assertEqual(self.f.installs,0);self.assertEqual(list(Path(self.d).iterdir()),[])
    def test_success(self):
        self.assertEqual(self.f.run(self.d),self.f.want)
        self.assertEqual(self.f.installs,1);self.assertEqual(self.f.installed,self.f.want)
        self.assertEqual(self.f.events[-1],('complete',{'ok':True,'version':self.f.want}))
        self.assertEqual(self.f.release_reads,2);self.assertEqual(list(Path(self.d).iterdir()),[])
        self.assertEqual([a[0] for a in self.f.calls],['-Q','-Qp','-Qip','-Q','-Q'])
    def test_no_downgrade_or_reinstall(self):
        for old in ('0.1.5-1','0.1.4-2','0.1.4-3'):
            self.f.installed=old
            self.reject();self.assertEqual(self.f.requests,[])
    def test_strict_args_and_versions(self):
        for args in [[],['v0.1.4'],['v0.1.4','2','--noconfirm'],['../x','1'],['v01.1.4','1'],
                     ['v0.1.4','0'],['v0.1.4','-1'],['v0.1.4','02'],['v0.1.4','1/../x'],
                     ['v0.1.4-rc1','2'],['https://github.com/a/b','2'],['--help','1']]:
            with self.assertRaises(u.UpdateError):u.request_version(args)
        self.assertLess(u.version_key('0.1.9-7'),u.version_key('0.1.10-1'))
    def test_wrong_repo_or_tag(self):
        for key,value in [('url','https://api.github.com/repos/other/AJ159-Studio/releases/99'),
                          ('html_url','https://github.com/fake/studio/releases/tag/v0.1.4'),
                          ('tag_name','v0.1.5'),('draft',True),('prerelease',True)]:
            self.f=Fixture();self.f.info[key]=value;self.reject()
    def test_changed_or_duplicate_release(self):
        self.f.info['assets'].append(self.f.info['assets'][0].copy());self.reject()
        self.f=Fixture();self.f.replacement=dict(self.f.info,id=100,url=u.API+'/releases/100')
        self.reject()
    def test_malformed_asset(self):
        for key,value in [('digest',''),('size',u.MAX_PACKAGE+1),('id',True),('state','pending'),
                          ('url','https://api.github.com/repos/evil/repo/releases/assets/11'),
                          ('browser_download_url','https://example.org/package')]:
            self.f=Fixture();self.f.info['assets'][0][key]=value;self.reject()
    def test_manifest_digest_wrong(self):
        self.f.manifest=self.f.manifest.replace(b'  ',b' *');self.reject()
    def test_manifest_disagrees(self):
        self.f.manifest=('f'*64+'  '+self.f.name+'\n').encode()
        self.f.info['assets'][1].update(size=len(self.f.manifest),digest='sha256:'+sha(self.f.manifest))
        self.reject()
    def test_manifest_duplicate(self):
        self.f.manifest*=2
        self.f.info['assets'][1].update(size=len(self.f.manifest),digest='sha256:'+sha(self.f.manifest))
        self.reject()
    def test_package_digest_wrong_size_or_tamper(self):
        for b in (b'',self.f.package+b'x',b'X'+self.f.package[1:]):
            self.f=Fixture();self.f.package=b;self.reject()
    def test_package_identity_and_arch(self):
        self.f.metadata_version='0.0.1-1';self.reject()
        self.f=Fixture();self.f.arch='aarch64';self.reject()
    def test_concurrent_installed_version_changed(self):
        f=self.f;orig=f.query;counter=[0]
        def query(args):
            if args[0]=='-Q':
                counter[0]+=1
                if counter[0]>1:f.installed='0.1.5-1'
            return orig(args)
        f.query=query;self.reject()
    def test_install_failure_or_readback_failure(self):
        for field in ('install_error','wrong_after'):
            self.f=Fixture();setattr(self.f,field,True)
            with self.assertRaises(u.UpdateError):self.f.run(self.d)
            self.assertEqual(self.f.installs,1)
            self.assertFalse(any(x[0]=='complete' for x in self.f.events));self.assertEqual(list(Path(self.d).iterdir()),[])
    def test_unprivileged_main_never_downloads(self):
        with patch.object(u,'root_guard',side_effect=u.UpdateError('denied')),patch.object(u,'install_release') as install,patch.object(u,'emit') as emit:
            self.assertEqual(u.main(['v0.1.4','2']),1);install.assert_not_called()
            self.assertEqual(emit.call_args.args,('error',))
    def test_redirect_rejected_and_asset_allowed(self):
        from urllib.request import Request,HTTPRedirectHandler
        obj=u.SafeRedirect()
        src=Request(u.asset_url('v0.1.4',self.f.name))
        for target in ('http://release-assets.githubusercontent.com/a','https://release-assets.githubusercontent.com.evil/a',
                       'https://evil@objects.githubusercontent.com/a','https://objects.githubusercontent.com:444/a',
                       'file:///tmp/x','https://evil.test/a'):
            with self.assertRaises(u.UpdateError):obj.redirect_request(src,None,302,'',{},target)
        with patch.object(HTTPRedirectHandler,'redirect_request',return_value='ok') as p:
            self.assertEqual(obj.redirect_request(src,None,302,'',{},'https://release-assets.githubusercontent.com/a?sig=x'),'ok');p.assert_called_once()
        with self.assertRaises(u.UpdateError):obj.redirect_request(Request(u.API+'/releases/latest'),None,302,'',{},'https://objects.githubusercontent.com/a')
    def test_fixed_pacman_argv_and_no_timeout_during_transaction(self):
        class Result: returncode=0;stdout='ok'
        seen=[]
        def runner(args,**kw):seen.append((args,kw));return Result()
        self.assertEqual(u.pacman_run(['-Q','aj159-studio'],runner=runner),'ok')
        u.install_transaction(Path('/var/tmp/official-package'),runner=runner)
        self.assertEqual(seen[0][0],['/usr/bin/pacman','-Q','aj159-studio'])
        self.assertEqual(seen[1][0],['/usr/bin/pacman','-U','--noconfirm','--needed','--','/var/tmp/official-package'])
        self.assertNotIn('timeout',seen[1][1]);self.assertEqual(seen[1][1]['env'],u.ENV);self.assertEqual(seen[1][1]['cwd'],'/')
    def test_policy_requires_admin_each_time(self):
        import xml.etree.ElementTree as ET
        file=Path(__file__).resolve().parent.parent/'packaging/io.github.MrQuster.AJ159Studio.update.policy'
        action=ET.parse(file).getroot().find('action')
        self.assertEqual(action.findtext('defaults/allow_any'),'no');self.assertEqual(action.findtext('defaults/allow_inactive'),'no')
        self.assertEqual(action.findtext('defaults/allow_active'),'auth_admin')
        self.assertEqual(action.find('annotate').text,'/usr/lib/aj159-studio/update-helper')
if __name__=='__main__':unittest.main()
