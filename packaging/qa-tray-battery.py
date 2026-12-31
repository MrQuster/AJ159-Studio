"""StatusNotifierItem battery contract through a real private D-Bus.

Usage: python -B packaging/qa-tray-battery.py ROOT
ROOT is the checkout or /usr/share/aj159-studio. DBUS_SESSION_BUS_ADDRESS must
refer to a disposable bus. No GUI display, HID, filesystem or updater call.
"""
import os,sys,time
from pathlib import Path
root=Path(sys.argv[1]).resolve();sys.path.insert(0,str(root/'ui'))
from gi.repository import Gio,GLib
from studio_tray import Tray, V, WATCHER, WATCHER_PATH, ITEM, ITEM_PATH
from studio_battery import STALE_AFTER

flags=Gio.DBusConnectionFlags.AUTHENTICATION_CLIENT|Gio.DBusConnectionFlags.MESSAGE_BUS_CONNECTION
address=os.environ['DBUS_SESSION_BUS_ADDRESS']
# This must never register a dummy host over a user's live session bus.
assert os.environ.get('AJ159_TRAY_TEST_BUS')=='private'
host=Gio.DBusConnection.new_for_address_sync(address,flags,None,None)
app=Gio.DBusConnection.new_for_address_sync(address,flags,None,None)
watcher_xml="""<node><interface name="org.kde.StatusNotifierWatcher">
<method name="RegisterStatusNotifierItem"><arg type="s" direction="in"/></method>
<property name="IsStatusNotifierHostRegistered" type="b" access="read"/>
</interface></node>"""
watcher_info=Gio.DBusNodeInfo.new_for_xml(watcher_xml).interfaces[0]
registered=[];availability=[];actions=[];signals=[]
state=dict(ok=True,mode='hardware',transport='receiver',model_id=1755,dock_model_id=1759,battery_pct=73)
path='/dev/hidraw777'
props='org.freedesktop.DBus.Properties'

def spin(predicate,duration=3):
 t=time.monotonic()+duration;ctx=GLib.MainContext.default()
 while time.monotonic()<t:
    while ctx.pending():ctx.iteration(False)
    if predicate():return
    time.sleep(.003)
 assert predicate(),('Timed out on private tray bus',availability,registered,signals)

def async_call(conn,destination,path,iface,method,args,ret=None):
 results=[]
 def done(c,res,*_):
    try:results.append((True,c.call_finish(res)))
    except GLib.Error as exc:results.append((False,exc))
 conn.call(destination,path,iface,method,args,GLib.VariantType.new(ret) if ret else None,Gio.DBusCallFlags.NONE,1500,None,done,None)
 spin(lambda:bool(results))
 assert results[0][0],str(results[0][1])
 return results[0][1]

def get(name):
 return async_call(host,app.get_unique_name(),ITEM_PATH,props,'Get',V('(ss)',(ITEM,name)),'(v)').get_child_value(0).get_variant().unpack()

def register(conn,sender,pathname,iface,method,args,reply):
 assert method=='RegisterStatusNotifierItem'
 registered.append((sender,args.unpack()[0]));reply.return_value(None)
def property(*argv):
 return V('b',True)
registered_id=host.register_object(WATCHER_PATH,watcher_info,register,property,None)
assert registered_id
owner=host.call_sync('org.freedesktop.DBus','/org/freedesktop/DBus','org.freedesktop.DBus','RequestName',V('(su)',(WATCHER,0)),GLib.VariantType.new('(u)'),Gio.DBusCallFlags.NONE,1500,None)
assert owner.unpack()[0]==1,'Private bus unexpectedly already has a watcher'
sub=host.signal_subscribe(app.get_unique_name(),None,None,ITEM_PATH,None,Gio.DBusSignalFlags.NONE,
    lambda conn,sender,obj,iface,signal,args,*_:signals.append((iface,signal,args.unpack())),None)
tray=Tray(lambda:actions.append('show'),lambda:actions.append('exit'),availability.append,root/'ui/tray.svg',connection=app)
try:
 spin(lambda:tray.available);assert availability[-1] is True and registered[-1][1]==ITEM_PATH
 # Baseline brand and no battery number, even if the app has never polled.
 initial=get('IconPixmap');assert initial and len(initial)==3
 assert 'Заряд' not in get('ToolTip')[3]
 # Enable opt-in with a validated hardware-style fixture; package must export
 # both dynamic pixmap + tooltip over actual session bus.
 signals.clear()
 tray.set_battery(state,enabled=True,connected=True,path=path)
 spin(lambda: any(x[1]=='NewIcon' for x in signals) and any(x[1]=='NewToolTip' for x in signals))
 assert any(x[1]=='PropertiesChanged' for x in signals)
 assert get('IconPixmap')!=initial and '73 %' in get('ToolTip')[3]
 # Readback another exact value, same receiver. No writes or probe calls.
 tray.set_battery(dict(state,battery_pct=100),path=path)
 assert '100 %' in get('ToolTip')[3]
 full=get('IconPixmap')
 tray.battery.when-=STALE_AFTER+1
 tray.poll_host()
 stale=get('IconPixmap');assert stale!=full;assert 'Последний заряд: 100 %' in get('ToolTip')[3]
 # Demonstrate stale cache is cleared upon target changes/disconnect; no demo number.
 tray.set_battery(None,path='/dev/hidraw778')
 assert '100 %' not in get('ToolTip')[3]
 tray.set_battery(state,enabled=True,demo=True,connected=True,path=path)
 assert '73 %' not in get('ToolTip')[3]
 tray.set_battery(None,enabled=False,connected=False)
 assert get('IconPixmap')==initial
 # Existing activate and Exit through DBusMenu still usable.
 async_call(host,app.get_unique_name(),ITEM_PATH,ITEM,'Activate',V('(ii)',(0,0)))
 spin(lambda:'show' in actions)
 async_call(host,app.get_unique_name(),'/MenuBar','com.canonical.dbusmenu','Event',V('(isvu)',(3,'clicked',V('s',''),0)))
 spin(lambda:'exit' in actions)
 # Actual host loss is surfaced to app, and stop unregisters service objects.
 host.call_sync('org.freedesktop.DBus','/org/freedesktop/DBus','org.freedesktop.DBus','ReleaseName',V('(s)',(WATCHER,)),GLib.VariantType.new('(u)'),Gio.DBusCallFlags.NONE,1500,None)
 spin(lambda:not tray.available);assert availability[-1] is False
 print('PASS: real private D-Bus SNI registration, dynamic IconPixmap and ToolTip, PropertiesChanged, exact 100%, stale ?, disconnect/demo, disabled brand, activate, exit, host loss')
finally:
 tray.stop()
 assert tray.stopped and tray.timer is None and not tray.ids
 host.signal_unsubscribe(sub);host.unregister_object(registered_id)
 app.close_sync(None);host.close_sync(None)
