"""Language selection and display strings shared with the optional-game host."""
from functools import cache
import json
from pathlib import Path

from PySide6.QtCore import QCoreApplication, QTranslator

LANGUAGES = ("ja", "en", "es", "ko", "zh", "ru")
locale = "ja"
catalogue = {}
translator = None


def language_code(value):
    return value if value in LANGUAGES else "ja"


@cache
def load_catalogue(root, language):
    if language == "ja":
        return {}
    path = root / "assets" / "language" / (language + ".json")
    return json.loads(path.read_text(encoding="utf-8"))


class StandardButtons(QTranslator):
    def translate(self, context, sourceText, disambiguation=None, n=-1):
        if context in ("QPlatformTheme", "QDialogButtonBox"):
            return catalogue.get(sourceText, "")
        return ""


def set_language(value, root):
    global locale, catalogue, translator
    selected = language_code(value)
    catalogue = load_catalogue(Path(root), selected)
    locale = selected
    app = QCoreApplication.instance()
    if app and translator:
        app.removeTranslator(translator)
        translator = None
    if app and selected != "ja":
        translator = StandardButtons(app)
        app.installTranslator(translator)


def tr(key, *args):
    text = catalogue.get(key, key)
    return text.format(*args) if args else text
