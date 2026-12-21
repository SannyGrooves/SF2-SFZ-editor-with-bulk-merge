"""GUI entry point."""
from __future__ import annotations

import os
import sys
import tempfile

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QImage, QPainter, QPainterPath, QPalette, QPen
from PySide6.QtWidgets import QApplication

ACCENT = QColor(64, 132, 230)


def _indicator_images() -> dict[str, str]:
    """Draw checkbox indicators (Fusion's are nearly invisible on a dark palette)."""
    folder = os.path.join(tempfile.gettempdir(), "sfforge-ui")
    os.makedirs(folder, exist_ok=True)
    out = {}
    size = 64
    for name in ("off", "on", "part", "off_dis", "on_dis", "r_off", "r_on", "r_off_dis", "r_on_dis"):
        img = QImage(size, size, QImage.Format.Format_ARGB32_Premultiplied)
        img.fill(Qt.GlobalColor.transparent)
        p = QPainter(img)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        box = QRectF(4, 4, size - 8, size - 8)
        dis = name.endswith("_dis")
        if name.startswith("r_"):
            on = name.startswith("r_on")
            p.setPen(QPen((ACCENT if on else QColor(150, 158, 175)) if not dis else QColor(90, 95, 105), 5))
            p.setBrush(QColor(30, 33, 40))
            p.drawEllipse(box.adjusted(2, 2, -2, -2))
            if on:
                p.setPen(Qt.PenStyle.NoPen)
                p.setBrush(ACCENT if not dis else QColor(90, 95, 105))
                p.drawEllipse(box.adjusted(16, 16, -16, -16))
            p.end()
            path = os.path.join(folder, f"radio_{name}.png")
            img.save(path)
            out[name] = path.replace("\\", "/")
            continue
        if name.startswith("off"):
            p.setPen(QPen(QColor(150, 158, 175) if not dis else QColor(90, 95, 105), 5))
            p.setBrush(QColor(30, 33, 40))
        else:
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(ACCENT if not dis else QColor(80, 90, 110))
        p.drawRoundedRect(box, 10, 10)
        p.setPen(QPen(QColor(255, 255, 255), 7, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap,
                      Qt.PenJoinStyle.RoundJoin))
        p.setBrush(Qt.BrushStyle.NoBrush)
        if name.startswith("on"):
            path = QPainterPath(QPointF(17, 33))
            path.lineTo(28, 44)
            path.lineTo(47, 21)
            p.drawPath(path)
        elif name == "part":
            p.drawLine(QPointF(18, 32), QPointF(46, 32))
        p.end()
        path = os.path.join(folder, f"check_{name}.png")
        img.save(path)
        out[name] = path.replace("\\", "/")
    return out


def _stylesheet() -> str:
    im = _indicator_images()
    rules = []
    for w in ("QTreeView", "QListView", "QTableView", "QCheckBox"):
        rules.append(f"{w}::indicator {{ width: 14px; height: 14px; }}")
        rules.append(f"{w}::indicator:unchecked {{ image: url({im['off']}); }}")
        rules.append(f"{w}::indicator:checked {{ image: url({im['on']}); }}")
        rules.append(f"{w}::indicator:indeterminate {{ image: url({im['part']}); }}")
        rules.append(f"{w}::indicator:unchecked:disabled {{ image: url({im['off_dis']}); }}")
        rules.append(f"{w}::indicator:checked:disabled {{ image: url({im['on_dis']}); }}")
    rules.append("QRadioButton::indicator { width: 14px; height: 14px; }")
    rules.append(f"QRadioButton::indicator:unchecked {{ image: url({im['r_off']}); }}")
    rules.append(f"QRadioButton::indicator:checked {{ image: url({im['r_on']}); }}")
    rules.append(f"QRadioButton::indicator:unchecked:disabled {{ image: url({im['r_off_dis']}); }}")
    rules.append(f"QRadioButton::indicator:checked:disabled {{ image: url({im['r_on_dis']}); }}")
    return "\n".join(rules)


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
    app.setStyleSheet(_stylesheet())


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
