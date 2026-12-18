"""Prepare the Client-wide numbered SE pool for the native 16 kHz mono Mixer.

Games can use the returned SE_001...SE_011 keys directly; Slots adds its own
legacy event aliases without copying or changing the approved source WAVs.
"""
import array
from contextlib import contextmanager
import errno
import hashlib
import io
import sys
import tempfile
import threading
import time
import wave
from pathlib import Path
from .shared_assets import SE_FILES, se_path

_PREPARE_LOCK = threading.Lock()
_MEMORY_SE = {}
_MEMORY_SE_LOCK = threading.Lock()
_WINDOWS = sys.platform == 'win32'
_LOCK_TIMEOUT = 10.0


def _file_lock(handle, unlock=False):
    handle.seek(0)
    if _WINDOWS:
        import msvcrt
        msvcrt.locking(handle.fileno(), msvcrt.LK_UNLCK if unlock else msvcrt.LK_NBLCK, 1)
    else:
        import fcntl
        fcntl.flock(handle.fileno(), fcntl.LOCK_UN if unlock else fcntl.LOCK_EX | fcntl.LOCK_NB)


@contextmanager
def _cache_guard(directory, cancel):
    """Serialize validation through publication, across threads and processes.

    The OS releases the sidecar lock if a process exits. Never unlink the lock
    file: replacing its inode would let two processes acquire different locks.
    """
    deadline = time.monotonic() + _LOCK_TIMEOUT
    thread_locked = file_locked = False
    handle = None
    try:
        while not thread_locked:
            if cancel():
                yield False
                return
            if time.monotonic() >= deadline:
                raise TimeoutError('SHARED_SE_CACHE_BUSY')
            thread_locked = _PREPARE_LOCK.acquire(timeout=.025)
        directory.mkdir(parents=True, exist_ok=True)
        handle = (directory / '.se-cache.lock').open('a+b')
        while not file_locked:
            if cancel():
                yield False
                return
            try:
                _file_lock(handle)
                file_locked = True
            except OSError as error:
                if error.errno not in (errno.EACCES, errno.EAGAIN, errno.EDEADLK):
                    raise
                if time.monotonic() >= deadline:
                    raise TimeoutError('SHARED_SE_CACHE_BUSY') from error
                time.sleep(.025)
        yield True
    finally:
        try:
            if handle is not None:
                try:
                    if file_locked:
                        _file_lock(handle, unlock=True)
                finally:
                    handle.close()
        finally:
            if thread_locked:
                _PREPARE_LOCK.release()


def _publish_cache(temporary, path, frames, cancel):
    """Publish atomically; tolerate transient Windows sharing violations only.

    A valid destination from another/older process can be reused. Persistent
    access denial still fails instead of claiming that the audio is ready.
    """
    for attempt in range(8):
        if cancel():
            return False
        try:
            temporary.replace(path)
            return True
        except PermissionError:
            if _valid_cache(path, frames):
                return True
            if attempt == 7:
                raise
            time.sleep(min(.02 * 2**attempt, .2))


def _valid_cache(path, frames):
    try:
        with wave.open(str(path), 'rb') as wav:
            return ((wav.getnchannels(), wav.getsampwidth(), wav.getframerate(), wav.getnframes())
                    == (1, 2, 16000, frames)
                    and len(wav.readframes(frames)) == frames * 2)
    except (OSError, EOFError, wave.Error):
        return False


def prepare_se(root, directory, cancel=lambda: False):
    directory = Path(directory)
    with _cache_guard(directory, cancel) as acquired:
        if not acquired:
            return None
        return _prepare_se_locked(root, directory, cancel)

def prepare_se_memory(root,cancel=lambda:False):
    """Approved PCM conversion in RAM, shared by every game in this process."""
    raw_files={ident:se_path(root,ident).read_bytes() for ident in SE_FILES}
    key=hashlib.sha256(b''.join(raw_files.values())).hexdigest()
    with _MEMORY_SE_LOCK:
        if key in _MEMORY_SE:return dict(_MEMORY_SE[key])
    paths={}
    for ident in SE_FILES:
        if cancel():return None
        raw=raw_files[ident]
        with wave.open(io.BytesIO(raw),'rb') as wav:
            if (wav.getnchannels(),wav.getsampwidth(),wav.getframerate(),wav.getcomptype())!=(2,2,32000,'NONE'):raise ValueError('shared SE format')
            pcm=array.array('h');pcm.frombytes(wav.readframes(wav.getnframes()))
        if sys.byteorder!='little':pcm.byteswap()
        mono=array.array('h',(round(sum(pcm[i:i+4])/4) for i in range(0,len(pcm)-3,4)))
        if sys.byteorder!='little':mono.byteswap()
        stream=io.BytesIO()
        with wave.open(stream,'wb') as wav:wav.setnchannels(1);wav.setsampwidth(2);wav.setframerate(16000);wav.writeframes(mono.tobytes())
        paths[ident]=stream.getvalue()
    with _MEMORY_SE_LOCK:_MEMORY_SE.clear();_MEMORY_SE[key]=paths
    return dict(paths)


def _prepare_se_locked(root, directory, cancel):
    paths = {}
    for ident in SE_FILES:
        if cancel():
            return None
        source = se_path(root, ident)
        raw = source.read_bytes()
        digest = hashlib.sha256(raw).hexdigest()[:16]
        path = directory / (ident + '-' + digest + '.wav')
        with wave.open(io.BytesIO(raw), 'rb') as wav:
            frames = wav.getnframes()
            if (wav.getnchannels(), wav.getsampwidth(), wav.getframerate(), wav.getcomptype()) != (2, 2, 32000, 'NONE'):
                raise ValueError('shared SE format: ' + ident)
        if not _valid_cache(path, frames // 2):
            with wave.open(io.BytesIO(raw), 'rb') as wav:
                if (wav.getnchannels(), wav.getsampwidth(), wav.getframerate(), wav.getcomptype()) != (2, 2, 32000, 'NONE'):
                    raise ValueError('shared SE format: ' + ident)
                pcm = array.array('h')
                pcm.frombytes(wav.readframes(wav.getnframes()))
            if sys.byteorder != 'little':
                pcm.byteswap()
            # Preserve the exact approved stereo32k -> mono16k conversion.
            mono = array.array('h', (round(sum(pcm[i:i+4]) / 4) for i in range(0, len(pcm)-3, 4)))
            if sys.byteorder != 'little':
                mono.byteswap()
            # Multiple game windows can prepare the same shared pool safely.
            with tempfile.NamedTemporaryFile(dir=directory, prefix=ident+'-', suffix='.new.wav', delete=False) as temp:
                temporary = Path(temp.name)
            try:
                with wave.open(str(temporary), 'wb') as wav:
                    wav.setnchannels(1)
                    wav.setsampwidth(2)
                    wav.setframerate(16000)
                    wav.writeframes(mono.tobytes())
                if not _publish_cache(temporary, path, frames // 2, cancel):
                    return None
            finally:
                temporary.unlink(missing_ok=True)
        paths[ident] = str(path)
    return paths
