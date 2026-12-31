#!/usr/bin/env python3
"""AJ159 Studio • Native GTK 3 shell. No shell commands and no automatic writes."""
from __future__ import annotations
import argparse, functools, importlib, json, os, shlex, shutil, subprocess, sys, tempfile, threading
from pathlib import Path
from studio_model import (DEFAULT,RATES,BUTTONS,ACTIONS,KEYS,checked,save_profile,load_profiles,
                          cli,eligible_devices,read_device,write_setting,sync_clock,node,dock_status,probe_receiver,reconnect_delay,load_tray_preference,save_tray_preference)
import app_updates
import app_install
BASE=Path(__file__).resolve().parent
PAGES=(('overview','Обзор','input-mouse-symbolic'),('sensor','Сенсор','preferences-system-symbolic'),
       ('buttons','Кнопки и макрос','input-keyboard-symbolic'),('profiles','Профили','folder-symbolic'),
       ('dock','Док и экран','video-display-symbolic'),('firmware','Прошивки','changes-prevent-symbolic'),('updates','Обновления','software-update-available-symbolic'))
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
    for k,v in items: c.append(str(k),str(v))
    if current is not None: c.set_active_id(str(current))
    return c
def clear(w):
    for child in w.get_children(): w.remove(child)
class Studio:
    def __init__(self,sim=False):
        self.win=Gtk.Window(title='AJ159 Studio'); self.win.set_default_size(930,665)
        self.win.set_size_request(700,480); self.win.connect('destroy',self.close); self.win.connect('delete-event',self.before_close)
        self.mode='demo' if sim else 'live'; self.active=None; self.busy=False; self.closed=False
        self.simulation_instance=sim; self.application=None; self.tray=None; self.tray_ready=False; self.hidden=False; self.exiting=False; self.worker=None
        self.hide_on_close=True
        if not sim:
            try:self.hide_on_close=load_tray_preference()
            except (ValueError,OSError):self.hide_on_close=False
        self.path=None; self.nodes=[]; self.state=None; self.dock_state=None; self.page='overview'
        self.auto_enabled=not sim; self.poll_id=None; self.failures=0; self.dialog_depth=0; self.transfer_busy=False
        self.app_release=None;self.update_message='Проверка не выполнялась.'
        self.update_running=False;self.restart_required=False;self.update_success=False;self.update_stage='';self.update_fraction=None;self.update_pulse_id=None;self.progress_widget=None;self.update_progress_label=None
        self.draft=checked(DEFAULT); self.profile='Новый профиль'; self.valid_profiles={}
        self.image_source=None; self.media=None; self.media_info=None; self.tmp=tempfile.TemporaryDirectory(prefix='aj159-ui-')
        self.fw={}; self.message='Деморежим: образец, без записи на USB.' if sim else 'Для чтения настроек выбери приёмник.'
        self.simstate=dict(dpi=1200,dpi_y=1200,active_slot=2,rate_hz=1000,profile=1,battery_pct=73,mode='simulated',lod=0,angle=0,debounce=4,ripple=0)
        if sim:self.draft['dpi']=self.simstate['dpi']
        root=cls(box(True,0),'bg'); self.win.add(root); body=add(root,box(False,0),True)
        rail=cls(box(True,10),'rail'); rail.set_size_request(180,-1); add(body,rail)
        add(rail,text('AJ159 Studio','brand')); add(rail,text('Настройка AJ159 Apex','fine')); add(rail,Gtk.Separator())
        self.menu={}
        for k,t,i in PAGES:
            b=Gtk.Button(); layout=box(False,9); add(layout,Gtk.Image.new_from_icon_name(i,Gtk.IconSize.MENU)); add(layout,text(t))
            b.add(layout); b.connect('clicked',lambda _,name=k:self.navigate(name)); add(rail,cls(b,'nav')); self.menu[k]=b
        add(rail,box(),True); add(rail,Gtk.Separator()); add(rail,text('Режим работы','fine'))
        self.mode_btn=add(rail,button('Деморежим',self.toggle_mode))
        self.auto_btn=add(rail,button('Автоподключение',self.toggle_auto))
        sc=Gtk.ScrolledWindow(); sc.set_policy(Gtk.PolicyType.NEVER,Gtk.PolicyType.AUTOMATIC); add(body,sc,True)
        self.content=box(True,15); self.content.set_border_width(22); sc.add(self.content)
        self.status=add(root,cls(text(self.message,wrap=True),'status')); self.refresh()
        if not sim:self.schedule_auto(150)
    def start_tray(self):
        if self.closed or self.exiting or self.tray is not None:return
        try:
            from studio_tray import Tray
            connection=self.application.get_dbus_connection() if self.application else None
            self.tray=Tray(self.restore,self.request_exit,self.tray_changed,BASE/'tray.svg',connection=connection)
            self.tray_changed(self.tray.available)
        except (ImportError,GLib.Error,RuntimeError):self.tray_changed(False)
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
        add(content,text('Системный трей доступен.' if self.tray_ready else 'Хост системного трея не обнаружен. Закрытие завершает программу.','muted',True))
        add(content,text('Щелчок по значку или повторный запуск открывает окно. «Выйти полностью» останавливает программу и фоновый опрос.','fine',True))
        if self.simulation_instance:add(content,text('В деморежиме параметр не сохраняется.','fine',True))
        dlg.show_all();self.dialog_depth+=1
        try:response=dlg.run();hide=chk.get_active()
        finally:self.dialog_depth-=1;dlg.destroy()
        if response==Gtk.ResponseType.REJECT:self.request_exit()
        elif response==Gtk.ResponseType.OK:
            try:
                if not self.simulation_instance:save_tray_preference(hide)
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
        self.exiting=True;self.cancel_poll();self.cancel_update_pulse()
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
        self.exiting=True;self.closed=True;self.cancel_poll();self.cancel_update_pulse()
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
    def navigate(self,p): self.page=p; self.refresh()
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
        self.auto_enabled=False; self.cancel_poll(); self.state=None; self.dock_state=None
        self.notice('Отключено от настроек устройства. Автоподключение приостановлено.'); self.refresh()
    def toggle_mode(self):
        if self.busy or self.update_running or self.restart_required or self.simulation_instance or self.exiting:return
        self.cancel_poll()
        self.mode='live' if self.mode=='demo' else 'demo'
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
                self.state=None; self.dock_state=None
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
            self.path=new; self.state=None; self.dock_state=None; self.refresh();self.schedule_auto(150)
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
            if field=='dpi':self.simstate['dpi_y']=val
            self.notice(f'В примере установлено {val}. На устройство ничего не отправлялось.'); self.refresh(); return
        if not self.live:return
        dlg=Gtk.MessageDialog(transient_for=self.win,modal=True,message_type=Gtk.MessageType.QUESTION,buttons=Gtk.ButtonsType.NONE,text=f'Изменить {name} на {val}?')
        dlg.format_secondary_text(f'Устройство: {self.path}. '+('В активной ступени изменятся обе оси X и Y.' if field=='dpi' else 'Изменится одна настройка активного профиля.')+' Остальные настройки черновика не отправляются.')
        dlg.add_button('Отмена',Gtk.ResponseType.CANCEL); dlg.add_button('Записать',Gtk.ResponseType.YES); dlg.set_default_response(Gtk.ResponseType.CANCEL)
        self.dialog_depth+=1
        try:result=dlg.run()
        finally:self.dialog_depth-=1;dlg.destroy()
        if result!=Gtk.ResponseType.YES or self.busy:return
        path=self.path; prior=self.state
        def done(res,err):
            if path!=self.path:return
            if err:self.state=None; self.notice('Не подтверждено. Прочитай состояние заново: '+err)
            else:
                self.state,verified=res
                self.notice('Настройка подтверждена повторным чтением.' if verified else 'Отправлено, но новое значение не подтверждено.')
            self.refresh()
        self.busywork(lambda:write_setting(path,field,val,prior),done)
    def refresh(self):
        self.progress_widget=None;self.update_progress_label=None
        clear(self.content)
        for k,b in self.menu.items():
            b.set_sensitive(not (self.update_running or self.restart_required) or k=='updates')
            if k==self.page:cls(b,'active')
            else:b.get_style_context().remove_class('active')
        self.mode_btn.set_label('Демо · без USB' if self.simulation_instance else ('Выйти из демо' if self.mode=='demo' else 'Деморежим'));self.mode_btn.set_sensitive(not self.simulation_instance and not self.busy and not self.update_running and not self.restart_required)
        self.auto_btn.set_label('Автоподкл.: вкл.' if self.auto_enabled else 'Автоподкл.: выкл.');self.auto_btn.set_sensitive(self.mode=='live' and not self.busy and not self.update_running and not self.restart_required)
        heading=add(self.content,box(False,9)); add(heading,text('Устройства  /  AJ159 Apex','muted'),True)
        badge=cls(text('Демо · без USB' if self.mode=='demo' else ('Мышь и док' if self.live and self.dock_live else ('Мышь подключена' if self.live else ('Док подключён' if self.dock_live else 'Не подключено')))),'chip')
        if not (self.live or self.dock_live):cls(badge,'warn')
        add(heading,badge);add(heading,button('Окно',self.settings_dialog));add(heading,button('Выйти полностью',self.request_exit))
        getattr(self,'show_'+self.page)(); self.content.show_all()
    def heading(self,title,subtitle):
        group=add(self.content,box(True,4)); add(group,text(title,'title')); add(group,text(subtitle,'muted',True))
    def panel(self,title=None,note=None):
        p=add(self.content,cls(box(True,9),'panel'))
        if title:add(p,text(title,'subhead'))
        if note:add(p,text(note,'muted',True))
        return p
    def line(self,p,label,w,desc=None):
        r=add(p,box(False,10)); col=add(r,box(True,3),True); add(col,text(label))
        if desc:add(col,text(desc,'fine',True))
        add(r,w); return r
    def show_overview(self):
        read=self.simstate if self.mode=='demo' else (self.state or {})
        hero=add(self.content,cls(box(False,12),'hero')); ht=add(hero,box(True,5),True)
        add(ht,text('AJ159 Apex','title'))
        add(ht,text('Мышь и док-станция 8K','muted'))
        scope='Демонстрационные данные' if self.mode=='demo' else (self.path if self.path else 'Приёмник не выбран')
        add(ht,text(scope,'fine'))
        if (BASE/'device.svg').exists():
            try:
                img=Gtk.Image.new_from_pixbuf(GdkPixbuf.Pixbuf.new_from_file_at_scale(str(BASE/'device.svg'),190,99,True)); add(hero,img)
            except GLib.Error: pass
        row=add(self.content,box(False,9))
        for key,title,suffix in [('dpi','Чувствительность',' DPI'),('rate_hz','Частота опроса',' Гц'),('battery_pct','Заряд мыши',' %')]:
            q=add(row,cls(box(True,7),'panel'),True)
            add(q,text(title,'muted')); v=read.get(key); add(q,text('—' if v is None else f'{v}{suffix}','metric'))
        p=self.panel('Активные настройки')
        self.line(p,'Профиль',text(str(read.get('profile','—')),'mono'))
        add(p,Gtk.Separator())
        slot=read.get('active_slot'); axes=str(read.get('dpi','—'))+' / '+str(read.get('dpi_y','—'))
        self.line(p,'Ступень DPI',text(str(slot+1) if type(slot) is int else '—','mono'))
        self.line(p,'Оси X / Y',text(axes,'mono'))
        actions=add(p,box(False,8)); add(actions,button('Настроить сенсор',lambda:self.navigate('sensor'),'accent')); add(actions,button('Экран дока',lambda:self.navigate('dock')))
        p=self.panel('Приёмник')
        if self.mode=='demo':
            add(p,text('Виртуальное подключение. USB не используется.','muted',True))
        else:
            r=add(p,box(False,7))
            cb=combo([(d['path'],d['path']+' · '+str(d['pid'])+' / '+str(d['revision'])) for d in self.nodes],self.path)
            cb.connect('changed',self.toggle_device); add(r,cb,True); add(r,button('Обновить',self.discover)); add(r,button('Отключить' if (self.live or self.dock_live) else 'Подключить',self.disconnect if (self.live or self.dock_live) else (self.connect if self.path else None),'accent'))
    def show_sensor(self):
        self.heading('Сенсор','Настройки изменяются только после подтверждения.')
        p=self.panel('Чувствительность и опрос')
        read=self.simstate if self.mode=='demo' else (self.state or {})
        spin=Gtk.SpinButton.new_with_range(50,42000,50); spin.set_numeric(True); spin.set_value(self.draft['dpi'])
        spin.connect('value-changed',lambda w:self.draft.update(dpi=w.get_value_as_int()))
        rate=combo([(n,f'{n} Гц') for n in RATES],self.draft['rate'])
        rate.connect('changed',lambda q:self.draft.update(rate=int(q.get_active_id())) if q.get_active_id() else None)
        for key,title,w,actual,desc in [
            ('dpi','DPI',spin,read.get('dpi'),'Обе оси активной ступени, шаг 50 DPI'),
            ('rate','Частота опроса',rate,read.get('rate_hz'),'125 Гц – 8000 Гц')]:
            hint='Сейчас: '+(str(actual)+(' Гц' if key=='rate' else ' DPI') if actual is not None else 'не прочитано')
            group=box(False,6); add(group,w)
            action=button('В демо' if self.mode=='demo' else 'Применить',lambda k=key:self.apply(k),'accent')
            action.set_sensitive(self.mode=='demo' or self.live); add(group,action)
            self.line(p,title,group,hint+' · '+desc)
            if key=='dpi':add(p,Gtk.Separator())
        q=self.panel('Расширенные параметры')
        for key,label,opts in [
            ('lod','LOD (высота отрыва)',[(0,'Низкая'),(1,'Средняя'),(2,'Высокая')]),
            ('angle','Коррекция угла',[(0,'Выкл.'),(1,'Вкл.')]),
            ('debounce','Антидребезг',[(n,f'{n} мс') for n in range(2,11)]),
            ('ripple','Сглаживание',[(0,'Выкл.'),(1,'Вкл.')])]:
            actual=read.get(key); names=dict(opts)
            if type(actual) is int and actual in names and (self.live or self.mode=='demo'):
                c=combo(opts,actual); row=box(False,6);add(row,c)
                add(row,button('В демо' if self.mode=='demo' else 'Применить',lambda k=key,w=c:self.apply(k,int(w.get_active_id())),'accent'))
                self.line(q,label,row,'Сейчас: '+names[actual])
            else:self.line(q,label,text('Не подтверждено','muted'))
        self.line(q,'Режим энергопотребления',text('Недоступно','muted'))
    def show_buttons(self):
        self.heading('Кнопки и макрос','Локальный редактор. Запись на мышь недоступна.')
        p=self.panel('Назначения')
        for key in BUTTONS:
            c=combo([(k,LABELS[k]) for k in ACTIONS],self.draft['mapping'][key]); self.line(p,NAMES[key],c)
            c.connect('changed',lambda w,k=key:self.draft['mapping'].update({k:w.get_active_id()}) if w.get_active_id() else None)
        p=self.panel('Макрос','Каждый шаг: нажать и отпустить клавишу, затем выдержать паузу.')
        self.macro_rows=add(p,box(True,4)); self.render_steps()
        entry=add(p,box(False,6)); key=add(entry,combo([(k,k) for k in KEYS],'A')); pause=Gtk.SpinButton.new_with_range(0,5000,10); pause.set_value(50); add(entry,pause); add(entry,text('мс','fine'))
        def append():
            if len(self.draft['macro'])>=64:self.notice('Лимит: 64 шага.'); return
            self.draft['macro'].append([key.get_active_id(),pause.get_value_as_int()]); self.render_steps()
        add(entry,button('Добавить шаг',append)); add(entry,button('Убрать последний',lambda:(self.draft['macro'].pop(),self.render_steps()) if self.draft['macro'] else None))
    def render_steps(self):
        clear(self.macro_rows)
        if self.draft['macro']:
            add(self.macro_rows,text('   ·   '.join(f'{i+1}. {k} / {n} мс' for i,(k,n) in enumerate(self.draft['macro'])),wrap=True))
        else:add(self.macro_rows,text('Нет шагов','fine'))
        self.macro_rows.show_all()
    def show_profiles(self):
        self.heading('Профили','Локальные профили. Загрузка не меняет настройки мыши.')
        p=self.panel('Сохранить текущий черновик')
        name=Gtk.Entry(); name.set_text(self.profile); name.set_max_length(48); name.set_placeholder_text('Имя профиля'); add(p,name)
        def save():
            try:
                nameval=name.get_text().strip()
                if nameval in load_profiles() and not self.confirm('Заменить локальный профиль?',nameval):return
                save_profile(nameval,self.draft); self.profile=nameval; self.notice('Профиль сохранён на компьютере.'); self.refresh()
            except (OSError,ValueError) as e:self.notice('Не удалось сохранить: '+str(e))
        self.line(p,'DPI / частота',text(f"{self.draft['dpi']}   /   {self.draft['rate']} Гц",'mono'))
        self.line(p,'Цвет подсветки (локальный)',self.color_picker())
        add(p,button('Сохранить профиль',save,'accent'))
        p=self.panel('Библиотека профилей')
        try: profiles=load_profiles()
        except (ValueError,OSError) as e:add(p,text('Файл профилей не удалось прочитать. Он не изменён: '+str(e),'muted',True)); profiles={}
        if not profiles:add(p,text('Пока нет сохранённых профилей.','muted'))
        else:
            select=combo([(k,k) for k in sorted(profiles)],self.profile if self.profile in profiles else sorted(profiles)[0])
            def load():
                key=select.get_active_id()
                if key and self.confirm('Заменить текущий черновик?',key):
                    self.draft=checked(profiles[key]); self.profile=key; self.notice('Профиль загружен в черновик. Записи на мышь не было.'); self.refresh()
            row=add(p,box(False,7)); add(row,select,True); add(row,button('Загрузить в редактор',load))
    def color_picker(self):
        c=Gtk.ColorButton(); val=Gdk.RGBA(); val.parse(self.draft['color']); c.set_rgba(val); c.set_use_alpha(False)
        def update(w):
            rgb=w.get_rgba(); self.draft['color']='#'+''.join(f'{round(255*i):02X}' for i in (rgb.red,rgb.green,rgb.blue))
        c.connect('color-set',update); return c
    def confirm(self,title,explain):
        dlg=Gtk.MessageDialog(transient_for=self.win,modal=True,message_type=Gtk.MessageType.QUESTION,buttons=Gtk.ButtonsType.NONE,text=title)
        dlg.format_secondary_text(explain); dlg.add_button('Отмена',Gtk.ResponseType.CANCEL); dlg.add_button('Продолжить',Gtk.ResponseType.OK)
        dlg.set_default_response(Gtk.ResponseType.CANCEL); self.dialog_depth+=1
        try:result=dlg.run()
        finally:self.dialog_depth-=1;dlg.destroy()
        return result==Gtk.ResponseType.OK
    def show_dock(self):
        self.heading('Док и экран','Подготовка медиа для экрана 128 × 128.')
        p=self.panel('Изображение','PNG и GIF · предпросмотр без USB')
        row=add(p,box(False,14))
        frame=cls(box(True,0),'panel'); frame.set_size_request(144,144); add(row,frame)
        if self.media:
            try:
                anim=GdkPixbuf.PixbufAnimation.new_from_file(self.media); add(frame,Gtk.Image.new_from_animation(anim),True)
            except GLib.Error: add(frame,text('Нет превью','fine'),True)
        else:add(frame,Gtk.Image.new_from_icon_name('image-x-generic-symbolic',Gtk.IconSize.DIALOG),True)
        info=add(row,box(True,7),True); add(info,text('ЭКРАН ДОКА','eyebrow'))
        add(info,text(Path(self.image_source).name if self.image_source else 'Выбери изображение','subhead',True))
        if self.media_info:
            add(info,text('Кадров: '+str(self.media_info.get('frames','—'))+' · холст 128 × 128','muted'))
        add(info,button('Открыть GIF или PNG…',self.import_media))
        add(info,button('Экспортировать копию…',self.export_media if self.media else None))
        add(info,button('Проверить передачу без USB',self.simulate_media if self.media else None))
        slot_count=1 if self.media_info and self.media_info.get('frames',1)>1 else 5
        self.slot_choice=combo([(n,str(n)) for n in range(1,slot_count+1)],1)
        row=add(p,box(False,8));add(row,text('Ячейка'));add(row,self.slot_choice)
        enabled=bool(self.can_upload and self.media)
        add(row,button('Передать на док',self.upload_picture if enabled else None,'accent'),True)
        add(p,text('Экспериментальная передача, с заменой выбранной ячейки. Результат проверяется на дисплее.' if self.can_upload else 'Передача доступна только после чтения совместимого дока.','fine',True))
        q=self.panel('Подсветка и часы')
        self.line(q,'Цвет в профиле',self.color_picker(),'Только локальный образец, не чтение и не запись RGB.')
        self.line(q,'Часы дока',button('Синхронизировать…',self.dock_clock if self.can_sync_clock else None),'Только для подтверждённого дока 1759. Проверь время на самом доке.')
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
        dlg=Gtk.FileChooserDialog(title=title,transient_for=self.win,action=Gtk.FileChooserAction.SAVE if save else Gtk.FileChooserAction.OPEN)
        dlg.add_buttons('Отмена',Gtk.ResponseType.CANCEL,'Сохранить' if save else 'Открыть',Gtk.ResponseType.OK)
        if save:
            dlg.set_do_overwrite_confirmation(True); dlg.set_current_name('aj159-dock-preview.gif')
        else:
            f=Gtk.FileFilter(); f.set_name('GIF / PNG'); f.add_mime_type('image/gif'); f.add_mime_type('image/png'); dlg.add_filter(f)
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
            try: dock=importlib.import_module('aj159_dock')
            except ImportError as e:raise RuntimeError('Для обработки нужен модуль aj159_dock и Pillow.') from e
            out=os.path.join(self.tmp.name,'next.gif')
            info=dock.prepare_media(path,out)
            final=os.path.join(self.tmp.name,'preview.gif'); os.replace(out,final)
            return final,info
        def done(result,err):
            if err:self.notice('Ошибка импорта: '+err);return
            self.image_source=path; self.media,self.media_info=result
            self.notice('Локальная копия готова; на док ничего не отправлено.'); self.refresh()
        self.busywork(work,done)
    @property
    def can_upload(self):
        return bool(self.dock_live and self.dock_state.get('picture_upload') is True and self.dock_state.get('dock_model_id') in (1759,2350))
    def upload_picture(self):
        if self.busy or not self.can_upload or not self.media:return
        path=self.path;dock_id=self.dock_state['dock_model_id'];media=self.media;slot=int(self.slot_choice.get_active_id() or 1)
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
        if self.busy or not self.media:return
        media=self.media
        def work():
            dock=importlib.import_module('aj159_dock'); return dock.simulate_transfer(media,slot=1)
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
        self.cancel_poll();self.auto_enabled=False;self.state=None;self.dock_state=None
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
        self.heading('Прошивки','Официальные образы для мыши и дока проверяются отдельно.')
        for key,title,desc in [('mouse','Прошивка мыши','Только заводской образ для точной ревизии мыши.'),('dock','Прошивка дока','Радиоприёмник и контроллер дисплея могут обновляться раздельно.')]:
            p=self.panel(title,desc); r=add(p,box(False,6)); add(r,button('Проверить основания',lambda k=key:self.check_update(k))); add(r,button('Установить · заблокировано'))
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
