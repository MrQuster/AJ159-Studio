"""Unprivileged front end to the fixed, root-owned application updater.

No USB, shell, sudo, arbitrary package paths or privilege fallback.
"""
from __future__ import annotations
from dataclasses import dataclass
import json, os, re, stat, subprocess
from pathlib import Path
import app_updates

PKEXEC='/usr/bin/pkexec'
HELPER='/usr/lib/aj159-studio/update-helper'
INSTALLED_UI=Path('/usr/share/aj159-studio/ui')
PHASES=('checking','downloading','verifying','installing','complete')

@dataclass(frozen=True)
class Result:
    ok:bool
    version:str|None
    message:str
    restart_required:bool
    code:int|None

def trusted_executable(path):
    try:
        st=os.stat(path,follow_symlinks=False)
        return stat.S_ISREG(st.st_mode) and st.st_uid==0 and not st.st_mode&0o022 and bool(st.st_mode&0o111)
    except OSError:return False

def available(base):
    return os.geteuid()!=0 and Path(base).resolve()==INSTALLED_UI and app_updates.is_arch() and trusted_executable(PKEXEC) and trusted_executable(HELPER)

def expected_version(release):
    if not isinstance(release,app_updates.Release) or release.latest is not True or not release.package or not release.manifest:
        raise ValueError('Нет подтверждённого обновления.')
    if not isinstance(release.tag,str) or not re.fullmatch('v'+app_updates.VERSION_RE,release.tag) or type(release.pkgrel) is not int or not 1<=release.pkgrel<=99999:
        raise ValueError('Не подтверждена версия обновления.')
    version=release.tag[1:]+'-'+str(release.pkgrel)
    if release.package.name!='aj159-studio-'+version+'-x86_64.pkg.tar.zst':
        raise ValueError('Не совпало имя пакета.')
    if (app_updates.version_tuple(release.tag[1:]),release.pkgrel)<=(app_updates.version_tuple(app_updates.VERSION),app_updates.PKGREL):
        raise ValueError('Релиз не новее установленной версии.')
    return version

def clean_error(message):
    if not isinstance(message,str):return ''
    return ''.join(c if c.isprintable() else ' ' for c in message)[:280].strip()

def install_release(release,base,progress=lambda e:None,*,popen=subprocess.Popen,availability=available):
    try:
        version=expected_version(release)
        if not availability(base):raise ValueError('Системный модуль обновления недоступен.')
        proc=popen([PKEXEC,HELPER,release.tag,str(release.pkgrel)],
                   stdin=subprocess.DEVNULL,stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,
                   text=True,encoding='utf-8',errors='replace',bufsize=1,cwd='/',close_fds=True)
    except (OSError,ValueError) as e:
        return Result(False,None,clean_error(str(e)),False,None)
    stage=-1;reported_error='';complete=False;bad_transition=False;seen_install=False;read_error=False
    try:
        while line:=proc.stdout.readline(8193):
            if len(line)>8192 or not line.endswith('\n'):continue
            try:event=json.loads(line)
            except (json.JSONDecodeError,ValueError):continue
            if not isinstance(event,dict):continue
            label=event.get('stage')
            if label=='error':
                reported_error=clean_error(event.get('error'));continue
            if label not in PHASES:continue
            index=PHASES.index(label)
            if label in ('installing','complete'):seen_install=True
            if index<stage or index>stage+1:
                bad_transition=True;continue
            stage=index
            if label=='complete':
                complete=event.get('ok') is True and event.get('version')==version
                if not complete:bad_transition=True
            # Only sanitized structural progress reaches the UI, not process text.
            event_out={'stage':label}
            received=event.get('received_bytes'); total=event.get('total_bytes')
            if label=='downloading' and type(total) is int and type(received) is int and 0<total<=app_updates.MAX_PACKAGE and 0<=received<=total:
                event_out.update(received_bytes=received,total_bytes=total)
            try:progress(event_out)
            except Exception:pass
    except (OSError,UnicodeError):read_error=True
    finally:
        proc.stdout.close()
        code=proc.wait() # never kill an in-flight package-manager transaction
    if code==0 and complete and seen_install and not bad_transition and not read_error and not reported_error:
        return Result(True,version,'Обновление установлено.',True,code)
    if code==126 and not seen_install:msg='Запрос системной авторизации отменён.'
    elif code==127 and not seen_install:msg='Нет системной авторизации. Проверь агент Polkit.'
    else:msg=reported_error or ('Не подтверждено завершение обновления.' if seen_install else 'Не удалось запустить обновление.')
    return Result(False,None,msg,seen_install or read_error,code)
