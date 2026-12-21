"""Render the screenshots in docs/images from the synthesized demo library.

    python tools/make_screenshots.py [OUT_DIR]

Runs the real GUI offscreen at 2x scale. On Windows, fonts come from C:/Windows/Fonts.
"""
from __future__ import annotations

import os
import sys
import tempfile

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, ROOT)
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.setdefault("QT_SCALE_FACTOR", "2")
if sys.platform == "win32":
    os.environ.setdefault("QT_QPA_FONTDIR", "C:/Windows/Fonts")

from PySide6.QtCore import QSettings, Qt  # noqa: E402
from PySide6.QtGui import QFont  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

QSettings.setPath(QSettings.Format.IniFormat, QSettings.Scope.UserScope, tempfile.mkdtemp())

from tools.demo_assets import build  # noqa: E402
from sfforge.core.importer import load_bank, scan_paths  # noqa: E402
from sfforge.core.merge import MergeOptions, MergeSource, merge_banks  # noqa: E402
from sfforge.gui.app import _dark  # noqa: E402
from sfforge.gui.dialogs import MergeDialog  # noqa: E402
from sfforge.gui.editors import BankDoc  # noqa: E402
from sfforge.gui.main_window import MainWindow  # noqa: E402

DISPLAY_DIR = "D:/Soundfonts"   # shown instead of the temporary demo folder


def settle(app, n=30):
    for _ in range(n):
        app.processEvents()


def main(out_dir: str):
    os.makedirs(out_dir, exist_ok=True)
    app = QApplication.instance() or QApplication([])
    app.setFont(QFont("Segoe UI", 9))
    _dark(app)
    demo = os.path.join(tempfile.mkdtemp(), "demo")
    paths = build(demo)
    files = scan_paths(paths)
    banks = [load_bank(f) for f in files]
    for b in banks:
        b.path = f"{DISPLAY_DIR}/{os.path.basename(b.path)}"

    w = MainWindow()
    w.resize(1360, 840)
    w.show()
    docs = []
    for b in banks:
        d = BankDoc(b)
        w.docs.append(d)
        w._add_doc_item(d)
        docs.append(d)
    w._update_selection_label()
    names = [d.bank.name for d in docs]
    keys = w._doc_item(docs[names.index("Studio Keys")])
    keys.setExpanded(True)
    keys.child(0).setExpanded(True)
    # untick one preset and one bank so the tree shows partial selection
    for i in range(keys.child(0).childCount()):
        it = keys.child(0).child(i)
        if "Bright" in it.text(0):
            it.setCheckState(0, Qt.CheckState.Unchecked)
    saw = w._doc_item(docs[names.index("Saw Lead")])
    saw.setCheckState(0, Qt.CheckState.Unchecked)
    strings = w._doc_item(docs[names.index("Ensemble Strings")])
    strings.setExpanded(True)
    strings.child(0).setExpanded(True)
    inst_folder = keys.child(1)
    inst_folder.setExpanded(True)
    w.tree.setCurrentItem(inst_folder.child(0))  # Grand Piano
    w.statusBar().showMessage("Opened 6 file(s)")
    settle(app)
    w.grab().save(os.path.join(out_dir, "editor-instrument.png"))

    # preset page
    w.tree.setCurrentItem(strings.child(0).child(0))
    settle(app)
    w.grab().save(os.path.join(out_dir, "editor-preset.png"))

    # sample page: stereo looped pad
    pad = w._doc_item(docs[names.index("Warm Pad")])
    pad.setExpanded(True)
    sf = pad.child(2)
    sf.setExpanded(True)
    w._populate(sf)
    w.tree.setCurrentItem(sf.child(4))
    settle(app)
    w.grab().save(os.path.join(out_dir, "editor-sample.png"))

    # combine dialog, SF2 and single-file SFZ variants
    src = [(d.bank.name + f"  ({os.path.basename(d.bank.path)})", len(c), len(d.bank.presets))
           for d, c in w.checked_sources() if c]
    for variant in ("sf2", "sfz"):
        dlg = MergeDialog(src, w)
        dlg.name.setText("My Combined Bank")
        dlg.out.base_dir = DISPLAY_DIR
        if variant == "sfz":
            dlg.out.sfz.setChecked(True)
            dlg.out.layout_box.setCurrentIndex(1)
        dlg.out.set_name("My Combined Bank")
        dlg.show()
        settle(app)
        dlg.grab().save(os.path.join(out_dir, f"combine-{variant}.png"))
        dlg.close()

    # combined bank open in the editor
    sources = [MergeSource(d.bank, c, os.path.basename(d.bank.path)) for d, c in w.checked_sources() if c]
    res = merge_banks(sources, MergeOptions(bank_name="My Combined Bank"))
    doc = BankDoc(res.bank)
    doc.bank.warnings[:0] = res.report
    w.docs.append(doc)
    top = w._add_doc_item(doc)
    for d in docs:
        it = w._doc_item(d)
        it.setExpanded(False)
    top.setExpanded(True)
    top.child(0).setExpanded(True)
    w.tree.setCurrentItem(top)
    w.tree.scrollToItem(top)
    w.statusBar().showMessage("Combined 10 presets from 5 files")
    settle(app)
    w.grab().save(os.path.join(out_dir, "combined-bank.png"))
    w.close()
    print("\n".join(sorted(os.listdir(out_dir))))


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else os.path.join(ROOT, "docs", "images"))
