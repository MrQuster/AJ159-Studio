import hashlib
import io
import json
import os
from contextlib import redirect_stdout, redirect_stderr
from pathlib import Path
import tempfile
import unittest
import aj159_update as fw


class PreflightTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(); self.addCleanup(self.tmp.cleanup)
        self.man = Path(self.tmp.name)/'manifest.json'; self.image = Path(self.tmp.name)/'sample.fixture'
        self.image.write_bytes(b'synthetic test data; not any actual device firmware')
        self.m = dict(schema=1, model=fw.PRODUCT, target='mouse', version='fixture-1',
                      size=self.image.stat().st_size, sha256=hashlib.sha256(self.image.read_bytes()).hexdigest())
        self.write()
    def write(self): self.man.write_text(json.dumps(self.m))
    def report(self,t='mouse'): return fw.inspect(t,self.man,self.image)
    def test_mouse_and_dock_separate_and_blocked(self):
        for t in fw.TARGETS:
            with self.subTest(t=t):
                a=fw.status(t); self.assertEqual(a['target'],t); self.assertFalse(a['can_flash']);self.assertFalse(a['device_io']);self.assertIsNone(a['installed_firmware_version'])
    def test_vendor_catalog_snapshot_is_not_firmware_verification(self):
        for t,ids in (('mouse',[1755,2349,3346,3806]),('dock',[1759,2350,3347])):
            r = fw.status(t); a = r['vendor_catalog_snapshot']; self.assertEqual(a['catalog_ids'],ids); self.assertFalse(a['live']); self.assertFalse(r['can_flash']); self.assertEqual(a['result'],'record_not_found_http_500')
    def test_perfect_pair_still_untrusted(self):
        r=self.report();self.assertEqual(r['integrity'],'matches_supplied_manifest_only'); self.assertFalse(r['can_flash']); self.assertEqual(r['vendor_authentication'],'not_established')
    def test_target_mixup(self): self.assertEqual(self.report('dock')['inspection_error'],'declared_model_or_target_mismatch')
    def test_pro_is_not_apex(self): self.m['model']='AJAZZ AJ159 PRO';self.write(); self.assertIn('inspection_error',self.report())
    def test_wrong_hash(self): self.m['sha256']='0'*64;self.write();self.assertEqual(self.report()['integrity'],'mismatch')
    def test_wrong_size(self): self.m['size']+=1;self.write();self.assertEqual(self.report()['integrity'],'mismatch')
    def test_wrong_type(self): self.m['size']=True;self.write();self.assertEqual(self.report()['inspection_error'],'invalid_declared_size')
    def test_wrong_schema_type(self):self.m['schema']=True;self.write();self.assertEqual(self.report()['inspection_error'],'invalid_manifest_schema')
    def test_extra_install_command_not_accepted(self):self.m['install']='ignored';self.write();self.assertIn('inspection_error',self.report())
    def test_duplicate_key_not_accepted(self):self.man.write_text(self.man.read_text()[:-1]+',"target":"mouse"}');self.assertEqual(self.report()['inspection_error'],'duplicate_manifest_key')
    def test_no_device_or_fifo_read(self): self.image.unlink();os.mkfifo(self.image);self.assertEqual(self.report()['inspection_error'],'not_regular_file')
    def test_symlink_refused(self): self.image.unlink(); self.image.symlink_to('/dev/null'); self.assertEqual(self.report()['inspection_error'],'not_regular_file')
    def test_input_cap(self): self.man.write_bytes(b'x'*(fw.MAX_MANIFEST+1));self.assertIn('inspection_error',self.report())
    def test_version_label_cannot_escape_output(self): self.m['version']='line\nbreak';self.write();self.assertEqual(self.report()['inspection_error'],'invalid_version_label')
    def test_no_flash_subcommand(self):
        with self.assertRaises(SystemExit) as raised, redirect_stderr(io.StringIO()): fw.main(['flash'])
        self.assertEqual(raised.exception.code,2)
    def test_cli_status_return(self):
        with redirect_stdout(io.StringIO()) as out: self.assertEqual(fw.main(['status','--target','dock','--json']),0)
        self.assertFalse(json.loads(out.getvalue())['can_flash'])
    def test_cli_check_never_succeeds_as_flash_gate(self):
        with redirect_stdout(io.StringIO()): ret=fw.main(['check','--target','mouse','--manifest',str(self.man),'--image',str(self.image),'--json'])
        self.assertEqual(ret,2)

if __name__=='__main__': unittest.main()
