"""Manifest-bound auxiliary updates; user data and path escapes are never targets."""
import os, re, stat
from pathlib import Path, PurePosixPath
from nee_core.protocol import require

PROTECTED = {'app','dat','log','nee-light-data','settings.json','config.json','update.json',
             'update-result.json','update-pending.json','last-update-result.json','installed-patches.json','job.json','update.ps1','helper-process.json','helper-output.log','client-app.lock','wallet','wallets','secrets'}

def relative(name):
    require(type(name) is str and name.startswith('patch/'), 'UPDATE_INVALID')
    parts=name.split('/')[1:]
    require(bool(parts) and all(p and p not in ('.','..') and not p.endswith(('.', ' ')) and
        not any(c in p for c in '\\:< >"|?*'.replace(' ','')) and all(ord(c)>=32 for c in p) and
        not re.fullmatch(r'(CON|PRN|AUX|NUL|COM[1-9]|LPT[1-9])(?:\..*)?',p,re.I) for p in parts), 'UPDATE_INVALID')
    require(all(p.casefold() not in PROTECTED and not p.startswith('.') and
        not p.casefold().startswith(('wallet.','seed.','private.','nee-update-')) and
        Path(p).suffix.casefold() not in ('.dpapi','.key','.nlck','.pem','.neelink') for p in parts), 'UPDATE_PROTECTED')
    require(parts[0].casefold() not in ('nee_light_cc.exe','update.ps1','job.json'), 'UPDATE_PROTECTED')
    return Path(*parts)

def target(root,name):
    root=Path(root).absolute();rel=relative(name);result=root/rel
    for p in [root,*reversed(result.parents),result]:
        if p!=root and root not in p.parents:continue
        if p.exists() or p.is_symlink():
            info=p.lstat()
            require(not p.is_symlink() and not (getattr(info,'st_file_attributes',0)&0x400),'UPDATE_INVALID')
            if p!=result:require(p.is_dir(),'UPDATE_INVALID')
    require(root.resolve() in result.resolve().parents,'UPDATE_INVALID')
    return result

def apply_local(entries, root, check):
    """Portable integration harness for the same stage/backup/check transaction.

    The production Windows helper implements these steps after the exe exits.
    No entry contains code to execute.
    """
    import shutil,tempfile
    from .updater import sha256
    backups=[]
    with tempfile.TemporaryDirectory(prefix='nee-patch-') as temporary:
        try:
            for index,entry in enumerate(entries):
                destination=target(root,entry['name']);source=Path(entry['staged'])
                require(sha256(source)==entry['sha256'],'UPDATE_HASH_MISMATCH')
                old=Path(temporary)/str(index) if destination.exists() else None
                if old:shutil.copy2(destination,old)
                backups.append((destination,old));destination.parent.mkdir(parents=True,exist_ok=True)
                shutil.copy2(source,destination)
            require(check(),'UPDATE_SELF_CHECK_FAILED')
        except BaseException:
            for destination,old in reversed(backups):
                if old:shutil.copy2(old,destination)
                else:destination.unlink(missing_ok=True)
            raise
