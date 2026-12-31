"""Local profiles and a fail-closed bridge to aj159ctl. No desktop dependencies."""
from __future__ import annotations
import json, os, re, shutil, subprocess, tempfile
from pathlib import Path

RATES = (125, 250, 500, 1000, 2000, 4000, 8000)
BUTTONS = ('middle', 'back', 'forward')
ACTIONS = ('default', 'middle', 'back', 'forward', 'dpi_cycle', 'macro')
DEFAULT = dict(dpi=1600, rate=1000, color='#74DED1',
               mapping=dict.fromkeys(BUTTONS,'default'), macro=[])
KEYS = tuple('ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789') + ('SPACE','ENTER','TAB','ESC','SHIFT','CTRL','ALT')
def checked(p):
    if not isinstance(p, dict): raise ValueError('Некорректный профиль')
    dpi,rate=p.get('dpi'),p.get('rate')
    if type(dpi) is not int or not 50 <= dpi <= 42000 or dpi % 50: raise ValueError('DPI: 50–42000, шаг 50')
    if type(rate) is not int or rate not in RATES: raise ValueError('Некорректная частота')
    rgb=p.get('color')
    if not isinstance(rgb,str) or not re.fullmatch(r'#[0-9a-fA-F]{6}',rgb): raise ValueError('Ожидается цвет #RRGGBB')
    mapping=p.get('mapping'); macro=p.get('macro')
    if not isinstance(mapping,dict) or set(mapping)!=set(BUTTONS) or any(v not in ACTIONS for v in mapping.values()): raise ValueError('Некорректное назначение кнопок')
    if not isinstance(macro,list) or len(macro)>64: raise ValueError('Не больше 64 действий в макросе')
    sequence=[]
    for s in macro:
        if not isinstance(s,(list,tuple)) or len(s)!=2 or s[0] not in KEYS or type(s[1]) is not int or not 0<=s[1]<=5000: raise ValueError('Некорректный шаг макроса')
        sequence.append(list(s))
    return dict(dpi=dpi,rate=rate,color=rgb.upper(),mapping=dict(mapping),macro=sequence)
def validname(s):
    if not isinstance(s,str) or not 1 <= len(s.strip()) <= 48 or any(ord(c)<32 for c in s) or any(c in s for c in '/\\'): raise ValueError('Название профиля: 1–48 знаков без слешей')
    return s.strip()
def profile_path():
    p=os.environ.get('XDG_CONFIG_HOME','')
    return (Path(p) if p and os.path.isabs(p) else Path.home()/'.config')/'aj159-studio'/'profiles.json'
def load_profiles(path=None):
    path=Path(path) if path else profile_path()
    if not path.exists(): return {}
    if path.stat().st_size > 524288: raise ValueError('Файл профилей слишком большой')
    d=json.loads(path.read_text())
    if not isinstance(d,dict) or d.get('schema')!=1 or not isinstance(d.get('profiles'),dict) or len(d['profiles'])>128: raise ValueError('Неизвестный формат профилей')
    return {validname(k):checked(v) for k,v in d['profiles'].items()}
def save_profile(name, profile, path=None):
    path=Path(path) if path else profile_path()
    d=load_profiles(path)
    name=validname(name); d[name]=checked(profile)
    if len(d)>128: raise ValueError('Не больше 128 профилей')
    path.parent.mkdir(mode=0o700,parents=True,exist_ok=True)
    fd,tmp=tempfile.mkstemp(prefix='.profiles-',dir=path.parent)
    try:
        with os.fdopen(fd,'w',encoding='utf-8') as f:
            json.dump(dict(schema=1,profiles=d),f,ensure_ascii=False,indent=2); f.flush(); os.fsync(f.fileno())
        os.replace(tmp,path)
    finally:
        if os.path.exists(tmp): os.unlink(tmp)
    return d
def decode_status(obj, *, simulated=False):
    if not isinstance(obj,dict) or obj.get('ok') is not True: raise ValueError('Нет достоверного ответа')
    if obj.get('mode') != ('simulated' if simulated else 'hardware'): raise ValueError('Неожиданный режим транспорта')
    if obj.get('transport')!='receiver' or obj.get('model_id') not in (2349,1755): raise ValueError('Модель приёмника не подтверждена')
    return obj
def node(path):
    return isinstance(path,str) and bool(re.fullmatch(r'/dev/hidraw[0-9]+',path))
def cli(args):
    binary=shutil.which('aj159ctl')
    if not binary:
        raise RuntimeError('Не найден aj159ctl. Установи пакет с CLI или открой деморежим.')
    result=subprocess.run([binary,*args],capture_output=True,timeout=12,text=True,encoding='utf-8',errors='replace',check=False)
    try: data=json.loads(result.stdout)
    except (ValueError,TypeError):
        try: data=json.loads(result.stderr)
        except (ValueError,TypeError): raise RuntimeError('aj159ctl не вернул JSON ('+str(result.returncode)+')')
    if not isinstance(data,dict) or result.returncode or data.get('ok') is not True:
        raise RuntimeError(str(data.get('error','Ошибка устройства'))[:380] if isinstance(data,dict) else 'Ошибка протокола CLI')
    return data
def eligible_devices(result):
    if not isinstance(result,dict) or result.get('ok') is not True or not isinstance(result.get('devices'),list): return []
    seen=set(); devices=[]
    for d in result['devices']:
        if not isinstance(d,dict) or not node(d.get('path')) or d['path'] in seen: continue
        if d.get('transport')!='receiver' or str(d.get('pid','')).lower() not in ('5007','0x5007') or str(d.get('revision','')).lower() not in ('0300','0x0300'): continue
        seen.add(d['path']); devices.append(d)
    return devices
def read_device(path):
    if not node(path): raise ValueError('Сначала выбери приёмник')
    return decode_status(cli(['--device',path,'status']))
def write_setting(path, field, value, previous):
    if not node(path): raise ValueError('Недостоверный путь')
    decode_status(previous)
    values={'lod':(0,1,2),'angle':(0,1),'debounce':tuple(range(2,11)),'ripple':(0,1)}
    if field in ('dpi','rate'):
        checked(dict(checked(DEFAULT),**{field:value}))
    elif field in values:
        if type(value) is not int or value not in values[field] or type(previous.get(field)) is not int or previous[field] not in values[field]:
            raise ValueError('Нет подтверждённой настройки сенсора')
    else: raise ValueError('Нет подтверждённого транспорта для этой функции')
    identity_fields=('model_id','dock_model_id','profile','active_slot')
    now=read_device(path)
    if any(type(previous.get(k)) is not int or now.get(k)!=previous[k] for k in identity_fields): raise ValueError('Изменилось устройство или активный профиль. Прочитай его заново.')
    # Revalidate that advanced option remains understood before writing it.
    if field in values and (type(now.get(field)) is not int or now[field] not in values[field]):
        raise ValueError('Значение сенсора больше не подтверждается.')
    reply=cli(['--device',path,'set',field,str(value),'--apply'])
    # Never announce verification from the write ACK alone.
    updated=read_device(path)
    # The independent read is a new process/USB session. A same-path reconnect,
    # profile/slot change, or only one matching axis must not imply success.
    same_target=all(type(updated.get(k)) is int and updated[k]==now[k] for k in identity_fields)
    keys=('dpi','dpi_y') if field=='dpi' else ('rate_hz' if field=='rate' else field,)
    verified=(reply.get('operation')=='applied' and reply.get('mode')=='hardware' and same_target
              and all(type(updated.get(k)) is int and updated[k]==value for k in keys))
    return updated,verified

def sync_clock(path, previous, clock=None):
    from datetime import datetime
    if not node(path): raise ValueError('Сначала выбери док')
    decode_status(previous)
    if previous.get('dock_model_id')!=1759 or previous.get('clock_write') is not True:
        raise ValueError('Синхронизация часов для этой ревизии не подтверждена.')
    now=read_device(path)
    if now['model_id'] != previous['model_id'] or now.get('dock_model_id') != 1759 or now.get('clock_write') is not True:
        raise ValueError('Изменилось устройство или возможность синхронизации.')
    at=(clock or datetime.now()).strftime('%Y-%m-%dT%H:%M:%S')
    ack=cli(['--device',path,'set','clock',at,'--apply'])
    if ack.get('mode')!='hardware' or ack.get('operation')!='sent_unverified':
        raise ValueError('Неизвестный ответ. Проверь часы на доке; не повторяй автоматически.')
    return at

def dock_status(path):
    if not node(path): raise ValueError('Выбери приёмник')
    d=cli(['--device',path,'dock-status'])
    if d.get('mode')!='hardware' or d.get('dock_model_id') not in (1759,2350):
        raise ValueError('Модель дока не подтверждена')
    return d

def preferred_receiver(devices, previous):
    paths=[d['path'] for d in devices]
    return previous if previous in paths else paths[0] if len(paths)==1 else None

def reconnect_delay(failures, healthy=False):
    """Milliseconds; single timer, 2→4→8→16→30s for unavailable device."""
    return 12000 if healthy else min(30000,2000*(2**min(4,max(0,int(failures)-1))))

def probe_receiver(previous=None, *, only_selected=False):
    """Read-only topology and device status. Mouse and dock availability independent."""
    devices=eligible_devices(cli(['discover']))
    paths=[d['path'] for d in devices]
    path=(previous if previous in paths else None) if only_selected else preferred_receiver(devices,previous)
    result=dict(nodes=devices,path=path,state=None,dock=None,mouse_error=None,dock_error=None)
    if not path:return result
    try:result['dock']=dock_status(path)
    except (RuntimeError,ValueError,OSError,subprocess.SubprocessError) as e:result['dock_error']=str(e)
    try:result['state']=read_device(path)
    except (RuntimeError,ValueError,OSError,subprocess.SubprocessError) as e:result['mouse_error']=str(e)
    return result

def tray_preferences_path():
    return profile_path().parent/'preferences.json'

def load_tray_preference(path=None):
    p=Path(path) if path else tray_preferences_path()
    if not p.exists():return True
    if p.stat().st_size>4096:raise ValueError('Файл параметров окна слишком большой.')
    data=json.loads(p.read_text(encoding='utf-8'))
    if not isinstance(data,dict) or data.get('schema')!=1 or type(data.get('hide_on_close')) is not bool:
        raise ValueError('Неизвестные параметры окна.')
    return data['hide_on_close']

def save_tray_preference(hide_on_close,path=None):
    if type(hide_on_close) is not bool:raise ValueError('Некорректный параметр окна.')
    p=Path(path) if path else tray_preferences_path()
    p.parent.mkdir(mode=0o700,parents=True,exist_ok=True)
    fd,tmp=tempfile.mkstemp(prefix='.prefs-',dir=p.parent)
    try:
        with os.fdopen(fd,'w',encoding='utf-8') as f:
            json.dump({'schema':1,'hide_on_close':hide_on_close},f);f.flush();os.fsync(f.fileno())
        os.replace(tmp,p)
    finally:
        if os.path.exists(tmp):os.unlink(tmp)
