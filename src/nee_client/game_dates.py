"""Display-only publication dates for the game catalogue."""

from datetime import datetime
import json
import re
import time

from PySide6.QtCore import QObject, QUrl, Signal
from PySide6.QtNetwork import QNetworkAccessManager, QNetworkReply, QNetworkRequest

from .game_packages import BASE_URL


FILENAME = "game-dates.json"
MAX_BYTES = 16 * 1024


def parse_minute(value):
    if isinstance(value, str) and re.fullmatch(r"[0-9]{12}", value):
        try:
            return datetime.strptime(value, "%Y%m%d%H%M")
        except ValueError:
            pass
    return None


def read_dates(raw):
    if len(raw) > MAX_BYTES:
        return {}
    try:
        dates = json.loads(raw)
    except (ValueError, RecursionError):
        return {}
    if not isinstance(dates, dict):
        return {}
    return {
        app_id: {key: item[key] for key in ("release_1_0_0", "updated_at")
                 if parse_minute(item.get(key)) is not None}
        for app_id, item in dates.items()
        if re.fullmatch(r"[1-9][0-9]{0,5}", app_id) and isinstance(item, dict)
    }


class GameDates(QObject):
    changed = Signal()

    def __init__(self, root, parent):
        super().__init__(parent)
        try:
            with (root / "assets" / "games" / FILENAME).open("rb") as source:
                self.values = read_dates(source.read(MAX_BYTES + 1))
        except OSError:
            self.values = {}
        self._network = QNetworkAccessManager(self)
        self._next_refresh = 0

    def refresh(self):
        now = time.monotonic()
        if now < self._next_refresh:
            return
        self._next_refresh = now + 300
        request = QNetworkRequest(QUrl(BASE_URL + FILENAME))
        request.setAttribute(QNetworkRequest.RedirectPolicyAttribute,
                             QNetworkRequest.ManualRedirectPolicy)
        request.setTransferTimeout(4000)
        reply = self._network.get(request)
        reply.setReadBufferSize(MAX_BYTES + 1)
        reply.readyRead.connect(lambda: self._check_size(reply))
        reply.finished.connect(lambda: self._finish(reply))

    @staticmethod
    def _check_size(reply):
        if reply.bytesAvailable() > MAX_BYTES:
            reply.abort()

    def _finish(self, reply):
        reply.deleteLater()
        if (reply.error() != QNetworkReply.NetworkError.NoError
                or reply.attribute(QNetworkRequest.HttpStatusCodeAttribute) != 200):
            return
        values = {app_id: dict(dates) for app_id, dates in self.values.items()}
        for app_id, dates in read_dates(bytes(reply.readAll())).items():
            record = values.setdefault(app_id, {})
            if dates.get("release_1_0_0"):
                record.setdefault("release_1_0_0", dates["release_1_0_0"])
            if dates.get("updated_at", "") > record.get("updated_at", ""):
                record["updated_at"] = dates["updated_at"]
        if values != self.values:
            self.values = values
            self.changed.emit()
