"""Load verified external asset patches into a onefile resource directory."""
import json, shutil, sys
from pathlib import Path
from . import VERSION, BUILD

def overlay(root):
    if not getattr(sys,'frozen',False):return
    from .patching import target,relative
    from .updater import sha256
    base=Path(sys.executable).resolve().parent;receipt=base/'installed-patches.json'
    try:
        if receipt.is_symlink() or receipt.stat().st_size>65536:return
        value=json.loads(receipt.read_text('utf-8'))
        if value.get('version')!=VERSION or value.get('build')!=BUILD:return
        files=value.get('files',{})
        if type(files) is not dict or len(files)>128:return
        for name,digest in files.items():
            rel=relative(name)
            # Aux files may be installed, but only passive assets override bundled
            # resources. Python modules and arbitrary code never enter _MEIPASS.
            if rel.parts[0]!='assets' or rel.suffix.lower() not in ('.png','.jpg','.jpeg','.svg','.json','.md','.txt'):continue
            source=target(base,name);destination=Path(root)/rel
            if sha256(source)!=digest:raise ValueError()
            if Path(root).resolve() not in destination.resolve().parents:raise ValueError()
            destination.parent.mkdir(parents=True,exist_ok=True);shutil.copy2(source,destination)
    except (OSError,ValueError,TypeError,KeyError):
        from .diagnosis import event
        event('asset_patch_unavailable')
