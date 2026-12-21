"""Waveform display with loop markers."""
from __future__ import annotations

import numpy as np
from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QPainter, QPen, QPolygonF
from PySide6.QtWidgets import QSizePolicy, QWidget


class WaveformView(QWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setMinimumHeight(160)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        self._data: np.ndarray | None = None
        self._peaks: tuple[np.ndarray, np.ndarray] | None = None
        self.loop: tuple[int, int] | None = None
        self.message = ""

    def set_data(self, data: np.ndarray | None, loop: tuple[int, int] | None, message: str = ""):
        self._data = data
        self._peaks = None
        self.loop = loop
        self.message = message
        self.update()

    def _compute(self, width: int):
        d = self._data
        if d is None or len(d) == 0 or width <= 0:
            return None
        n = len(d)
        cols = min(width, n)
        edges = np.linspace(0, n, cols + 1).astype(np.int64)
        idx = edges[:-1]
        mx = np.maximum.reduceat(d, idx)
        mn = np.minimum.reduceat(d, idx)
        return mn, mx

    def resizeEvent(self, e):  # noqa: N802 - Qt API
        self._peaks = None
        super().resizeEvent(e)

    def paintEvent(self, _e):  # noqa: N802 - Qt API
        p = QPainter(self)
        r = self.rect()
        p.fillRect(r, QColor(28, 30, 36))
        mid = r.height() / 2
        p.setPen(QPen(QColor(70, 74, 84), 1))
        p.drawLine(0, int(mid), r.width(), int(mid))
        if self._data is None or len(self._data) == 0:
            p.setPen(QColor(160, 160, 170))
            p.drawText(r, Qt.AlignmentFlag.AlignCenter, self.message or "No sample data")
            return
        if self._peaks is None:
            self._peaks = self._compute(r.width())
        mn, mx = self._peaks
        cols = len(mn)
        xs = np.linspace(0, r.width(), cols)
        top = [QPointF(float(x), float(mid - y * mid * 0.95)) for x, y in zip(xs, mx)]
        bot = [QPointF(float(x), float(mid - y * mid * 0.95)) for x, y in zip(xs[::-1], mn[::-1])]
        p.setRenderHint(QPainter.RenderHint.Antialiasing, False)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(90, 170, 255))
        p.drawPolygon(QPolygonF(top + bot))
        n = len(self._data)
        if self.loop and self.loop[1] > self.loop[0]:
            x0 = self.loop[0] / n * r.width()
            x1 = self.loop[1] / n * r.width()
            p.fillRect(QRectF(x0, 0, max(1.0, x1 - x0), r.height()), QColor(255, 200, 60, 40))
            p.setPen(QPen(QColor(255, 200, 60), 1))
            p.drawLine(QPointF(x0, 0), QPointF(x0, r.height()))
            p.drawLine(QPointF(x1, 0), QPointF(x1, r.height()))
        if self.message:
            p.setPen(QColor(200, 200, 210))
            p.drawText(r.adjusted(6, 4, -6, -4), Qt.AlignmentFlag.AlignTop | Qt.AlignmentFlag.AlignRight, self.message)
