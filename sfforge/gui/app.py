"""GUI entry point."""
from __future__ import annotations

import sys

from PySide6.QtGui import QColor, QPalette
from PySide6.QtWidgets import QApplication


def _dark(app: QApplication):
    app.setStyle("Fusion")
    p = QPalette()
    base, alt, text, hi = QColor(37, 40, 48), QColor(45, 49, 58), QColor(222, 226, 233), QColor(64, 132, 230)
    p.setColor(QPalette.ColorRole.Window, alt)
    p.setColor(QPalette.ColorRole.WindowText, text)
    p.setColor(QPalette.ColorRole.Base, base)
    p.setColor(QPalette.ColorRole.AlternateBase, alt)
    p.setColor(QPalette.ColorRole.ToolTipBase, base)
    p.setColor(QPalette.ColorRole.ToolTipText, text)
    p.setColor(QPalette.ColorRole.Text, text)
    p.setColor(QPalette.ColorRole.Button, alt)
    p.setColor(QPalette.ColorRole.ButtonText, text)
    p.setColor(QPalette.ColorRole.Highlight, hi)
    p.setColor(QPalette.ColorRole.HighlightedText, QColor(255, 255, 255))
    p.setColor(QPalette.ColorRole.Link, QColor(110, 170, 255))
    p.setColor(QPalette.ColorRole.PlaceholderText, QColor(130, 136, 148))
    for role in (QPalette.ColorRole.Text, QPalette.ColorRole.ButtonText, QPalette.ColorRole.WindowText):
        p.setColor(QPalette.ColorGroup.Disabled, role, QColor(110, 114, 122))
    app.setPalette(p)


def main(files: list[str] | None = None) -> int:
    app = QApplication.instance() or QApplication(sys.argv)
    app.setApplicationName("SF Forge")
    app.setOrganizationName("SFForge")
    _dark(app)
    from .main_window import MainWindow
    w = MainWindow()
    w.show()
    if files:
        w.open_paths(files)
    return app.exec()


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
