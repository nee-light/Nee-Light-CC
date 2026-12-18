"""Only known generated audio is disposable; journals and installed games aren't."""
import re,sys,time
from pathlib import Path
from . import model
from .shared_sound import _cache_guard

def audio_root():
    return (Path(sys.executable).resolve().parent if getattr(sys,'frozen',False) else model.BASE)/'dat/audio'

def cleanup_audio(base=None):
    base=Path(base) if base else audio_root();removed=0
    if not base.exists() or base.is_symlink():return removed
    for folder in base.iterdir():
        if folder.is_symlink() or not folder.is_dir() or not re.fullmatch('[0-9a-f]{16,64}',folder.name):continue
        try:
            deadline=time.monotonic()+.1
            with _cache_guard(folder,lambda:time.monotonic()>deadline) as acquired:
                if not acquired:continue
                for path in folder.iterdir():
                    if path.is_symlink() or not path.is_file():continue
                    if re.fullmatch(r'(normal|bonus|lever|line_[123]|win_small|win_bonus|win_777|ng|cherry|coin_change|SE_[0-9]{3}-[a-zA-Z0-9_-]+)(?:\.new)?\.wav',path.name):
                        try:n=path.stat().st_size;path.unlink();removed+=n
                        except OSError:pass
        except (OSError,TimeoutError):pass
    # Stable lock sidecars remain. Never replace an inode used by another build.
    return removed
