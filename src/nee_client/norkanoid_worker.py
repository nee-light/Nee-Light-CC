"""Wallet broker for the G07 signed main-ledger operations."""
import queue
import threading
import time

from PySide6.QtCore import QLockFile, QThread, Signal
from nee_core.protocol import CoreError, decode, digest, envelope, request_id, require, verify, write_json

from . import CORE_RELEASE
from .game_runtime import connect
from .norkanoid_link import ACTIONS, APP_ID, FEATURE, action, checked_state, read_profile
from .package_runtime import journal

REJECTED = {
    "APP_DISABLED", "INSUFFICIENT_BALANCE", "NORKANOID_NOT_CONFIGURED", "NORKANOID_RUN_CHANGED",
    "NORKANOID_LIVES_INVALID", "NORKANOID_TRACE_INVALID", "ACCOUNT_DAILY_SPEND_LIMIT",
    "ACCOUNT_DAILY_REWARD_LIMIT", "GAME_REWARD_LIMIT", "BANK_FUNDS_INSUFFICIENT", "BANK_STOPPED",
    "GAME_START_RESTRICTED", "BACKUP_GAME_START_STOPPED", "NORKANOID_RULES_MISMATCH",
    "NORKANOID_DAILY_REWARD_LIMIT", "NORKANOID_RUN_EXPIRED",
}


class NorkanoidWorker(QThread):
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
        self.state.emit({"norkanoid": checked_state({"action": kind, "code": code, "profile": self.snapshot})})

    def nonce(self, session):
        return session.api("GET", "/api/v1/accounts/" + self.wallet.account, retry=False)["nonce"]

    def time(self, session):
        return session.api("GET", "/api/v1/status", retry=False)["timestamp"]

    def clear(self):
        self.pending.unlink(missing_ok=True)
        self.pin.unlink(missing_ok=True)

    def save(self, session, kind, value):
        self.read(session)
        run = self.snapshot["run"]
        if kind == "open":
            require(self.snapshot["enabled"] and (not run or run["phase"] != "playing"), "NORKANOID_RUN_CHANGED")
            require(value.get("rules") == self.snapshot.get("rules"), "NORKANOID_RULES_MISMATCH")
            fields = {**value, "previous_run": run["id"] if run else ""}
        else:
            require(run and run["phase"] == "playing", "NORKANOID_RUN_CHANGED")
            fields = {"run_id": run["id"], **value}
        actor, chain = self.wallet.account, self.profile["chain_id"]
        nonce = self.nonce(session) + 1
        body = {"chain_id": chain, "release": CORE_RELEASE, "actor": actor, "nonce": nonce,
                "request_id": request_id(chain, actor, nonce), "expires_at": self.time(session) + 180,
                "type": "norkanoid." + kind, "data": {"app_id": APP_ID, **fields}}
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
            require(self.nonce(session) < b["nonce"], "NORKANOID_RESULT_UNKNOWN")
            if self.time(session) > b["expires_at"]:
                self.clear()
                raise CoreError("NORKANOID_EXPIRED_UNUSED")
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
        run = self.snapshot["run"]
        expected = b["request_id"] if b["type"] == "norkanoid.open" else b["data"]["run_id"]
        expected_phase = {"norkanoid.open": "playing", "norkanoid.finish": "finished", "norkanoid.close": "closed"}
        require(run and run["id"] == expected and run["phase"] == expected_phase[b["type"]],
                "NORKANOID_RESULT_UNKNOWN")
        self.clear()
        return True

    def run(self):
        session = None
        owned = False
        current = "status"
        deadline = time.monotonic() + 22 if self.close_only else float("inf")
        try:
            self.pending.parent.mkdir(parents=True, exist_ok=True)
            lock = QLockFile(str(self.pending.with_name("worker.lock")))
            lock.setStaleLockTime(0)
            owned = lock.tryLock(0)
            require(owned, "APP_ALREADY_ACTIVE")
            session = connect(self.environment, self.profile, self.wallet, self.stop)
            require(session.info.get("client_features", {}).get(FEATURE) is True, "NORKANOID_NOT_CONFIGURED")
            next_refresh = 0
            while not self.stop.is_set() and time.monotonic() < deadline:
                try:
                    if self.pending.exists():
                        require(self.pending.stat().st_size <= 65536, "NORKANOID_JOURNAL_INVALID")
                        signed = decode(self.pending.read_bytes())
                        b = signed["body"]
                        verify(self.wallet.public_key, "command", b, signed["signature"])
                        current = b["type"].removeprefix("norkanoid.")
                        require(b["type"] == "norkanoid." + current and current in ACTIONS
                                and b["actor"] == self.wallet.account and b["chain_id"] == self.profile["chain_id"]
                                and b["data"]["app_id"] == APP_ID and b["release"] == CORE_RELEASE,
                                "NORKANOID_JOURNAL_INVALID")
                        self.notify(current, "COMMITTED" if self.resolve(session, signed) else "NORKANOID_PENDING")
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
                            self.notify(current, "NORKANOID_PENDING")
                except Exception as error:
                    code = "NORKANOID_PENDING" if self.pending.exists() else getattr(error, "code", "NETWORK_ERROR")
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
