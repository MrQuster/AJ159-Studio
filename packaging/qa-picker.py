"""Real Gtk modal + accepted local path + import + cancel; synthetic media, no HID."""
import sys,os,tempfile,time
from pathlib import Path
p=Path(sys.argv[1]);sys.path[:0]=[str(p/'ui'),str(p/'dock')]
import gi
for name in ('Gtk','Gdk','GdkPixbuf'):gi.require_version(name,'3.0' if name!='GdkPixbuf' else '2.0')
from gi.repository import Gtk,GLib,Gdk,GdkPixbuf,Gio
from PIL import Image
from unittest.mock import patch
import aj159_studio as studio, safe_dialogs
studio.Gtk,studio.GLib,studio.Gdk,studio.GdkPixbuf,studio.Gio=Gtk,GLib,Gdk,GdkPixbuf,Gio
def descendants(w):
 yield w
 if isinstance(w,Gtk.Container):
  for c in w.get_children():yield from descendants(c)
def respond(text=None):
 def tick():
  for d in Gtk.Window.list_toplevels():
   if isinstance(d,Gtk.Dialog) and d.get_visible():
    if text is not None:
     entry=next(w for w in descendants(d) if isinstance(w,Gtk.Entry));entry.set_text(text)
    d.response(Gtk.ResponseType.OK if text is not None else Gtk.ResponseType.CANCEL);return False
  return True
 GLib.timeout_add(120,tick)
with tempfile.TemporaryDirectory() as t:
 os.environ['XDG_CONFIG_HOME']=t
 app=studio.Studio(sim=True);app.win.show_all();app.navigate('dock')
 file=Path(t)/'Выбранный файл.gif';Image.new('RGB',(40,25),'orange').save(file)
 # Exercise real dialogs/app handlers; always run fallback branch regardless of desktop theme availability.
 with patch.object(safe_dialogs,'can_show_system_icons',return_value=False):
  respond(str(file));app.import_media()
  deadline=time.monotonic()+5
  while (not app.media or app.busy) and time.monotonic()<deadline:
   ctx=GLib.MainContext.default()
   while ctx.pending():ctx.iteration(False)
   time.sleep(.02)
  assert app.media and Image.open(app.media).size==(128,128),app.message
  c=app.color_picker();assert isinstance(c,Gtk.Entry);before=app.draft['color'];c.set_text('#bad');assert app.draft['color']==before
  c.set_text('#bb5544');assert app.draft['color']=='#bb5544';c.destroy()
  old=app.media;respond();app.import_media();assert app.media==old and not app.busy
  respond();assert not app.confirm('Проверка','Это тест отмены.')
 app.win.destroy()
print('Real plain GTK path picker selected local Unicode GIF, normalized actual pixels, canceled safely, zero USB operations.')
