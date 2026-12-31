"""Validated DPI stage snapshots and a single explicitly initiated write."""
from studio_model import cli,decode_status,read_device,node

def valid_dpi(value):
    return type(value) is int and 50<=value<=42000 and value%50==0

def stages(state):
    """Do not synthesize unread stages; invalid values are read-only/unknown."""
    if not isinstance(state,dict):return ()
    raw=state.get('dpi_stages');active=state.get('active_slot')
    if not isinstance(raw,list) or not 1<=len(raw)<=8 or type(active) is not int or not 0<=active<len(raw):return ()
    if any(not isinstance(pair,(list,tuple)) or len(pair)!=2 or any(type(v) is not int for v in pair) for pair in raw):return ()
    if tuple(raw[active])!=(state.get('dpi'),state.get('dpi_y')):return ()
    return tuple(tuple(v) for v in raw)

def can_edit(state):
    values=stages(state)
    return bool(values and state.get('stage_write') is True and all(valid_dpi(v) for pair in values for v in pair))

def snapshot(state):
    fields=tuple(state.get(k) for k in ('model_id','dock_model_id','profile','active_slot'))
    if any(type(v) is not int for v in fields) or fields[0] not in (1755,2349) or fields[1] not in (1759,2350):
        raise ValueError('Не подтверждена совместимая мышь или док.')
    if not can_edit(state):raise ValueError('Ступени DPI не подтверждены.')
    return fields,stages(state)

def write_stage(path,previous,index,x,y):
    if not node(path) or not valid_dpi(x) or not valid_dpi(y) or type(index) is not int:
        raise ValueError('Некорректный приёмник, ступень или значение DPI.')
    fields,old=snapshot(decode_status(previous))
    if not 0<=index<len(old):raise ValueError('Неверная ступень DPI.')
    # Reject changes to any read stage or identity after the user chose an edit.
    now=read_device(path)
    if snapshot(now)!=(fields,old):raise ValueError('Ступени или активный профиль изменились. Прочитай их заново.')
    if old[index]==(x,y):return now,True
    spec=':'.join(map(str,(*fields,len(old),index,*old[index],x,y)))
    ack=cli(['--device',path,'set','dpi-stage',spec,'--apply'])
    after=read_device(path)
    expected=list(old);expected[index]=(x,y)
    verified=(ack.get('operation')=='applied' and ack.get('mode')=='hardware' and
              snapshot(after)==(fields,tuple(expected)) and after.get('rate_hz')==now.get('rate_hz'))
    return after,verified
