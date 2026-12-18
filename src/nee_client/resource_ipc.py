"""Per-user local resource protocol v2. One authenticated request per connection."""
import hashlib
import json
import os
import re
import secrets
from PySide6.QtCore import QCoreApplication, QEventLoop, QObject, QTimer, Slot
from PySide6.QtNetwork import QLocalServer, QLocalSocket
from PySide6.QtWidgets import QApplication
from nee_core.protocol import (check_envelope, digest, envelope, exact,
                               decode, public_hex, require)
from . import model, resource_access as access
from .resource_cli import failure, receipt
from .resource_service import LinkJob, safe_code, validate

MAX_FRAME = 32768
CONNECTED = QLocalSocket.LocalSocketState.ConnectedState
HELLO = 'resource-link-v2-hello'
REQUEST = 'resource-link-v2-call'
REPLY = 'resource-link-v2-result'


def channel():
    key = os.path.normcase(str(model.BASE.resolve())).encode('utf-8')
    return 'nee-client-resource-v2-' + hashlib.sha256(key).hexdigest()[:24]


def frame(value):
    return (json.dumps(value, ensure_ascii=False, separators=(',', ':')) + '\n').encode('utf-8')


class Frames:
    def __init__(self):
        self.buffer = bytearray()

    def feed(self, chunk):
        self.buffer.extend(chunk)
        while b'\n' in self.buffer:
            end = self.buffer.index(b'\n') + 1
            require(end <= MAX_FRAME, 'INVALID_FRAME')
            raw = bytes(self.buffer[:end])
            del self.buffer[:end]
            yield decode(raw)
        require(len(self.buffer) < MAX_FRAME, 'INVALID_FRAME')


def packet(sock, item):
    raw = frame(item)
    require(len(raw) <= MAX_FRAME and sock.write(raw) == len(raw), 'CLIENT_DISCONNECTED')
    sock.flush()


def prove(target, key, server, hello, op, value, call):
    body = check_envelope(server, HELLO, hello)
    require(body['scope'] == digest(target) and re.fullmatch('[0-9a-f]{64}', body['challenge']),
            'LINK_KEY_INVALID')
    validate(op, value, call)
    return envelope(key, REQUEST, dict(challenge=body['challenge'], scope=body['scope'],
                    nonce=secrets.token_hex(32), op=op, value=value, call=call))


def authenticate(target, state, challenge, signed):
    body = check_envelope(state['client'], REQUEST, signed)
    exact(body, ('challenge', 'scope', 'nonce', 'op', 'value', 'call'))
    require(body['challenge'] == challenge and body['scope'] == digest(target)
            and re.fullmatch('[0-9a-f]{64}', body['nonce']), 'LINK_KEY_INVALID')
    validate(body['op'], body['value'], body['call'])
    return body


def request(target, key, server, op, value, call=None):
    app = QCoreApplication.instance() or QCoreApplication([])
    sock = QLocalSocket()
    sock.setReadBufferSize(MAX_FRAME + 1)
    try:
        sock.connectToServer(channel())
        if sock.state() != CONNECTED and not sock.waitForConnected(1500):
            return failure('CLIENT_NOT_RUNNING')
        return exchange(sock, target, key, server, op, value, call or secrets.token_hex(16))
    finally:
        sock.abort()


def exchange(sock, target, key, server, op, value, call):
    loop, timer, frames = QEventLoop(), QTimer(), Frames()
    timer.setSingleShot(True)
    binding = progress = result = None

    def stop(code):
        nonlocal result
        if result is None:
            result = dict(progress or failure(code), error=code, call_id=call)
            loop.quit()

    def receive():
        nonlocal binding, progress, result
        if result is not None:
            return
        try:
            for message in frames.feed(bytes(sock.readAll())):
                if binding is None:
                    if message.get('state') == 'ERROR':
                        code = message.get('error')
                        stop(code if code in ('LINK_DISABLED', 'CLIENT_BUSY', 'CLIENT_SETUP_REQUIRED',
                                              'LINK_KEY_INVALID') else 'CLIENT_NOT_READY')
                        return
                    signed = prove(target, key, server, message, op, value, call)
                    binding = digest(signed)
                    packet(sock, signed)
                    timer.start(120000)
                    continue
                response = check_envelope(server, REPLY, message)
                require(response['binding'] == binding, 'INVALID_RESPONSE')
                item = response['result']
                if item['state'] == 'SIGNED':
                    require(op == 'write' and progress is None and item['chain_id'] == target['chain_id']
                            and re.fullmatch('[0-9a-f]{32}', item['txid']), 'INVALID_RESPONSE')
                    progress = receipt(target['chain_id'], item['txid'])
                    continue
                if progress:
                    require(item.get('txid') == progress['txid'], 'INVALID_RESPONSE')
                if item['state'] == 'COMMITTED':
                    require(item['chain_id'] == target['chain_id'] and type(item['height']) is int
                            and item['height'] > 0 and item['block_number'] == item['height']
                            and re.fullmatch('[0-9a-f]{32}', item['txid'])
                            and re.fullmatch('[0-9a-f]{64}', item['block_hash'])
                            and (op != 'write' or progress is not None), 'INVALID_RESPONSE')
                result = dict(item, call_id=call)
                loop.quit()
                return
        except Exception:
            stop('LINK_KEY_INVALID' if binding is None else 'INVALID_RESPONSE')

    def disconnected(*_):
        if sock.bytesAvailable():
            receive()
        stop('CLIENT_DISCONNECTED')

    sock.readyRead.connect(receive)
    sock.disconnected.connect(disconnected)
    sock.errorOccurred.connect(disconnected)
    timer.timeout.connect(lambda: stop('CLIENT_TIMEOUT'))
    timer.start(5000)
    try:
        if sock.bytesAvailable():
            receive()
        if result is None:
            loop.exec()
        stop('CLIENT_DISCONNECTED')
        return result
    finally:
        timer.stop()
        sock.readyRead.disconnect(receive)
        sock.disconnected.disconnect(disconnected)
        sock.errorOccurred.disconnect(disconnected)


class Peer(QObject):
    def __init__(self, server, sock):
        super().__init__(server)
        self.server, self.sock = server, sock
        self.binding = self.job = None
        self.done = False
        self.frames = Frames()
        self.timer = QTimer(self)
        self.timer.setSingleShot(True)
        self.timer.timeout.connect(sock.abort)
        self.challenge = secrets.token_hex(32)
        sock.setReadBufferSize(MAX_FRAME + 1)
        sock.disconnected.connect(self.disconnected)
        sock.readyRead.connect(self.receive)
        self.timer.start(5000)
        try:
            self.target = access.current(server.window.controller)
            state = access.get(self.target)
            require(state['client'] and state['options']['enabled'], 'LINK_DISABLED')
            self.key, self.client = access.private(state['server']), state['client']
            packet(sock, envelope(self.key, HELLO, dict(scope=digest(self.target), challenge=self.challenge)))
            if sock.bytesAvailable():
                self.receive()
        except Exception as exc:
            self.finish(failure(safe_code(exc)))

    @Slot()
    def disconnected(self):
        self.timer.stop()
        if self.job and not self.done:
            self.job.cancel.set()
        self.sock.deleteLater()
        self.sock = None
        self.deleteLater()

    @Slot()
    def receive(self):
        if self.done or self.sock is None:
            return
        if self.binding:
            self.sock.abort()
            return
        try:
            messages = list(self.frames.feed(bytes(self.sock.readAll())))
            if not messages:
                return
            require(len(messages) == 1 and not self.frames.buffer, 'INVALID_ARGUMENTS')
            c = self.server.window.controller
            require(access.current(c) == self.target, 'WRONG_CHAIN')
            state = access.get(self.target)
            require(state['client'] == self.client, 'LINK_KEY_INVALID')
            body = authenticate(self.target, state, self.challenge, messages[0])
            self.binding = digest(messages[0])
            self.timer.start(125000)
            op = body['op']
            access.permit(self.target, self.client, op)
            require(not (c.queued or QApplication.activeModalWidget()
                         or getattr(self.server.window, 'manager_window', None)), 'CLIENT_BUSY')
            if op == 'write':
                require(not c.maintenance_state().get('operations_disabled'), 'BACKUP_MAINTENANCE')
            self.job = LinkJob(c, self.target, self.client, op, body['value'], body['call'])
            self.job.progress.connect(self.progress)
            self.job.completed.connect(self.finish)
            self.job.start_for(c)
        except Exception as exc:
            self.finish(failure(safe_code(exc)))

    def send(self, item):
        if self.sock is None or self.sock.state() != CONNECTED:
            return
        try:
            packet(self.sock, envelope(self.key, REPLY, dict(binding=self.binding, result=item))
                   if self.binding else item)
        except Exception:
            if self.sock is not None:
                self.sock.abort()

    @Slot(object)
    def progress(self, item):
        if not self.done:
            self.send(item)

    @Slot(object)
    def finish(self, result):
        if not self.done:
            self.done = True
            self.timer.start(5000)
            self.send(result)


class ResourceServer(QLocalServer):
    def __init__(self, window):
        super().__init__(window)
        self.window = window
        self.setSocketOptions(QLocalServer.SocketOption.UserAccessOption)
        self.setMaxPendingConnections(4)
        self.newConnection.connect(self.accept_call)
        self.listen(channel())

    def accept_call(self):
        while self.hasPendingConnections():
            sock = self.nextPendingConnection()
            if len(self.findChildren(Peer)) >= 8:
                sock.abort()
                sock.deleteLater()
            else:
                Peer(self, sock)
