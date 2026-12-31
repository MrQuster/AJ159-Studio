"""Native StatusNotifierItem + DBusMenu on the local session bus. No USB."""
from __future__ import annotations
import gi
gi.require_version('Gio','2.0');gi.require_version('GdkPixbuf','2.0')
from gi.repository import Gio, GLib, GdkPixbuf
from studio_battery import BatteryCache, battery_pixels
WATCHER='org.kde.StatusNotifierWatcher';WATCHER_PATH='/StatusNotifierWatcher'
ITEM='org.kde.StatusNotifierItem';ITEM_PATH='/StatusNotifierItem'
MENU='com.canonical.dbusmenu';MENU_PATH='/MenuBar'
ITEM_XML="""<node><interface name="org.kde.StatusNotifierItem">
<method name="Activate"><arg type="i" direction="in"/><arg type="i" direction="in"/></method><method name="SecondaryActivate"><arg type="i" direction="in"/><arg type="i" direction="in"/></method><method name="ContextMenu"><arg type="i" direction="in"/><arg type="i" direction="in"/></method><method name="Scroll"><arg type="i" direction="in"/><arg type="s" direction="in"/></method>
<property name="Category" type="s" access="read"/><property name="Id" type="s" access="read"/><property name="Title" type="s" access="read"/><property name="Status" type="s" access="read"/><property name="WindowId" type="i" access="read"/><property name="IconName" type="s" access="read"/><property name="IconPixmap" type="a(iiay)" access="read"/><property name="OverlayIconName" type="s" access="read"/><property name="OverlayIconPixmap" type="a(iiay)" access="read"/><property name="AttentionIconName" type="s" access="read"/><property name="AttentionIconPixmap" type="a(iiay)" access="read"/><property name="AttentionMovieName" type="s" access="read"/><property name="ToolTip" type="(sa(iiay)ss)" access="read"/><property name="IconThemePath" type="s" access="read"/><property name="ItemIsMenu" type="b" access="read"/><property name="Menu" type="o" access="read"/><signal name="NewIcon"/><signal name="NewToolTip"/><signal name="NewTitle"/><signal name="NewStatus"><arg type="s"/></signal></interface></node>"""
MENU_XML="""<node><interface name="com.canonical.dbusmenu">
<method name="GetLayout"><arg type="i" direction="in"/><arg type="i" direction="in"/><arg type="as" direction="in"/><arg type="u" direction="out"/><arg type="(ia{sv}av)" direction="out"/></method>
<method name="GetGroupProperties"><arg type="ai" direction="in"/><arg type="as" direction="in"/><arg type="a(ia{sv})" direction="out"/></method>
<method name="GetProperty"><arg type="i" direction="in"/><arg type="s" direction="in"/><arg type="v" direction="out"/></method>
<method name="Event"><arg type="i" direction="in"/><arg type="s" direction="in"/><arg type="v" direction="in"/><arg type="u" direction="in"/></method>
<method name="EventGroup"><arg type="a(isvu)" direction="in"/><arg type="ai" direction="out"/></method>
<method name="AboutToShow"><arg type="i" direction="in"/><arg type="b" direction="out"/></method><method name="AboutToShowGroup"><arg type="ai" direction="in"/><arg type="ai" direction="out"/><arg type="ai" direction="out"/></method>
<property name="Version" type="u" access="read"/><property name="TextDirection" type="s" access="read"/><property name="Status" type="s" access="read"/><property name="IconThemePath" type="as" access="read"/><signal name="LayoutUpdated"><arg type="u"/><arg type="i"/></signal><signal name="ItemsPropertiesUpdated"><arg type="a(ia{sv})"/><arg type="a(ias)"/></signal></interface></node>"""
ITEM_INFO=Gio.DBusNodeInfo.new_for_xml(ITEM_XML).interfaces[0]
MENU_INFO=Gio.DBusNodeInfo.new_for_xml(MENU_XML).interfaces[0]
V=GLib.Variant

def icon_pixels(path):
 # A PNG and Pillow avoid depending on an installed SVG pixbuf loader on minimal Arch.
 from pathlib import Path
 from PIL import Image
 png=Path(path).with_suffix('.png')
 try:
  with Image.open(png) as src:base=src.convert('RGBA')
 except (OSError,ValueError):return []
 result=[]
 for n in (16,22,32):
  r,g,b,a=base.resize((n,n),Image.Resampling.LANCZOS).split()
  result.append((n,n,Image.merge('RGBA',(a,r,g,b)).tobytes()))
 return result

def menu_properties(index,selected=()):
 p={0:{'children-display':V('s','submenu')},
  1:{'label':V('s','Открыть AJ159 Studio'),'enabled':V('b',True),'visible':V('b',True),'icon-name':V('s','document-open')},
  2:{'type':V('s','separator'),'visible':V('b',True)},
  3:{'label':V('s','Выйти полностью'),'enabled':V('b',True),'visible':V('b',True),'icon-name':V('s','application-exit')}}.get(index,{})
 return {k:v for k,v in p.items() if not selected or k in selected}

def menu_layout(index=0,depth=-1,props=()):
 children=[V('(ia{sv}av)',(n,menu_properties(n,props),[])) for n in (1,2,3)] if index==0 and depth!=0 else []
 return (index,menu_properties(index,props),children)

class Tray:
 def __init__(self,on_show,on_exit,on_available,icon,connection=None):
  self.on_show=on_show;self.on_exit=on_exit;self.on_available=on_available
  self.available=False;self.stopped=False;self.registered=False;self.owner=None;self.check_inflight=False
  self.connection=connection;self.watch=None;self.subscription=None;self.timer=None;self.ids=[]
  self.cancel=Gio.Cancellable();self.default_pixmaps=icon_pixels(icon);self.pixmaps=self.default_pixmaps
  self.battery=BatteryCache();self.battery_view=self.battery.view()
  try:
   self.connection=connection or Gio.bus_get_sync(Gio.BusType.SESSION,None)
   self.ids.append(self.connection.register_object(ITEM_PATH,ITEM_INFO,self.item_method,self.item_property,None))
   self.ids.append(self.connection.register_object(MENU_PATH,MENU_INFO,self.menu_method,self.menu_property,None))
   self.watch=Gio.bus_watch_name_on_connection(self.connection,WATCHER,Gio.BusNameWatcherFlags.NONE,self.appeared,self.vanished)
   self.subscription=self.connection.signal_subscribe(None,None,None,WATCHER_PATH,None,Gio.DBusSignalFlags.NONE,self.watcher_signal)
   self.timer=GLib.timeout_add_seconds(8,self.poll_host)
  except (GLib.Error,RuntimeError,TypeError):self.stop()

 def set_battery(self,state,*,enabled=True,demo=False,connected=True,path=None):
  # Called by the GUI's existing fresh read/readback completion, never a poll here.
  if self.stopped:return
  self.battery.observe(state,enabled=enabled,demo=demo,connected=connected,path=path)
  self.refresh_battery()
 def refresh_battery(self):
  if self.stopped:return
  view=self.battery.view()
  if view==self.battery_view:return
  icon_changed=view.icon_key!=self.battery_view.icon_key
  self.battery_view=view
  if icon_changed:
   try:self.pixmaps=battery_pixels(view.icon_key) if view.icon_key is not None else self.default_pixmaps
   except (ImportError,ValueError,OSError):self.pixmaps=self.default_pixmaps
  # The SNI watcher/host usually listens to NewIcon/NewToolTip; standard property
  # notifications also support hosts that use D-Bus property-change subscriptions.
  if self.connection is not None:
   try:
    props=['ToolTip']
    if icon_changed:props+=['IconName','IconPixmap']
    values={name:self.item_property(self.connection,None,ITEM_PATH,ITEM,name) for name in props}
    self.connection.emit_signal(None,ITEM_PATH,'org.freedesktop.DBus.Properties','PropertiesChanged',V('(sa{sv}as)',(ITEM,values,[])))
    if icon_changed:self.connection.emit_signal(None,ITEM_PATH,ITEM,'NewIcon',None)
    self.connection.emit_signal(None,ITEM_PATH,ITEM,'NewToolTip',None)
   except (GLib.Error,RuntimeError,TypeError):
    # A disappearing host or unsupported property update cannot affect USB or exit.
    pass

 def set_available(self,value):
  value=bool(value and not self.stopped)
  if value!=self.available:self.available=value;self.on_available(value)
 def appeared(self,conn,name,owner):
  if self.stopped:return
  self.owner=owner;self.registered=False;self.check_inflight=False;self.set_available(False)
  def done(c,res,*_):
   if self.stopped or self.owner!=owner:return
   try:c.call_finish(res)
   except GLib.Error:self.registered=False;return
   self.registered=True;self.query_host()
  conn.call(owner,WATCHER_PATH,WATCHER,'RegisterStatusNotifierItem',V('(s)',(ITEM_PATH,)),None,Gio.DBusCallFlags.NONE,3000,self.cancel,done,None)
 def vanished(self,*_):
  self.owner=None;self.registered=False;self.check_inflight=False;self.set_available(False)
 def watcher_signal(self,conn,sender,path,interface,signal,params,*_):
  if sender==self.owner and signal in ('StatusNotifierHostRegistered','StatusNotifierHostUnregistered','PropertiesChanged'):self.query_host()
 def poll_host(self):
  if self.stopped:return False
  self.refresh_battery() # expiry follows the existing host timer; no extra HID poll
  if self.owner and not self.registered:self.appeared(self.connection,WATCHER,self.owner)
  else:self.query_host()
  return True
 def query_host(self):
  if self.stopped or not self.owner or not self.registered or self.check_inflight:return
  owner=self.owner;self.check_inflight=True
  def done(c,res,*_):
   if self.stopped or self.owner!=owner:return
   self.check_inflight=False
   try:
    v=c.call_finish(res).get_child_value(0).get_variant()
    self.set_available(v.get_type_string()=='b' and v.get_boolean())
   except GLib.Error:self.set_available(False)
  self.connection.call(owner,WATCHER_PATH,'org.freedesktop.DBus.Properties','Get',V('(ss)',(WATCHER,'IsStatusNotifierHostRegistered')),GLib.VariantType.new('(v)'),Gio.DBusCallFlags.NONE,3000,self.cancel,done,None)
 def item_method(self,conn,sender,path,iface,method,args,reply):
  if method in ('Activate','SecondaryActivate','ContextMenu'):self.dispatch(self.on_show)
  reply.return_value(None)
 def item_property(self,conn,sender,path,iface,prop):
  return {'Category':V('s','ApplicationStatus'),'Id':V('s','aj159-studio'),'Title':V('s','AJ159 Studio'),'Status':V('s','Active'),'WindowId':V('i',0),
   'IconName':V('s','' if self.pixmaps else 'input-mouse'),'IconPixmap':V('a(iiay)',self.pixmaps),'OverlayIconName':V('s',''),'OverlayIconPixmap':V('a(iiay)',[]),
   'AttentionIconName':V('s',''),'AttentionIconPixmap':V('a(iiay)',[]),'AttentionMovieName':V('s',''),'ToolTip':V('(sa(iiay)ss)',('',self.pixmaps,'AJ159 Studio',self.battery_view.text)),
   'IconThemePath':V('s',''),'ItemIsMenu':V('b',False),'Menu':V('o',MENU_PATH)}.get(prop)
 def menu_property(self,conn,sender,path,iface,prop):
  return {'Version':V('u',3),'TextDirection':V('s','ltr'),'Status':V('s','normal'),'IconThemePath':V('as',[])}.get(prop)
 def menu_method(self,conn,sender,path,iface,method,args,reply):
  a=args.unpack()
  try:
   if method=='GetLayout':
    parent,depth,props=a;reply.return_value(V('(u(ia{sv}av))',(1,menu_layout(parent,depth,props))))
   elif method=='GetGroupProperties':
    ids,props=a;reply.return_value(V('(a(ia{sv}))',([(i,menu_properties(i,props)) for i in ids if i in (0,1,2,3)],)))
   elif method=='GetProperty':
    i,p=a;val=menu_properties(i).get(p)
    if val is None:reply.return_dbus_error('com.canonical.dbusmenu.Error.UnknownProperty','Unknown property')
    else:reply.return_value(V('(v)',(val,)))
   elif method=='Event':
    i,event,_,_=a;reply.return_value(None);self.event(i,event)
   elif method=='EventGroup':
    reply.return_value(V('(ai)',([i for i,event,_,_ in a[0] if i not in (0,1,2,3)],)))
    for i,event,_,_ in a[0]:self.event(i,event)
   elif method=='AboutToShow':reply.return_value(V('(b)',(False,)))
   elif method=='AboutToShowGroup':reply.return_value(V('(aiai)',([],[])))
   else:reply.return_dbus_error('org.freedesktop.DBus.Error.UnknownMethod','Unimplemented')
  except (TypeError,ValueError,GLib.Error):reply.return_dbus_error('org.freedesktop.DBus.Error.InvalidArgs','Invalid menu request')
 def event(self,index,event):
  if event=='clicked' and index in (1,3):self.dispatch(self.on_show if index==1 else self.on_exit)
 def dispatch(self,action):
  def invoke():
   if not self.stopped:action()
   return False
  if not self.stopped:GLib.idle_add(invoke)
 def stop(self):
  if self.stopped:return
  self.stopped=True;self.set_available(False);self.cancel.cancel()
  if self.timer is not None:GLib.source_remove(self.timer);self.timer=None
  if self.watch is not None:Gio.bus_unwatch_name(self.watch);self.watch=None
  if self.subscription is not None:self.connection.signal_unsubscribe(self.subscription);self.subscription=None
  for ident in self.ids:self.connection.unregister_object(ident)
  self.ids.clear()
