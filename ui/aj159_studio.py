#!/usr/bin/env python3
"""AJ159 Studio • Native GTK 3 shell. No shell commands and no automatic writes."""
from __future__ import annotations
import argparse, importlib, json, os, shutil, stat, subprocess, sys, tempfile, threading
from pathlib import Path
from studio_model import (DEFAULT,RATES,BUTTONS,ACTIONS,KEYS,checked,save_profile,load_profiles,
                          cli,eligible_devices,read_device,write_setting,sync_clock,node,dock_status,probe_receiver,reconnect_delay,load_tray_preference,save_tray_preference)
import app_updates
import app_install
import dpi_stages
from media_library import MediaLibrary
from auto_profiles import AutoProfileMonitor, load_bindings, save_bindings, validate_binding
from studio_battery import load_battery_preference, save_battery_preference
BASE=Path(__file__).resolve().parent
PAGES=(('overview','Обзор','input-mouse-symbolic'),('sensor','Сенсор','input-gaming-symbolic'),
       ('dock','Док и экран','video-display-symbolic'),('buttons','Назначения','input-keyboard-symbolic'),
       ('profiles','Профили','folder-symbolic'),('firmware','Диагностика','dialog-information-symbolic'),('updates','Обновления','software-update-available-symbolic'))
NAMES={'middle':'Колесо (нажатие)','back':'Боковая · назад','forward':'Боковая · вперёд'}
LABELS={'default':'По умолчанию','middle':'Средний клик','back':'Назад','forward':'Вперёд','dpi_cycle':'Следующий DPI','macro':'Локальный макрос'}
def arguments(argv=None):
    a=argparse.ArgumentParser(description='AJ159 Studio: нативная панель Linux для мыши и дока')
    a.add_argument('--simulate',action='store_true',help='изолированное демо: без доступа к USB')
    a.add_argument('--self-test',action='store_true',help='проверить модель профиля без экрана и USB'); return a.parse_args(argv)
def main(argv=None):
    args=arguments(argv)
    if args.self_test:
        assert checked(DEFAULT)['dpi']==1600 and not eligible_devices({'devices':[]})
        print('AJ159 Studio: model OK'); return 0
    try:
        global Gtk,Gdk,GdkPixbuf,GLib,Gio
        import gi
        gi.require_version('Gtk','3.0'); gi.require_version('Gdk','3.0'); gi.require_version('GdkPixbuf','2.0')
        from gi.repository import Gtk,Gdk,GdkPixbuf,GLib,Gio
        if not Gtk.init_check(None)[0]:
            print('Нет графического сеанса. Запусти из Wayland/X11.',file=sys.stderr); return 2
    except (ImportError,ValueError) as exc:
        print('Для окна нужны gtk3 и python-gobject: '+str(exc),file=sys.stderr); return 2
    css=Gtk.CssProvider(); css.load_from_path(str(BASE/'style.css'))
    Gtk.StyleContext.add_provider_for_screen(Gdk.Screen.get_default(),css,Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION)
    # The session singleton restores the window even when hidden. Demo is separate.
    app=Gtk.Application(application_id='io.github.MrQuster.AJ159StudioDemo' if args.simulate else 'io.github.MrQuster.AJ159Studio',
                        flags=Gio.ApplicationFlags.NON_UNIQUE if args.simulate else Gio.ApplicationFlags.FLAGS_NONE)
    instance=[]
    def activate(application):
        if instance:instance[0].restore();return
        w=Studio(args.simulate);w.application=application;application.add_window(w.win)
        instance.append(w);w.win.show_all();w.start_tray()
    app.connect('activate',activate)
    return app.run([sys.argv[0]])
def box(v=False,n=8):
    return Gtk.Box(orientation=Gtk.Orientation.VERTICAL if v else Gtk.Orientation.HORIZONTAL,spacing=n)
def cls(w,name): w.get_style_context().add_class(name); return w
def text(s,kind=None,wrap=False):
    w=Gtk.Label(label=str(s),xalign=0,yalign=.5)
    w.set_line_wrap(wrap); w.set_line_wrap_mode(2)
    if wrap: w.set_max_width_chars(78)
    return cls(w,kind) if kind else w
def add(p,w,grow=False): p.pack_start(w,grow,grow,0); return w
def button(label,fun=None,style=None):
    b=Gtk.Button.new_with_label(label)
    if style: cls(b,style)
    if fun: b.connect('clicked',lambda *_:fun())
    else: b.set_sensitive(False)
    return b
def combo(items,current=None):
    c=Gtk.ComboBoxText()
    from gi.repository import Pango
    for cell in c.get_cells():
        if isinstance(cell,Gtk.CellRendererText):cell.set_property('ellipsize',Pango.EllipsizeMode.END);cell.set_property('width-chars',14);cell.set_property('max-width-chars',24)
    for k,v in items: c.append(str(k),str(v))
    if current is not None: c.set_active_id(str(current))
    return c
def clear(w):
    for child in w.get_children(): w.remove(child)
def prepare_dock_asset(path,tmp,dock):
    """Pin the file selected in the chooser for preview, offline validation and later upload.

    GIF is a display preview only; photos retain their original RGB information for
    the dock's RGB565 conversion. An edited external path never changes a pending send.
    """
    directory=Path(tempfile.mkdtemp(dir=tmp,prefix='media-'))
    try:
        source=directory/'source';preview=directory/'preview.gif'
        # O_NONBLOCK prevents a special-file chooser input from stalling the worker.
        with os.fdopen(os.open(path,os.O_RDONLY|os.O_NONBLOCK),'rb') as src:
            st=os.fstat(src.fileno())
            if not stat.S_ISREG(st.st_mode) or not 0<st.st_size<=dock.MAX_FILE:
                raise ValueError('Нужен обычный файл размером до 32 МиБ.')
            with source.open('xb') as out:
                left=dock.MAX_FILE
                while True:
                    data=src.read(min(1024*1024,left+1))
                    if not data:break
                    if len(data)>left:raise ValueError('Файл превышает 32 МиБ.')
                    out.write(data);left-=len(data)
        info=dock.prepare_media(source,preview)
        try:dock.simulate_transfer(source,slot=1)
        except ValueError as e:
            msg=str(e)
            if 'max 20' in msg:info['can_adapt']=True;msg='Для дока сократи анимацию до 20 кадров.'
            elif 'delay' in msg:info['can_adapt']=True;msg='Для дока средняя длительность кадра должна быть не больше 255 мс.'
            elif 'black' in msg:msg='Полностью чёрное изображение не содержит области для передачи.'
            info['transfer_error']='Только предпросмотр. '+msg
        return str(directory),str(source),str(preview),info
    except BaseException:
        shutil.rmtree(directory,ignore_errors=True);raise
def adapt_dock_animation(preview,tmp,dock):
    """Build an explicitly requested, reduced copy; still run the ordinary preflight.

    Work on the already normalized 128px preview, not the external source path.
    Keep the endpoints and distribute frame selection over the whole clip. Delays
    may shorten to the device field limit. Never send or modify the original.
    """
    from PIL import Image
    with tempfile.TemporaryDirectory(dir=tmp,prefix='reduce-') as stage:
        clip=Path(stage)/'adapted.gif'
        with Image.open(preview,formats=('GIF',)) as im:
            total=im.n_frames
            if im.size!=(128,128) or not 2<=total<=dock.MAX_FRAMES:raise ValueError('Для адаптации нужен сохранённый предпросмотр анимации.')
            count=min(total,dock.MAX_TRACE_FRAMES)
            picks=[round(i*(total-1)/(count-1)) for i in range(count)]
            frames=[];delays=[];loop=im.info.get('loop')
            for i in range(total):
                im.seek(i)
                if i in picks:
                    frames.append(im.convert('RGB'));delays.append(0)
                delays[-1]+=max(10,int(im.info.get('duration',100) or 100))
            durations=[min(250,max(10,round(ms/10)*10)) for ms in delays]
            kwargs={'loop':loop} if loop is not None else {}
            frames[0].save(clip,format='GIF',save_all=True,append_images=frames[1:],duration=durations,disposal=1,**kwargs)
        result=prepare_dock_asset(clip,tmp,dock)
        if result[3].get('transfer_error'):
            shutil.rmtree(result[0],ignore_errors=True);raise ValueError('Не удалось адаптировать файл. Попробуй более короткую анимацию.')
        result[3]['adapted_from']=total
        return result
def load_dock_preview(path):
    """Decode *our prepared* 128×128 GIF, never the full-resolution selected file.
    No GTK loader subprocess is involved; cap decoded RGB pixels at 5.625 MiB.
    """
    from PIL import Image
    frames=[]
    with Image.open(path,formats=('GIF',)) as im:
        if im.size!=(128,128):raise ValueError('Неожиданный размер предпросмотра.')
        loop=im.info.get('loop')
        for i in range(121):
            try:im.seek(i)
            except EOFError:break
            if i==120 or im.size!=(128,128):raise ValueError('Предпросмотр превышает лимит.')
            rgb=im.convert('RGB')
            pixels=GdkPixbuf.Pixbuf.new_from_bytes(GLib.Bytes.new(rgb.tobytes()),GdkPixbuf.Colorspace.RGB,False,8,128,128,384)
            frames.append((pixels,max(10,min(655350,int(im.info.get('duration') or 100)))))
    if not frames:raise ValueError('Пустой предпросмотр.')
    return frames,(None if loop==0 else min(65536,1+(loop or 0)))

def visible_dock_preview(frames,plays):
    """Run frame updates only for a mapped widget; immediately cancel on unmap.
    Widgets can be replaced when the device refreshes. Keep no timer referencing
    an old page, hidden window or finished application.
    """
    widget=Gtk.Image.new_from_pixbuf(frames[0][0]);widget.get_accessible().set_name('Предпросмотр экрана дока')
    if len(frames)==1:return widget
    # GObject weak reference follows the native widget even if PyGObject
    # temporarily releases the Python wrapper while it is owned by GTK.
    ref=widget.weak_ref()
    state={'idx':0,'passes':0,'timer':0,'finished':False}
    def stop(*_):
        timer=state['timer'];state['timer']=0
        if timer:GLib.source_remove(timer)
    def schedule(*_):
        w=ref()
        if w is not None and w.get_mapped() and not state['finished'] and not state['timer']:
            state['timer']=GLib.timeout_add(frames[state['idx']][1],tick)
    def tick():
        state['timer']=0;w=ref()
        if w is None or not w.get_mapped():return False
        i=state['idx']+1
        if i==len(frames):
            state['passes']+=1
            if plays is not None and state['passes']>=plays:
                state['finished']=True;return False
            i=0
        state['idx']=i;w.set_from_pixbuf(frames[i][0]);schedule();return False
    widget.connect('map',schedule);widget.connect('unmap',stop);widget.connect('destroy',stop)
    return widget


def shell_icon(kind, size):
    """Original instrument-glyph set. Render to memory without theme/loader services."""
    from PIL import Image,ImageDraw
    scale=4; im=Image.new('RGBA',(24*scale,24*scale));d=ImageDraw.Draw(im)
    ink=(193,203,215,255);accent=(235,181,104,255)
    def pts(values):return tuple(round(v*scale) for v in values)
    def line(v,color=ink,w=1.6):d.line(pts(v),fill=color,width=round(w*scale),joint='curve')
    def box(v,r=2):d.rounded_rectangle(pts(v),radius=round(r*scale),outline=ink,width=round(1.6*scale))
    def dot(v,c=accent):d.ellipse(pts(v),fill=c)
    if kind=='input-mouse-symbolic':
        box((6.4,2,17.6,22),5.2);line((12,3,12,11),accent)
    elif kind=='input-gaming-symbolic':
        d.ellipse(pts((4,4,20,20)),outline=ink,width=round(1.6*scale));dot((10,10,14,14));line((12,1,12,5));line((19,12,23,12));line((12,19,12,23));line((1,12,5,12))
    elif kind=='video-display-symbolic':
        box((2,4,22,18));line((8,21,16,21));line((12,18,12,21));line((5,14,8,10,11,12,14,8,19,9),accent,1.2)
    elif kind=='input-keyboard-symbolic':
        box((1,5,23,19));line((4,9,8,9));line((10,9,14,9));line((16,9,20,9));line((4,13,7,13));line((9,13,19,13),accent)
    elif kind=='folder-symbolic':
        line((2,18,2,5,9,5,12,8,21,8,21,18,2,18));line((6,13,16,13),accent)
    elif kind=='software-update-available-symbolic':
        line((12,2,12,14),accent);line((7,10,12,15,17,10),accent);line((3,15,3,20,21,20,21,15))
    elif kind=='image-x-generic-symbolic':
        box((2,3,22,21));dot((6,7,9,10));line((3,18,9,13,13,16,17,11,21,15))
    else:
        d.ellipse(pts((3,3,21,21)),outline=ink,width=round(1.6*scale));line((12,11,12,17),accent);dot((11,7,13,9))
    n=40 if size==Gtk.IconSize.DIALOG else 24 if size==Gtk.IconSize.LARGE_TOOLBAR else 16
    im=im.resize((n,n),Image.Resampling.LANCZOS)
    px=GdkPixbuf.Pixbuf.new_from_bytes(GLib.Bytes.new(im.tobytes()),GdkPixbuf.Colorspace.RGB,True,8,n,n,n*4)
    return Gtk.Image.new_from_pixbuf(px)

def integer_field(low,high,step,initial,title):
    # GTK's stock spin CSS uses icon-theme loader requests even on a purely
    # numerical control. Use a native, accessible editable field; ↑/↓ step.
    e=Gtk.Entry();e.set_input_purpose(Gtk.InputPurpose.DIGITS);e.set_width_chars(len(str(high))+1)
    e.set_max_length(len(str(high)));e.set_text(str(initial));e.get_accessible().set_name(title)
    e.set_tooltip_text(f'{low}–{high}, шаг {step}. Стрелки вверх и вниз меняют значение.')
    def value():
        t=e.get_text().strip()
        if not t.isascii() or not t.isdecimal():return None
        n=int(t)
        return n if low<=n<=high and (n-low)%step==0 else None
    def key(_,event):
        if event.keyval not in (Gdk.KEY_Up,Gdk.KEY_Down):return False
        n=value();n=initial if n is None else n
        e.set_text(str(max(low,min(high,n+(step if event.keyval==Gdk.KEY_Up else -step)))));return True
    e.connect('key-press-event',key)
    return e,value

class Studio:
    def __init__(self,sim=False):
        self.win=Gtk.Window(title='AJ159 Studio');self.win.set_default_size(1020,710);icon=self.art('app-icon.svg',64,64)
        if icon is not None:self.win.set_icon(icon.get_pixbuf())
        self.win.set_size_request(680,460); self.win.connect('destroy',self.close); self.win.connect('delete-event',self.before_close)
        self.mode='demo' if sim else 'live'; self.active=None; self.busy=False; self.closed=False
        self.simulation_instance=sim; self.application=None; self.tray=None; self.tray_ready=False; self.hidden=False; self.exiting=False; self.worker=None
        self.hide_on_close=True; self.battery_enabled=False
        self.focus_monitor=AutoProfileMonitor();self.focus_timer=None;self.focus_label=None;self.focus_load_button=None
        if not sim:
            try:self.hide_on_close=load_tray_preference()
            except (ValueError,OSError):self.hide_on_close=False
            try:self.battery_enabled=load_battery_preference()
            except (ValueError,OSError):self.battery_enabled=False
        self.path=None; self.nodes=[]; self.state=None; self.dock_state=None; self.page='overview'
        self.auto_enabled=not sim; self.poll_id=None; self.failures=0; self.dialog_depth=0; self.transfer_busy=False
        self.app_release=None;self.update_message='Проверка не выполнялась.'
        self.update_running=False;self.restart_required=False;self.update_success=False;self.update_stage='';self.update_fraction=None;self.update_pulse_id=None;self.progress_widget=None;self.update_progress_label=None
        self.draft=checked(DEFAULT); self.profile='Новый профиль'; self.valid_profiles={}
        self.image_source=None; self.media=None; self.media_payload=None; self.media_dir=None; self.media_info=None; self.tmp=tempfile.TemporaryDirectory(prefix='aj159-ui-')
        self.library=None;self.library_open=False;self.library_page=0;self.library_faves=False;self.library_items=[];self.library_count=0;self.library_warning=''
        self.fw={}; self.message='Можно менять параметры примера. Устройство не используется.' if sim else 'Поиск совместимого USB-приёмника…'
        self.simstate=dict(dpi=1200,dpi_y=1200,dpi_stages=[[400,400],[800,800],[1200,1200],[1600,1600],[3200,3200],[6400,6400]],stage_write=True,active_slot=2,rate_hz=1000,profile=1,battery_pct=73,mode='simulated',lod=0,angle=0,debounce=4,ripple=0)
        if sim:self.draft['dpi']=self.simstate['dpi']
        root=cls(box(True,0),'bg'); self.win.add(root)
        body=add(root,box(False,0),True)
        rail=add(body,cls(box(True,0),'rail')); rail.set_size_request(163,-1)
        brand=add(rail,cls(box(False,9),'brand-row'))
        brand_image=self.art('app-icon.svg',37,37)
        if not brand_image:brand_image=shell_icon('input-mouse-symbolic',Gtk.IconSize.LARGE_TOOLBAR)
        add(brand,brand_image); lockup=add(brand,box(True,1))
        add(lockup,text('AJ159','brand'));add(lockup,text('STUDIO','wordmark'))
        self.menu={}
        for k,t,i in PAGES:
            label={'overview':'УСТРОЙСТВО','buttons':'БИБЛИОТЕКА','firmware':'ПРИЛОЖЕНИЕ'}.get(k)
            if label:add(rail,cls(text(label),'rail-group'))
            b=Gtk.Button(); layout=box(False,11); icon=shell_icon(i,Gtk.IconSize.MENU)
            add(layout,icon); add(layout,text(t)); b.add(layout); b.get_accessible().set_name(t)
            b.connect('clicked',lambda _,name=k:self.navigate(name));add(rail,cls(b,'nav'));self.menu[k]=b
        add(rail,box(),True)
        options=Gtk.MenuButton(); options.set_label('Параметры  ▾')
        options.get_accessible().set_name('Меню приложения');add(rail,cls(options,'options'))
        pop=Gtk.Popover.new(options);prefs=cls(box(True,5),'pop-panel');pop.add(prefs)
        def close_pop(fn):
            def call():
                pop.popdown();fn()
            return call
        self.mode_btn=add(prefs,button('Деморежим',close_pop(self.toggle_mode)))
        self.auto_btn=add(prefs,button('Автоподключение',close_pop(self.toggle_auto)))
        add(prefs,button('Поведение окна…',close_pop(self.settings_dialog)))
        add(prefs,Gtk.Separator());add(prefs,button('Выйти полностью',close_pop(self.request_exit)))
        prefs.show_all();options.set_popover(pop)
        workspace=add(body,box(True,0),True)
        toolbar=add(workspace,cls(box(False,8),'toolbar'))
        add(toolbar,text('AJ159 APEX','product-code'));add(toolbar,text('/','slash'))
        self.location=add(toolbar,text('Обзор','location'),True)
        self.indicator=add(toolbar,text('','link-state'))
        self.scroll=Gtk.ScrolledWindow();self.scroll.set_policy(Gtk.PolicyType.NEVER,Gtk.PolicyType.AUTOMATIC);add(workspace,self.scroll,True)
        self.content=box(True,16); self.content.set_border_width(22);self.scroll.add(self.content)
        bar=add(workspace,cls(box(False,9),'footer'))
        add(bar,shell_icon('dialog-information-symbolic',Gtk.IconSize.MENU))
        self.status=add(bar,text(self.message,'status',True),True); self.refresh()
        if not sim:self.schedule_auto(150)
    def start_tray(self):
        if self.closed or self.exiting or self.tray is not None:return
        try:
            from studio_tray import Tray
            connection=self.application.get_dbus_connection() if self.application else None
            self.tray=Tray(self.restore,self.request_exit,self.tray_changed,BASE/'tray.svg',connection=connection)
            self.tray_changed(self.tray.available);self.publish_battery()
        except (ImportError,GLib.Error,RuntimeError):self.tray_changed(False)
    def publish_battery(self,*,fresh=False,clear=False):
        if self.tray is not None and hasattr(self.tray,'set_battery'):
            state=self.state if fresh and not clear and self.mode=='live' else None
            self.tray.set_battery(state,enabled=self.battery_enabled,demo=self.mode=='demo',
                                  connected=bool(not clear and self.path and (self.state or self.dock_state)),path=self.path)
    def tray_changed(self,available):
        self.tray_ready=bool(available)
        if not available and self.hidden and not self.exiting:
            self.restore();self.notice('Трей недоступен. Окно восстановлено.')
    def restore(self):
        if self.closed:return
        self.hidden=False; self.win.show_all();self.win.deiconify();self.win.present()
    def settings_dialog(self):
        if self.busy or self.exiting:return
        dlg=Gtk.Dialog(title='Параметры окна',transient_for=self.win,modal=True)
        dlg.add_buttons('Выйти полностью',Gtk.ResponseType.REJECT,'Отмена',Gtk.ResponseType.CANCEL,'Сохранить',Gtk.ResponseType.OK)
        dlg.set_default_response(Gtk.ResponseType.OK)
        content=dlg.get_content_area();content.set_spacing(9);content.set_border_width(16)
        chk=Gtk.CheckButton.new_with_label('Скрывать окно в системный трей при закрытии')
        chk.set_active(self.hide_on_close);add(content,chk)
        battery=Gtk.CheckButton.new_with_label('Показывать заряд мыши в значке трея');battery.set_active(self.battery_enabled);add(content,battery)
        add(content,text('Использует только текущие данные штатного опроса. При потере связи значение устаревает.','fine',True))
        add(content,text('Системный трей доступен.' if self.tray_ready else 'Хост системного трея не обнаружен. Закрытие завершает программу.','muted',True))
        add(content,text('Щелчок по значку или повторный запуск открывает окно. «Выйти полностью» останавливает программу и фоновый опрос.','fine',True))
        if self.simulation_instance:add(content,text('В деморежиме параметр не сохраняется.','fine',True))
        dlg.show_all();self.dialog_depth+=1
        try:response=dlg.run();hide=chk.get_active();battery_on=battery.get_active()
        finally:self.dialog_depth-=1;dlg.destroy()
        if response==Gtk.ResponseType.REJECT:self.request_exit()
        elif response==Gtk.ResponseType.OK:
            try:
                if not self.simulation_instance:save_tray_preference(hide);save_battery_preference(battery_on)
                if self.battery_enabled!=battery_on:self.battery_enabled=battery_on;self.publish_battery(clear=True)
                self.hide_on_close=hide;self.notice('Параметр окна сохранён.' if not self.simulation_instance else 'Параметр демо изменён.')
            except OSError as e:self.notice('Не удалось сохранить параметр: '+str(e))
    def before_close(self,*a):
        if self.closed or self.exiting:return True
        if self.hide_on_close and self.tray_ready:
            self.hidden=True;self.win.hide()
        else:self.request_exit()
        return True
    def request_exit(self):
        if self.closed or self.exiting:return
        self.exiting=True;self.cancel_poll();self.cancel_update_pulse();self.stop_focus_monitor()
        if self.busy:
            self.restore();self.notice('Дожидаюсь завершения системного обновления перед выходом.' if self.update_running else 'Завершаю текущую операцию и полностью выхожу. Не отключай устройство.')
            self.win.set_sensitive(False)
        else:self.finish_exit()
    def finish_exit(self):
        if self.closed:return
        self.cancel_poll()
        if self.tray is not None:self.tray.stop();self.tray=None
        self.win.destroy()
    def close(self,*a):
        if self.closed:return
        self.exiting=True;self.closed=True;self.cancel_poll();self.cancel_update_pulse();self.stop_focus_monitor()
        if self.tray is not None:self.tray.stop();self.tray=None
        self.tmp.cleanup()
        if self.application is not None:self.application.quit()
        elif Gtk.main_level():Gtk.main_quit()
    def notice(self,s):
        self.message=str(s); self.status.set_text(self.message)
    def busywork(self,worker,done):
        if self.closed or self.exiting or self.restart_required:return
        if self.busy: self.notice('Текущая операция ещё не завершена.'); return
        self.busy=True; self.mode_btn.set_sensitive(False); self.auto_btn.set_sensitive(False)
        def run():
            try: result,err=worker(),None
            except Exception as e: result,err=None,str(e)
            def finish():
                if not self.closed:
                    if self.worker is not None:self.worker.join();self.worker=None
                    self.busy=False
                    if self.exiting:self.finish_exit()
                    else:
                        self.mode_btn.set_sensitive(not self.simulation_instance);self.auto_btn.set_sensitive(self.mode=='live')
                        done(result,err)
                return False
            GLib.idle_add(finish)
        self.worker=threading.Thread(target=run,daemon=False);self.worker.start()
    def navigate(self,p):
        if p not in self.menu or ((self.update_running or self.restart_required) and p!='updates'):return
        self.page=p;self.refresh();self.scroll.get_vadjustment().set_value(0)
    @staticmethod
    def art(name,width,height):
        try:
            pix=GdkPixbuf.Pixbuf.new_from_file_at_scale(str(BASE/name),width,height,True)
            img=Gtk.Image.new_from_pixbuf(pix);return img
        except (GLib.Error,OSError):
            try:
                from PIL import Image
                with Image.open((BASE/name).with_suffix('.png')) as src: image=src.convert('RGBA')
                image.thumbnail((width,height),Image.Resampling.LANCZOS)
                pix=GdkPixbuf.Pixbuf.new_from_bytes(GLib.Bytes.new(image.tobytes()),GdkPixbuf.Colorspace.RGB,True,8,image.width,image.height,image.width*4)
                return Gtk.Image.new_from_pixbuf(pix)
            except (ValueError,OSError,GLib.Error):return None
    def cancel_poll(self):
        if self.poll_id is not None:
            GLib.source_remove(self.poll_id); self.poll_id=None
    def schedule_auto(self,delay=None):
        self.cancel_poll()
        if self.closed or self.exiting or self.update_running or self.restart_required or self.mode!='live' or not self.auto_enabled:return
        def tick():
            self.poll_id=None
            if self.closed or self.exiting:return False
            if self.busy or self.dialog_depth:
                self.schedule_auto(1000)
            else:self.probe(automatic=True)
            return False
        self.poll_id=GLib.timeout_add(delay if delay is not None else reconnect_delay(self.failures,bool(self.state and self.dock_state)),tick)
    def toggle_auto(self):
        if self.busy or self.update_running or self.restart_required or self.mode!='live':return
        self.auto_enabled=not self.auto_enabled
        self.failures=0
        self.notice('Автоподключение включено.' if self.auto_enabled else 'Автоподключение отключено. Текущий сеанс можно завершить вручную.')
        self.refresh(); self.schedule_auto(100)
    def disconnect(self):
        if self.busy:return
        self.auto_enabled=False; self.cancel_poll(); self.state=None; self.dock_state=None;self.publish_battery(clear=True)
        self.notice('Отключено от настроек устройства. Автоподключение приостановлено.'); self.refresh()
    def toggle_mode(self):
        if self.busy or self.update_running or self.restart_required or self.simulation_instance or self.exiting:return
        self.cancel_poll()
        self.mode='live' if self.mode=='demo' else 'demo'
        self.stop_focus_monitor();self.publish_battery(clear=True)
        self.state=None; self.dock_state=None; self.path=None; self.nodes=[]; self.failures=0; self.auto_enabled=self.mode=='live'
        self.notice('Деморежим: USB не используется.' if self.mode=='demo' else 'Демо отключено. Поиск приёмника.')
        self.refresh(); self.schedule_auto(100)
    def discover(self):
        if self.closed or self.exiting or self.mode!='live' or self.busy:return
        self.notice('Ищу совместимые приёмники…')
        def finish(result,err):
            self.nodes=[] if err else eligible_devices(result)
            if not any(d['path']==self.path for d in self.nodes):
                self.path=self.nodes[0]['path'] if len(self.nodes)==1 else None
                self.state=None; self.dock_state=None;self.publish_battery(clear=True)
            self.notice(err or ('Выбери приёмник и нажми «Подключить».' if self.nodes else 'Совместимый приёмник не найден.'))
            self.refresh()
        self.busywork(lambda:cli(['discover']),finish)
    def probe(self,automatic=False):
        if self.closed or self.exiting or self.mode!='live' or self.busy:return
        previous=self.path
        if not automatic and not node(previous):return
        if not automatic or not (self.state or self.dock_state):self.notice('Читаю состояние приёмника…')
        old=(self.nodes,self.path,self.state,self.dock_state)
        def done(obj,err):
            if err:
                self.nodes=[]; self.path=None; self.state=None; self.dock_state=None
                self.failures+=1; self.notice(err)
            else:
                self.nodes=obj['nodes'];self.path=obj['path'];self.state=obj['state'];self.dock_state=obj['dock']
                self.failures=0 if self.state and self.dock_state else self.failures+1
                if self.state and self.dock_state:status='Мышь и док доступны.'
                elif self.state:status='Мышь доступна. Док: '+str(obj.get('dock_error') or 'не подтверждён')
                elif self.dock_state:status='Док доступен. Мышь: '+str(obj.get('mouse_error') or 'не подключена')
                elif self.nodes and not self.path:status='Выбери один из совместимых приёмников.'
                else:status=(obj.get('mouse_error') or obj.get('dock_error') or 'Ожидаю совместимый приёмник.')
                if not automatic or old!=(self.nodes,self.path,self.state,self.dock_state):self.notice(status)
            same_dock=bool(self.path and self.path==old[1] and self.dock_state and old[3] and self.dock_state.get('dock_model_id')==old[3].get('dock_model_id'))
            self.publish_battery(fresh=True,clear=not bool(self.path and (self.state or same_dock)))
            # Don't rebuild inactive settings forms every time battery telemetry changes.
            current=(self.nodes,self.path,self.state,self.dock_state)
            old_nodes,old_path,old_mouse,old_dock=old
            relevant=(old_path!=self.path or bool(old_mouse)!=bool(self.state) or old_dock!=self.dock_state)
            if self.page=='sensor':
                trim=lambda d:{k:v for k,v in (d or {}).items() if k!='battery_pct'}
                relevant=relevant or trim(old_mouse)!=trim(self.state)
            if not automatic or (self.page=='overview' and old!=current) or relevant:self.refresh()
            self.schedule_auto()
        self.busywork(lambda:probe_receiver(previous,only_selected=not automatic),done)
    def connect(self):self.probe()
    def toggle_device(self,cb):
        if self.busy:return
        new=cb.get_active_id()
        if new!=self.path:
            self.path=new; self.state=None; self.dock_state=None;self.publish_battery(clear=True); self.refresh();self.schedule_auto(150)
    @property
    def live(self):return bool(not self.update_running and not self.restart_required and self.mode=='live' and self.state and self.path)
    @property
    def dock_live(self):return bool(not self.update_running and not self.restart_required and self.mode=='live' and self.dock_state and self.path)
    def apply(self,field,selected=None):
        if self.busy:return
        val=self.draft[field] if selected is None else selected
        name={'dpi':'DPI','rate':'частоту опроса','lod':'LOD','angle':'коррекцию угла','debounce':'антидребезг','ripple':'сглаживание'}[field]
        if self.mode=='demo':
            self.simstate['rate_hz' if field=='rate' else field]=val
            if field=='dpi':
                self.simstate['dpi_y']=val;self.simstate['dpi_stages'][self.simstate['active_slot']]=[val,val]
            self.notice(f'В примере установлено {val}. На устройство ничего не отправлялось.'); self.refresh(); return
        if not self.live:return
        detail=f'Устройство: {self.path}. '+('В активной ступени изменятся обе оси X и Y.' if field=='dpi' else 'Изменится одна настройка активного профиля.')+' Остальные настройки черновика не отправляются.'
        if not self.confirm(f'Изменить {name} на {val}?',detail) or self.busy:return
        path=self.path; prior=self.state
        def done(res,err):
            if path!=self.path:return
            if err:self.state=None; self.notice('Не подтверждено. Прочитай состояние заново: '+err)
            else:
                self.state,verified=res
                self.notice('Настройка подтверждена повторным чтением.' if verified else 'Отправлено, но новое значение не подтверждено.')
            self.publish_battery(fresh=True,clear=err is not None);self.refresh()
        self.busywork(lambda:write_setting(path,field,val,prior),done)
    def refresh(self):
        self.progress_widget=None;self.update_progress_label=None
        self.focus_label=None;self.focus_load_button=None
        clear(self.content)
        for k,b in self.menu.items():
            b.set_sensitive(not (self.update_running or self.restart_required) or k=='updates')
            if k==self.page:cls(b,'active')
            else:b.get_style_context().remove_class('active')
        self.mode_btn.set_label('Демо · без USB' if self.simulation_instance else ('Выйти из демо' if self.mode=='demo' else 'Деморежим'));self.mode_btn.set_sensitive(not self.simulation_instance and not self.busy and not self.update_running and not self.restart_required)
        self.auto_btn.set_label('Автоподкл.: вкл.' if self.auto_enabled else 'Автоподкл.: выкл.');self.auto_btn.set_sensitive(self.mode=='live' and not self.busy and not self.update_running and not self.restart_required)
        self.location.set_text(next(label for name,label,_ in PAGES if name==self.page))
        name=('Деморежим' if self.mode=='demo' else
              'Мышь и док подключены' if self.live and self.dock_live else 'Мышь подключена' if self.live else
              'Док подключён' if self.dock_live else 'Нет соединения')
        self.indicator.set_text('●  '+name);context=self.indicator.get_style_context()
        for state in ('sim','online','offline'): context.remove_class(state)
        context.add_class('sim' if self.mode=='demo' else 'online' if self.live or self.dock_live else 'offline')
        getattr(self,'show_'+self.page)(); self.content.show_all()
    def heading(self,title,subtitle):
        group=add(self.content,box(True,5));add(group,text(title,'title',True));add(group,text(subtitle,'muted',True))
    def panel(self,title=None,note=None):
        p=add(self.content,cls(box(True,8),'panel'))
        if title:add(p,text(title,'subhead',True))
        if note:add(p,text(note,'muted',True))
        return p
    def line(self,p,label,w,desc=None):
        r=add(p,cls(box(False,12),'row-item'));col=add(r,box(True,3),True);add(col,text(label,'field',True))
        if desc:add(col,text(desc,'fine',True))
        add(r,w);return r
    def show_overview(self):
        read=self.simstate if self.mode=='demo' else (self.state or {})
        self.heading('AJ159 Apex','Мышь и док-станция')
        deck=add(self.content,cls(box(False,16),'deck'))
        plate=add(deck,cls(box(True,3),'plate'),True)
        add(plate,text('AJAZZ   /   APEX','figure-id'))
        illustration=self.art('instrument.svg',280,159)
        if illustration:
            illustration.get_accessible().set_name('Иллюстрация: мышь AJ159 Apex и док-станция')
            add(plate,illustration,True)
        else:
            add(plate,shell_icon('input-mouse-symbolic',Gtk.IconSize.DIALOG),True)
        readout=add(deck,cls(box(True,0),'readout'),True)
        add(readout,text('ПОКАЗАТЕЛИ','eyebrow'))
        for key,label,unit in [('dpi','Чувствительность','DPI'),('rate_hz','Частота опроса','Гц'),('battery_pct','Заряд мыши','%')]:
            r=add(readout,cls(box(False,8),'reading'));add(r,text(label,'fine'),True)
            v=read.get(key);add(r,text('—' if v is None else f'{v} {unit}','value'))
        p=self.panel('Активный профиль')
        slot=read.get('active_slot')
        data=[('Профиль мыши',read.get('profile')),('Ступень DPI',slot+1 if type(slot) is int else None),
              ('Оси X / Y',f"{read['dpi']} / {read['dpi_y']}" if read.get('dpi') is not None and read.get('dpi_y') is not None else None)]
        stats=add(p,box(False,10));stats.set_homogeneous(True)
        for label,v in data:
            vbox=add(stats,box(True,4),True);add(vbox,text(label,'fine',True));add(vbox,text('—' if v is None else str(v),'metric'))
        actions=add(p,box(False,7));add(actions,button('Настроить сенсор',lambda:self.navigate('sensor'),'accent'));add(actions,button('Экран дока',lambda:self.navigate('dock')))
        p=self.panel('Подключение')
        if self.mode=='demo':
            add(p,text('Демонстрационный приёмник. Реальные показатели появятся при подключении совместимого устройства.','muted',True))
        else:
            cb=combo([(d['path'],d['path']+' · '+str(d['pid'])+' / '+str(d['revision'])) for d in self.nodes],self.path)
            cb.get_accessible().set_name('USB-приёмник');cb.connect('changed',self.toggle_device)
            if self.nodes:add(p,cb)
            else:add(p,text('Подключи приёмник по USB. При нескольких устройствах появится список для выбора.','muted',True))
            r=add(p,box(False,8));add(r,button('Найти приёмник',self.discover))
            if self.live or self.dock_live:add(r,button('Отключить',self.disconnect))
            elif self.path:add(r,button('Подключить',self.connect,'accent'))
    def show_sensor(self):
        self.heading('Сенсор','Измени нужный параметр. Остальные настройки останутся без изменений.')
        read=self.simstate if self.mode=='demo' else (self.state or {})
        values=dpi_stages.stages(read)
        p=self.panel('Ступени чувствительности','Выбери ступень для редактирования. Активная ступень самой мыши не переключается.')
        if values:
            active=read['active_slot']
            idx=min(max(0,getattr(self,'selected_stage',active)),len(values)-1)
            header=add(p,box(False,8))
            add(header,text('СТУПЕНЬ','eyebrow'));add(header,text('X / Y · DPI','eyebrow'),True)
            table=add(p,box(True,3))
            for i,(x,y) in enumerate(values):
                line=add(table,box(False,8));lab=f'{i+1:02d}';b=button(lab,lambda n=i:self.choose_stage(n));b.get_accessible().set_name(f'Редактировать ступень {i+1}')
                if i==idx:cls(b,'accent')
                add(line,b);add(line,text(f'{x} / {y}' if dpi_stages.valid_dpi(x) and dpi_stages.valid_dpi(y) else 'Не подтверждено','mono'),True)
                if i==active:add(line,text('Активная','fine'))
            if not (dpi_stages.can_edit(read) and (self.live or self.mode=='demo')):
                add(p,text('Значения доступны только для чтения: совместимость записи ступеней не подтверждена.','muted',True))
            else:
                x,y=values[idx]
                # The local draft follows the active slot only if the user loads a profile.
                seed=getattr(self,'profile_dpi_seed',None)
                if seed is not None and idx==active:x=y=seed
                add(p,Gtk.Separator())
                editor=add(p,box(True,6));row=add(editor,box(False,8));add(row,text(f'Редактирование · {idx+1:02d}','field'),True)
                lock=Gtk.CheckButton.new_with_label('Связать оси');lock.set_active(x==y);add(row,lock)
                row=add(editor,box(False,8));add(row,text('X'));xfield,xval=integer_field(50,42000,50,x,'DPI по оси X');add(row,xfield,True)
                add(row,text('Y'));yfield,yval=integer_field(50,42000,50,y,'DPI по оси Y');add(row,yfield,True)
                def lock_changed(*_):
                    yfield.set_sensitive(not lock.get_active())
                    if lock.get_active():yfield.set_text(xfield.get_text())
                lock.connect('toggled',lock_changed);xfield.connect('changed',lambda *_:lock_changed() if lock.get_active() else None);lock_changed()
                def submit():
                    a=xval();b=a if lock.get_active() else yval()
                    if a is None or b is None:self.notice('DPI: введи число от 50 до 42000 с шагом 50.');return
                    self.apply_stage(read,idx,a,b)
                add(editor,text('Диапазон 50–42 000 DPI, шаг 50. Изменяется только выбранная ступень. Независимые оси и неактивные ступени проверены в симуляции, но не на физической мыши.','fine',True))
                add(editor,button('Применить в демо' if self.mode=='demo' else 'Записать ступень…',submit,'accent')).set_halign(Gtk.Align.START)
        else:
            add(p,text('Сначала подключи мышь, чтобы прочитать фактические ступени.','muted',True))
            spin,val=integer_field(50,42000,50,self.draft['dpi'],'DPI черновика')
            spin.connect('changed',lambda *_:self.draft.update(dpi=val()) if val() is not None else None)
            self.line(p,'Локальное значение DPI',spin,'Сохраняется в профиле; не записывается в устройство.')
        p=self.panel('Частота опроса')
        rate=combo([(n,f'{n} Гц') for n in RATES],self.draft['rate'])
        rate.get_accessible().set_name('Частота опроса');rate.connect('changed',lambda q:self.draft.update(rate=int(q.get_active_id())) if q.get_active_id() else None)
        group=box(False,6);add(group,rate);action=button('В демо' if self.mode=='demo' else 'Применить',lambda:self.apply('rate'))
        action.get_accessible().set_name('Применить: Частота опроса');action.set_sensitive(self.mode=='demo' or self.live);add(group,action)
        actual=read.get('rate_hz');self.line(p,'Частота опроса',group,'Сейчас: '+(f'{actual} Гц' if actual is not None else 'не прочитано')+' · 125–8000 Гц')
        q=self.panel('Трекинг и отклик')
        for key,label,opts in [
            ('lod','Высота отрыва · LOD',[(0,'Низкая'),(1,'Средняя'),(2,'Высокая')]),
            ('angle','Коррекция угла',[(0,'Выкл.'),(1,'Вкл.')]),
            ('debounce','Антидребезг кнопок',[(n,f'{n} мс') for n in range(2,11)]),
            ('ripple','Сглаживание сенсора',[(0,'Выкл.'),(1,'Вкл.')])]:
            actual=read.get(key); names=dict(opts)
            if type(actual) is int and actual in names and (self.live or self.mode=='demo'):
                c=combo(opts,actual); row=box(False,6);add(row,c)
                c.get_accessible().set_name(label)
                action=add(row,button('В демо' if self.mode=='demo' else 'Применить',lambda k=key,w=c:self.apply(k,int(w.get_active_id()))))
                action.get_accessible().set_name('Применить: '+label)
                self.line(q,label,row,'Сейчас: '+names[actual])
            else:self.line(q,label,text('Не подтверждено','muted'))
        self.line(q,'Энергопотребление',text('Не поддерживается','muted'))
    def choose_stage(self,index):
        self.selected_stage=index;self.refresh()
    def apply_stage(self,read,index,x,y):
        if self.busy or self.closed or self.exiting or not all(dpi_stages.valid_dpi(v) for v in (x,y)):return
        pairs=dpi_stages.stages(read)
        if not dpi_stages.can_edit(read) or not 0<=index<len(pairs):return
        if self.mode=='demo':
            self.simstate['dpi_stages'][index]=[x,y]
            if self.simstate['active_slot']==index:self.simstate.update(dpi=x,dpi_y=y)
            if self.simstate['active_slot']==index:self.draft['dpi']=x;self.profile_dpi_seed=None
            self.notice('Ступень изменена в демо. Устройство не используется.');self.refresh();return
        if not self.live:return
        try:
            if dpi_stages.snapshot(self.state)!=dpi_stages.snapshot(read):self.notice('Ступени изменились. Прочитай состояние заново.');return
        except ValueError as e:self.notice(str(e));return
        if pairs[index]==(x,y):self.notice('Эти значения уже установлены.');return
        detail=f'Ступень {index+1}: X/Y {pairs[index][0]}/{pairs[index][1]} → {x}/{y}. Приёмник {self.path}. Будут перепроверены все считанные ступени. Не отключай мышь. Новая функция проверена только в симуляции.'
        if not self.confirm('Записать ступень DPI?',detail) or self.busy:return
        path=self.path
        def done(res,err):
            if self.path!=path:return
            if err:self.state=None;self.notice('Не подтверждено. Прочитай состояние заново: '+err)
            else:
                self.state,verified=res
                if verified and read['active_slot']==index:self.draft['dpi']=x;self.profile_dpi_seed=None
                self.notice('Ступень подтверждена повторным чтением.' if verified else 'Отправлено, но чтение не подтвердило значения. Не повторяй автоматически.')
            self.publish_battery(fresh=True,clear=err is not None)
            self.refresh()
        self.busywork(lambda:dpi_stages.write_stage(path,read,index,x,y),done)
    def show_buttons(self):
        self.heading('Назначения','Черновик на компьютере. Назначения и макросы не записываются в мышь.')
        p=self.panel('Колесо и боковые кнопки')
        for key in BUTTONS:
            c=combo([(k,LABELS[k]) for k in ACTIONS],self.draft['mapping'][key]); c.get_accessible().set_name(NAMES[key]);self.line(p,NAMES[key],c)
            c.connect('changed',lambda w,k=key:self.draft['mapping'].update({k:w.get_active_id()}) if w.get_active_id() else None)
        p=self.panel('Макрос','Каждый шаг: нажать и отпустить клавишу, затем выдержать паузу.')
        self.macro_rows=add(p,box(True,3));self.render_steps()
        entry=add(p,box(False,7));key=add(entry,combo([(k,k) for k in KEYS],'A'));key.get_accessible().set_name('Клавиша макроса')
        pause,pause_value=integer_field(0,5000,10,50,'Пауза после шага, мс');add(entry,pause);add(entry,text('мс','fine'))
        def append():
            if len(self.draft['macro'])>=64:self.notice('Лимит: 64 шага.');return
            n=pause_value()
            if n is None:self.notice('Пауза: введи от 0 до 5000 мс с шагом 10.');return
            self.draft['macro'].append([key.get_active_id(),n]);self.render_steps()
        add(entry,button('Добавить шаг',append))
        add(p,button('К сохранению профиля',lambda:self.navigate('profiles'))).set_halign(Gtk.Align.START)
    def render_steps(self):
        clear(self.macro_rows)
        def remove_step(i):
            if 0<=i<len(self.draft['macro']):self.draft['macro'].pop(i);self.render_steps()
        for i,(key,delay) in enumerate(self.draft['macro']):
            row=add(self.macro_rows,cls(box(False,9),'step'))
            add(row,text(f'{i+1:02d}','fine'));add(row,text(key,'mono'),True);add(row,text(f'{delay} мс','fine'))
            remove=button('Убрать',lambda ix=i:remove_step(ix));remove.get_accessible().set_name(f'Убрать шаг {i+1}');add(row,remove)
        if not self.draft['macro']:add(self.macro_rows,text('Шагов пока нет. Выбери клавишу и задержку ниже.','fine',True))
        self.macro_rows.show_all()
    def show_profiles(self):
        self.heading('Профили','Пресеты хранятся на этом компьютере. Загрузка заполняет редактор, но не меняет настройки мыши.')
        p=self.panel('Сохранить текущий черновик')
        name=Gtk.Entry();name.get_accessible().set_name('Имя локального профиля'); name.set_text(self.profile); name.set_max_length(48); name.set_placeholder_text('Имя профиля'); add(p,name)
        def save():
            try:
                nameval=name.get_text().strip()
                if nameval in load_profiles() and not self.confirm('Заменить локальный профиль?',nameval):return
                save_profile(nameval,self.draft); self.profile=nameval; self.notice('Профиль сохранён на компьютере.'); self.refresh()
            except (OSError,ValueError) as e:self.notice('Не удалось сохранить: '+str(e))
        self.line(p,'DPI / частота',text(f"{self.draft['dpi']}   /   {self.draft['rate']} Гц",'mono'))
        self.line(p,'Цвет подсветки (локальный)',self.color_picker())
        save_button=add(p,button('Сохранить профиль',save,'accent'));save_button.set_halign(Gtk.Align.START)
        p=self.panel('Библиотека профилей')
        try: profiles=load_profiles()
        except (ValueError,OSError) as e:add(p,text('Файл профилей не удалось прочитать. Он не изменён: '+str(e),'muted',True)); profiles={}
        if not profiles:add(p,text('Пока нет сохранённых профилей.','muted'))
        else:
            select=combo([(k,k) for k in sorted(profiles)],self.profile if self.profile in profiles else sorted(profiles)[0])
            select.get_accessible().set_name('Сохранённые локальные профили')
            def load():
                key=select.get_active_id()
                if key and self.confirm('Заменить текущий черновик?',key):
                    self.draft=checked(profiles[key]); self.profile_dpi_seed=self.draft['dpi']; self.profile=key; self.notice('Профиль загружен в черновик. Записи на мышь не было.'); self.refresh()
            row=add(p,box(False,7)); add(row,select,True); add(row,button('Загрузить в редактор',load))
        self.show_game_profiles(profiles)
    def stop_focus_monitor(self):
        if self.focus_timer is not None:
            GLib.source_remove(self.focus_timer);self.focus_timer=None
        self.focus_monitor.disable()
    def focus_tick(self):
        if self.closed or self.exiting or self.restart_required:
            self.focus_timer=None;self.focus_monitor.disable();return False
        if self.focus_label is not None:
            snap=self.focus_monitor.snapshot()
            message=snap.detail or {'disabled':'Подбор отключён.','waiting':'Ожидаю активное окно…','no_match':'Нет подходящей привязки.','unavailable':'Hyprland недоступен.','matched':'Профиль найден.'}.get(snap.status,'')
            if snap.profile:message=f'{snap.app_class or "Приложение"} → {snap.profile}'+(' (последнее совпадение)' if snap.retained else '')
            self.focus_label.set_text(message)
            if self.focus_load_button is not None:self.focus_load_button.set_sensitive(bool(not self.busy and not self.restart_required and snap.profile and snap.status=='matched'))
        return True
    def show_game_profiles(self,profiles):
        p=self.panel('Профили приложений','Hyprland: подбирает сохранённый профиль по точному классу активного окна. Настройки мыши сами не изменяются.')
        try:bindings=load_bindings() if not self.simulation_instance else getattr(self,'demo_bindings',{})
        except (ValueError,OSError) as e:add(p,text(str(e),'muted',True));return
        snap=self.focus_monitor.snapshot()
        enabled=Gtk.CheckButton.new_with_label('Подбирать профиль по классу активного окна');enabled.set_active(snap.enabled);enabled.set_sensitive(self.mode=='live' and not self.simulation_instance)
        add(p,enabled)
        self.focus_label=add(p,text('','muted',True));self.focus_load_button=add(p,button('Загрузить предложенный профиль',self.load_suggested_profile));self.focus_load_button.set_halign(Gtk.Align.START)
        def toggled(w):
            if w.get_active():
                try:
                    self.focus_monitor.enable(bindings)
                    if self.focus_timer is None:self.focus_timer=GLib.timeout_add(950,self.focus_tick)
                except (ValueError,RuntimeError) as e:self.notice(str(e));w.set_active(False)
            else:self.stop_focus_monitor()
            self.focus_tick()
        enabled.connect('toggled',toggled)
        self.focus_tick()
        if not profiles:
            add(p,text('Сначала сохрани локальный профиль, чтобы создать привязку.','fine',True));return
        if bindings:
            sel=combo([(app,f"{app} → {v['profile']}"+('' if v['enabled'] else ' (откл.)')) for app,v in sorted(bindings.items())],sorted(bindings)[0])
            sel.get_accessible().set_name('Привязки приложений')
            self.line(p,'Сохранённые привязки',sel)
            row=add(p,box(False,8))
            def change_binding(remove):
                key=sel.get_active_id()
                if not key:return
                data=dict(bindings)
                if remove:
                    if not self.confirm('Удалить привязку?',key):return
                    del data[key]
                else:data[key]=dict(data[key],enabled=not data[key]['enabled'])
                self.store_bindings(data)
            add(row,button('Вкл. / выкл.',lambda:change_binding(False)));add(row,button('Удалить',lambda:change_binding(True)))
        klass=Gtk.Entry();klass.set_placeholder_text('Например, steam_app_730');klass.set_max_length(128);klass.get_accessible().set_name('Точный класс приложения');add(p,klass)
        choice=combo([(n,n) for n in sorted(profiles)],sorted(profiles)[0]);choice.get_accessible().set_name('Профиль для приложения')
        self.line(p,'Локальный профиль',choice)
        binding_enabled=Gtk.CheckButton.new_with_label('Включить эту привязку');add(p,binding_enabled)
        def save():
            try:
                key,item=validate_binding(klass.get_text().strip(),choice.get_active_id(),binding_enabled.get_active())
                if key in bindings and not self.confirm('Заменить привязку?',key):return
                self.store_bindings(dict(bindings,**{key:item}))
            except (ValueError,OSError) as e:self.notice(str(e))
        add(p,button('Сохранить привязку',save)).set_halign(Gtk.Align.START)
        add(p,text('Класс окна можно посмотреть командой hyprctl clients. Учитываются только привязки, которые ты сохранил.','fine',True))
    def store_bindings(self,data):
        try:
            if self.simulation_instance:self.demo_bindings=data
            else:save_bindings(data)
            self.focus_monitor.configure(data);self.notice('Привязки сохранены.');self.refresh()
        except (ValueError,OSError) as e:self.notice(str(e))
    def load_suggested_profile(self):
        snap=self.focus_monitor.snapshot()
        if snap.status!='matched' or not snap.profile:return
        try:
            value=load_profiles().get(snap.profile)
            if value is None:self.notice('Сохранённый профиль больше не найден.');return
            if self.busy or self.exiting or self.restart_required:return
            if not self.confirm('Заменить локальный черновик?',snap.profile+' · настройки мыши не меняются.'):return
            if load_profiles().get(snap.profile)!=value:self.notice('Сохранённый профиль изменился. Выбери его заново.');return
            # Revalidate the recommendation after the modal before changing local state.
            current=self.focus_monitor.snapshot()
            if current.profile!=snap.profile or current.app_class!=snap.app_class:
                self.notice('Активное приложение изменилось. Сначала выбери профиль заново.');return
            self.draft=checked(value);self.profile=snap.profile;self.profile_dpi_seed=self.draft['dpi']
            self.notice('Предложенный профиль загружен только в редактор.');self.navigate('sensor')
        except (ValueError,OSError) as e:self.notice(str(e))
    def color_picker(self):
        from safe_dialogs import can_show_system_icons
        if not can_show_system_icons(BASE/'app-icon.svg'):
            import re
            e=Gtk.Entry();e.set_width_chars(8);e.set_max_length(7);e.set_text(self.draft['color'])
            e.set_tooltip_text('Цвет локального профиля, формат #RRGGBB');e.get_accessible().set_name('Цвет локального профиля в формате #RRGGBB')
            def changed(w):
                v=w.get_text();valid=bool(re.fullmatch(r'#[0-9A-Fa-f]{6}',v))
                if valid:self.draft['color']=v.lower();w.get_style_context().remove_class('error')
                else:w.get_style_context().add_class('error')
            e.connect('changed',changed);return e
        c=Gtk.ColorButton();c.get_accessible().set_name('Образец цвета локального профиля'); val=Gdk.RGBA(); val.parse(self.draft['color']); c.set_rgba(val); c.set_use_alpha(False)
        def update(w):
            rgb=w.get_rgba(); self.draft['color']='#'+''.join(f'{round(255*i):02X}' for i in (rgb.red,rgb.green,rgb.blue))
        c.connect('color-set',update); return c
    def confirm(self,title,explain):
        from safe_dialogs import question
        self.dialog_depth+=1
        try:return question(self.win,title,explain,'Продолжить',Gtk.ResponseType.YES)
        finally:self.dialog_depth-=1

    def show_dock(self):
        self.heading('Экран дока','Подготовь фото или анимацию, затем отправь на подключённый док.')
        p=self.panel('Медиатека')
        row=add(p,box(False,16))
        frame=cls(box(True,0),'screen-preview');frame.set_size_request(142,142);add(row,frame)
        if self.media:
            try:
                if getattr(self,'_cached_preview_key',None)!=self.media:
                    self._cached_preview_key=None;self._cached_preview=None
                    self._cached_preview=load_dock_preview(self.media);self._cached_preview_key=self.media
                add(frame,visible_dock_preview(*self._cached_preview),True)
            except (OSError,ValueError,GLib.Error):add(frame,text('Не удалось прочитать предпросмотр','fine',True),True)
        else:add(frame,shell_icon('image-x-generic-symbolic',Gtk.IconSize.DIALOG),True)
        info=add(row,box(True,5),True);add(info,text('ПРЕДПРОСМОТР  /  128 × 128','eyebrow',True))
        label=text(Path(self.image_source).name if self.image_source else 'Файл не выбран','subhead',True)
        label.set_line_wrap_mode(2);add(info,label)
        if self.media_info:
            if self.media_info.get('adapted_from'):add(info,text('Адаптированная копия','fine'))
            add(info,text(f"{self.media_info['format']}  ·  {self.media_info['source_width']} × {self.media_info['source_height']}  ·  Кадров: {self.media_info['frames']}",'fine',True))
        else:add(info,text('GIF, PNG, JPEG, WebP или BMP. Исходный файл не изменится.','fine',True))
        choose=add(info,button('Выбрать файл…',self.import_media,'accent' if not self.media else None));choose.set_halign(Gtk.Align.START)
        if self.media:add(info,button('Сохранить превью…',self.export_media)).set_halign(Gtk.Align.START)
        q=self.panel('Передача на устройство')
        slot_count=1 if self.media_info and self.media_info.get('frames',1)>1 else 5
        selected=min(getattr(self,'media_slot',1),slot_count)
        self.slot_choice=combo([(n,str(n)) for n in range(1,slot_count+1)],selected)
        self.slot_choice.get_accessible().set_name('Ячейка экрана')
        self.slot_choice.connect('changed',lambda w:setattr(self,'media_slot',int(w.get_active_id() or '1')))
        self.line(q,'Ячейка экрана',self.slot_choice,'Анимация занимает ячейку 1; для фото доступны ячейки 1–5.')
        issue=(self.media_info or {}).get('transfer_error')
        if issue:notice=issue
        elif not self.can_upload:notice='Нужен совместимый док, подключённый по USB.' if self.mode!='demo' else 'В деморежиме можно проверить подготовку без USB.'
        elif not self.media:notice='Сначала выбери фото или GIF для этой ячейки.'
        else:notice='Содержимое ячейки будет заменено. После отправки проверь экран дока.'
        add(q,text(notice,'muted',True))
        if issue and self.media_info.get('can_adapt'):
            add(q,text('Можно подготовить отдельную копию: до 20 кадров, не более 250 мс на кадр. Движение может стать быстрее.','fine',True))
            add(q,button('Подготовить копию для дока',self.adapt_media)).set_halign(Gtk.Align.START)
        actions=add(q,box(False,7))
        send=button('Отправить на док…',self.upload_picture if self.can_upload and self.media_payload and not issue else None,'accent')
        if not send.get_sensitive():send.set_tooltip_text(notice)
        add(actions,send)
        if self.media_payload and not issue:add(actions,button('Проверить без USB',self.simulate_media))
        self.show_media_library()
        q=self.panel('Часы и подсветка')
        self.line(q,'Часы дока',button('Установить время…',self.dock_clock if self.can_sync_clock else None),'Только для подтверждённого дока 1759.')
        self.line(q,'Образец подсветки',self.color_picker(),'Сохраняется в локальный профиль, не записывается на док.')
    def media_store(self):
        if self.library is None:
            pkg=BASE.parent/'dock'
            if str(pkg) not in sys.path:sys.path.insert(0,str(pkg))
            self.library=MediaLibrary(Path(self.tmp.name)/'demo-library' if self.simulation_instance else None)
        return self.library
    def load_library_index(self,action=None):
        if self.busy:return
        self.library_open=True
        faves,page=self.library_faves,self.library_page
        def work():
            store=self.media_store()
            if action:action(store)
            items=store.list_items(favorites_only=faves)
            pg=min(page,max(0,(len(items)-1)//6));records=[]
            for item in items[pg*6:(pg+1)*6]:
                try:thumb=store.thumbnail_png(item.id,64)
                except (OSError,ValueError):thumb=None
                records.append((item,thumb))
            return pg,len(items),records,bool(getattr(store,'last_warnings',()))
        def done(result,err):
            if err:self.notice('Медиатека: '+err);return
            self.library_page,self.library_count,self.library_items,warning=result
            self.library_warning='Некоторые повреждённые записи скрыты.' if warning else ''
            self.notice('Локальная медиатека обновлена.');self.refresh()
        self.notice('Читаю локальную медиатеку…');self.busywork(work,done)
    @staticmethod
    def library_thumb(raw):
        if raw is None:return shell_icon('image-x-generic-symbolic',Gtk.IconSize.LARGE_TOOLBAR)
        import io
        from PIL import Image
        with Image.open(io.BytesIO(raw),formats=('PNG',)) as src:image=src.convert('RGBA')
        pix=GdkPixbuf.Pixbuf.new_from_bytes(GLib.Bytes.new(image.tobytes()),GdkPixbuf.Colorspace.RGB,True,8,image.width,image.height,image.width*4)
        return Gtk.Image.new_from_pixbuf(pix)
    def show_media_library(self):
        p=self.panel('Библиотека GIF и фото','Сохранённые файлы остаются на компьютере. Открытие не отправляет их на док.')
        if not self.library_open:
            add(p,button('Открыть библиотеку',self.load_library_index)).set_halign(Gtk.Align.START);return
        tools=add(p,box(False,7))
        add(tools,button('Импорт в библиотеку…',self.library_import))
        fav=Gtk.CheckButton.new_with_label('Только избранное');fav.set_active(self.library_faves);add(tools,fav)
        def filter_changed(w):
            if self.busy:return
            self.library_faves=w.get_active();self.library_page=0;self.load_library_index()
        fav.connect('toggled',filter_changed)
        if self.library_warning:add(p,text(self.library_warning,'muted',True))
        if not self.library_items:add(p,text('Нет сохранённых файлов в этом разделе.','fine',True))
        for item,thumb in self.library_items:
            row=add(p,box(False,9));add(row,self.library_thumb(thumb))
            labels=add(row,box(True,3),True);add(labels,text(item.name,'field',True));add(labels,text(f'{item.format} · {item.width} × {item.height} · {item.frames} кадр.','fine',True))
            add(row,button('Открыть',lambda value=item:self.library_select(value)))
            b=Gtk.MenuButton();b.set_label('…');b.get_accessible().set_name('Действия с '+item.name);add(row,b)
            pop=Gtk.Popover.new(b);layout=cls(box(True,5),'pop-panel');pop.add(layout)
            # Bind each popover and item now, not after the loop advances.
            def invoke(fn,item=item,pop=pop):
                def run():pop.popdown();fn(item)
                return run
            add(layout,button('Убрать из избранного' if item.favorite else 'В избранное',invoke(lambda v:self.load_library_index(lambda store:store.set_favorite(v.id,not v.favorite)))))
            add(layout,button('Переименовать…',invoke(self.library_rename)))
            add(layout,button('Удалить…',invoke(self.library_delete)))
            layout.show_all();b.set_popover(pop)
        if self.library_count>6:
            nav=add(p,box(False,7))
            def pagechange(n):
                if not self.busy:self.library_page=n;self.load_library_index()
            add(nav,button('Назад',lambda:pagechange(self.library_page-1) if self.library_page else None) if self.library_page else button('Назад'))
            add(nav,text(f'{self.library_page+1} / {(self.library_count+5)//6}','fine'),True)
            add(nav,button('Далее',lambda:pagechange(self.library_page+1)) if (self.library_page+1)*6<self.library_count else button('Далее'))
    def library_import(self):
        if self.busy:return
        path=self.choose('Добавить фото или GIF в библиотеку')
        if path:self.load_library_index(lambda store:store.import_file(path))
    def library_select(self,item):
        if self.busy:return
        def work():
            pkg=BASE.parent/'dock'
            if str(pkg) not in sys.path:sys.path.insert(0,str(pkg))
            dock=importlib.import_module('aj159_dock')
            return prepare_dock_asset(self.media_store().source_path(item.id),self.tmp.name,dock)
        def done(result,err):
            if err:self.notice('Медиатека: '+err);return
            previous=self.media_dir
            self.media_dir,self.media_payload,self.media,self.media_info=result;self.image_source=item.name;self.media_slot=1
            self.notice(self.media_info.get('transfer_error') or 'Файл открыт из библиотеки. На док ничего не отправлено.');self.refresh()
            if previous:shutil.rmtree(previous,ignore_errors=True)
        self.busywork(work,done)
    def library_rename(self,item):
        if self.busy:return
        dlg=Gtk.Dialog(title='Переименовать файл в библиотеке',transient_for=self.win,modal=True)
        dlg.add_buttons('Отмена',Gtk.ResponseType.CANCEL,'Сохранить',Gtk.ResponseType.OK)
        e=Gtk.Entry();e.set_text(item.name);e.set_max_length(120);e.get_accessible().set_name('Название файла');dlg.get_content_area().add(e);dlg.show_all()
        self.dialog_depth+=1
        try:ok=dlg.run()==Gtk.ResponseType.OK;name=e.get_text()
        finally:self.dialog_depth-=1;dlg.destroy()
        if ok:self.load_library_index(lambda store:store.rename(item.id,name))
    def library_delete(self,item):
        if not self.busy and self.confirm('Удалить локальную копию?',item.name+' · исходный файл и содержимое дока не изменятся.'):
            self.load_library_index(lambda store:store.delete(item.id,confirmed=True))
    @property
    def can_sync_clock(self):
        return self.live and self.state.get('clock_write') is True and self.state.get('dock_model_id')==1759
    def dock_clock(self):
        if self.busy or not self.can_sync_clock:return
        if not self.confirm('Установить время док-станции?',f'На {self.path} будет отправлено местное время компьютера. Обратного чтения часов нет.'):return
        path=self.path; prior=self.state
        def done(t,err):
            if self.path!=path:return
            self.notice(err or ('Время отправлено: '+t.replace('T',' ')+'. Сверь его с экраном дока.'))
        self.busywork(lambda:sync_clock(path,prior),done)
    def choose(self,title,save=False):
        from safe_dialogs import can_show_system_icons,path_dialog
        if not can_show_system_icons(BASE/'app-icon.svg'):
            self.dialog_depth+=1
            try:return path_dialog(self.win,title,save=save,suggested='aj159-dock-preview.gif')
            finally:self.dialog_depth-=1
        dlg=Gtk.FileChooserDialog(title=title,transient_for=self.win,action=Gtk.FileChooserAction.SAVE if save else Gtk.FileChooserAction.OPEN)
        dlg.add_buttons('Отмена',Gtk.ResponseType.CANCEL,'Сохранить' if save else 'Открыть',Gtk.ResponseType.OK)
        if save:
            dlg.set_do_overwrite_confirmation(True); dlg.set_current_name('aj159-dock-preview.gif')
        else:
            f=Gtk.FileFilter();f.set_name('Фото и анимация · GIF, PNG, JPEG, WebP, BMP')
            for mime in ('image/gif','image/png','image/jpeg','image/webp','image/bmp','image/x-bmp','image/x-ms-bmp'):f.add_mime_type(mime)
            # File managers can omit MIME guesses for upper-case extensions.
            for ext in ('gif','png','jpg','jpeg','webp','bmp'):
                f.add_pattern('*.'+ext);f.add_pattern('*.'+ext.upper())
            dlg.add_filter(f)
        self.dialog_depth+=1
        try:result=dlg.run(); path=dlg.get_filename()
        finally:self.dialog_depth-=1;dlg.destroy()
        return path if result==Gtk.ResponseType.OK else None
    def import_media(self):
        if self.busy:return
        path=self.choose('Изображение для дока')
        if not path:return
        def work():
            pkg=BASE.parent/'dock'
            if str(pkg) not in sys.path:sys.path.insert(0,str(pkg))
            try:dock=importlib.import_module('aj159_dock')
            except ImportError as e:raise RuntimeError('Для обработки нужен модуль aj159_dock и Pillow.') from e
            return prepare_dock_asset(path,self.tmp.name,dock)
        def done(result,err):
            if err:self.notice('Ошибка импорта: '+err);return
            previous=self.media_dir
            self.media_dir,self.media_payload,self.media,self.media_info=result;self.image_source=path;self.media_slot=1
            self.notice(self.media_info.get('transfer_error') or 'Файл готов. На док ничего не отправлено.');self.refresh()
            if previous:shutil.rmtree(previous,ignore_errors=True)
        self.busywork(work,done)
    def adapt_media(self):
        if self.busy or not self.media or not (self.media_info or {}).get('can_adapt'):return
        preview=self.media
        def work():return adapt_dock_animation(preview,self.tmp.name,importlib.import_module('aj159_dock'))
        def done(result,err):
            if err:self.notice('Копию не удалось подготовить: '+err);return
            previous=self.media_dir
            self.media_dir,self.media_payload,self.media,self.media_info=result;self.media_slot=1
            self.notice('Адаптированная копия готова. Проверь анимацию; на док ничего не отправлено.');self.refresh()
            if previous:shutil.rmtree(previous,ignore_errors=True)
        self.busywork(work,done)
    @property
    def can_upload(self):
        return bool(self.dock_live and self.dock_state.get('picture_upload') is True and self.dock_state.get('dock_model_id') in (1759,2350))
    def upload_picture(self):
        if self.busy or not self.can_upload or not self.media_payload or (self.media_info or {}).get('transfer_error'):return
        path=self.path;dock_id=self.dock_state['dock_model_id'];media=self.media_payload;slot=int(self.slot_choice.get_active_id() or 1)
        if not self.confirm('Заменить изображение в доке?',f'Ячейка {slot}. Экспериментальная передача может заменить её содержимое. Закрой официальный софт и не отключай USB. Проверь результат на экране дока.'):return
        def work():
            now=dock_status(path)
            if now.get('dock_model_id')!=dock_id or now.get('picture_upload') is not True:raise ValueError('Возможность дока изменилась.')
            dock=importlib.import_module('aj159_dock')
            return dock.upload_media(path,media,dock_id,slot=slot,simulate=False)
        def done(data,err):
            self.transfer_busy=False
            if err:self.notice('Передача не подтверждена. Проверь экран; не повторяй автоматически. '+err)
            elif isinstance(data,dict) and data.get('operation')=='sent_unverified':
                self.notice('Изображение отправлено. Сверь результат на экране дока.')
            else:self.notice('Неожиданный ответ. Проверь экран, не повторяй передачу автоматически.')
        self.transfer_busy=True; self.notice('Передаю изображение. Не отключай док…');self.busywork(work,done)
    def simulate_media(self):
        if self.busy or not self.media_payload or (self.media_info or {}).get('transfer_error'):return
        media=self.media_payload;slot=int(self.slot_choice.get_active_id() or 1)
        def work():
            dock=importlib.import_module('aj159_dock'); return dock.simulate_transfer(media,slot=slot)
        def done(d,err):
            self.notice(('Симуляция: '+err) if err else f'Локальная симуляция: {d.get("frames",0)} кадр., {d.get("data_packets",0)} пак. На док отправлено 0 байт.')
        self.busywork(work,done)
    def export_media(self):
        path=self.choose('Сохранить подготовленное изображение',True)
        if not path:return
        if self.image_source and os.path.realpath(path)==os.path.realpath(self.image_source):self.notice('Выбери другое имя, чтобы сохранить оригинал.');return
        try:
            if not path.lower().endswith('.gif'):raise OSError('Для подготовленной копии выбери расширение .gif.')
            if os.path.exists(path) and self.image_source and os.path.samefile(path,self.image_source):raise OSError('Выбери другой файл, чтобы сохранить оригинал.')
            with tempfile.NamedTemporaryFile(dir=os.path.dirname(os.path.abspath(path)),delete=False) as dest:
                tmp=dest.name
            try:
                shutil.copyfile(self.media,tmp); os.replace(tmp,path)
            finally:
                if os.path.exists(tmp):os.unlink(tmp)
            self.notice('Копия сохранена: '+path)
        except OSError as e:self.notice('Ошибка сохранения: '+str(e))
    def can_install_update(self):
        return bool(not self.simulation_instance and self.mode=='live' and not self.update_running and not self.restart_required
                    and app_install.available(BASE) and self.app_release and self.app_release.latest)
    def cancel_update_pulse(self):
        if self.update_pulse_id is not None:
            GLib.source_remove(self.update_pulse_id);self.update_pulse_id=None
    def progress_caption(self):
        names={'authorizing':'Ожидаю системного подтверждения','checking':'Проверка релиза и пакета',
               'downloading':'Скачивание пакета','verifying':'Проверка контрольной суммы и версии',
               'installing':'Установка через pacman','complete':'Подтверждение установленной версии'}
        caption=names.get(self.update_stage,'Обновление')
        if self.update_stage=='downloading' and self.update_fraction is not None:
            caption+=f' · {round(self.update_fraction*100)}%'
        return caption
    def paint_progress(self):
        if self.update_progress_label is not None:self.update_progress_label.set_text(self.progress_caption())
        if self.progress_widget is not None:
            if self.update_fraction is None:self.progress_widget.pulse()
            else:self.progress_widget.set_fraction(self.update_fraction)
    def show_updates(self):
        self.heading('Обновления приложения','Обновление AJ159 Studio. Не меняет прошивки мыши и док-станции.')
        p=self.panel('AJ159 Studio')
        self.line(p,'Текущая версия программы',text(app_updates.VERSION,'mono'))
        if self.restart_required:
            q=self.panel('Обновление установлено' if self.update_success else 'Требуется перезапуск',self.update_message)
            add(q,button('Закрыть приложение',self.request_exit,'accent'))
            add(q,text('Открой AJ159 Studio заново, чтобы продолжить работу.','muted',True))
            return
        if self.update_running:
            q=self.panel('Выполняется системное обновление','До запуска можно отменить системный запрос авторизации. Установка пакета после запуска не прерывается.')
            self.update_progress_label=add(q,text(self.progress_caption(),'subhead',True))
            self.progress_widget=add(q,Gtk.ProgressBar());self.progress_widget.set_show_text(False);self.paint_progress()
            add(q,text('Фоновый опрос устройства приостановлен.','fine',True))
            return
        self.line(p,self.update_message,button('Проверить',self.check_app_update if not self.busy else None,'accent'))
        if self.app_release:
            r=self.app_release
            self.line(p,'Последний релиз',text(r.tag,'mono'))
            if r.latest and r.package:
                q=self.panel('Доступно обновление',
                    f'{r.tag[1:]} · {r.package.size/1048576:.2f} МБ · Arch Linux x86_64')
                add(q,text('Программа сама скачает официальный пакет, проверит SHA-256 и установит его после системной авторизации.','muted',True))
                add(q,button('Установить обновление',self.install_app_update if self.can_install_update() else None,'accent'))
                if not self.can_install_update():
                    add(q,text('Для установки нужна установленная версия AJ159 Studio на Arch Linux x86_64 и системный помощник Polkit. Деморежим не устанавливает пакеты.','fine',True))
            notes=Gtk.Expander(label='Заметки к релизу')
            view=Gtk.TextView();view.set_editable(False);view.set_cursor_visible(False);view.set_wrap_mode(Gtk.WrapMode.WORD_CHAR)
            view.get_buffer().set_text(r.notes or 'Нет заметок.')
            sc=Gtk.ScrolledWindow();sc.set_size_request(-1,140);sc.add(view);notes.add(sc);add(p,notes)
    def check_app_update(self):
        if self.busy or self.update_running or self.restart_required:return
        self.notice('Проверяю публичный релиз GitHub…')
        def done(release,err):
            self.app_release=release
            self.update_message=('Не удалось проверить: '+err[:150]) if err else ('Доступна новая версия.' if release.latest else 'У тебя актуальная версия или новее.')
            self.notice(self.update_message);self.refresh()
        self.busywork(app_updates.latest,done)
    def install_app_update(self):
        if self.busy or self.exiting or self.closed or not self.can_install_update():return
        release=self.app_release;was_auto=self.auto_enabled
        self.cancel_poll();self.auto_enabled=False;self.state=None;self.dock_state=None;self.stop_focus_monitor();self.publish_battery(clear=True)
        self.update_running=True;self.update_success=False;self.update_stage='authorizing';self.update_fraction=None;self.page='updates'
        self.notice('Подтверди установку в системном окне Polkit.');self.refresh()
        def pulse():
            if self.closed or self.exiting or not self.update_running:
                self.update_pulse_id=None;return False
            self.paint_progress();return True
        self.update_pulse_id=GLib.timeout_add(160,pulse)
        def progress(event):
            def change():
                if not self.closed and not self.exiting and self.update_running:
                    self.update_stage=event['stage']
                    self.update_fraction=event['received_bytes']/event['total_bytes'] if 'received_bytes' in event else None
                    self.paint_progress();self.notice(self.progress_caption())
                return False
            GLib.idle_add(change)
        def done(result,err):
            self.cancel_update_pulse();self.update_running=False
            self.update_success=bool(not err and result and result.ok)
            # A failed/interrupted package transaction is also a reason to reopen
            # the application, not to continue accessing potentially replaced files.
            self.restart_required=bool(err or (result and result.restart_required))
            if self.update_success:self.update_message=f'Версия {result.version} установлена. Перезапусти AJ159 Studio.'
            else:self.update_message='Обновление не завершено: '+(err or (result.message if result else 'Неожиданный ответ модуля обновления.'))
            self.notice(self.update_message);self.refresh()
            if not self.restart_required:
                self.auto_enabled=was_auto;self.refresh();self.schedule_auto(250)
        self.busywork(lambda:app_install.install_release(release,BASE,progress),done)
    def show_firmware(self):
        self.heading('Диагностика','Сведения о прошивках и возможности восстановления. Запись в устройства отключена.')
        for key,title,desc in [('mouse','Прошивка мыши','Только заводской образ для точной ревизии мыши.'),('dock','Прошивка дока','Радиоприёмник и контроллер дисплея могут обновляться раздельно.')]:
            p=self.panel(title,desc); r=add(p,box(False,6)); add(r,button('Проверить совместимость',lambda k=key:self.check_update(k))); add(r,button('Запись недоступна'))
            if key in self.fw:add(p,text(self.fw[key],'muted',True))
        self.panel('Почему установка закрыта','Для записи нужны подходящий фирменный образ, подтверждённая процедура и путь восстановления. Одна ссылка на Windows-драйвер или кнопка в веб-программе этого не доказывает.')
    def check_update(self,target):
        if self.busy:return
        def work():
            binary=shutil.which('aj159-update')
            if not binary:raise RuntimeError('Модуль проверки aj159-update не установлен.')
            r=subprocess.run([binary,'status','--target',target,'--json'],timeout=10,capture_output=True,text=True,check=False)
            d=json.loads(r.stdout)
            if r.returncode or not isinstance(d,dict) or d.get('target')!=target:raise RuntimeError('Нет подтверждённых данных для этой цели.')
            return d
        def done(data,err):
            if err:self.notice(err);return
            issues=data.get('blockers',[])
            tr={'no_verified_image_for_exact_hardware':'Нет проверенного заводского образа для этой ревизии.','no_validated_native_update_transport':'Запись через Linux не подтверждена.','no_verified_recovery_for_this_target':'Не подтверждено восстановление этой части устройства.'}
            self.fw[target]='Проверка завершена. Запись отключена.'+ ('\n'+'\n'.join('• '+tr.get(str(j),str(j)) for j in issues[:6]) if isinstance(issues,list) and issues else '')
            self.notice('Локальная проверка; устройство не изменялось.'); self.refresh()
        self.busywork(work,done)
if __name__=='__main__':
    raise SystemExit(main())
