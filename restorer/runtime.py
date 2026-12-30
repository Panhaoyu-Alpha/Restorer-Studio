"""Bundled desktop JDK. Never search working directory or browser-supplied paths."""
import os,sys
from pathlib import Path

def bundled():
    exe = Path(sys.executable).resolve()
    if getattr(sys,'frozen',False):
        parent=exe.parent
    elif exe.parent.name.lower()=='runtime' and os.name=='nt':
        parent=exe.parent.parent
    elif exe.parent.name=='bin' and exe.parent.parent.name=='python' and exe.parents[2].name in ('x64','arm64'):
        parent=exe.parents[2]
    else:
        parent=Path(__file__).resolve().parent.parent
    candidate=parent/'java25'/'bin'/('java.exe' if os.name=='nt' else 'java')
    if candidate.is_file():return candidate
    return None
