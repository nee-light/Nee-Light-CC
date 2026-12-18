"""Offline companion keys for independently salted, password-compatible backups."""
import hashlib
import json
from pathlib import Path

from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from nee_core.protocol import CoreError, atomic_write, decode, require
from . import model
from .account_state import wallet_module

EXT = {'polygon': '.polkey', 'solana': '.solkey', 'nee': '.nlckey'}
MAGIC = b'NLC-RECOVERY-1\0'


def read(path, limit=32768):
    path = Path(path)
    require(path.is_file() and 0 < path.stat().st_size <= limit, 'BACKUP_INVALID')
    with path.open('rb') as stream:
        data = stream.read(limit + 1)
    require(0 < len(data) <= limit, 'BACKUP_INVALID')
    return data


def header(kind, raw):
    return MAGIC + kind.encode('ascii') + b'\0' + hashlib.sha256(raw).digest()


def open_pair(kind, raw, companion):
    prefix = header(kind, raw)
    require(len(companion) == len(prefix) + 32 and companion.startswith(prefix),
            'RECOVERY_PAIR_INVALID')
    key = companion[-32:]
    if kind.startswith('nee:'):
        return model._decrypt_backup(raw, kind[4:], lambda salt: key)
    vault = wallet_module(kind)
    require(raw.startswith(vault.BACKUP), 'RECOVERY_PAIR_INVALID')
    blob = raw[len(vault.BACKUP):]
    try:
        plain = AESGCM(key).decrypt(blob[16:28], blob[28:], vault.BACKUP)
        return vault.validate(decode(plain))
    except Exception:
        raise CoreError('RECOVERY_PAIR_INVALID') from None


def load_pair(kind, backup, key_file):
    return open_pair(kind, read(backup), read(key_file, 256))


def save_key(kind, backup, target, companion):
    target = Path(target)
    require(not Path(backup).parent.samefile(target.parent), 'RECOVERY_SEPARATE')
    raw = read(backup)
    open_pair(kind, raw, companion)
    atomic_write(target, companion, overwrite=False)
    load_pair(kind, backup, target)


def export_external(chain, value, password, path):
    vault = wallet_module(chain)
    # Never expose the key to the on-device vault. Re-seal with fresh salt and nonce.
    blob = vault.seal(value, password)
    raw = vault.BACKUP + blob
    companion = header(chain, raw) + vault.derive(password, blob[:16])
    atomic_write(path, raw, overwrite=False)
    require(read(path) == raw and vault.read_backup(path, password) == value, 'BACKUP_INVALID')
    vault.record_backup(True, str(Path(path).resolve()))
    return companion


def export_drawer(wallet, password, name, path):
    value = model.backup_encrypt(wallet, password, name)
    raw = json.dumps(value).encode('utf-8')
    kind = 'nee:' + wallet.environment
    companion = header(kind, raw) + model.backup_key(password, bytes.fromhex(value['salt']))
    atomic_write(path, raw, overwrite=False)
    require(read(path) == raw and model.backup_decrypt(raw, password, wallet.environment).public_key
            == wallet.public_key, 'BACKUP_INVALID')
    return companion
