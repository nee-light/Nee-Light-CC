"""Wallet broker for the G08 signed main-ledger operations."""
import queue
import threading
import time

from PySide6.QtCore import QLockFile, QThread, Signal
from nee_core.protocol import CoreError, decode, digest, envelope, request_id, require, verify, write_json

from . import CORE_RELEASE
from .game_runtime import connect
from .g08_link import ACTIONS, APP_ID, FEATURE, action, checked_state, read_profile
from .package_runtime import journal

REJECTED = {
    "APP_DISABLED", "INSUFFICIENT_BALANCE", "G08_NOT_CONFIGURED", "G08_SESSION_CHANGED",
    "G08_SESSION_EXPIRED", "G08_ROUND_CHANGED", "G08_ROUND_EXPIRED", "G08_SONG_LOCKED",
    "G08_TRACE_INVALID", "ACCOUNT_DAILY_SPEND_LIMIT", "ACCOUNT_DAILY_REWARD_LIMIT",
    "GAME_REWARD_LIMIT", "GLOBAL_DAILY_REWARD_LIMIT", "DAILY_REWARD_LIMIT",
    "BANK_FUNDS_INSUFFICIENT", "BANK_STOPPED",
    "GAME_START_RESTRICTED", "BACKUP_GAME_START_STOPPED", "G08_NODE_UPDATE_REQUIRED",
}


class G08Worker(QThread):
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
        self.snapshot = read_profile(session, self.profile["chain_id"], self.wallet.account, self.clock_update)

    def clock_update(self, session_id, phase, remaining):
        self.state.emit({"g08_clock": (session_id, phase, remaining)})

    def notify(self, kind, code):
        self.state.emit({"g08": checked_state({"action": kind, "code": code, "profile": self.snapshot})})

    def nonce(self, session):
        return session.api("GET", "/api/v1/accounts/" + self.wallet.account, retry=False)["nonce"]

    def time(self, session):
        return session.api("GET", "/api/v1/status", retry=False)["timestamp"]

    def clear(self):
        self.pending.unlink(missing_ok=True)
        self.pin.unlink(missing_ok=True)

    def save(self, session, kind, value):
        self.read(session)
        current = self.snapshot["session"]
        if kind == "open":
            require(self.snapshot["enabled"] and (not current or current["phase"] != "active")
                    and value["previous_session"] == (current["id"] if current else ""), "G08_SESSION_CHANGED")
        else:
            require(current and current["phase"] == "active" and value["session_id"] == current["id"],
                    "G08_SESSION_CHANGED")
            if kind in ("finish", "abandon"):
                require(current["round"] and value["round_id"] == current["round"]["id"], "G08_ROUND_CHANGED")
        actor, chain = self.wallet.account, self.profile["chain_id"]
        nonce = self.nonce(session) + 1
        body = {"chain_id": chain, "release": CORE_RELEASE, "actor": actor, "nonce": nonce,
                "request_id": request_id(chain, actor, nonce), "expires_at": self.time(session) + 180,
                "type": "g08." + kind, "data": {"app_id": APP_ID, **value}}
        write_json(self.pin, {"hash": self.package_hash})
        write_json(self.pending, envelope(self.wallet.key, "command", body), overwrite=False)

    def resolve(self, session, signed):
        b = signed["body"]
        endpoint = "/api/v1/requests/" + b["request_id"]
        try:
            receipt = session.api("GET", endpoint, retry=False)
        except CoreError as error:
            if error.code != "REQUEST_NOT_FOUND":
                raise
            require(self.nonce(session) < b["nonce"], "G08_RESULT_UNKNOWN")
            if self.time(session) > b["expires_at"]:
                self.clear()
                raise CoreError("G08_EXPIRED_UNUSED")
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
        require(receipt.get("actor") == self.wallet.account and receipt.get("request_id") == b["request_id"]
                and receipt.get("command_hash") == digest(signed), "COMMAND_RECEIPT_INVALID")
        if receipt.get("status") != "COMMITTED":
            return False
        self.read(session)
        current = self.snapshot["session"]
        kind = b["type"].removeprefix("g08.")
        expected = b["request_id"] if kind == "open" else b["data"]["session_id"]
        require(current and current["id"] == expected, "G08_RESULT_UNKNOWN")
        if kind == "start":
            require(current["round"] and current["round"]["id"] == b["request_id"], "G08_RESULT_UNKNOWN")
        elif kind in ("finish", "abandon"):
            result = current["result"]
            require(result and result["round_id"] == b["data"]["round_id"], "G08_RESULT_UNKNOWN")
        elif kind == "close":
            require(current["phase"] == "closed", "G08_RESULT_UNKNOWN")
        self.clear()
        return True

    def run(self):
        session = None
        owned = False
        current = "status"
        deadline = time.monotonic() + 22 if self.close_only else float("inf")
        try:
            require(self.environment in ('test', 'production'), "G08_TEST_ONLY")
            self.pending.parent.mkdir(parents=True, exist_ok=True)
            lock = QLockFile(str(self.pending.with_name("worker.lock")))
            lock.setStaleLockTime(0)
            owned = lock.tryLock(0)
            require(owned, "APP_ALREADY_ACTIVE")
            session = connect(self.environment, self.profile, self.wallet, self.stop)
            require(session.info.get("client_features", {}).get(FEATURE) is True, "G08_NOT_CONFIGURED")
            next_refresh = 0
            while not self.stop.is_set() and time.monotonic() < deadline:
                try:
                    if self.pending.exists():
                        require(self.pending.stat().st_size <= 65536, "G08_JOURNAL_INVALID")
                        signed = decode(self.pending.read_bytes())
                        b = signed["body"]
                        verify(self.wallet.public_key, "command", b, signed["signature"])
                        current = b["type"].removeprefix("g08.")
                        require(b["type"] == "g08." + current and current in ACTIONS
                                and b["actor"] == self.wallet.account and b["chain_id"] == self.profile["chain_id"]
                                and b["data"]["app_id"] == APP_ID and b["release"] == CORE_RELEASE,
                                "G08_JOURNAL_INVALID")
                        self.notify(current, "COMMITTED" if self.resolve(session, signed) else "G08_PENDING")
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
                                next_refresh = time.monotonic() + 12
                        else:
                            self.save(session, current, value)
                            self.notify(current, "G08_PENDING")
                except Exception as error:
                    code = "G08_PENDING" if self.pending.exists() else getattr(error, "code", "NETWORK_ERROR")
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
