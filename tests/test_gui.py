"""Drive the real main window headlessly (QT_QPA_PLATFORM=offscreen)."""
import os
import time

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
QtWidgets = pytest.importorskip("PySide6.QtWidgets")

from PySide6.QtCore import Qt  # noqa: E402
from PySide6.QtWidgets import QApplication, QMessageBox  # noqa: E402

from sfforge.core.generators import G  # noqa: E402
from sfforge.core.sf2_reader import read_sf2  # noqa: E402
from sfforge.core.model import Sf2SampleData  # noqa: E402


@pytest.fixture(scope="module")
def app():
    return QApplication.instance() or QApplication([])


def wait_until(cond, timeout=30.0):
    end = time.time() + timeout
    while time.time() < end:
        QApplication.processEvents()
        if cond():
            return True
        time.sleep(0.01)
    raise AssertionError("timeout")


@pytest.fixture
def win(app, monkeypatch):
    from sfforge.gui import main_window
    msgs = []
    monkeypatch.setattr(QMessageBox, "information", lambda *a, **k: msgs.append(a[2] if len(a) > 2 else ""))
    monkeypatch.setattr(QMessageBox, "warning", lambda *a, **k: msgs.append(a[2] if len(a) > 2 else ""))
    monkeypatch.setattr(QMessageBox, "question", lambda *a, **k: QMessageBox.StandardButton.Yes)
    w = main_window.MainWindow()
    w.msgs = msgs
    yield w
    w.docs.clear()
    w.close()
    Sf2SampleData.release_all()


def test_open_edit_undo_combine(win, sfz_library, tmp_path, monkeypatch):
    win.open_paths([str(sfz_library)])
    wait_until(lambda: len(win.docs) == 3)
    assert win.tree.topLevelItemCount() == 3
    assert "4 preset(s) ticked in 3 of 3" in win.sel_label.text()

    # select the piano preset and edit attenuation in its global zone
    top = next(win.tree.topLevelItem(i) for i in range(3) if "piano" in win.tree.topLevelItem(i).text(0))
    preset_item = top.child(0).child(0)
    win.tree.setCurrentItem(preset_item)
    page = win.preset_page
    assert win.stack.currentWidget() is page
    table = page.zones
    row = table.gens.index(G.initialAttenuation)
    table._apply([(row, 0)], "-3 dB")
    doc = preset_item.data(0, Qt.ItemDataRole.UserRole)[1]
    # preset-level attenuation is relative: -3 dB lowers it by 75 cB (EMU 0.4 dB scale)
    assert doc.bank.presets[0].global_zone.gens[G.initialAttenuation] == -75
    assert doc.dirty and len(doc.undo) == 1
    win.undo()
    assert G.initialAttenuation not in doc.bank.presets[0].global_zone.gens
    win.redo()
    assert doc.bank.presets[0].global_zone.gens[G.initialAttenuation] == -75
    win.undo()
    top = win._doc_item(doc)  # undo/redo rebuilds the bank's tree items

    # instruments and samples are populated lazily
    inst_folder = top.child(1)
    inst_folder.setExpanded(True)
    win.tree.setCurrentItem(inst_folder.child(0))
    assert win.stack.currentWidget() is win.inst_page
    assert win.inst_page.zones.table.columnCount() == 1 + len(doc.bank.instruments[0].zones)
    smp_folder = top.child(2)
    smp_folder.setExpanded(True)
    win.tree.setCurrentItem(smp_folder.child(0))
    assert win.stack.currentWidget() is win.sample_page
    assert win.sample_page.wave._data is not None

    # untick one bank, then combine the rest straight to an SF2
    ks_top = next(win.tree.topLevelItem(i) for i in range(3) if win.tree.topLevelItem(i).text(0).endswith("ks"))
    ks_top.setCheckState(0, Qt.CheckState.Unchecked)
    assert "2 preset(s) ticked in 2 of 3" in win.sel_label.text()

    from sfforge.gui import dialogs
    out = tmp_path / "combined.sf2"

    def fake_exec(self):
        self.action = "export"
        self.name.setText("My Combined")
        self.out.base_dir = str(tmp_path)
        self.out.set_name("combined")
        return 1
    monkeypatch.setattr(dialogs.MergeDialog, "exec", fake_exec)
    win.combine()
    wait_until(lambda: len(win.docs) == 4)
    assert out.exists()
    b = read_sf2(str(out))
    assert b.name == "My Combined"
    assert len(b.presets) == 2
    assert any("Wrote" in m for m in win.msgs)


def test_save_over_source(win, sfz_library, tmp_path):
    from sfforge.core.sfz_reader import read_sfz
    from sfforge.core.sf2_writer import write_sf2
    src = tmp_path / "piano.sf2"
    write_sf2(read_sfz(str(sfz_library / "piano.sfz")), str(src))
    win.open_paths([str(src)])
    wait_until(lambda: len(win.docs) == 1)
    top = win.tree.topLevelItem(0)
    win.tree.setCurrentItem(top.child(0).child(0))
    win.preset_page.name.setText("Changed")
    win.preset_page._name()
    assert win.docs[0].dirty
    win.save()
    wait_until(lambda: not win.docs[0].dirty)
    assert read_sf2(str(src)).presets[0].name == "Changed"
