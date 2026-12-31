"""GUI smoke on an existing display. No real USB, profiles, or persistent changes."""
import sys
import gi
gi.require_version('Gtk','3.0')
from gi.repository import GLib
import aj159_studio as s
def run():
 seen=[]; errors=[]; original=s.Studio
 class Spy(original):
  def __init__(self,sim):
   super().__init__(sim); self.win.show_all()
   def traverse():
    try:
     for page,_,_ in s.PAGES:
      self.navigate(page); assert self.content.get_children(); seen.append(page)
     self.draft['dpi']=2450;self.apply('dpi')
     assert self.simstate['dpi']==2450 and self.mode=='demo' and not self.live
     assert self.path is None
    except BaseException as e:errors.append(repr(e))
    self.win.destroy();return False
   GLib.timeout_add(190,traverse)
 s.Studio=Spy
 try:ret=s.main(['--simulate'])
 finally:s.Studio=original
 if ret:return ret
 if errors or len(seen)!=6:print(errors,seen,file=sys.stderr);return 1
 print('GTK smoke: all six tabs opened, demo apply verified, no hardware.');return 0
if __name__=='__main__':sys.exit(run())
