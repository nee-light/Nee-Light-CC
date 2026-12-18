"""Local resource grants. No wallet keys or public text in the grant/log."""
import time
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from nee_core.protocol import CoreError, atomic_write, canonical, decode, digest, public_hex, require
from . import model, windows_crypto

GRANT = b'NEE-RESOURCE-GRANT-1\0'
KEY = b'NEE-RESOURCE-KEY-1\0'
DEFAULT = dict(enabled=False, read=True, write=False, limit=99, cents=0)


def scope(env, profile, wallet):
    require(env in ('production', 'test') and wallet and wallet.environment == env
            and wallet.backed_up, 'CLIENT_SETUP_REQUIRED')
    require(all(profile.get(k) for k in ('chain_id', 'core_public_key', 'genesis_hash')),
            'CLIENT_SETUP_REQUIRED')
    return dict(network=env, chain_id=profile['chain_id'], account=wallet.account,
                genesis_hash=profile['genesis_hash'], core_public_key=profile['core_public_key'])


def current(controller):
    env = controller.environment
    return scope(env, controller.settings['networks'][env], controller.wallet)


def location(target):
    return model.BASE / target['network'] / 'resource-links' / (digest(target) + '.dpapi')


def check_options(options):
    require(type(options) is dict and set(options) == set(DEFAULT)
            and all(type(options[k]) is bool for k in ('enabled', 'read', 'write'))
            and type(options['limit']) is int and 1 <= options['limit'] <= 1440
            and type(options['cents']) is int and 0 <= options['cents'] <= 99999999,
            'INVALID_LINK_SETTINGS')


def encode(prefix, value):
    return prefix + windows_crypto.protect(prefix + canonical(value))


def load(path, prefix, maximum):
    require(path.is_file() and path.stat().st_size <= maximum, 'LINK_FILE_INVALID')
    with path.open('rb') as stream:
        data = stream.read(maximum + 1)
    require(len(data) <= maximum and data.startswith(prefix), 'LINK_FILE_INVALID')
    raw = windows_crypto.unprotect(data[len(prefix):])
    require(raw.startswith(prefix), 'LINK_FILE_INVALID')
    return decode(raw[len(prefix):])


def private(hex_value):
    return Ed25519PrivateKey.from_private_bytes(bytes.fromhex(hex_value))


def credential(path):
    try:
        data = load(path, KEY, 16384)
        return data['scope'], private(data['seed']), data['server']
    except Exception:
        raise CoreError('INVALID_KEY_FILE') from None


def get(target):
    path = location(target)
    if not path.exists():
        return dict(scope=target, options=DEFAULT.copy(), client='', server='',
                    day='', spent=0, confirmed=0, count=0, calls={}, history=[])
    state = load(path, GRANT, 4*1024*1024)
    require(state['scope'] == target, 'WRONG_CHAIN')
    check_options(state['options'])
    return state


def save(state):
    check_options(state['options'])
    raw = encode(GRANT, state)
    require(len(raw) <= 4*1024*1024, 'LINK_STORAGE_FULL')
    atomic_write(location(state['scope']), raw)


def issue(target, path):
    # Only the verifier of the exported credential is retained by Client.
    state = get(target)
    client, server = Ed25519PrivateKey.generate(), Ed25519PrivateKey.generate()
    data = dict(scope=target, seed=client.private_bytes_raw().hex(), server=public_hex(server))
    atomic_write(path, encode(KEY, data), overwrite=False)
    state.update(client=public_hex(client), server=server.private_bytes_raw().hex(),
                 options=DEFAULT.copy())
    save(state)
    return state


def revoke(target):
    state = get(target)
    if state['client']:
        state.update(client='', server='', options=DEFAULT.copy())
        save(state)


def forget_wallet(env, wallet):
    if not wallet:
        return
    for path in (model.BASE / env / 'resource-links').glob('*.dpapi'):
        record = load(path, GRANT, 4*1024*1024)
        if record['scope']['account'] == wallet.account:
            revoke(record['scope'])


def permit(target, client, op):
    state = get(target)
    options = state['options']
    require(client and state['client'] == client, 'LINK_KEY_INVALID')
    require(options['enabled'], 'LINK_DISABLED')
    require(op in ('read', 'write', 'status'), 'INVALID_ARGUMENTS')
    if op != 'status':
        require(options[op], 'LINK_PERMISSION_DENIED')
    return state


def log(state, op, result):
    item = dict(at=int(time.time()), operation=op)
    for key in ('state', 'txid', 'error', 'block_number', 'fee'):
        if key in result:
            item[key] = result[key]
    state['history'] = [item] + state['history'][:99]
    save(state)


def fee_cents(units, decimals):
    require(type(decimals) is int and 0 <= decimals <= 12, 'RESOURCE_FEE_INVALID')
    value, fraction = divmod(int(units) * 100, 10**decimals)
    require(not fraction and value >= 0, 'RESOURCE_FEE_INVALID')
    return value


def neeco(cents):
    return f'{cents // 100}.{cents % 100:02d}'


def reserve(target, client, call, text, fresh, body, cancel):
    """Persist a debit before signing. An ambiguous outcome does not free a slot."""
    state = permit(target, client, 'write')
    quote = fresh['resource_fee_quote']
    require(body['type'] == 'resource.write' and body['actor'] == target['account']
            and body['chain_id'] == target['chain_id'] and body['resource']['payload'] == text
            and body['resource']['visibility'] == 'public' and not body['resource']['recipients']
            and body['data'] == {'expected_fee': quote['fee']}
            and quote['account'] == target['account'] and quote['chain_id'] == target['chain_id'],
            'TRANSFER_REVIEW_CHANGED')
    require(abs(quote['timestamp'] - time.time()) <= 120 and
            abs(quote['timestamp'] - fresh['created_at']) <= 30
            and quote['resets_at'] - quote['timestamp'] > 5, 'RESOURCE_FEE_STALE')
    day = quote['day']
    require(day >= state['day'], 'RESOURCE_FEE_STALE')
    require(call not in state['calls'], 'CALL_ALREADY_USED')
    if state['day'] != day:
        state.update(day=day, count=0, spent=0, confirmed=0)
        state['calls'] = {k:v for k,v in state['calls'].items()
                          if v['at'] >= quote['timestamp'] - 86400}
    options = state['options']
    cost = fee_cents(quote['fee'], fresh['decimals'])
    # The account ordinal already includes confirmed manual and automatic
    # writes. Also hold slots for this device's unresolved attempts.
    unresolved = sum(1 for item in state['calls'].values()
                     if item['day'] == day and not item.get('confirmed'))
    require(max(quote['next_ordinal'] + unresolved, state['count'] + 1) <= options['limit'],
            'DAILY_WRITE_LIMIT')
    require(state['spent'] + cost <= options['cents'], 'DAILY_FEE_LIMIT')
    require(not cancel.is_set(), 'CANCELLED')
    state['count'] += 1
    state['spent'] += cost
    state['calls'][call] = dict(at=quote['timestamp'], txid=body['request_id'],
                                payload_hash=digest(text), fee=neeco(cost), cents=cost, day=day)
    body['expires_at'] = min(body['expires_at'], quote['resets_at'] - 1)
    log(state, 'write', dict(state='RESERVED', txid=body['request_id'], fee=neeco(cost)))
    require(not cancel.is_set(), 'CANCELLED')


def confirm(state, result):
    if result.get('state') != 'COMMITTED':
        return
    for item in reversed(list(state['calls'].values())):
        if item['txid'] != result['txid'] or item.get('confirmed'):
            continue
        if 'text' in result and (digest(result['text']) != item['payload_hash']
                                 or result['author'] != state['scope']['account']):
            continue
        if item['day'] == state['day']:
            state['confirmed'] += item['cents']
        item['confirmed'] = True
        return


def summary(state, quote, decimals):
    today = state['day'] == quote['day']
    opts = state['options']
    return dict(state='STATUS', day=quote['day'], successful_writes=quote['successful_writes'],
                reserved_writes=state['count'] if today else 0,
                confirmed_neeco=neeco(state['confirmed'] if today else 0),
                reserved_neeco=neeco(state['spent'] if today else 0),
                next_fee=model.format_fee(quote['fee'], decimals),
                basic_fee=model.format_fee(quote['basic_fee'], decimals),
                daily_limit=opts['limit'], daily_neeco=neeco(opts['cents']),
                read=opts['read'], write=opts['write'], resets_at=quote['resets_at'])
