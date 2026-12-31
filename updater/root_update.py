#!/usr/bin/python3 -I
"""AJ159 Studio update helper: authenticated, newer stable package only.

This root entry point does not accept URLs, package paths, arbitrary flags,
passwords or commands. It downloads and verifies the exact official release
independently of the calling desktop application. No device I/O.
"""
from __future__ import annotations
import contextlib,fcntl,hashlib,json,os,re,ssl,stat,subprocess,sys,tempfile,time
from pathlib import Path
from urllib.parse import urlsplit
from urllib.request import Request,HTTPRedirectHandler,HTTPSHandler,ProxyHandler,build_opener

# -I in the installed executable ignores PYTHONPATH/PYTHONHOME and caller CWD.
# The module located alongside this helper is installed root-owned by pacman.
# No GUI module/user configuration directory is on the privileged import path.
ROOT=Path('/usr/lib/aj159-studio')
PACMAN='/usr/bin/pacman'
ENV={'PATH':'/usr/bin:/bin','LC_ALL':'C','LANG':'C','HOME':'/root','TZ':'UTC'}
LOCK=Path('/run/aj159-studio-update.lock')
ALLOWED_STORAGE={'release-assets.githubusercontent.com','objects.githubusercontent.com'}
API='https://api.github.com/repos/MrQuster/AJ159-Studio'
WEB='https://github.com/MrQuster/AJ159-Studio'
MAX_PACKAGE=64<<20
MAX_JSON=1<<20
MAX_MANIFEST=65536
VER=r'(?:0|[1-9][0-9]{0,5})\.(?:0|[1-9][0-9]{0,5})\.(?:0|[1-9][0-9]{0,5})'
REV=r'[1-9][0-9]{0,4}'
SHA=r'[0-9a-fA-F]{64}'
class UpdateError(RuntimeError):pass

def version_key(v):
    if not isinstance(v,str) or not re.fullmatch(VER+'-'+REV,v):
        raise UpdateError('Unsupported package version format')
    a,b=v.split('-')
    return (*map(int,a.split('.')),int(b))

def request_version(args):
    if len(args)!=2 or not re.fullmatch('v'+VER,args[0]) or not re.fullmatch(REV,args[1]):
        raise UpdateError('Expected exact stable release tag and package revision')
    return args[0],args[1],args[0][1:]+'-'+args[1]

def package_name(version):
    version_key(version)
    return 'aj159-studio-'+version+'-x86_64.pkg.tar.zst'

def asset_url(tag,name):
    return WEB+'/releases/download/'+tag+'/'+name

class SafeRedirect(HTTPRedirectHandler):
    """Never follow a release asset redirect to a non-GitHub host or to HTTP."""
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        p=urlsplit(newurl)
        if (len(newurl)>16384 or p.scheme!='https' or p.hostname not in ALLOWED_STORAGE or
            p.port not in (None,443) or p.username is not None or p.password is not None or
            not req.full_url.startswith(WEB+'/releases/download/')):
            # Reject redirects of the canonical API request too.
            if not (len(newurl)<=16384 and p.scheme=='https' and p.hostname in ALLOWED_STORAGE and
                p.port in (None,443) and p.username is None and p.password is None and
                urlsplit(req.full_url).hostname in ALLOWED_STORAGE):
                raise UpdateError('Unexpected GitHub redirect')
        return super().redirect_request(req,fp,code,msg,headers,newurl)

def open_http(url):
    valid_api=(url==API+'/releases/latest')
    valid_asset=re.fullmatch(re.escape(WEB)+r'/releases/download/v'+VER+
        r'/(?:SHA256SUMS|aj159-studio-'+VER+'-'+REV+r'-x86_64\.pkg\.tar\.zst)',url)
    if not (valid_api or valid_asset):raise UpdateError('Unexpected release URL')
    request=Request(url,headers={'User-Agent':'AJ159-Studio-privileged-update/0.3.0',
                                  'Accept':'application/vnd.github+json' if valid_api else 'application/octet-stream'})
    # Disable caller proxy variables, credentials and cookie handlers. TLS uses
    # the installed OS certificate store after the privileged environment is reset.
    op=build_opener(ProxyHandler({}),SafeRedirect(),HTTPSHandler(context=ssl.create_default_context()))
    response=op.open(request,timeout=12)
    if response.status!=200:response.close();raise UpdateError('GitHub release unavailable')
    return response

def blocks(url,limit,opener,expected=None):
    deadline=time.monotonic()+150
    total=0
    with opener(url) as r:
        while True:
            if time.monotonic()>deadline:raise UpdateError('Release download timed out')
            read=getattr(r,'read1',r.read)
            p=read(min(65536,limit+1-total))
            if not p:break
            if not isinstance(p,bytes):raise UpdateError('Invalid download response')
            total+=len(p)
            if total>limit:raise UpdateError('Release file exceeds allowed size')
            yield p
        if expected is not None and total!=expected:raise UpdateError('Release asset size mismatch')

def read_bytes(url,limit,opener=open_http,expected=None):
    return b''.join(blocks(url,limit,opener,expected))

def verified_asset(a,tag,name,limit):
    if not isinstance(a,dict):raise UpdateError('Malformed asset')
    digest=a.get('digest')
    i=a.get('id'); size=a.get('size')
    if (a.get('name')!=name or a.get('state')!='uploaded' or type(i) is not int or i<=0 or
        type(size) is not int or not 0<size<=limit or not isinstance(digest,str) or not re.fullmatch('sha256:'+SHA,digest)
        or a.get('url')!=API+'/releases/assets/'+str(i) or a.get('browser_download_url')!=asset_url(tag,name)):
        raise UpdateError('Release asset metadata mismatch')
    return (i,size,digest[7:].lower(),asset_url(tag,name))

def release_info(tag,revision,opener=open_http):
    """Only currently published stable release and exactly one native package."""
    _,_,v=request_version([tag,revision])
    try:data=json.loads(read_bytes(API+'/releases/latest',MAX_JSON,opener))
    except (ValueError,UnicodeError) as exc:raise UpdateError('Invalid GitHub release JSON') from exc
    if (not isinstance(data,dict) or data.get('tag_name')!=tag or data.get('draft') is not False or
        data.get('prerelease') is not False or type(data.get('id')) is not int or data['id']<=0 or
        data.get('html_url')!=WEB+'/releases/tag/'+tag or data.get('url')!=API+'/releases/'+str(data['id'])):
        raise UpdateError('Stable published release changed; check updates again')
    assets=data.get('assets')
    if not isinstance(assets,list) or not 1<=len(assets)<=80:raise UpdateError('Unexpected release asset list')
    all_names=[]
    for asset in assets:
        if not isinstance(asset,dict) or not isinstance(asset.get('name'),str):raise UpdateError('Malformed asset')
        all_names.append(asset['name'])
    if len(set(all_names))!=len(all_names):raise UpdateError('Duplicate release asset names')
    expected=package_name(v)
    competing=[n for n in all_names if re.fullmatch(r'aj159-studio-'+re.escape(tag[1:])+'-'+REV+r'-x86_64\.pkg\.tar\.zst',n)]
    if competing!=[expected] or 'SHA256SUMS' not in all_names:raise UpdateError('No unique matching package and checksum list')
    package=verified_asset(assets[all_names.index(expected)],tag,expected,MAX_PACKAGE)
    manifest=verified_asset(assets[all_names.index('SHA256SUMS')],tag,'SHA256SUMS',MAX_MANIFEST)
    if package[0]==manifest[0]:raise UpdateError('Asset IDs conflict')
    return (data['id'],package,manifest)

def verify_manifest(data,name,digest):
    try:lines=data.decode('ascii').splitlines()
    except UnicodeError as exc:raise UpdateError('Invalid SHA256SUMS encoding') from exc
    matches=[]
    for line in lines:
        m=re.fullmatch('('+SHA+')[ \\t]+\\*?([^\\r\\n]+)',line)
        if m and m.group(2)==name:matches.append(m.group(1).lower())
    if matches!=[digest]:raise UpdateError('Release checksum and API digest disagree')

def pacman_run(args,*,timeout=45,runner=subprocess.run):
    # Commands are formed internally; no caller path, arguments, config, or env.
    r=runner([PACMAN,*args],check=False,stdin=subprocess.DEVNULL,
             stdout=subprocess.PIPE,stderr=subprocess.PIPE,text=True,
             errors='replace',env=ENV,cwd='/',timeout=timeout)
    if r.returncode!=0:raise UpdateError('Pacman query failed')
    return r.stdout

def installed_version(query=pacman_run):
    result=query(['-Q','aj159-studio']).strip()
    m=re.fullmatch('aj159-studio ('+VER+'-'+REV+')',result)
    if not m:raise UpdateError('Cannot confirm currently installed AJ159 Studio version')
    return m.group(1)

def verify_package_metadata(path,wanted,query=pacman_run):
    if query(['-Qp','--',str(path)]).strip()!='aj159-studio '+wanted:
        raise UpdateError('Pacman reports wrong package name or version')
    info=query(['-Qip','--',str(path)])
    arches=re.findall(r'^Architecture\s*:\s*([^\r\n]*)$',info,re.M)
    if [x.strip() for x in arches]!=['x86_64']:
        raise UpdateError('Package architecture not x86_64')

def emit(stage,**extra):
    print(json.dumps({'stage':stage,**extra},ensure_ascii=False),flush=True)

def install_transaction(path,runner=subprocess.run):
    # No timeout here: killing pacman mid-transaction risks corrupting install.
    # Capture outputs so UI receives machine-readable progress from the helper.
    r=runner([PACMAN,'-U','--noconfirm','--needed','--',str(path)],
             check=False,stdin=subprocess.DEVNULL,stdout=subprocess.PIPE,
             stderr=subprocess.PIPE,text=True,errors='replace',env=ENV,cwd='/')
    if r.returncode!=0:
        raise UpdateError('Package installation failed; inspect pacman log; no automatic retry')

def install_release(tag,revision,*,opener=open_http,query=pacman_run,installer=install_transaction,
                    progress=emit,temp_parent='/var/tmp'):
    """Pure transaction coordinator under injected fixture services in tests."""
    _,_,wanted=request_version([tag,revision])
    old=installed_version(query)
    if version_key(wanted)<=version_key(old):raise UpdateError('Release is not newer than installed package')
    progress('checking',version=wanted)
    identity=release_info(tag,revision,opener)
    _,package,manifest=identity
    _,n,pkg_sha,url=package
    _,mn,m_sha,murl=manifest
    name=package_name(wanted)
    contents=read_bytes(murl,MAX_MANIFEST,opener,expected=mn)
    if hashlib.sha256(contents).hexdigest()!=m_sha:raise UpdateError('Checksum manifest digest mismatch')
    verify_manifest(contents,name,pkg_sha)
    # On production this is created by root in /var/tmp, permissions 0700. All
    # downloads and checks happen here; user never controls or supplies the path.
    with tempfile.TemporaryDirectory(prefix='aj159-update-',dir=temp_parent) as folder:
        root=Path(folder);root.chmod(0o700);p=root/name
        progress('downloading',version=wanted,total_bytes=n)
        h=hashlib.sha256();total=0;last=0
        with p.open('xb') as out:
            os.chmod(p,0o600)
            for b in blocks(url,MAX_PACKAGE,opener,expected=n):
                total+=len(b)
                if total>n:raise UpdateError('Package exceeds advertised size')
                h.update(b);out.write(b)
                if total-last>=262144 or total==n:
                    progress('downloading',version=wanted,received_bytes=total,total_bytes=n);last=total
            out.flush();os.fsync(out.fileno())
        if total!=n or h.hexdigest()!=pkg_sha:raise UpdateError('Package SHA-256 mismatch')
        progress('verifying',version=wanted)
        verify_package_metadata(p,wanted,query)
        if release_info(tag,revision,opener)!=identity:raise UpdateError('Published release changed during download')
        if installed_version(query)!=old:raise UpdateError('Installed package changed during update; check again')
        progress('installing',version=wanted)
        installer(p)
        if installed_version(query)!=wanted:raise UpdateError('Pacman did not confirm installed version')
        progress('complete',ok=True,version=wanted)
    return wanted

def trusted_file(path):
    st=os.lstat(path)
    return stat.S_ISREG(st.st_mode) and st.st_uid==0 and not(st.st_mode&0o022)

def trusted_dir(path):
    st=os.lstat(path)
    return stat.S_ISDIR(st.st_mode) and st.st_uid==0 and not(st.st_mode&0o022)

def root_guard():
    if os.geteuid()!=0:raise UpdateError('System administrator authorization required')
    if Path(__file__).resolve()!=ROOT/'update-helper':raise UpdateError('Use the installed update helper')
    for p in (Path('/usr'),Path('/usr/lib'),ROOT):
        if not trusted_dir(p):raise UpdateError('Privileged helper path is not root-owned and protected')
    if not trusted_file(ROOT/'update-helper') or not trusted_file(Path(PACMAN)):
        raise UpdateError('Privileged executable is not root-owned and protected')
    # /etc/os-release may be a distro symlink; content is only used to reject
    # unsupported environments. Pacman must still confirm package and arch.
    if os.uname().sysname!='Linux' or os.uname().machine!='x86_64':
        raise UpdateError('Only Arch Linux x86_64 is supported')
    if not any(line.strip() in ('ID=arch','ID="arch"') for line in Path('/etc/os-release').read_text().splitlines()):
        raise UpdateError('Only Arch Linux is supported')

@contextlib.contextmanager
def update_lock():
    if not trusted_dir(LOCK.parent):raise UpdateError('Unsafe system update lock directory')
    fd=os.open(LOCK,os.O_CREAT|os.O_RDWR|os.O_NOFOLLOW,0o600)
    try:
        st=os.fstat(fd)
        if not stat.S_ISREG(st.st_mode) or st.st_uid!=0 or (st.st_mode&0o077) or st.st_nlink!=1:
            raise UpdateError('Unsafe update lock')
        try:fcntl.flock(fd,fcntl.LOCK_EX|fcntl.LOCK_NB)
        except BlockingIOError as exc:raise UpdateError('Another AJ159 Studio update is already running') from exc
        yield
    finally:os.close(fd)

def main(args=None):
    try:
        tag,rev,_=request_version(list(sys.argv[1:] if args is None else args))
        root_guard()
        os.environ.clear();os.environ.update(ENV)
        os.chdir('/');os.umask(0o077)
        with update_lock():install_release(tag,rev)
        return 0
    except (UpdateError,OSError,subprocess.SubprocessError,ValueError) as exc:
        emit('error',ok=False,error=str(exc)[:500])
        return 1

if __name__=='__main__':sys.exit(main())
