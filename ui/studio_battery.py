"""Read-only tray battery presentation.

Accept only a new, validated AJ159 Apex receiver status from the GUI's existing
poll or explicit readback. There is no HID operation in this module: the tray
never starts a second USB worker, wakes the mouse, or writes any setting.
"""
from __future__ import annotations
from dataclasses import dataclass
from pathlib import Path
import json
import os
import re
import tempfile
import time

STALE_AFTER=40
MODEL_IDS=(1755,2349)
DOCK_IDS=(1759,2350)
BASE_TOOLTIP='Настройка мыши и док-станции'


def now():
    # A laptop suspended for an hour must not display its cached battery as new.
    boottime=getattr(time,'CLOCK_BOOTTIME',None)
    try:
        if boottime is not None:return time.clock_gettime(boottime)
    except OSError:pass
    return time.monotonic()


@dataclass(frozen=True)
class BatteryView:
    # label consumed by SNI tooltip/context menu; icon_key None keeps brand.
    text:str
    icon_key:str|None


class BatteryCache:
    def __init__(self,clock=now):
        self.clock=clock
        self.enabled=False;self.demo=False;self.connected=False
        self.path=None;self.identity=None;self.pct=None;self.when=None;self.uncertain=False

    def clear(self):
        self.identity=None;self.pct=None;self.when=None;self.uncertain=False

    def observe(self,state,*,enabled=True,demo=False,connected=True,path=None):
        self.enabled=bool(enabled);self.demo=bool(demo)
        path=path if isinstance(path,str) and re.fullmatch(r'/dev/hidraw[0-9]{1,16}',path,flags=re.ASCII) else None
        self.connected=bool(connected and path)
        if not self.enabled or self.demo or not self.connected or path!=self.path:
            self.clear()
        self.path=path
        if not self.enabled or self.demo or not self.connected:return
        if state is None:
            self.uncertain=True;return
        if not (isinstance(state,dict) and state.get('ok') is True and state.get('mode')=='hardware'
                and state.get('transport')=='receiver' and type(state.get('model_id')) is int
                and state['model_id'] in MODEL_IDS and type(state.get('dock_model_id')) is int
                and state['dock_model_id'] in DOCK_IDS):
            self.clear();return
        identity=(state['model_id'],state['dock_model_id'])
        if identity!=self.identity:
            self.clear();self.identity=identity
        value=state.get('battery_pct')
        if type(value) is not int or not 0<=value<=100:
            self.uncertain=True;return
        self.pct=value;self.when=self.clock();self.uncertain=False

    def view(self):
        if not self.enabled:return BatteryView(BASE_TOOLTIP,None)
        if self.demo:return BatteryView('Заряд: неизвестен (деморежим) – устройство не опрашивается.','unknown')
        if not self.connected:return BatteryView('Заряд: неизвестен – мышь не подключена.','unknown')
        if self.pct is None or self.when is None:return BatteryView('Заряд: неизвестен – ожидается чтение.','unknown')
        age=max(0,int(self.clock()-self.when))
        if age>=60:
            age_text=f'{age//60} мин. назад'
        else:
            # Keep signal traffic bounded; do not update a tooltip every second.
            age_text=f'{age//10*10} с назад' if age>=10 else 'менее 10 с назад'
        if self.uncertain or age>=STALE_AFTER:
            return BatteryView(f'Нет свежего значения. Последний заряд: {self.pct} % ({age_text}).','unknown')
        return BatteryView(f'Заряд мыши: {self.pct} % · обновлено {age_text}.','fresh-'+str(self.pct))


_DIGITS={
 '0':('111','101','101','101','111'),
 '1':('010','110','010','010','111'),
 '2':('111','001','111','100','111'),
 '3':('111','001','111','001','111'),
 '4':('101','101','111','001','001'),
 '5':('111','100','111','001','111'),
 '6':('111','100','111','101','111'),
 '7':('111','001','010','010','010'),
 '8':('111','101','111','101','111'),
 '9':('111','101','111','001','111'),
 '?':('111','001','011','000','010'),
}


def battery_pixels(key):
    """SNI ARGB network-order pixmaps, no theme/font/SVG file loader needed.

    The numeric mark is the exact whole percentage in a battery-shaped icon.
    An unknown/stale value is '?' instead of a misleading cached numeric icon.
    Use the same sizes as the original tray asset (incl. Waybar's typical 16px).
    """
    from PIL import Image,ImageDraw
    if key is None:return []
    if key=='unknown':pct=None
    elif isinstance(key,str) and key.startswith('fresh-'):
        try:pct=int(key.removeprefix('fresh-'))
        except ValueError:return []
        if pct not in range(101):return []
    else:return []
    label='?' if pct is None else str(pct)
    result=[]
    for size in (16,22,32):
        canvas=Image.new('RGBA',(size,size),(0,0,0,0));d=ImageDraw.Draw(canvas)
        # Compact dark capsule, warm ivory readout: high contrast on either panel.
        # At 16px three 3-pixel digits need 11px, hence no tiny illegible percent sign.
        fg='#F0EDE4';accent='#F6C06A' if pct is None or pct<20 else '#9BD6B2'
        x1=size-3;y0=max(1,size//6);y1=size-y0-1;yl=(y0+y1)//2
        d.rounded_rectangle((0,y0,x1,y1),radius=max(2,size//7),fill='#202725',outline=accent,width=max(1,size//16))
        d.rectangle((x1+1,yl-max(1,size//12),size-1,yl+max(1,size//12)),fill=accent)
        scale=2 if size>=28 or (size>=22 and len(label)<=2) else 1
        text_w=(len(label)*4-1)*scale;text_x=max(1,(x1+1-text_w)//2)
        ty=(y0+y1+1-5*scale)//2
        for char_idx,char in enumerate(label):
            for row,bits in enumerate(_DIGITS[char]):
                for col,bit in enumerate(bits):
                    if bit=='1':
                        px=text_x+(char_idx*4+col)*scale;py=ty+row*scale
                        d.rectangle((px,py,px+scale-1,py+scale-1),fill=fg)
        r,g,b,a=canvas.split()
        result.append((size,size,Image.merge('RGBA',(a,r,g,b)).tobytes()))
    return result


def preference_path():
    from studio_model import profile_path
    return profile_path().parent/'battery-tray.json'


def load_battery_preference(path=None):
    p=Path(path) if path else preference_path()
    if not p.exists():return False
    if p.stat().st_size>4096:raise ValueError('Файл настроек трея слишком большой.')
    data=json.loads(p.read_text(encoding='utf-8'))
    if not isinstance(data,dict) or data.get('schema')!=1 or type(data.get('show_battery')) is not bool:
        raise ValueError('Некорректная настройка заряда в трее.')
    return data['show_battery']


def save_battery_preference(enabled,path=None):
    if type(enabled) is not bool:raise ValueError('Некорректная настройка заряда в трее.')
    p=Path(path) if path else preference_path()
    p.parent.mkdir(mode=0o700,parents=True,exist_ok=True)
    fd,temp=tempfile.mkstemp(prefix='.battery-tray-',dir=p.parent)
    try:
        with os.fdopen(fd,'w',encoding='utf-8') as f:
            json.dump({'schema':1,'show_battery':enabled},f);f.flush();os.fsync(f.fileno())
        os.replace(temp,p)
    finally:
        if os.path.exists(temp):os.unlink(temp)
