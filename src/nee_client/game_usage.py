"""OS-owned usage markers: keep running optional packages through an update."""
import os,secrets,re
from .shared_sound import _file_lock

class Lease:
    def __init__(self,directory,package_hash):
        self.path=directory/('.use-'+package_hash+'-'+secrets.token_hex(16)+'.lock')
        self.handle=self.path.open('x+b');self.handle.write(b'1');self.handle.flush();_file_lock(self.handle)
    def close(self):
        if self.handle is None:return
        try:_file_lock(self.handle,unlock=True)
        finally:self.handle.close();self.handle=None
        try:self.path.unlink()
        except OSError:pass

def active(directory,package_hash):
    for path in directory.glob('.use-'+package_hash+'-*.lock'):
        if path.is_symlink() or not re.fullmatch(r'\.use-[0-9a-f]{64}-[0-9a-f]{32}\.lock',path.name):continue
        handle=None
        try:
            handle=path.open('r+b')
            try:_file_lock(handle)
            except OSError:return True
            _file_lock(handle,unlock=True);handle.close();handle=None;path.unlink()
        except OSError:return True
        finally:
            if handle:handle.close()
    return False
