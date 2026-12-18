"""Local wallet rotation. Keep encrypted originals and all transfer records."""
from copy import deepcopy
from datetime import datetime
import hashlib
import secrets

from nee_core.protocol import CoreError, atomic_write, require
from . import model, recovery
from .account_state import wallet_module


def snapshot(ctrl, chain):
    vault = wallet_module(chain)
    require(vault.path().is_file() and not vault.path().is_symlink(), 'RECOVERY_CHANGED')
    return (deepcopy(ctrl.settings['external'][chain]), vault.fingerprint())


def guard(ctrl, chain, expected):
    vault = wallet_module(chain)
    require(not (ctrl.foreground_busy() or ctrl.game_mode or ctrl.closing
                 or ctrl.maintenance_state().get('operations_disabled')), 'RECOVERY_BUSY')
    require(not any((vault.path().parent/'transfers').glob('*/pending.json')), 'RECOVERY_BUSY')
    require(not any(item[0] in ('external_submit','external_resume','shop_buy')
                    for item in ctrl.queued), 'RECOVERY_BUSY')
    require(snapshot(ctrl, chain) == expected, 'RECOVERY_CHANGED')


def verify(ctrl, chain, expected, value):
    guard(ctrl, chain, expected)
    profile, fingerprint = expected
    addresses = wallet_module(chain).public_accounts(value)
    require(profile.get('key_id') == fingerprint and profile.get('accounts') == addresses,
            'RECOVERY_DIFFERENT')
    index = profile.get('selected_account', 0)
    require(type(index) is int and 0 <= index < len(addresses) and
            addresses[index] == profile['address'], 'RECOVERY_DIFFERENT')


def archives(chain):
    return wallet_module(chain).path().parent / 'retired'


def read_archive(chain, path, password):
    vault = wallet_module(chain)
    try:
        raw = recovery.read(path)
        require(raw.startswith(vault.MAGIC), 'RECOVERY_PASSWORD')
        blob = model.windows_crypto.unprotect(raw[len(vault.MAGIC):])
        return vault.open_sealed(blob, password)
    except Exception:
        raise CoreError('RECOVERY_PASSWORD') from None


def reset(ctrl, chain, expected, *, pair=None, lost=False):
    # Never switch to the no-backup path on read/verification failure.
    if lost is True:
        require(pair is None, 'RECOVERY_PAIR_INVALID')
    else:
        require(lost is False and pair and len(pair) == 2, 'RECOVERY_PAIR_INVALID')
        verify(ctrl, chain, expected, recovery.load_pair(chain, *pair))
    return _replace(ctrl, chain, expected, None)


def rekey(ctrl, chain, expected, value, password):
    vault = wallet_module(chain)
    verify(ctrl, chain, expected, value)
    sealed = model.windows_crypto.protect(vault.seal(value, password))
    require(vault.open_sealed(model.windows_crypto.unprotect(sealed), password) == value,
            'RECOVERY_DIFFERENT')
    _replace(ctrl, chain, expected, vault.MAGIC + sealed)
    vault.record_backup(False)


def _replace(ctrl, chain, expected, replacement):
    guard(ctrl, chain, expected)
    vault = wallet_module(chain)
    path = vault.path()
    old = recovery.read(path)
    require(hashlib.sha256(old).hexdigest() == expected[1], 'RECOVERY_CHANGED')
    name = datetime.now().strftime('%Y%m%d-%H%M%S') + '-' + secrets.token_hex(6)
    archived = archives(chain) / (chain + '-' + name + '.dpapi')
    archived.parent.mkdir(parents=True,exist_ok=True)
    require(not archived.exists() and not archived.parent.is_symlink()
            and archived.parent.resolve().parent == path.parent.resolve(), 'RECOVERY_STORAGE')
    if replacement is not None:
        atomic_write(archived, old, overwrite=False)
        require(recovery.read(archived) == old, 'RECOVERY_STORAGE')
    updated = deepcopy(ctrl.settings)
    profile = updated['external'][chain]
    if replacement is None:
        profile.update(address='', accounts=[], key_id='', selected_account=0)
    else:
        profile['key_id'] = hashlib.sha256(replacement).hexdigest()
    guard(ctrl, chain, expected)
    if replacement is None:
        path.rename(archived)
    try:
        if replacement is None:
            require(recovery.read(archived) == old, 'RECOVERY_STORAGE')
        else:
            atomic_write(path, replacement)
            require(recovery.read(path) == replacement, 'RECOVERY_STORAGE')
        model.save_settings(updated)
    except Exception:
        if replacement is None and not path.exists():
            archived.rename(path)
        elif replacement is not None and (not path.exists() or path.read_bytes() == replacement):
            atomic_write(path, old)
        raise
    ctrl.settings = updated
    ctrl.external_cache.pop(chain, None)
    ctrl.connections.pop(chain, None)
    for key in list(ctrl.errors):
        if key[0] == chain:
            ctrl.errors.pop(key)
    ctrl.select_error()
    ctrl.manual_until[chain] = 0
    ctrl.queued = [item for item in ctrl.queued if item[:2] != ('external', chain)]
    ctrl.invalidate_history(chain)
    ctrl.publish()
    return archived
