"""Plain GTK fallback for restricted desktops whose system icon loader cannot start.
No loader security settings are changed. Imports/exports are local filesystem only.
"""
from functools import lru_cache
from pathlib import Path
import stat

@lru_cache(maxsize=4)
def can_show_system_icons(probe):
    from gi.repository import GdkPixbuf,GLib
    try:
        return bool(GdkPixbuf.Pixbuf.new_from_file_at_scale(str(probe),16,16,True))
    except (GLib.Error,OSError,ValueError):return False

def question(parent,title,detail,affirm,yes):
    from gi.repository import Gtk
    d=Gtk.Dialog(title=title,transient_for=parent,modal=True)
    d.add_buttons('Отмена',Gtk.ResponseType.CANCEL,affirm,yes);d.set_default_response(Gtk.ResponseType.CANCEL)
    body=d.get_content_area();body.set_border_width(16);body.set_spacing(8)
    label=Gtk.Label(label=detail,xalign=0);label.set_line_wrap(True);label.set_max_width_chars(66);body.add(label)
    body.show_all()
    try:return d.run()==yes
    finally:d.destroy()

def path_dialog(parent,title,*,save=False,suggested='',extensions=()):
    """Used only when the real desktop picker cannot render. Never creates or writes a file."""
    from gi.repository import Gtk
    d=Gtk.Dialog(title=title,transient_for=parent,modal=True);d.set_default_size(550,160)
    d.add_buttons('Отмена',Gtk.ResponseType.CANCEL,'Сохранить' if save else 'Открыть',Gtk.ResponseType.OK)
    d.set_default_response(Gtk.ResponseType.OK)
    body=d.get_content_area();body.set_border_width(16);body.set_spacing(10)
    hint=Gtk.Label(label='Системный диалог выбора файлов недоступен. Вставьте полный путь к файлу.',xalign=0);hint.set_line_wrap(True);body.add(hint)
    e=Gtk.Entry();e.set_placeholder_text('~/Downloads/…');e.get_accessible().set_name('Путь к файлу');e.set_activates_default(True);body.add(e)
    if save and suggested:e.set_text(str(Path.home()/'Downloads'/Path(suggested).name))
    error=Gtk.Label(xalign=0);error.set_line_wrap(True);body.add(error);body.show_all();e.grab_focus()
    try:
        while d.run()==Gtk.ResponseType.OK:
            try:
                text=e.get_text().strip()
                if not text or len(text)>4096:raise ValueError('Укажите локальный путь к файлу.')
                p=Path(text).expanduser()
                if not p.is_absolute():raise ValueError('Нужен полный путь, например ~/Downloads/photo.png.')
                if save:
                    if not p.parent.is_dir():raise ValueError('Папка назначения не найдена.')
                    if p.exists() or p.is_symlink():
                        if p.is_symlink() or not stat.S_ISREG(p.stat().st_mode):raise ValueError('Нельзя заменить этот объект.')
                        if not question(d,'Заменить файл?',str(p),'Заменить',Gtk.ResponseType.YES):continue
                elif not p.is_file():raise ValueError('Файл не найден.')
                return str(p)
            except (ValueError,OSError,RuntimeError) as exc:error.set_text(str(exc))
        return None
    finally:d.destroy()
