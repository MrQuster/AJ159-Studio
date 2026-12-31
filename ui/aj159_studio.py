#!/usr/bin/env python3
"""AJ159 Studio • Native GTK 3 shell. No shell commands and no automatic writes."""
from __future__ import annotations
import argparse, functools, importlib, json, os, shutil, subprocess, sys, tempfile, threading
from pathlib import Path
from studio_model import (DEFAULT,RATES,BUTTONS,ACTIONS,KEYS,checked,save_profile,load_profiles,
                          cli,eligible_devices,read_device,write_setting,sync_clock,node)
BASE=Path(__file__).resolve().parent
PAGES=(('overview','Обзор','input-mouse-symbolic'),('sensor','Сенсор','preferences-system-symbolic'),
       ('buttons','Кнопки и макрос','input-keyboard-symbolic'),('profiles','Профили','folder-symbolic'),
       ('dock','Док и экран','video-display-symbolic'),('firmware','Прошивки','changes-prevent-symbolic'))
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
        global Gtk,Gdk,GdkPixbuf,GLib
        import gi
        gi.require_version('Gtk','3.0'); gi.require_version('Gdk','3.0'); gi.require_version('GdkPixbuf','2.0')
        from gi.repository import Gtk,Gdk,GdkPixbuf,GLib
        if not Gtk.init_check(None)[0]:
            print('Нет графического сеанса. Запусти из Wayland/X11.',file=sys.stderr); return 2
    except (ImportError,ValueError) as exc:
        print('Для окна нужны gtk3 и python-gobject: '+str(exc),file=sys.stderr); return 2
    css=Gtk.CssProvider(); css.load_from_path(str(BASE/'style.css'))
    Gtk.StyleContext.add_provider_for_screen(Gdk.Screen.get_default(),css,Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION)
    w=Studio(args.simulate); w.win.show_all(); Gtk.main(); return 0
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
        self.win.set_size_request(700,480); self.win.connect('destroy',self.close)
        self.mode='demo' if sim else 'live'; self.active=None; self.busy=False; self.closed=False
        self.path=None; self.nodes=[]; self.state=None; self.page='overview'
        self.draft=checked(DEFAULT); self.profile='Новый профиль'; self.valid_profiles={}
        self.image_source=None; self.media=None; self.media_info=None; self.tmp=tempfile.TemporaryDirectory(prefix='aj159-ui-')
        self.fw={}; self.message='Деморежим: образец, без записи на USB.' if sim else 'Для чтения настроек выбери приёмник.'
        self.simstate=dict(dpi=1200,dpi_y=1200,active_slot=2,rate_hz=1000,profile=1,battery_pct=73,mode='simulated')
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
        sc=Gtk.ScrolledWindow(); sc.set_policy(Gtk.PolicyType.NEVER,Gtk.PolicyType.AUTOMATIC); add(body,sc,True)
        self.content=box(True,15); self.content.set_border_width(22); sc.add(self.content)
        self.status=add(root,cls(text(self.message,wrap=True),'status')); self.refresh()
        if not sim: GLib.idle_add(lambda:(self.discover(),False)[1])
    def close(self,*a):
        self.closed=True; self.tmp.cleanup(); Gtk.main_quit()
    def notice(self,s):
        self.message=str(s); self.status.set_text(self.message)
    def busywork(self,worker,done):
        if self.busy: self.notice('Текущая операция ещё не завершена.'); return
        self.busy=True; self.mode_btn.set_sensitive(False)
        def run():
            try: result,err=worker(),None
            except Exception as e: result,err=None,str(e)
            def finish():
                if not self.closed:
                    self.busy=False; self.mode_btn.set_sensitive(True)
                    done(result,err)
                return False
            GLib.idle_add(finish)
        threading.Thread(target=run,daemon=True).start()
    def navigate(self,p): self.page=p; self.refresh()
    def toggle_mode(self):
        if self.busy:return
        self.mode='live' if self.mode=='demo' else 'demo'
        # Never reuse simulated status or its path as a live device selection.
        self.state=None; self.path=None; self.nodes=[]
        self.notice('Деморежим: USB не используется.' if self.mode=='demo' else 'Демо отключено. Устройство не выбрано.')
        self.refresh()
        if self.mode=='live': self.discover()
    def discover(self):
        if self.mode!='live' or self.busy:return
        self.state=None; self.nodes=[]; self.path=None; self.refresh(); self.notice('Ищу совместимые приёмники…')
        def finish(result,err):
            self.nodes=[] if err else eligible_devices(result)
            if len(self.nodes)==1:self.path=self.nodes[0]['path']
            self.notice(err or ('Выбери «Прочитать», чтобы проверить устройство.' if self.nodes else 'Совместимый приёмник не найден. Данные не отправлялись.'))
            self.refresh()
        self.busywork(lambda:cli(['discover']),finish)
    def connect(self):
        if self.mode!='live' or self.busy or not node(self.path):return
        path=self.path; self.notice('Читаю настройки выбранного приёмника…')
        def done(obj,err):
            if path!=self.path:return
            self.state=None if err else obj
            self.notice(err or 'Настройки прочитаны. Ничего не изменено.'); self.refresh()
        self.busywork(lambda:read_device(path),done)
    def toggle_device(self,cb):
        new=cb.get_active_id()
        if new!=self.path:self.path=new; self.state=None; self.refresh()
    @property
    def live(self):return bool(self.mode=='live' and self.state and self.path)
    def apply(self,field):
        if self.busy:return
        val=self.draft[field]; name='DPI' if field=='dpi' else 'частоту опроса'
        if self.mode=='demo':
            self.simstate['dpi' if field=='dpi' else 'rate_hz']=val
            if field=='dpi':self.simstate['dpi_y']=val
            self.notice(f'В примере установлено {val}. На устройство ничего не отправлялось.'); self.refresh(); return
        if not self.live:return
        dlg=Gtk.MessageDialog(transient_for=self.win,modal=True,message_type=Gtk.MessageType.QUESTION,buttons=Gtk.ButtonsType.NONE,text=f'Изменить {name} на {val}?')
        dlg.format_secondary_text(f'Устройство: {self.path}. '+('В активной ступени изменятся обе оси X и Y.' if field=='dpi' else 'Изменится частота в активном профиле.')+' Остальные настройки черновика не отправляются.')
        dlg.add_button('Отмена',Gtk.ResponseType.CANCEL); dlg.add_button('Записать',Gtk.ResponseType.YES); dlg.set_default_response(Gtk.ResponseType.CANCEL)
        result=dlg.run(); dlg.destroy()
        if result!=Gtk.ResponseType.YES:return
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
        clear(self.content)
        for k,b in self.menu.items():
            if k==self.page:cls(b,'active')
            else:b.get_style_context().remove_class('active')
        self.mode_btn.set_label('Выйти из демо' if self.mode=='demo' else 'Деморежим')
        heading=add(self.content,box(False,9)); add(heading,text('Устройства  /  AJ159 Apex','muted'),True)
        badge=cls(text('Демо · без USB' if self.mode=='demo' else ('Настройки прочитаны' if self.live else 'Не подключено')),'chip')
        if not self.live:cls(badge,'warn')
        add(heading,badge)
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
            cb.connect('changed',self.toggle_device); add(r,cb,True); add(r,button('Обновить',self.discover)); add(r,button('Прочитать',self.connect if self.path else None,'accent'))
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
        for label in ('LOD (высота отрыва)','Коррекция угла','Антидребезг и режим сенсора'):
            self.line(q,label,text('Недоступно','muted'))
        add(q,text('Параметры этой ревизии не подтверждены.','fine'))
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
        dlg.set_default_response(Gtk.ResponseType.CANCEL); result=dlg.run(); dlg.destroy(); return result==Gtk.ResponseType.OK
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
        add(p,button('Передать на док · недоступно'))
        add(p,text('Протокол передачи анимаций для этой ревизии не подтверждён. В устройство ничего не загружается.','fine',True))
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
        result=dlg.run(); path=dlg.get_filename(); dlg.destroy(); return path if result==Gtk.ResponseType.OK else None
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
