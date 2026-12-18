"""Game-language capabilities by playable UI version, shared by cards and host."""
import json
import re
from time import monotonic

from PySide6.QtCore import QObject, Qt, QUrl, Signal
from PySide6.QtGui import QPixmap
from PySide6.QtNetwork import QNetworkAccessManager, QNetworkReply, QNetworkRequest
from PySide6.QtWidgets import QHBoxLayout, QLabel, QWidget

from .game_packages import BASE_URL, app_root, game_id
from .language import LANGUAGES
from .startup import LANGUAGES as LANGUAGE_NAMES

_SIX_FROM = {"2": (1, 0, 0), "3": (1, 0, 2), "4": (1, 0, 2),
             "5": (0, 2, 4), "7": (1, 0, 2), "8": (1, 0, 5)}
_VERSION = re.compile(r"[0-9]{1,6}\.[0-9]{1,6}\.[0-9]{1,6}")
_MAX_BYTES = 32768


def supported_languages(aid, version):
    if aid == "1":
        return LANGUAGES
    if aid in _SIX_FROM and isinstance(version, str) and _VERSION.fullmatch(version):
        parts = tuple(map(int, version.split(".")))
        if parts >= _SIX_FROM[aid]:
            return LANGUAGES
        if aid in ("3", "4") and parts >= (1, 0, 1):
            return ("ja", "en")
    return ("ja",)


class CardVersions(QObject):
    """Display metadata only. Package admission still checks publisher signatures."""
    changed = Signal()

    def __init__(self, parent):
        super().__init__(parent)
        self.values = {}
        self.refresh_after = {}
        self.network = QNetworkAccessManager(self)

    def version(self, environment, aid):
        if (environment, aid) in self.values:
            return self.values[environment, aid]
        if aid not in _SIX_FROM:
            return None
        base = app_root()
        if environment == "production":
            base = base / "production"
        try:
            with (base / game_id(aid) / "state.json").open("rb") as source:
                state = json.loads(source.read(_MAX_BYTES + 1))
            return state["manifest"]["body"]["version"]
        except (OSError, ValueError, KeyError, TypeError):
            return None

    def refresh(self, environment):
        now = monotonic()
        if now < self.refresh_after.get(environment, 0):
            return
        self.refresh_after[environment] = now + 300
        if environment == "production":
            self.fetch(environment, None, "mainnet-releases.json")
        else:
            for aid in _SIX_FROM:
                self.fetch(environment, aid, game_id(aid) + "/latest.json")

    def fetch(self, environment, aid, path):
        request = QNetworkRequest(QUrl(BASE_URL + path))
        request.setTransferTimeout(5000)
        request.setAttribute(QNetworkRequest.RedirectPolicyAttribute, QNetworkRequest.ManualRedirectPolicy)
        reply = self.network.get(request)
        reply.setReadBufferSize(_MAX_BYTES + 1)
        reply.readyRead.connect(lambda: reply.abort() if reply.bytesAvailable() > _MAX_BYTES else None)
        reply.finished.connect(lambda: self.finish(reply, environment, aid))

    def finish(self, reply, environment, aid):
        reply.deleteLater()
        if (reply.error() != QNetworkReply.NoError or
                reply.attribute(QNetworkRequest.HttpStatusCodeAttribute) != 200):
            return
        try:
            data = json.loads(bytes(reply.readAll()))
            if aid is not None:
                body = data["body"]
                if body["app_id"] != aid:
                    return
                data = {aid: body["version"]}
            if not isinstance(data, dict):
                return
        except (ValueError, RecursionError, TypeError, KeyError):
            return
        changed = False
        for key in ((aid,) if aid else _SIX_FROM):
            value = data.get(key)
            if isinstance(value, str) and _VERSION.fullmatch(value) and self.values.get((environment, key)) != value:
                self.values[environment, key] = value
                changed = True
        if changed:
            self.changed.emit()


class LanguageStrip(QWidget):
    def __init__(self, root, locale, aid, env, versions):
        super().__init__()
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(5)
        layout.addWidget(QLabel("言語" if locale == "ja" else "LANG"))
        self.flags = {}
        for code, name in LANGUAGE_NAMES:
            icon = QLabel()
            pixmap = QPixmap(str(root / "assets" / "language" / (code + ".png")))
            icon.setPixmap(pixmap.scaled(19, 15, Qt.KeepAspectRatio, Qt.SmoothTransformation))
            icon.setToolTip(name)
            icon.setAccessibleName(name)
            layout.addWidget(icon)
            self.flags[code] = icon
        layout.addStretch()
        self.aid, self.env, self.versions = aid, env, versions
        versions.changed.connect(self.refresh)
        self.refresh()

    def refresh(self):
        supported = supported_languages(self.aid, self.versions.version(self.env, self.aid))
        for code, icon in self.flags.items():
            icon.setVisible(code in supported)
