"""Stage checked files only into a *package root*, not the live system."""
from pathlib import Path
from shutil import copyfile
import argparse, os, subprocess, sys
p=argparse.ArgumentParser()
p.add_argument('--src',required=True,type=Path)
p.add_argument('--dest',required=True,type=Path)
p.add_argument('--binary',required=True,type=Path)
a=p.parse_args(); src=a.src.resolve(); dest=a.dest.resolve()
if str(dest)=='/' or src==dest or dest in src.parents: raise SystemExit("destination must be private staging dir")
def put(source,out,mode=0o644):
    source=Path(source); out=dest/out
    if not source.is_file() or source.is_symlink(): raise ValueError(source)
    out.parent.mkdir(parents=True, exist_ok=True); copyfile(source,out); out.chmod(mode)
def wrapper(name,relative):
    out=dest/'usr/bin'/name; out.parent.mkdir(parents=True,exist_ok=True)
    out.write_text('#!/bin/sh\nset -eu\nself=$(/usr/bin/realpath -- "$0")\nusr=${self%/bin/*}\nexec /usr/bin/python3 -I -B "$usr/share/aj159-studio/launch.py" '+relative+' "$@"\n'); out.chmod(0o755)
root='usr/share/aj159-studio/'
put(a.binary,'usr/bin/aj159ctl',0o755)
for f in ['aj159_studio.py','style.css','studio_model.py','app_updates.py','app_install.py','studio_tray.py','safe_dialogs.py','auto_profiles.py','dpi_stages.py','studio_battery.py','media_library.py','tray.svg','device.svg','instrument.svg','app-icon.svg','tray.png','app-icon.png','instrument.png']:put(src/'ui'/f,root+'ui/'+f)
put(src/'dock/aj159_dock.py',root+'dock/aj159_dock.py')
put(src/'updater/aj159_update.py',root+'updater/aj159_update.py')
put(src/'updater/root_update.py','usr/lib/aj159-studio/update-helper',0o755)
put(src/'packaging/io.github.MrQuster.AJ159Studio.update.policy','usr/share/polkit-1/actions/io.github.MrQuster.AJ159Studio.update.policy')
for scale in (16,24,32,48,64,128,256):
    put(src/'packaging/icons'/f'{scale}.png', f'usr/share/icons/hicolor/{scale}x{scale}/apps/aj159-studio.png')
put(src/'packaging/icons/aj159-studio-symbolic.svg','usr/share/icons/hicolor/scalable/apps/aj159-studio-symbolic.svg')
put(src/'packaging/launch.py',root+'launch.py')
put(src/'ui/device.svg','usr/share/icons/hicolor/scalable/apps/aj159-studio.svg')
put(src/'packaging/aj159-studio.desktop','usr/share/applications/aj159-studio.desktop')
put(src/'backend/udev/70-aj159-studio.rules','usr/lib/udev/rules.d/70-aj159-studio.rules')
for n in ('README.md','README.ru.md','research/protocol/COMPATIBILITY.md','research/protocol/catalog_fixture.json'):
    put(src/n,'usr/share/doc/aj159-studio/'+Path(n).name)
for n in ('docs/QA.md','docs/QA-0.2.md','docs/QA-0.3.md','docs/screenshot.png'):
    if (src/n).is_file():put(src/n,'usr/share/doc/aj159-studio/'+n)
if (src/'LICENSE').is_file():put(src/'LICENSE','usr/share/licenses/aj159-studio/LICENSE.studio')
for sub in ('backend','dock','updater','ui'):
    for f in sorted((src/sub).glob('*.md')):
        put(f,'usr/share/doc/aj159-studio/'+sub+'/'+f.name)
for f in sorted((src/'backend').glob('LICENSE*')):
    put(f,'usr/share/licenses/aj159-studio/'+f.name)
for n in (('aj159-studio','ui'),('aj159-dock','dock'),('aj159-update','updater')):wrapper(*n)
