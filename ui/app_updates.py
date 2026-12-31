"""Explicit read/download of releases from this application's public GitHub repo.

No credentials, subprocess, scripts, browser execution, firmware updates or installation.
Download integrity binds exact release and checksums, not a separate publisher signature.
"""
from __future__ import annotations
import dataclasses, hashlib, json, os, platform, re, ssl, tempfile
from pathlib import Path
from urllib.parse import urlsplit
from urllib.request import Request, HTTPRedirectHandler, build_opener, HTTPSHandler

REPO='MrQuster/AJ159-Studio'
API='https://api.github.com/repos/'+REPO
WEB='https://github.com/'+REPO
VERSION='0.1.3'
PKGREL=1
VERSION_RE=r'(?:0|[1-9][0-9]{0,5})\.(?:0|[1-9][0-9]{0,5})\.(?:0|[1-9][0-9]{0,5})'
PKG_REL_RE=r'[1-9][0-9]{0,4}'
SHA_RE=r'[0-9a-fA-F]{64}'
MAX_PACKAGE=64<<20
MAX_JSON=1<<20
MAX_MANIFEST=65536
class UpdateError(ValueError):pass
def version_tuple(version):
    if not isinstance(version,str) or not re.fullmatch(VERSION_RE,version):raise UpdateError('Некорректная версия релиза.')
    return tuple(int(v) for v in version.split('.'))
def is_arch():
    if platform.system()!='Linux' or platform.machine()!='x86_64':return False
    try:
        for line in Path('/etc/os-release').read_text(encoding='utf-8').splitlines():
            if line.startswith('ID='):return line.partition('=')[2].strip('"\'')=='arch'
    except OSError:pass
    return False
def asset_url(tag,name):
    return WEB+'/releases/download/'+tag+'/'+name
class Redirects(HTTPRedirectHandler):
    """Accept only HTTPS redirect targets used by GitHub release storage."""
    def redirect_request(self,req,fp,code,msg,headers,newurl):
        p=urlsplit(newurl)
        if p.scheme!='https' or p.hostname not in ('release-assets.githubusercontent.com','objects.githubusercontent.com') or p.username is not None or p.password is not None or p.port not in (None,443):
            raise UpdateError('Неожиданное перенаправление GitHub.')
        return super().redirect_request(req,fp,code,msg,headers,newurl)
def open_http(url):
    if not (url.startswith(API+'/') or url.startswith(WEB+'/releases/download/')):
        raise UpdateError('Неизвестный источник файла.')
    # No token, cookies or command execution.
    op=build_opener(Redirects(),HTTPSHandler(context=ssl.create_default_context()))
    req=Request(url,headers={'User-Agent':'AJ159-Studio/'+VERSION,'Accept':'application/vnd.github+json' if url.startswith(API+'/') else 'application/octet-stream'})
    r=op.open(req,timeout=12)
    if r.status!=200:r.close();raise UpdateError('Релиз недоступен.')
    return r
def get_bytes(url,limit,opener=open_http):
    with opener(url) as r:
        data=r.read(limit+1)
    if len(data)>limit:raise UpdateError('Файл превышает допустимый размер.')
    return data
@dataclasses.dataclass(frozen=True)
class Asset:
    id:int; name:str; size:int; sha:str; url:str
@dataclasses.dataclass(frozen=True)
class Release:
    id:int; tag:str; pkgrel:int; notes:str; package:Asset|None; manifest:Asset|None; latest:bool
def make_asset(a,tag,limit):
    name=a.get('name'); sha=a.get('digest','')
    if (
        type(a.get('id')) is not int or a['id']<=0 or a.get('state')!='uploaded'
        or type(a.get('size')) is not int or not 0<a['size']<=limit
        or not isinstance(sha,str) or not re.fullmatch('sha256:'+SHA_RE,sha)
        or a.get('browser_download_url')!=asset_url(tag,name)
        or a.get('url')!=API+'/releases/assets/'+str(a['id'])
    ):raise UpdateError('Не подтверждены параметры файла релиза.')
    return Asset(a['id'],name,a['size'],sha.split(':',1)[1].lower(),a['browser_download_url'])
def parse_release(d,installed=VERSION,pkgrel=PKGREL):
    if not isinstance(d,dict) or type(d.get('id')) is not int or d['id']<=0 or d.get('draft') is not False or d.get('prerelease') is not False:raise UpdateError('Доступен только стабильный опубликованный релиз.')
    tag=d.get('tag_name')
    if not isinstance(tag,str) or not re.fullmatch('v'+VERSION_RE,tag) or d.get('html_url')!=WEB+'/releases/tag/'+tag or d.get('url')!=API+'/releases/'+str(d['id']):raise UpdateError('Не совпали репозиторий и тег релиза.')
    compare=version_tuple(tag[1:])
    notes=d.get('body') or ''
    if not isinstance(notes,str):raise UpdateError('Неизвестный формат заметок релиза.')
    if compare<version_tuple(installed):return Release(d['id'],tag,0,notes[:16000],None,None,False)
    assets=d.get('assets')
    if not isinstance(assets,list) or len(assets)>80 or any(not isinstance(x,dict) or not isinstance(x.get('name'),str) for x in assets):raise UpdateError('Не удалось прочитать список файлов релиза.')
    by_name={}
    for a in assets:
        if a['name'] in by_name:raise UpdateError('Список файлов релиза неоднозначен.')
        by_name[a['name']]=a
    exp=re.compile(r'aj159-studio-'+re.escape(tag[1:])+r'-('+PKG_REL_RE+r')-x86_64\.pkg\.tar\.zst')
    matches=[(a,exp.fullmatch(a['name'])) for a in assets if exp.fullmatch(a['name'])]
    if len(matches)!=1:raise UpdateError('Не найден один точный пакет Arch x86_64.')
    a,m=matches[0];rel=int(m.group(1))
    if compare==version_tuple(installed) and rel<=pkgrel:return Release(d['id'],tag,rel,notes[:16000],None,None,False)
    if 'SHA256SUMS' not in by_name:raise UpdateError('Нет опубликованного SHA256SUMS.')
    package=make_asset(a,tag,MAX_PACKAGE);manifest=make_asset(by_name['SHA256SUMS'],tag,MAX_MANIFEST)
    if package.id==manifest.id:raise UpdateError('Не совпала идентичность файлов.')
    return Release(d['id'],tag,rel,notes[:16000],package,manifest,True)
def latest(opener=open_http,installed=VERSION,pkgrel=PKGREL):
    return parse_release(json.loads(get_bytes(API+'/releases/latest',MAX_JSON,opener)),installed,pkgrel)
def checksum_for(data,package):
    try: lines=data.decode('ascii').splitlines()
    except UnicodeDecodeError:raise UpdateError('Некорректный SHA256SUMS.')
    found=[]
    for line in lines:
        m=re.fullmatch('('+SHA_RE+')[ \t]+\\*?([^\r\n]+)',line)
        if m and m.group(2)==package:found.append(m.group(1).lower())
    if len(found)!=1:raise UpdateError('В SHA256SUMS нет единственного хеша точного пакета.')
    return found[0]
def download(release,destination,*,opener=open_http,architecture=is_arch):
    if not architecture():raise UpdateError('Этот пакет предназначен для Arch Linux x86_64.')
    if not release.latest or not release.package or not release.manifest:raise UpdateError('Нет подтверждённого обновления.')
    verified=latest(opener)
    if (verified.id,verified.tag,verified.pkgrel,verified.package,verified.manifest)!=(release.id,release.tag,release.pkgrel,release.package,release.manifest):raise UpdateError('Релиз изменился. Проверь обновления ещё раз.')
    package=release.package; manifest=release.manifest
    target=Path(destination)
    if target.name!=package.name:raise UpdateError('Сохрани пакет под точным именем релиза.')
    if target.exists() or target.is_symlink():raise UpdateError('Этот файл уже существует. Выбери другую папку.')
    data=get_bytes(manifest.url,manifest.size,opener)
    if len(data)!=manifest.size or hashlib.sha256(data).hexdigest()!=manifest.sha:raise UpdateError('SHA256SUMS не совпал с метаданными релиза.')
    if checksum_for(data,package.name)!=package.sha:raise UpdateError('Контрольная сумма релиза не совпала с метаданными файла.')
    tmp=None
    try:
        with tempfile.NamedTemporaryFile(mode='wb',dir=target.parent,prefix='.aj159-download-',delete=False) as f:
            tmp=Path(f.name); h=hashlib.sha256(); length=0
            with opener(package.url) as r:
                while block:=r.read(65536):
                    length+=len(block)
                    if length>package.size:raise UpdateError('Размер пакета не совпал с релизом.')
                    h.update(block);f.write(block)
            if length!=package.size or h.hexdigest()!=package.sha:raise UpdateError('Проверка SHA-256 пакета не пройдена.')
            f.flush(); os.fsync(f.fileno())
        os.link(tmp,target) # atomic, no overwrites even in a race
        return target
    finally:
        if tmp is not None:tmp.unlink(missing_ok=True)
