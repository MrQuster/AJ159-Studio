"""Independent, real-GTK integration QA; no real device, DBus or Hyprland session."""
import copy,os,sys,tempfile,time,threading
from pathlib import Path
from unittest.mock import patch
from PIL import Image
sandbox=Path(tempfile.mkdtemp(prefix='aj159-independent-'))
os.environ['XDG_CONFIG_HOME']=str(sandbox/'config');os.environ['XDG_DATA_HOME']=str(sandbox/'data')
ROOT=Path(os.environ.get('AJ159_QA_SOURCE',str(Path(__file__).resolve().parent.parent)))
sys.path[:0]=[str(ROOT/'ui'),str(ROOT/'dock')]
import gi
gi.require_version('Gtk','3.0');gi.require_version('Gdk','3.0');gi.require_version('GdkPixbuf','2.0')
from gi.repository import Gtk,Gdk,GdkPixbuf,GLib,Gio
import aj159_studio as s
import dpi_stages,auto_profiles,studio_battery,studio_model
s.Gtk,s.Gdk,s.GdkPixbuf,s.GLib,s.Gio=Gtk,Gdk,GdkPixbuf,GLib,Gio
css=Gtk.CssProvider();css.load_from_path(str(ROOT/'ui/style.css'));Gtk.StyleContext.add_provider_for_screen(Gdk.Screen.get_default(),css,Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION)
def pump(seconds=.08):
    end=time.monotonic()+seconds
    while time.monotonic()<end:
        ctx=GLib.MainContext.default()
        while ctx.pending():ctx.iteration(False)
        time.sleep(.005)
def until(fn,seconds=4):
    end=time.monotonic()+seconds
    while time.monotonic()<end:
        pump(.02)
        if fn():return
    raise AssertionError('Timed out waiting for '+str(fn))
def walk(root):
    yield root
    if isinstance(root,Gtk.Container):
        for c in root.get_children():yield from walk(c)
def accessible(root,name,kind=None):
    for w in walk(root):
        if (kind is None or isinstance(w,kind)) and w.get_accessible() and w.get_accessible().get_name()==name:return w
    raise AssertionError('Widget not found '+name)
def labeled(root,name,kind=Gtk.Button):
    for w in walk(root):
        if isinstance(w,kind) and w.get_label()==name:return w
    raise AssertionError('Button not found '+name)
def capture(win,name):
    pump(.18)
    out=os.environ.get('AJ159_QA_SHOTS')
    if not out:return
    p=Path(out);p.mkdir(parents=True,exist_ok=True)
    w=win.get_window();pix=Gdk.pixbuf_get_from_window(w,0,0,w.get_width(),w.get_height())
    mode='RGBA' if pix.get_has_alpha() else 'RGB'
    Image.frombytes(mode,(pix.get_width(),pix.get_height()),pix.get_pixels(),'raw',mode,pix.get_rowstride(),1).save(p/name)
def hardware():
    return dict(ok=True,mode='hardware',transport='receiver',model_id=2349,dock_model_id=1759,profile=1,active_slot=2,dpi=1200,dpi_y=1200,
        dpi_stages=[[400,400],[800,800],[1200,1200],[1600,1600],[3200,3200],[6400,6400]],stage_write=True,rate_hz=1000,battery_pct=54,lod=0,angle=0,debounce=4,ripple=0)
class FakeTray:
    def __init__(self):self.cache=studio_battery.BatteryCache();self.calls=[];self.stopped=False
    def set_battery(self,state,**kwargs):self.calls.append((state,kwargs));self.cache.observe(state,**kwargs)
    def stop(self):self.stopped=True
def modal(title,actions):
    errors=[]
    def run():
        try:
            for w in Gtk.Window.list_toplevels():
                if isinstance(w,Gtk.Dialog) and w.get_visible() and w.get_title()==title:
                    actions(w);return False
            return True
        except BaseException as e:
            errors.append(e)
            for w in Gtk.Window.list_toplevels():
                if isinstance(w,Gtk.Dialog):w.response(Gtk.ResponseType.CANCEL)
            return False
    source=GLib.timeout_add(50,run)
    def check():
        if GLib.MainContext.default().find_source_by_id(source):GLib.source_remove(source)
        if errors:raise errors[0]
    return check

def test():
    forbidden=AssertionError('Unexpected real-device or network path')
    writes=[]
    def mock_stage(path,previous,index,x,y):
        writes.append((path,index,x,y))
        after=copy.deepcopy(previous);after['dpi_stages'][index]=[x,y]
        if index==after['active_slot']:after['dpi']=x;after['dpi_y']=y
        return after,not failed[0]
    failed=[False]
    with patch.object(s,'cli',side_effect=forbidden),patch.object(s,'probe_receiver',side_effect=forbidden),patch.object(s,'write_setting',side_effect=forbidden),patch.object(s,'sync_clock',side_effect=forbidden),patch.object(dpi_stages,'write_stage',side_effect=mock_stage):
        a=s.Studio(sim=True);a.win.show_all();pump();a.navigate('sensor')
        # Actual widgets: choose inactive sixth stage, unlock independent axes,
        # invalid step must not change demo, then commit lower/upper boundaries.
        accessible(a.content,'Редактировать ступень 6',Gtk.Button).clicked()
        lock=labeled(a.content,'Связать оси',Gtk.CheckButton);lock.set_active(False)
        x=accessible(a.content,'DPI по оси X',Gtk.Entry);y=accessible(a.content,'DPI по оси Y',Gtk.Entry)
        x.set_text('51');y.set_text('42000');labeled(a.content,'Применить в демо').clicked()
        assert a.simstate['dpi_stages'][5]==[6400,6400]
        x.set_text('50');labeled(a.content,'Применить в демо').clicked()
        assert a.simstate['dpi_stages'][5]==[50,42000] and a.simstate['active_slot']==2 and a.simstate['dpi']==1200 and not writes
        a.win.resize(1020,710);capture(a.win,'01-dpi-stages.png')
        # Switch only in fixture memory; automatic polling explicitly disabled.
        a.mode='live';a.simulation_instance=False;a.auto_enabled=False;a.cancel_poll();a.path='/dev/hidraw99';a.state=hardware();a.dock_state=None;a.confirm=lambda *_:False
        a.navigate('sensor');accessible(a.content,'Редактировать ступень 4',Gtk.Button).clicked()
        x=accessible(a.content,'DPI по оси X',Gtk.Entry);x.set_text('2450');labeled(a.content,'Записать ступень…').clicked();assert not writes and not a.busy
        a.confirm=lambda *_:True;labeled(a.content,'Записать ступень…').clicked();until(lambda:not a.busy)
        assert writes==[('/dev/hidraw99',3,2450,2450)] and a.state['dpi_stages'][3]==[2450,2450] and a.state['active_slot']==2
        failed[0]=True;x=accessible(a.content,'DPI по оси X',Gtk.Entry);x.set_text('2500');labeled(a.content,'Записать ступень…').clicked();until(lambda:not a.busy);assert 'не подтверд' in a.message.lower()
        assert len(writes)==2
        # Real profile editor and exact focus matching; no automatic write.
        studio_model.save_profile('Тест игры',dict(studio_model.DEFAULT,dpi=2350,rate=2000))
        focus=['steam_app_730'];a.focus_monitor=auto_profiles.AutoProfileMonitor(reader=lambda:focus[0],interval=.1,debounce=.5)
        a.navigate('profiles');accessible(a.content,'Точный класс приложения',Gtk.Entry).set_text(focus[0]);labeled(a.content,'Включить эту привязку',Gtk.CheckButton).set_active(True);labeled(a.content,'Сохранить привязку').clicked()
        assert auto_profiles.load_bindings()[focus[0]]['profile']=='Тест игры'
        opt=labeled(a.content,'Подбирать профиль по классу активного окна',Gtk.CheckButton);assert not opt.get_active();opt.set_active(True)
        until(lambda:a.focus_load_button.get_sensitive());assert a.focus_monitor.snapshot().profile=='Тест игры' and len(writes)==2
        capture(a.win,'02-game-profiles.png')
        a.focus_load_button.clicked();assert a.page=='sensor' and a.draft['dpi']==2350 and a.state['dpi']==1200 and len(writes)==2
        focus[0]='steam_app_730_other';until(lambda:a.focus_monitor.snapshot().status=='no_match')
        a.navigate('profiles');assert not a.focus_load_button.get_sensitive()
        labeled(a.content,'Подбирать профиль по классу активного окна',Gtk.CheckButton).set_active(False);assert not a.focus_monitor.snapshot().enabled
        # Battery UI preference and fresh read / disconnect presentation.
        t=FakeTray();a.tray=t;a.tray_ready=True
        def enable(w):
            labeled(w,'Показывать заряд мыши в значке трея',Gtk.CheckButton).set_active(True);w.response(Gtk.ResponseType.OK)
        checked=modal('Параметры окна',enable);a.settings_dialog();checked()
        assert a.battery_enabled and studio_battery.load_battery_preference()
        a.publish_battery(fresh=True);assert t.cache.view().icon_key=='fresh-54'
        a.disconnect();assert t.cache.view().icon_key=='unknown' and '54' not in t.cache.view().text
        # Local media library, real GUI actions, simulated selection path only.
        source=sandbox/'Мой GIF.gif';Image.new('RGB',(24,24),'#ff9966').save(source,save_all=True,append_images=[Image.new('RGB',(24,24),'#88bbcc')],duration=110,loop=0)
        old=source.read_bytes()
        a.navigate('dock');labeled(a.content,'Открыть библиотеку').clicked();until(lambda:not a.busy)
        a.choose=lambda *_args,**_kw:str(source)
        labeled(a.content,'Импорт в библиотеку…').clicked();until(lambda:not a.busy);assert a.library_count==1
        labeled(a.content,'Импорт в библиотеку…').clicked();until(lambda:not a.busy);assert a.library_count==1
        assert not labeled(a.content,'Отправить на док…').get_sensitive()
        labeled(a.content,'Открыть').clicked();until(lambda:not a.busy);assert a.media and a.media_info['frames']==2 and not labeled(a.content,'Отправить на док…').get_sensitive()
        item=a.library_items[0][0];menu=accessible(a.content,'Действия с '+item.name,Gtk.MenuButton);pop=menu.get_popover()
        labeled(pop,'В избранное').clicked();until(lambda:not a.busy);assert a.library_items[0][0].favorite
        labeled(a.content,'Только избранное',Gtk.CheckButton).set_active(True);until(lambda:not a.busy);assert a.library_count==1
        item=a.library_items[0][0];menu=accessible(a.content,'Действия с '+item.name,Gtk.MenuButton);pop=menu.get_popover()
        def rename(w):
            accessible(w,'Название файла',Gtk.Entry).set_text('Любимая анимация');w.response(Gtk.ResponseType.OK)
        checked=modal('Переименовать файл в библиотеке',rename);labeled(pop,'Переименовать…').clicked();checked();until(lambda:not a.busy);assert a.library_items[0][0].name=='Любимая анимация'
        capture(a.win,'03-gif-library.png')
        item=a.library_items[0][0];menu=accessible(a.content,'Действия с '+item.name,Gtk.MenuButton);pop=menu.get_popover()
        a.confirm=lambda *_:False;labeled(pop,'Удалить…').clicked();assert a.library_count==1 and source.read_bytes()==old
        a.request_exit();until(lambda:a.closed);assert t.stopped
        b=s.Studio(sim=True);b.win.show_all();b.simulation_instance=False;b.mode='live';b.auto_enabled=False;b.navigate('dock')
        labeled(b.content,'Открыть библиотеку').clicked();until(lambda:not b.busy);assert b.library_count==1 and b.library_items[0][0].name=='Любимая анимация' and b.library_items[0][0].favorite
        item=b.library_items[0][0];menu=accessible(b.content,'Действия с '+item.name,Gtk.MenuButton);b.confirm=lambda *_:True;labeled(menu.get_popover(),'Удалить…').clicked();until(lambda:not b.busy)
        assert not b.library_count and source.read_bytes()==old and len(writes)==2
        # Existing pages / baseline controls still render at laptop size.
        b.win.resize(800,600);pump(.2);sizes={}
        for page,_,_ in s.PAGES:
            b.navigate(page);pump(.12);sizes[page]=(b.win.get_size(),b.win.get_preferred_width()[0])
        print('800x600 page sizes:',sizes,flush=True)
        b.request_exit();until(lambda:b.closed)
    print('Independent GTK integration PASS: inactive linked/unlinked DPI, cancel/failure, exact game profile host-only, battery preferences/disconnect, GIF library dedup/favorite/rename/preview/cancel/reopen/delete, all 7 pages; no USB or network.')
if __name__=='__main__':test()

