"""Wallet broker for the G09 signed main-ledger operations."""
import queue
import threading
import time

from PySide6.QtCore import QLockFile, QThread, Signal
from nee_core.protocol import CoreError, decode, digest, envelope, request_id, require, verify, write_json

from . import CORE_RELEASE
from .game_runtime import connect
from .g09_link import ACTIONS, APP_ID, FEATURE, action, checked_state, read_profile
from .package_runtime import journal

from .g09_link import CHAINS
REJECTED = {'APP_DISABLED','INSUFFICIENT_BALANCE','G09_NOT_CONFIGURED','G09_VISIT_CHANGED',
    'G09_ALREADY_DRAWN','ACCOUNT_DAILY_SPEND_LIMIT','ACCOUNT_DAILY_REWARD_LIMIT','BANK_CAPACITY',
    'GAME_REWARD_LIMIT','GLOBAL_DAILY_REWARD_LIMIT','DAILY_REWARD_LIMIT','BANK_FUNDS_INSUFFICIENT',
    'BANK_STOPPED','GAME_START_RESTRICTED','BACKUP_GAME_START_STOPPED','G09_NODE_UPDATE_REQUIRED'}

class G09Worker(QThread):
    state = Signal(dict)

    def __init__(self, environment, profile, wallet, parent=None, *, package_hash, close_only=False):
        super().__init__(parent)
        self.environment, self.profile, self.wallet = environment, dict(profile), wallet
        self.package_hash, self.close_only = package_hash, close_only
        self.stop = threading.Event()
        self.inbox = queue.Queue(maxsize=1)
        self.pending = journal(APP_ID, self.profile["chain_id"], wallet.account, environment)
        self.pin = self.pending.with_name("package.json")
        self.result_state = None
        self.snapshot = None

    def action(self, kind, value):
        message = action(kind, value)
        try:
            self.inbox.put_nowait(message)
        except queue.Full:
            pass

    def read(self, session):
        self.snapshot = read_profile(session, self.profile["chain_id"], self.wallet.account)

    def notify(self, kind, code):
        self.state.emit({"g09": checked_state({"action": kind, "code": code, "profile": self.snapshot})})

    def nonce(self, session):
        return session.api("GET", "/api/v1/accounts/" + self.wallet.account, retry=False)["nonce"]

    def time(self, session):
        return session.api("GET", "/api/v1/status", retry=False)["timestamp"]

    def clear(self):
        self.pending.unlink(missing_ok=True)
        self.pin.unlink(missing_ok=True)

    def save(self, session, kind, value):
        self.read(session)
        record = self.snapshot['record']
        require(value['visit']==record.get('visit',''),'G09_VISIT_CHANGED')
        if kind=='pray':
            require(self.snapshot['enabled'],'APP_DISABLED')
            require(not value['offer'] or int(self.snapshot['balance'])>=10**self.snapshot['decimals'],'INSUFFICIENT_BALANCE')
        else:
            require(not record['draw'],'G09_ALREADY_DRAWN')
        actor, chain = self.wallet.account, self.profile["chain_id"]
        nonce = self.nonce(session) + 1
        body = {"chain_id": chain, "release": CORE_RELEASE, "actor": actor, "nonce": nonce,
                "request_id": request_id(chain, actor, nonce), "expires_at": self.time(session) + 180,
                "type": "g09." + kind, "data": {"app_id": APP_ID, **value}}
        signed=envelope(self.wallet.key,"command",body)
        write_json(self.pin, {"hash": self.package_hash})
        try:write_json(self.pending,signed,overwrite=False)
        except Exception:
            if not self.pending.exists():self.pin.unlink(missing_ok=True)
            raise

    def resolve(self, session, signed):
        b = signed["body"]
        endpoint = "/api/v1/requests/" + b["request_id"]
        try:
            receipt = session.api("GET", endpoint, retry=False)
        except CoreError as error:
            if error.code not in ("REQUEST_NOT_FOUND","HISTORY_NOT_RETAINED"):
                raise
            if self.nonce(session)>=b['nonce']:
                self.read(session)
                field='visit' if b['type']=='g09.pray' else 'draw'
                self.clear()
                require(self.snapshot['record'].get(field)==b['request_id'] and self.snapshot['record'].get('last_hash')==digest(b),'G09_VISIT_CHANGED')
                return True
            if error.code=="HISTORY_NOT_RETAINED":raise
            if self.time(session) > b["expires_at"]:
                self.clear()
                raise CoreError("G09_EXPIRED_UNUSED")
            try:
                session.api("POST", "/api/v1/commands", signed, retry=False)
            except CoreError as rejected:
                if rejected.code in REJECTED:
                    try:
                        session.api("GET", endpoint, retry=False)
                    except CoreError as absent:
                        if absent.code == "REQUEST_NOT_FOUND" and self.nonce(session) < b["nonce"]:
                            self.clear()
                raise
            return False
        if receipt.get('command_hash')!=digest(signed) and receipt.get('status')=='COMMITTED' and self.nonce(session)>=b['nonce']:
            self.clear()
            raise CoreError('NONCE_CONFLICT')
        require(receipt.get("actor") == self.wallet.account and receipt.get("request_id") == b["request_id"]
                and receipt.get("command_hash") == digest(signed), "COMMAND_RECEIPT_INVALID")
        if receipt.get("status") != "COMMITTED":
            return False
        self.read(session)
        record=self.snapshot['record']
        field='visit' if b['type']=='g09.pray' else 'draw'
        self.clear()
        require(record.get(field)==b['request_id'],'G09_VISIT_CHANGED')
        return True

    def run(self):
        session = None
        owned = False
        current = "status"
        deadline = time.monotonic() + 22 if self.close_only else float("inf")
        try:
            require(self.environment in CHAINS and self.profile["chain_id"]==CHAINS[self.environment] and self.wallet.environment==self.environment, "WRONG_CHAIN")
            self.pending.parent.mkdir(parents=True, exist_ok=True)
            lock = QLockFile(str(self.pending.with_name("worker.lock")))
            lock.setStaleLockTime(0)
            owned = lock.tryLock(0)
            require(owned, "APP_ALREADY_ACTIVE")
            session = connect(self.environment, self.profile, self.wallet, self.stop)
            require(session.info.get("client_features", {}).get(FEATURE) is True, "G09_NOT_CONFIGURED")
            if self.pin.exists() and not self.pending.exists():self.pin.unlink()
            next_refresh = 0
            while not self.stop.is_set() and time.monotonic() < deadline:
                try:
                    if self.pending.exists():
                        require(self.pending.stat().st_size <= 65536, "G09_JOURNAL_INVALID")
                        signed = decode(self.pending.read_bytes())
                        b = signed["body"]
                        verify(self.wallet.public_key, "command", b, signed["signature"])
                        current = b["type"].removeprefix("g09.")
                        require(b["type"] == "g09." + current and current in ACTIONS
                                and b["actor"] == self.wallet.account and b["chain_id"] == self.profile["chain_id"]
                                and b["data"]["app_id"] == APP_ID and b["release"] == CORE_RELEASE,
                                "G09_JOURNAL_INVALID")
                        action(current,{k:v for k,v in b['data'].items() if k!='app_id'})
                        self.notify(current, "COMMITTED" if self.resolve(session, signed) else "G09_PENDING")
                        self.stop.wait(.6)
                    elif self.close_only:
                        break
                    else:
                        try:
                            current, value = self.inbox.get(timeout=.2)
                        except queue.Empty:
                            current = "status"
                            if time.monotonic() >= next_refresh:
                                from .blank_runtime import status
                                self.read(session)
                                self.notify("status", "OK")
                                self.state.emit({"state": "active", "network": status(session, self.profile, self.wallet)})
                                next_refresh = time.monotonic() + 30
                        else:
                            self.save(session, current, value)
                            self.notify(current, "G09_PENDING")
                except Exception as error:
                    code = "G09_PENDING" if self.pending.exists() else getattr(error, "code", "NETWORK_ERROR")
                    if code != "G09_PENDING":next_refresh=0
                    self.notify(current, code)
                    self.stop.wait(1)
        except Exception as error:
            self.notify(current, getattr(error, "code", "NETWORK_ERROR"))
        finally:
            if session:
                session.close()
            if owned:
                lock.unlock()
            self.result_state = "return_pending" if owned and self.pending.exists() else "closed"
