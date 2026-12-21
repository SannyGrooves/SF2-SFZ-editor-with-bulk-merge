"""Run long jobs (loading, merging, exporting) off the UI thread with a progress window.

Two Qt pitfalls are avoided here:
* every callback that touches widgets runs through ``_Task``, a QObject that lives in the
  UI thread. (A plain Python function connected with a queued connection to a signal of an
  object living in the worker thread would run in the *worker* thread.)
* QProgressDialog is not used: in modal mode its setValue() re-enters the event loop. The
  window below only repaints, and the worker throttles its updates to ~20 per second.
"""
from __future__ import annotations

import time
import traceback
from typing import Any, Callable

from PySide6.QtCore import QObject, QThread, Qt, Signal, Slot
from PySide6.QtWidgets import QDialog, QLabel, QMessageBox, QProgressBar, QVBoxLayout, QWidget


class _Worker(QObject):
    progress = Signal(float, str)
    done = Signal(object)
    failed = Signal(str)

    def __init__(self, fn: Callable[[Callable[[float, str], None]], Any]):
        super().__init__()
        self.fn = fn
        self._last = 0.0

    def _report(self, f: float, m: str):
        now = time.monotonic()
        if now - self._last >= 0.05 or f >= 1.0:
            self._last = now
            self.progress.emit(float(f), str(m))

    @Slot()
    def run(self):
        try:
            res = self.fn(self._report)
        except Exception as e:  # noqa: BLE001 - shown to the user
            self.failed.emit(f"{e}\n\n{traceback.format_exc(limit=4)}")
            return
        self.done.emit(res)


class ProgressWindow(QDialog):
    def __init__(self, title: str, parent: QWidget | None):
        super().__init__(parent)
        self.setWindowTitle("SF Forge")
        self.setWindowModality(Qt.WindowModality.ApplicationModal)
        self.setWindowFlag(Qt.WindowType.WindowCloseButtonHint, False)
        self.setMinimumWidth(480)
        lay = QVBoxLayout(self)
        self.title = QLabel(title)
        f = self.title.font()
        f.setBold(True)
        self.title.setFont(f)
        self.msg = QLabel("")
        self.msg.setWordWrap(True)
        self.bar = QProgressBar()
        self.bar.setRange(0, 1000)
        lay.addWidget(self.title)
        lay.addWidget(self.msg)
        lay.addWidget(self.bar)

    def reject(self):  # Esc does nothing while a job runs
        pass


class _Task(QObject):
    """Lives in the UI thread; receives the worker's signals there."""

    def __init__(self, parent: QWidget, title: str, fn, on_done, on_error):
        super().__init__(parent)
        self.parent_widget = parent
        self.on_done, self.on_error = on_done, on_error
        self.win = ProgressWindow(title, parent)
        self.thread = QThread(self)
        self.worker = _Worker(fn)
        self.worker.moveToThread(self.thread)
        self.worker.progress.connect(self._progress, Qt.ConnectionType.QueuedConnection)
        self.worker.done.connect(self._done, Qt.ConnectionType.QueuedConnection)
        self.worker.failed.connect(self._failed, Qt.ConnectionType.QueuedConnection)
        self.thread.started.connect(self.worker.run)
        self.finished = False

    def start(self):
        self.win.show()
        self.thread.start()

    @Slot(float, str)
    def _progress(self, f: float, m: str):
        if not self.finished:
            self.win.bar.setValue(int(max(0.0, min(1.0, f)) * 1000))
            self.win.msg.setText(m)

    def _finish(self) -> bool:
        if self.finished:
            return False
        self.finished = True
        self.win.hide()
        self.win.deleteLater()
        self.thread.quit()
        self.thread.wait()
        _running.discard(self)
        self.deleteLater()
        return True

    @Slot(object)
    def _done(self, res):
        if self._finish():
            self.on_done(res)

    @Slot(str)
    def _failed(self, msg: str):
        if not self._finish():
            return
        if self.on_error:
            self.on_error(msg)
        else:
            QMessageBox.critical(self.parent_widget, "SF Forge", msg)


_running: set[_Task] = set()


def run_task(parent: QWidget, title: str, fn, on_done: Callable[[Any], None],
             on_error: Callable[[str], None] | None = None):
    """Run ``fn(progress)`` in a thread; call ``on_done(result)`` on the UI thread."""
    task = _Task(parent, title, fn, on_done, on_error)
    _running.add(task)
    task.start()
    return task
