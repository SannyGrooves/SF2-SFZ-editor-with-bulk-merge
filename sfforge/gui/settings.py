"""Application settings in an INI file (%APPDATA%/SFForge/SFForge.ini, ~/.config/SFForge/SFForge.ini)."""
from PySide6.QtCore import QSettings


def settings() -> QSettings:
    return QSettings(QSettings.Format.IniFormat, QSettings.Scope.UserScope, "SFForge", "SFForge")
