"""Resource-only worker. Shares the Controller's foreground slot, never the GUI event loop."""
import re
from PySide6.QtCore import Signal
from nee_core.protocol import CoreError, digest, require
from . import model, resource_access as access
from .controller import Job
from .resource_cli import failure, read_resource, receipt, selector, validate_text


def safe_code(exc):
    code = getattr(exc, 'code', None)
    return code if type(code) is str and re.fullmatch('[A-Z0-9_]{1,72}', code) else 'CLIENT_ERROR'


def validate(op, value, call):
    require(type(value) is str and type(call) is str and re.fullmatch('[0-9a-f]{32}', call),
            'INVALID_ARGUMENTS')
    if op == 'write':
        validate_text(value)
    elif op == 'read':
        selector(value)
    else:
        require(op == 'status' and value == '', 'INVALID_ARGUMENTS')


def perform(session, target, client, op, value, call, cancel, notify):
    validate(op, value, call)
    require(access.scope(session.environment, session.info, session.wallet) == target, 'WRONG_CHAIN')
    state = access.permit(target, client, op)
    chain = target['chain_id']
    if op == 'read':
        return read_resource(session, value)
    if op == 'status':
        return access.summary(state, session.resource_fee_quote(), session.info['decimals'])
    previous = state['calls'].get(call)
    if previous:
        require(previous['payload_hash'] == digest(value), 'CALL_ID_CONFLICT')
        return dict(receipt(chain, previous['txid']), error='CALL_ALREADY_USED', fee=previous['fee'])
    if session.command_path.exists():
        # Resolve a prior receipt without ever re-posting pending commands.
        session.manager_status(cancel, 'resource')
    review = session.manager_quote('resource.write', {}, value, cancel)
    def budget(fresh, body):
        require(fresh['decimals'] == session.info['decimals'], 'RESOURCE_FEE_INVALID')
        access.reserve(target, client, call, value, fresh, body, cancel)
    result = session.manager_submit(review, cancel, on_signed=notify, before_sign=budget)
    txid = result['request_id']
    require(result['operation'] == 'resource.write', 'COMMAND_RECEIPT_INVALID')
    result = receipt(chain, txid, result['state'], result.get('height'), result.get('block_hash'))
    if result['state'] == 'COMMITTED':
        block = read_resource(session, str(result['height']))
        require(block['txid'] == txid and block['text'] == value and block['author'] == target['account']
                and (not result['block_hash'] or result['block_hash'] == block['block_hash']),
                'COMMAND_RECEIPT_INVALID')
        result['block_hash'] = block['block_hash']
    result['fee'] = model.format_fee(review['fee'], review['decimals'])
    return result


class LinkJob(Job):
    progress = Signal(object)
    completed = Signal(object)

    def __init__(self, controller, target, client, op, value, call, *, local=False):
        super().__init__('resource_link', target['network'])
        self.target, self.client, self.op = target, client, op
        self.value, self.call, self.local = value, call, local
        self.wallet = controller.wallet
        self.profile = dict(controller.settings['networks'][self.environment])
        self.txid = None

    def signed(self, txid):
        self.txid = txid
        self.progress.emit(receipt(self.target['chain_id'], txid, 'SIGNED'))

    def run(self):
        session = self.session
        resolved = session.on_resolved
        try:
            require(not self.cancel.is_set(), 'CANCELLED')
            if not self.local:
                access.permit(self.target, self.client, self.op)
            require(session.wallet is self.wallet, 'WRONG_CHAIN')
            session.on_resolved = lambda *_: None
            session.prepare(self.cancel)
            info = session.api('GET', '/api/v1/client/info', retry=False)
            session.info = model.check_info(info, self.environment, self.profile)
            require(access.scope(self.environment, info, self.wallet) == self.target, 'WRONG_CHAIN')
            if not session.token:
                session.login()
            if self.local:
                # Settings can show prices even before a key has been issued.
                result = access.summary(access.get(self.target), session.resource_fee_quote(), info['decimals'])
            else:
                result = perform(session, self.target, self.client, self.op, self.value,
                                 self.call, self.cancel, self.signed)
        except Exception as exc:
            result = failure(safe_code(exc))
            if self.txid:
                result = dict(receipt(self.target['chain_id'], self.txid), error=safe_code(exc))
        finally:
            self.value = ''
            session.on_resolved = resolved
        if not self.local:
            try:
                state = access.get(self.target)
                if self.client == state['client']:
                    access.confirm(state, result)
                    access.log(state, self.op, result)
            except Exception:
                result['history_error'] = 'LOCAL_STORAGE_FAILED'
            result.update(call_id=self.call, chain_id=self.target['chain_id'])
        self.completed.emit(result)

    def start_for(self, controller):
        require(not (controller.busy() or controller.closing or controller.game_mode
                     or controller.pending or controller.retry), 'CLIENT_BUSY')
        require(access.current(controller) == self.target, 'WRONG_CHAIN')
        self.session = controller.session(self.environment)
        controller.job = self
        self.finished.connect(controller.job_finished)
        self.start()
        controller.publish()
