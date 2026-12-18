"""Deterministic defaults for Qt controls on both light and dark desktops."""
from PySide6.QtCore import Qt
from PySide6.QtGui import QColor, QPalette


def install_light_palette(app):
    app.styleHints().setColorScheme(Qt.ColorScheme.Light)
    palette = QPalette()
    role = QPalette.ColorRole
    for color, names in (
        ('#ffffff', ('Window', 'Base', 'Button', 'ToolTipBase', 'Light', 'BrightText')),
        ('#18243c', ('Text', 'WindowText', 'ButtonText', 'ToolTipText', 'HighlightedText')),
        ('#f2f5f8', ('AlternateBase', 'Midlight')),
        ('#cbd5e1', ('Mid',)),
        ('#64748b', ('Dark', 'PlaceholderText')),
        ('#334155', ('Shadow',)),
        ('#ffdb49', ('Highlight',)),
        ('#285b99', ('Link', 'Accent')),
        ('#694498', ('LinkVisited',)),
    ):
        for name in names:
            palette.setColor(getattr(role, name), QColor(color))
    for key in (role.WindowText, role.ButtonText, role.Text):
        palette.setColor(QPalette.ColorGroup.Disabled, key, QColor('#65748b'))
    app.setPalette(palette)
