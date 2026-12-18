"""Small, local-only diagnostics. Payloads, exception messages and secrets stay out."""
import json, os, re, sys, threading
from datetime import datetime, timezone
from pathlib import Path

_lock = threading.RLock()
_directory = None
STARTUP_FILE = 'shindan_startup.log'
STARTUP_BYTES = 50_000
_EXCEPTIONS = frozenset((
    'ValueError', 'TypeError', 'RuntimeError', 'OSError', 'ClientError', 'CoreError',
    'TimeoutError', 'ModuleNotFoundError', 'ImportError', 'AttributeError', 'FileNotFoundError',
))
_MODULES = frozenset(('numpy', 'numpy.fft', 'PySide6.QtMultimedia'))
_CODES = frozenset((
    'GAME_HOST_FAILED', 'GAME_HOST_MESSAGE', 'GAME_ENTRY_INVALID', 'GAME_PACKAGE_INVALID',
    'GAME_PACKAGE_MISSING', 'GAME_RUNTIME_UNSUPPORTED', 'GAME_UPDATE_REQUIRED',
    'GAME_PREVIEW_SCOPE', 'CLIENT_UPDATE_REQUIRED', 'START_TIMEOUT',
    'FailedToStart', 'Crashed', 'Timedout', 'WriteError', 'ReadError', 'UnknownError',
    'NormalExit', 'CrashExit',
))

def configure(directory):
    global _directory
    _directory = Path(directory) if directory is not None else None

def failure_fields(error):
    fields = {'exception': type(error).__name__, 'code': getattr(error, 'code', None)}
    if isinstance(error, ModuleNotFoundError):
        fields['dependency'] = error.name
    return {name: value for name, value in fields.items()
            if type(value) is str and value in _FAILURE_FIELDS[name]}


_FAILURE_FIELDS = {'exception': _EXCEPTIONS, 'code': _CODES, 'dependency': _MODULES}


def _tail(path, cap):
    with path.open('rb') as stream:
        size = stream.seek(0, os.SEEK_END)
        stream.seek(max(0, size - cap))
        data = stream.read(cap)
    return data.partition(b'\n')[2] if size > cap else data


def startup_log():
    with _lock:
        if _directory is None or _directory.is_symlink():
            return ''
        path = _directory / STARTUP_FILE
        if path.is_symlink() or not path.is_file():
            return ''
        try:
            return _tail(path, STARTUP_BYTES).decode('utf-8', errors='replace')
        except OSError:
            return ''


def event(name, game_id=None, *, startup=False, **values):
    if _directory is None:
        return
    try:
        if not re.fullmatch('[a-z_]{1,48}', name):
            return
        row = {'time': datetime.now(timezone.utc).isoformat(timespec='seconds'), 'event': name}
        # Deliberate allowlist. Never repr(error), traceback locals or request bodies.
        for field in ('height', 'elapsed_ms', 'count', 'exit_code', 'build'):
            if type(values.get(field)) is int:
                row[field] = values[field]
        for field in ('version',):
            if type(values.get(field)) is str and re.fullmatch(r'\d{1,3}\.\d{1,3}\.\d{1,3}', values[field]):
                row[field] = values[field]
        for field, allowed in _FAILURE_FIELDS.items():
            value = values.get(field)
            if type(value) is str and value in allowed:
                row[field] = value
        game = str(game_id) if game_id is not None else None
        # Numeric game IDs use their original names; other app IDs get a stable
        # non-secret filename, with no user-controlled path components.
        if game is not None:
            import hashlib
            game = game if re.fullmatch('[0-9]{1,20}', game) else hashlib.sha256(game.encode()).hexdigest()[:16]
        cap = 10000 if game is not None else 20000
        filename = 'shindan_game' + game + '.log' if game is not None else 'shindan_diagnosis.log'
        if startup:
            cap, filename = STARTUP_BYTES, STARTUP_FILE
            if game is not None:
                row['game_id'] = game
        line = (json.dumps(row, ensure_ascii=True, separators=(',', ':')) + '\n').encode()
        with _lock:
            _directory.mkdir(parents=True, exist_ok=True)
            if _directory.is_symlink():
                return
            path = _directory / filename
            if path.is_symlink():
                return
            old = _tail(path, cap) if path.exists() else b''
            lines = old.splitlines(keepends=True) + [line]
            total = len(old) + len(line)
            first = 0
            while total > cap and first < len(lines):
                total -= len(lines[first])
                first += 1
            temporary = path.with_suffix('.tmp')
            if temporary.is_symlink():
                return
            temporary.write_bytes(b''.join(lines[first:]))
            os.replace(temporary, path)
    except Exception:
        pass  # Diagnostics must never break a wallet operation or shutdown.

def install(directory):
    configure(directory)
    previous = sys.excepthook
    def exception(kind, value, tb):
        event('unhandled_exception', exception=kind.__name__)
        previous(kind, value, tb)
    sys.excepthook = exception
    original = threading.excepthook
    def thread_exception(args):
        event('thread_exception', exception=args.exc_type.__name__)
        original(args)
    threading.excepthook = thread_exception
