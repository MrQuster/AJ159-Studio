import hashlib, io, json, tempfile, unittest
from pathlib import Path
import app_updates as u
class Updates(unittest.TestCase):
 def setUp(self):
  self.pkg=b'synthetic package fixture; not executable'
  self.name='aj159-studio-0.3.1-1-x86_64.pkg.tar.zst'
  self.sums=(hashlib.sha256(self.pkg).hexdigest()+'  '+self.name+'\n').encode()
  def a(id,name,data):return dict(id=id,name=name,state='uploaded',size=len(data),digest='sha256:'+hashlib.sha256(data).hexdigest(),url=u.API+'/releases/assets/'+str(id),browser_download_url=u.asset_url('v0.3.1',name))
  self.data=dict(id=93,tag_name='v0.3.1',draft=False,prerelease=False,body='Release notes',html_url=u.WEB+'/releases/tag/v0.3.1',url=u.API+'/releases/93',assets=[a(1,self.name,self.pkg),a(2,'SHA256SUMS',self.sums)])
  self.requests=[]
 def opener(self,url):
  self.requests.append(url)
  if url==u.API+'/releases/latest':return io.BytesIO(json.dumps(self.data).encode())
  if url==u.asset_url('v0.3.1',self.name):return io.BytesIO(self.pkg)
  if url==u.asset_url('v0.3.1','SHA256SUMS'):return io.BytesIO(self.sums)
  raise AssertionError(url)
 def test_exact_verified_download(self):
  r=u.latest(self.opener)
  with tempfile.TemporaryDirectory() as d:
   f=Path(d)/self.name
   self.assertEqual(u.download(r,f,opener=self.opener,architecture=lambda:True),f)
   self.assertEqual(f.read_bytes(),self.pkg)
   with self.assertRaises(u.UpdateError):u.download(r,f,opener=self.opener,architecture=lambda:True)
   self.assertEqual(f.read_bytes(),self.pkg)
   self.assertEqual(list(Path(d).iterdir()),[f])
 def test_arch_and_downgrade(self):
  r=u.latest(self.opener)
  self.assertFalse(u.parse_release(self.data,installed='0.3.2').latest)
  self.assertFalse(u.parse_release(self.data,installed='0.3.1').latest)
  with self.assertRaises(u.UpdateError):u.download(r,'irrelevant',opener=self.opener,architecture=lambda:False)
 def test_wrong_publisher(self):
  for field in ('url','html_url','tag_name'):
   with self.subTest(field=field),self.assertRaises(u.UpdateError):u.parse_release(dict(self.data,**{field:'https://example.org'}))
  self.data['assets'][0]['browser_download_url']='https://example.org/package'
  with self.assertRaises(u.UpdateError):u.latest(self.opener)
 def test_bad_manifest_and_wrong_digest(self):
  r=u.latest(self.opener)
  with tempfile.TemporaryDirectory() as d:
   f=Path(d)/self.name
   self.sums=self.sums.replace(b'  ',b' *') # same byte count, altered digest
   with self.assertRaises(u.UpdateError):u.download(r,f,opener=self.opener,architecture=lambda:True)
   self.assertFalse(f.exists())
   self.sums=self.sums.replace(b' *',b'  '); self.pkg=self.pkg[:-1]+b'X'
   with self.assertRaises(u.UpdateError):u.download(r,f,opener=self.opener,architecture=lambda:True)
   self.assertEqual(list(Path(d).iterdir()),[])
 def test_changed_release_refused(self):
  r=u.latest(self.opener)
  self.data['id']=94;self.data['url']=u.API+'/releases/94'
  with tempfile.TemporaryDirectory() as d:
   with self.assertRaises(u.UpdateError):u.download(r,Path(d)/self.name,opener=self.opener,architecture=lambda:True)
   self.assertFalse(any(Path(d).iterdir()))
 def test_checksum_and_ambiguous_asset(self):
  with self.assertRaises(u.UpdateError):u.checksum_for(self.sums*2,self.name)
  self.data['assets'].append(self.data['assets'][0])
  with self.assertRaises(u.UpdateError):u.latest(self.opener)
if __name__=='__main__':unittest.main()
