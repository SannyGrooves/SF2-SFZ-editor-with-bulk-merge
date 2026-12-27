"""Entry point of the packaged SF Forge editor.

Adds two things to ``sfforge.gui.app``:
  * macOS hands double-clicked files to an app as "open file" events, not as arguments;
  * ``--smoke-test SHOT.png [FILE...]`` opens the files, saves a picture of the window and
    quits with 0 only if everything loaded. The installer build uses it to test the result.
"""
import os
import sys
import time
import traceback

from PySide6.QtCore import QEvent, QObject, QTimer
from PySide6.QtGui import QIcon
from PySide6.QtWidgets import QApplication

from sfforge.gui.app import main


def main_window():
    from sfforge.gui.main_window import MainWindow
    return next((w for w in QApplication.topLevelWidgets() if isinstance(w, MainWindow)), None)


class FileOpenFilter(QObject):
    """Collects the files macOS asks us to open and passes them to the main window."""

    def __init__(self, app):
        super().__init__(app)
        self.pending: list[str] = []
        self.timer = QTimer(self, interval=150, singleShot=True)
        self.timer.timeout.connect(self.flush)

    def eventFilter(self, obj, event):  # noqa: N802 - Qt API
        if event.type() == QEvent.Type.FileOpen and event.file():
            self.pending.append(event.file())
            self.timer.start()
            return True
        return False

    def flush(self):
        w = main_window()
        if w is None or QApplication.activeModalWidget() is not None:  # still starting or loading
            self.timer.start()
            return
        files, self.pending = self.pending, []
        w.open_paths(files)


def start_smoke_test(app, shot: str, want: int):
    deadline = time.time() + 60

    def finish(code: int):
        app.closeAllWindows()
        app.exit(code)

    def check():
        try:
            w = main_window()
            if w is not None and len(w.docs) >= want and QApplication.activeModalWidget() is None:
                from PySide6.QtMultimedia import QSoundEffect
                QSoundEffect(w)
                ok = w.grab().save(shot)
                timer.stop()
                finish(0 if ok else 3)
            elif time.time() > deadline:
                timer.stop()
                finish(4)
        except Exception:  # noqa: BLE001 - reported through the exit code
            if sys.stderr:
                traceback.print_exc()
            timer.stop()
            finish(5)

    timer = QTimer(app, interval=300)
    timer.timeout.connect(check)
    timer.start()


if __name__ == "__main__":
    args = sys.argv[1:]
    qapp = QApplication(sys.argv)
    qapp.setDesktopFileName("sf-forge")
    if sys.platform != "darwin":  # macOS takes the icon from the app bundle
        qapp.setWindowIcon(QIcon(os.path.join(getattr(sys, "_MEIPASS", ""), "sfforge.png")))
    opener = FileOpenFilter(qapp)
    qapp.installEventFilter(opener)
    if args[:1] == ["--smoke-test"]:
        shot_path, args = args[1], args[2:]
        start_smoke_test(qapp, shot_path, len(args))
    sys.exit(main(args))
