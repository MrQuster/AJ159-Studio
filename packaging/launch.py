"""Isolated Python: applications resolve their sibling modules, not cwd/PYTHONPATH."""
import runpy, sys
from pathlib import Path
entries={'ui':'ui/aj159_studio.py','dock':'dock/aj159_dock.py','updater':'updater/aj159_update.py'}
if len(sys.argv)<2 or sys.argv[1] not in entries:
    raise SystemExit('unknown entrypoint')
f=Path(__file__).resolve().parent/entries[sys.argv[1]]
sys.path.insert(0,str(f.parent));sys.argv[:2]=[str(f)]
runpy.run_path(str(f),run_name='__main__')
