import unittest
from unittest.mock import patch
import dpi_stages as d
def state(**options):
    return dict(ok=True,mode='hardware',transport='receiver',model_id=1755,dock_model_id=1759,profile=1,active_slot=1,dpi=1200,dpi_y=1200,stage_write=True,dpi_stages=[[800,800],[1200,1200],[1600,1600]],rate_hz=1000,**options)
class Dpi(unittest.TestCase):
    def test_validated_table(self):
        s=state();self.assertTrue(d.can_edit(s));self.assertEqual(d.stages(s)[2],(1600,1600))
        for item in [dict(s,dpi_stages=[[800,800]]),dict(s,dpi_stages=[[800,800],[1200,1500]]),dict(s,dpi_stages=[[800,800],[1200,1200],[True,1600]]),dict(s,stage_write=False)]:
            self.assertFalse(d.can_edit(item))
    def test_independent_target_and_full_readback(self):
        s=state();a=dict(s,dpi_stages=[[800,800],[1200,1200],[2400,1800]])
        with patch.object(d,'read_device',side_effect=[s,a]),patch.object(d,'cli',return_value=dict(operation='applied',mode='hardware')) as cli:
            self.assertEqual(d.write_stage('/dev/hidraw8',s,2,2400,1800),(a,True))
            cli.assert_called_once_with(['--device','/dev/hidraw8','set','dpi-stage','1755:1759:1:1:3:2:1600:1600:2400:1800','--apply'])
        bad=dict(a,dpi_stages=[[900,800],[1200,1200],[2400,1800]])
        with patch.object(d,'read_device',side_effect=[s,bad]),patch.object(d,'cli',return_value=dict(operation='applied',mode='hardware')):
            self.assertFalse(d.write_stage('/dev/hidraw8',s,2,2400,1800)[1])
    def test_no_write_if_stale_invalid_or_unchanged(self):
        s=state()
        with patch.object(d,'read_device',return_value=dict(s,profile=2)),patch.object(d,'cli') as cli:
            with self.assertRaises(ValueError):d.write_stage('/dev/hidraw8',s,1,2400,1800)
            with self.assertRaises(ValueError):d.write_stage('/dev/hidraw8',s,1,45,1800)
            cli.assert_not_called()
        with patch.object(d,'read_device',return_value=s),patch.object(d,'cli') as cli:
            self.assertTrue(d.write_stage('/dev/hidraw8',s,2,1600,1600)[1]);cli.assert_not_called()
if __name__=='__main__':unittest.main()
