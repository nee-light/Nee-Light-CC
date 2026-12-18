"""Public resource commands for the windowed Client. No wallet operations on argv."""
import json
import os
import re
import sys
from pathlib import Path
from urllib.parse import urlencode

from nee_core.protocol import CoreError, require, digest
from . import model, resource_access as access
from .commands import compose
from .network import ClientError, verify_header

HELP = {
    'state': 'HELP',
    'usage': 'nee_light_cc.exe (--resource-status | --resource-write TEXT | --resource-file FILE | --resource-read TXID_OR_HEIGHT_OR_HASH) --key-file FILE.neelink [--network production|test] [--call-id HEX32] [--pretty | --text] [--output NEW_FILE]',
    'formats': '指定なしは1行JSON。--pretty は整形JSON。--text は --resource-read の確定本文のみ。併用不可。--output は選んだ形式で新規保存。例では output フォルダーを自動作成。',
    'exit_codes': '0 成功 / 1 エラー / 2 未確定 / 3 出力失敗。--text で未確定やエラーの場合は本文を出さず、診断を標準エラーに返します。',
    'note': 'Clientを起動し、設定 → 外部ソフト連携で許可してください。書き込みは確認画面なしで公開されます。未確定時は再送せずtxidで照会してください。',
}


def failure(code):
    return {'state': 'ERROR', 'error': code}


def receipt(chain, txid, state='UNCONFIRMED', height=None, block_hash=None):
    return dict(state=state, chain_id=chain, txid=txid, request_id=txid,
                block_number=height, height=height, block_hash=block_hash)


def selector(value):
    if re.fullmatch('[0-9a-fA-F]{32}', value):
        return 'request', value.lower()
    if re.fullmatch('[0-9a-fA-F]{64}', value):
        return 'hash', value.lower()
    require(bool(re.fullmatch('0|[1-9][0-9]{0,18}', value)) and int(value) < 2**63, 'SEARCH_INVALID')
    return 'height', int(value)


def lookup_receipt(session, txid, incomplete):
    # A receipt can locate a block, but cannot authenticate public text.
    journal = session.command_journal()
    body = journal['signed']['body'] if journal else {}
    own = body.get('request_id') == txid and body.get('type') == 'resource.write'
    try:
        result = session.api('GET', '/api/v1/requests/' + txid)
    except ClientError as error:
        if error.code == 'REQUEST_NOT_FOUND' and own:
            return receipt(session.info['chain_id'], txid)
        if incomplete and error.code == 'REQUEST_NOT_FOUND':
            raise CoreError('HISTORY_NOT_RETAINED') from None
        raise
    require(result['request_id'] == txid and result['actor'] == session.wallet.account,
            'COMMAND_RECEIPT_INVALID')
    if own:
        require(result['command_hash'] == digest(journal['signed']), 'COMMAND_RECEIPT_INVALID')
    if result['status'] == 'COMMITTED':
        return result['height']
    require(result['status'] in ('PREPARED', 'DECIDED'), 'COMMAND_RECEIPT_INVALID')
    return receipt(session.info['chain_id'], txid, result['status'])


def read_resource(session, value):
    kind, target = selector(value)
    chain = session.info['chain_id']
    height = target
    if kind != 'height':
        url = '/api/v1/client/blocks/search?' + urlencode(dict(kind=kind, value=target, limit=1))
        result = session.api('GET', url)
        require(result['chain_id'] == chain, 'WRONG_CHAIN')
        if result['items']:
            height = result['items'][0]['height']
        elif kind == 'request':
            height = lookup_receipt(session, target, result.get('incomplete'))
            if isinstance(height, dict):
                return height
        else:
            raise CoreError('HISTORY_NOT_RETAINED' if result.get('incomplete') else 'BLOCK_NOT_FOUND')
    require(type(height) is int and 0 <= height < 2**63, 'SEARCH_INVALID')
    require(height > 0, 'NO_PUBLIC_RESOURCE')
    block = verify_header(session.api('GET', '/api/v1/client/blocks/' + str(height)), session.info)
    require(block['height'] == height and (kind != 'hash' or block['hash'] == target)
            and (kind != 'request' or block.get('request_id') == target), 'RESOURCE_LOOKUP_MISMATCH')
    require(block.get('resource_visibility') == 'public' and block.get('resource_proof')
            and 'resource_text' in block, 'NO_PUBLIC_RESOURCE')
    proof = block['resource_proof']['body']
    return {**receipt(chain, block['request_id'], 'COMMITTED', height, block['hash']),
            'author': proof['author'], 'text': block['resource_text'], 'payload_hash': proof['payload_hash']}


def validate_text(text):
    compose('resource.write', {}, text)
    require('\x00' not in text, 'RESOURCE_PAYLOAD_INVALID')
    return text


def parse(args):
    require(bool(args), 'INVALID_ARGUMENTS')
    action = args[0]
    require(action in ('--resource-write', '--resource-file', '--resource-read',
                       '--resource-status', '--resource-help'), 'INVALID_ARGUMENTS')
    options = {}
    rest = iter(args[1:])
    value = '' if action in ('--resource-help', '--resource-status') else next(rest, None)
    require(value is not None, 'INVALID_ARGUMENTS')
    flags = ('--pretty', '--text')
    require(value not in flags, 'INVALID_ARGUMENTS')
    for key in rest:
        require(key not in options, 'INVALID_ARGUMENTS')
        if key in flags:
            options[key] = True
            continue
        require(key in ('--output', '--network', '--key-file', '--call-id'), 'INVALID_ARGUMENTS')
        options[key] = next(rest, None)
        require(bool(options[key]) and options[key] not in flags, 'INVALID_ARGUMENTS')
    if '--text' in options:
        require(action == '--resource-read' and '--pretty' not in options, 'INVALID_ARGUMENTS')
    require(options.get('--network') in (None, 'production', 'test'), 'INVALID_ARGUMENTS')
    if '--call-id' in options:
        require(action in ('--resource-file', '--resource-write') and
                re.fullmatch('[0-9a-f]{32}', options['--call-id']), 'INVALID_ARGUMENTS')
    return action, value, options


def execute(action, value, options):
    if action == '--resource-help':
        return HELP
    require(not os.environ.get('NEE_CLIENT_TEST_PROFILE') and not model.TEST_PROFILE, 'TEST_PROFILE_ONLY')
    require('--key-file' in options, 'LINK_KEY_REQUIRED')
    target, key, server = access.credential(Path(options['--key-file']))
    require(options.get('--network', target['network']) == target['network'], 'WRONG_CHAIN')
    op = 'write'
    if action == '--resource-file':
        with Path(value).open('rb') as stream:
            value = stream.read(4100).decode('utf-8-sig')
    elif action == '--resource-read':
        op = 'read'
        selector(value)
    elif action == '--resource-status':
        op = 'status'
    if op == 'write':
        validate_text(value)
    from .resource_ipc import request
    return request(target, key, server, op, value, options.get('--call-id'))


def standard_output(error=False):
    # PyInstaller --windowed sets sys.stdout to None. Honour redirected Windows
    # handles supplied by the parent without opening or attaching a console.
    dest = sys.stderr if error else sys.stdout
    if dest is not None:
        stream = getattr(dest, 'buffer', None)
        def emit(data):
            if stream is not None:
                stream.write(data)
                stream.flush()
            else:
                dest.write(data.decode('utf-8'))
                dest.flush()
        return emit
    if sys.platform == 'win32':
        import ctypes
        from ctypes import wintypes as wt
        kernel = ctypes.WinDLL('kernel32', use_last_error=True)
        kernel.GetStdHandle.argtypes = [wt.DWORD]
        kernel.GetStdHandle.restype = wt.HANDLE
        kernel.GetFileType.argtypes = [wt.HANDLE]
        kernel.WriteFile.argtypes = [wt.HANDLE, ctypes.c_void_p, wt.DWORD,
                                     ctypes.POINTER(wt.DWORD), ctypes.c_void_p]
        handle = kernel.GetStdHandle(-12 if error else -11)
        if handle and kernel.GetFileType(handle) in (1, 2, 3):
            def emit(data):
                written = wt.DWORD()
                if (not kernel.WriteFile(handle, data, len(data), ctypes.byref(written), None)
                        or written.value != len(data)):
                    raise OSError('stdout')
            return emit
    return None


def format_result(result, mode=''):
    if mode == '--text':
        require(result.get('state') == 'COMMITTED' and type(result.get('text')) is str,
                'NO_PUBLIC_RESOURCE')
        return result['text'].encode('utf-8')
    style = {'indent': 2} if mode == '--pretty' else {'separators': (',', ':')}
    return (json.dumps(result, ensure_ascii=False, **style) + '\n').encode('utf-8')


def main(args, root=None):
    from contextlib import ExitStack
    emit = standard_output()
    output = None
    mode = '--text' if '--text' in args[1:] else ''
    try:
        with ExitStack() as files:
            try:
                action, value, options = parse(args)
                mode = '--text' if '--text' in options else '--pretty' if '--pretty' in options else ''
                path = Path(options['--output']) if '--output' in options else None

                def open_new():
                    try:
                        # Only provision the relative directory used by the samples.
                        # Explicit paths from other callers retain their location.
                        if path.parent == Path('output'):
                            path.parent.mkdir(exist_ok=True)
                        return files.enter_context(path.open('xb'))
                    except OSError:
                        raise CoreError('OUTPUT_CREATE_FAILED') from None

                # Reserve the output before any possible write. A text-only
                # read creates its file only after verifying the public body.
                if path is not None and mode != '--text':
                    output = open_new()
                require(path is not None or emit is not None, 'OUTPUT_REQUIRED')
                result = execute(action, value, options)
                if mode == '--text' and result.get('state') == 'COMMITTED':
                    require(type(result.get('text')) is str, 'NO_PUBLIC_RESOURCE')
                    if path is not None:
                        output = open_new()
            except Exception as exc:
                result = failure(getattr(exc, 'code', 'FILE_ACCESS_FAILED' if isinstance(exc, OSError) else 'CLIENT_ERROR'))
            ok = result['state'] in ('HELP', 'STATUS', 'COMMITTED')
            result = dict(result, success=ok)
            if mode == '--text' and not ok:
                emit = standard_output(error=True)
                mode = ''
            data = format_result(result, mode)
            if output is not None:
                output.write(data)
                output.flush()
                os.fsync(output.fileno())
            elif emit:
                emit(data)
            return 0 if ok else 2 if result.get('txid') and result['state'] != 'ERROR' else 1
    except OSError:
        return 3
