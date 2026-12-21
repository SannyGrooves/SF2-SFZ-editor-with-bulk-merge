"""Editor pages shown on the right of the main window (Polyphone-style)."""
from __future__ import annotations

import os
import tempfile
from typing import Callable

from PySide6.QtCore import Qt, QUrl, Signal
from PySide6.QtGui import QColor, QFont
from PySide6.QtWidgets import (QAbstractItemView, QDialog, QDialogButtonBox, QFormLayout, QHBoxLayout,
                               QHeaderView, QLabel, QLineEdit, QListWidget, QListWidgetItem, QMessageBox,
                               QPlainTextEdit, QPushButton, QSpinBox, QTableWidget, QTableWidgetItem,
                               QVBoxLayout, QWidget)

from ..core.generators import EDITABLE_GENS, GEN_INFO, G, PRESET_GENS, SampleType
from ..core.model import Bank, INFO_FIELDS, Instrument, Preset, Sample, Zone
from ..core.units import format_gen, key_name, parse_gen
from .waveform import WaveformView


class BankDoc:
    """An open bank with its undo/redo history."""

    MAX_UNDO = 30

    def __init__(self, bank: Bank):
        self.bank = bank
        self.undo: list[Bank] = []
        self.redo: list[Bank] = []
        self.dirty = False

    def snapshot(self):
        self.undo.append(self.bank.clone())
        if len(self.undo) > self.MAX_UNDO:
            self.undo.pop(0)
        self.redo.clear()
        self.dirty = True

    def do_undo(self) -> bool:
        if not self.undo:
            return False
        self.redo.append(self.bank)
        self.bank = self.undo.pop()
        self.dirty = True
        return True

    def do_redo(self) -> bool:
        if not self.redo:
            return False
        self.undo.append(self.bank)
        self.bank = self.redo.pop()
        self.dirty = True
        return True


def _title(text: str) -> QLabel:
    lab = QLabel(text)
    f = lab.font()
    f.setPointSize(f.pointSize() + 4)
    f.setBold(True)
    lab.setFont(f)
    return lab


class Page(QWidget):
    edited = Signal()           # names / numbers changed -> refresh tree labels
    structure_changed = Signal()  # elements added / removed -> rebuild tree

    def __init__(self, parent=None):
        super().__init__(parent)
        self.doc: BankDoc | None = None

    def begin_edit(self):
        if self.doc:
            self.doc.snapshot()


# ----------------------------------------------------------------------------- bank


class BankPage(Page):
    remove_unused = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        lay = QVBoxLayout(self)
        self.title = _title("Bank")
        lay.addWidget(self.title)
        self.stats = QLabel()
        self.stats.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        lay.addWidget(self.stats)
        form = QFormLayout()
        self.fields: dict[str, QLineEdit | QPlainTextEdit] = {}
        for key, label in INFO_FIELDS:
            if key == "ICMT":
                w = QPlainTextEdit()
                w.setMaximumHeight(110)
                w.textChanged.connect(lambda k=key: self._changed(k))
            else:
                w = QLineEdit()
                w.editingFinished.connect(lambda k=key: self._changed(k))
            self.fields[key] = w
            form.addRow(label, w)
        lay.addLayout(form)
        row = QHBoxLayout()
        b = QPushButton("Remove unused instruments && samples")
        b.clicked.connect(self.remove_unused.emit)
        row.addWidget(b)
        row.addStretch(1)
        lay.addLayout(row)
        lay.addWidget(QLabel("Import notes / warnings:"))
        self.warnings = QListWidget()
        lay.addWidget(self.warnings, 1)
        self._loading = False

    def load(self, doc: BankDoc):
        self.doc = doc
        b = doc.bank
        self._loading = True
        self.title.setText(b.name)
        st = b.stats()
        bits = sorted({s.data.bits for s in b.samples})
        secs = sum(s.frames / max(1, s.rate) for s in b.samples)
        self.stats.setText(
            f"<b>{st['presets']}</b> presets &nbsp; <b>{st['instruments']}</b> instruments &nbsp; "
            f"<b>{st['samples']}</b> samples ({'/'.join(map(str, bits)) or '-'}-bit, {secs / 60:.1f} min of audio)"
            f"<br>File: {b.path or '(not saved)'}")
        for key, w in self.fields.items():
            v = b.info.get(key, "")
            if isinstance(w, QPlainTextEdit):
                w.setPlainText(v)
            else:
                w.setText(v)
        self.warnings.clear()
        self.warnings.addItems(b.warnings or ["(none)"])
        self._loading = False

    def _changed(self, key: str):
        if self._loading or not self.doc:
            return
        w = self.fields[key]
        v = w.toPlainText() if isinstance(w, QPlainTextEdit) else w.text()
        if self.doc.bank.info.get(key, "") == v:
            return
        self.begin_edit()
        self.doc.bank.info[key] = v
        if key == "INAM":
            self.title.setText(v)
        self.edited.emit()


# ----------------------------------------------------------------------------- zone table


class ZoneTable(QWidget):
    """Generators (rows) x zones (columns), with a global column first."""

    changed = Signal()
    structure = Signal()

    def __init__(self, preset_level: bool, parent=None):
        super().__init__(parent)
        self.preset_level = preset_level
        self.gens = PRESET_GENS if preset_level else EDITABLE_GENS
        self.owner: Preset | Instrument | None = None
        self.columns: list[Zone] = []
        self.before_edit: Callable[[], None] = lambda: None
        self.choices: Callable[[], list] = lambda: []
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        bar = QHBoxLayout()
        self.add_btn = QPushButton("Add zones…")
        self.add_btn.clicked.connect(self._add_zones)
        self.del_btn = QPushButton("Remove selected zones")
        self.del_btn.clicked.connect(self._remove_zones)
        self.value = QLineEdit()
        self.value.setPlaceholderText("value, e.g. 0.5 s, -3 dB, C2-G4, 2000 Hz")
        self.value.returnPressed.connect(self._set_selected)
        set_btn = QPushButton("Set selected cells")
        set_btn.clicked.connect(self._set_selected)
        clr_btn = QPushButton("Clear selected cells")
        clr_btn.clicked.connect(self._clear_selected)
        for w in (self.add_btn, self.del_btn):
            bar.addWidget(w)
        bar.addSpacing(16)
        bar.addWidget(self.value, 1)
        bar.addWidget(set_btn)
        bar.addWidget(clr_btn)
        lay.addLayout(bar)
        self.table = QTableWidget()
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.table.verticalHeader().setDefaultSectionSize(22)
        self.table.horizontalHeader().setDefaultSectionSize(110)
        self.table.itemChanged.connect(self._item_changed)
        lay.addWidget(self.table, 1)
        self._filling = False

    def load(self, owner: Preset | Instrument):
        self.owner = owner
        zones = list(owner.zones)
        zones.sort(key=lambda z: (z.key_range[0], z.key_range[1], z.vel_range[0]))
        self.columns = [owner.global_zone] + zones
        self._fill()

    def _zone_label(self, z: Zone) -> str:
        if z is self.owner.global_zone:  # type: ignore[union-attr]
            return "Global"
        if self.preset_level:
            nm = z.instrument.name if z.instrument else "?"
        else:
            nm = z.sample.name if z.sample else "?"
            if z.sample is not None and z.sample.stype == SampleType.LEFT:
                nm += " (L)"
            elif z.sample is not None and z.sample.stype == SampleType.RIGHT:
                nm += " (R)"
        lo, hi = z.key_range
        return f"{nm}\n{key_name(lo)}-{key_name(hi)}"

    def _fill(self):
        self._filling = True
        t = self.table
        t.clear()
        t.setRowCount(len(self.gens))
        t.setColumnCount(len(self.columns))
        t.setVerticalHeaderLabels([GEN_INFO[g].label for g in self.gens])
        t.setHorizontalHeaderLabels([self._zone_label(z) for z in self.columns])
        t.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Interactive)
        bold = QFont()
        bold.setBold(True)
        for c, z in enumerate(self.columns):
            for r, g in enumerate(self.gens):
                it = QTableWidgetItem(format_gen(g, z.gens[g]) if g in z.gens else "")
                it.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
                if c == 0:
                    it.setBackground(QColor(50, 56, 70))
                t.setItem(r, c, it)
        # fit columns to their header text (sample / instrument names), within limits
        fm = t.horizontalHeader().fontMetrics()
        for c in range(t.columnCount()):
            label = t.horizontalHeaderItem(c).text()
            width = max(fm.horizontalAdvance(line) for line in label.split("\n")) + 24
            t.setColumnWidth(c, max(100, min(240, width)))
        self._filling = False

    def _apply(self, cells: list[tuple[int, int]], text: str | None) -> list[str]:
        errors = []
        updates = []
        for r, c in cells:
            g = self.gens[r]
            if text is None or text.strip() == "":
                updates.append((c, g, None))
                continue
            try:
                v = parse_gen(g, text)
            except (ValueError, KeyError) as e:
                errors.append(f"{GEN_INFO[g].label}: {e}")
                continue
            updates.append((c, g, v))
        if updates:
            self.before_edit()
            for c, g, v in updates:
                self.columns[c].set(g, v)
            self.changed.emit()
        self._fill()
        return errors

    def _item_changed(self, it: QTableWidgetItem):
        if self._filling:
            return
        errs = self._apply([(it.row(), it.column())], it.text())
        if errs:
            QMessageBox.warning(self, "Invalid value", "\n".join(errs))

    def _selected_cells(self):
        return sorted({(i.row(), i.column()) for i in self.table.selectedIndexes()})

    def _set_selected(self):
        cells = self._selected_cells()
        if not cells:
            return
        errs = self._apply(cells, self.value.text())
        if errs:
            QMessageBox.warning(self, "Invalid value", "\n".join(errs[:10]))

    def _clear_selected(self):
        cells = self._selected_cells()
        if cells:
            self._apply(cells, None)

    def _remove_zones(self):
        cols = sorted({i.column() for i in self.table.selectedIndexes()} - {0})
        if not cols or self.owner is None:
            return
        self.before_edit()
        drop = {id(self.columns[c]) for c in cols}
        self.owner.zones = [z for z in self.owner.zones if id(z) not in drop]
        self.load(self.owner)
        self.structure.emit()

    def _add_zones(self):
        if self.owner is None:
            return
        items = self.choices()
        dlg = QDialog(self)
        dlg.setWindowTitle("Add instruments" if self.preset_level else "Add samples")
        lay = QVBoxLayout(dlg)
        flt = QLineEdit()
        flt.setPlaceholderText("Filter…")
        lst = QListWidget()
        lst.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        for obj in items:
            li = QListWidgetItem(obj.name)
            li.setData(Qt.ItemDataRole.UserRole, obj)
            lst.addItem(li)
        flt.textChanged.connect(lambda s: [lst.item(i).setHidden(s.lower() not in lst.item(i).text().lower())
                                           for i in range(lst.count())])
        lay.addWidget(flt)
        lay.addWidget(lst)
        bb = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        bb.accepted.connect(dlg.accept)
        bb.rejected.connect(dlg.reject)
        lay.addWidget(bb)
        dlg.resize(420, 520)
        if dlg.exec() != QDialog.DialogCode.Accepted:
            return
        chosen = [li.data(Qt.ItemDataRole.UserRole) for li in lst.selectedItems()]
        if not chosen:
            return
        self.before_edit()
        if self.preset_level:
            for inst in chosen:
                self.owner.zones.append(Zone(instrument=inst))
        else:
            added = set()
            for s in chosen:
                for smp in (s, s.link):
                    if smp is None or id(smp) in added:
                        continue
                    added.add(id(smp))
                    z = Zone(sample=smp)
                    if smp.stype == SampleType.LEFT:
                        z.gens[G.pan] = -500
                    elif smp.stype == SampleType.RIGHT:
                        z.gens[G.pan] = 500
                    self.owner.zones.append(z)
        self.load(self.owner)
        self.structure.emit()


# ----------------------------------------------------------------------------- preset / instrument


class PresetPage(Page):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.preset: Preset | None = None
        lay = QVBoxLayout(self)
        self.title = _title("Preset")
        lay.addWidget(self.title)
        form = QHBoxLayout()
        self.name = QLineEdit()
        self.name.setToolTip("SF2 keeps 20 characters")
        self.name.editingFinished.connect(self._name)
        self.bank_no = QSpinBox()
        self.bank_no.setRange(0, 16383)
        self.prog = QSpinBox()
        self.prog.setRange(0, 127)
        self.bank_no.editingFinished.connect(self._numbers)
        self.prog.editingFinished.connect(self._numbers)
        form.addWidget(QLabel("Name"))
        form.addWidget(self.name, 1)
        form.addWidget(QLabel("Bank"))
        form.addWidget(self.bank_no)
        form.addWidget(QLabel("Program"))
        form.addWidget(self.prog)
        lay.addLayout(form)
        self.zones = ZoneTable(True)
        self.zones.before_edit = self.begin_edit
        self.zones.changed.connect(self.edited.emit)
        self.zones.structure.connect(self.structure_changed.emit)
        self.zones.choices = lambda: list(self.doc.bank.instruments) if self.doc else []
        lay.addWidget(self.zones, 1)

    def load(self, doc: BankDoc, p: Preset):
        self.doc, self.preset = doc, p
        self.title.setText(f"Preset  {p.bank:03d}:{p.program:03d}  {p.name}")
        self.name.setText(p.name)
        self.bank_no.setValue(p.bank)
        self.prog.setValue(p.program)
        self.zones.load(p)

    def _name(self):
        if self.preset and self.name.text() != self.preset.name:
            self.begin_edit()
            self.preset.name = self.name.text()
            self.title.setText(f"Preset  {self.preset.bank:03d}:{self.preset.program:03d}  {self.preset.name}")
            self.edited.emit()

    def _numbers(self):
        p = self.preset
        if not p or (p.bank, p.program) == (self.bank_no.value(), self.prog.value()):
            return
        slot = (self.bank_no.value(), self.prog.value())
        other = next((o for o in self.doc.bank.presets if o is not p and (o.bank, o.program) == slot), None)
        if other is not None:
            QMessageBox.warning(self, "Slot in use",
                                f"{slot[0]:03d}:{slot[1]:03d} is already used by '{other.name}'.")
            self.bank_no.setValue(p.bank)
            self.prog.setValue(p.program)
            return
        self.begin_edit()
        p.bank, p.program = slot
        self.title.setText(f"Preset  {p.bank:03d}:{p.program:03d}  {p.name}")
        self.edited.emit()


class InstrumentPage(Page):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.inst: Instrument | None = None
        lay = QVBoxLayout(self)
        self.title = _title("Instrument")
        lay.addWidget(self.title)
        row = QHBoxLayout()
        self.name = QLineEdit()
        self.name.setToolTip("SF2 keeps 20 characters")
        self.name.editingFinished.connect(self._name)
        row.addWidget(QLabel("Name"))
        row.addWidget(self.name, 1)
        lay.addLayout(row)
        self.used = QLabel()
        self.used.setWordWrap(True)
        lay.addWidget(self.used)
        self.zones = ZoneTable(False)
        self.zones.before_edit = self.begin_edit
        self.zones.changed.connect(self.edited.emit)
        self.zones.structure.connect(self.structure_changed.emit)
        self.zones.choices = lambda: list(self.doc.bank.samples) if self.doc else []
        lay.addWidget(self.zones, 1)

    def load(self, doc: BankDoc, inst: Instrument):
        self.doc, self.inst = doc, inst
        self.title.setText(f"Instrument  {inst.name}")
        self.name.setText(inst.name)
        users = [p.name for p in doc.bank.presets if any(z.instrument is inst for z in p.zones)]
        self.used.setText("Used by: " + (", ".join(users[:12]) + (" …" if len(users) > 12 else "") if users
                                         else "no preset (unused)"))
        self.zones.load(inst)

    def _name(self):
        if self.inst and self.name.text() != self.inst.name:
            self.begin_edit()
            self.inst.name = self.name.text()
            self.title.setText(f"Instrument  {self.inst.name}")
            self.edited.emit()


# ----------------------------------------------------------------------------- sample


class SamplePage(Page):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.sample: Sample | None = None
        self._effect = None
        self._tmp = os.path.join(tempfile.gettempdir(), "sfforge_preview.wav")
        lay = QVBoxLayout(self)
        self.title = _title("Sample")
        lay.addWidget(self.title)
        form = QFormLayout()
        self.name = QLineEdit()
        self.name.editingFinished.connect(self._apply)
        self.rate = QSpinBox()
        self.rate.setRange(100, 384000)
        self.root = QSpinBox()
        self.root.setRange(0, 127)
        self.root.valueChanged.connect(lambda v: self.root.setSuffix(f"  ({key_name(v)})"))
        self.corr = QSpinBox()
        self.corr.setRange(-99, 99)
        self.corr.setSuffix(" cents")
        self.ls = QSpinBox()
        self.le = QSpinBox()
        for w in (self.ls, self.le):
            w.setRange(0, 2_000_000_000)
        for w in (self.rate, self.root, self.corr, self.ls, self.le):
            w.editingFinished.connect(self._apply)
        self.kind = QLabel()
        form.addRow("Name", self.name)
        form.addRow("Sample rate", self.rate)
        form.addRow("Root key", self.root)
        form.addRow("Pitch correction", self.corr)
        form.addRow("Loop start", self.ls)
        form.addRow("Loop end", self.le)
        form.addRow("Type", self.kind)
        lay.addLayout(form)
        row = QHBoxLayout()
        self.play_btn = QPushButton("▶ Play")
        self.play_btn.clicked.connect(self._play)
        stop = QPushButton("■ Stop")
        stop.clicked.connect(self._stop)
        row.addWidget(self.play_btn)
        row.addWidget(stop)
        row.addStretch(1)
        lay.addLayout(row)
        self.wave = WaveformView()
        lay.addWidget(self.wave, 1)
        self._loading = False

    def load(self, doc: BankDoc, s: Sample):
        self.doc, self.sample = doc, s
        self._loading = True
        self.title.setText(f"Sample  {s.name}")
        self.name.setText(s.name)
        self.rate.setValue(int(s.rate))
        self.root.setValue(max(0, min(127, s.root_key)))
        self.corr.setValue(s.correction)
        self.ls.setMaximum(max(0, s.frames))
        self.le.setMaximum(max(0, s.frames))
        self.ls.setValue(s.loop_start)
        self.le.setValue(s.loop_end)
        t = {SampleType.LEFT: "Stereo left", SampleType.RIGHT: "Stereo right"}.get(s.stype, "Mono")
        if s.link is not None:
            t += f"  (linked to '{s.link.name}')"
        self.kind.setText(f"{t}   ·   {s.frames} frames, {s.frames / max(1, s.rate):.2f} s, "
                          f"{s.data.bits}-bit   ·   from {s.origin}")
        try:
            data = s.data.as_float()
            msg = ""
        except Exception as e:  # noqa: BLE001 - show it in the view
            data, msg = None, f"Cannot load: {e}"
        self.wave.set_data(data, (s.loop_start, s.loop_end) if s.has_loop() else None, msg)
        self._loading = False

    def _apply(self):
        s = self.sample
        if self._loading or s is None:
            return
        new = (self.name.text(), self.rate.value(), self.root.value(), self.corr.value(),
               self.ls.value(), self.le.value())
        old = (s.name, s.rate, s.root_key, s.correction, s.loop_start, s.loop_end)
        if new == old:
            return
        if new[4] > new[5]:
            QMessageBox.warning(self, "Loop", "Loop start must not be after loop end.")
            self.load(self.doc, s)
            return
        self.begin_edit()
        s.name, s.rate, s.root_key, s.correction, s.loop_start, s.loop_end = new
        self.title.setText(f"Sample  {s.name}")
        self.wave.loop = (s.loop_start, s.loop_end) if s.has_loop() else None
        self.wave.update()
        self.edited.emit()

    def _play(self):
        s = self.sample
        if s is None:
            return
        try:
            from PySide6.QtMultimedia import QSoundEffect
        except ImportError:
            QMessageBox.information(self, "Play", "Qt Multimedia is not available.")
            return
        from ..core.audio import write_wav
        chans = [s.data.as16()]
        if s.link is not None and s.link.frames == s.frames:
            chans = [s.data.as16(), s.link.data.as16()] if s.stype == SampleType.LEFT else \
                [s.link.data.as16(), s.data.as16()]
        self._stop()
        self._tmp = os.path.join(tempfile.gettempdir(), f"sfforge_preview_{id(s)}.wav")
        write_wav(self._tmp, chans, int(s.rate), 16)
        self._effect = QSoundEffect(self)
        self._effect.setSource(QUrl.fromLocalFile(self._tmp))
        self._effect.setVolume(0.8)
        self._effect.play()

    def _stop(self):
        if self._effect is not None:
            self._effect.stop()
