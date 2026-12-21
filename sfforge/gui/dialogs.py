"""Combine (bulk merge) and export dialogs."""
from __future__ import annotations

import os

from PySide6.QtWidgets import (QButtonGroup, QCheckBox, QComboBox, QDialog, QDialogButtonBox, QFileDialog,
                               QFormLayout, QGroupBox, QHBoxLayout, QLabel, QLineEdit, QPushButton,
                               QRadioButton, QSpinBox, QTreeWidget, QTreeWidgetItem, QVBoxLayout, QWidget)

from ..core.export import ExportOptions
from .settings import settings
from ..core.merge import MergeOptions
from ..core.sfz_writer import SfzExportOptions
from ..core.units import key_name

NUMBERING_LABELS = [
    ("per-file-bank", "One bank number per source file (recommended)"),
    ("keep", "Keep original bank/program, move only collisions"),
    ("sequential", "Renumber everything 0..127, then next bank"),
]
LAYOUT_LABELS = [
    ("folder", "Folder: one .sfz per preset + samples/ (most compatible)"),
    ("single-programs", "ONE .sfz file, presets selected by MIDI program change"),
    ("single-keyswitch", "ONE .sfz file, presets selected by keyswitches"),
]


class OutputBox(QGroupBox):
    """Format / layout / bits / path picker shared by the merge and export dialogs."""

    def __init__(self, default_name: str, parent=None):
        super().__init__("Output", parent)
        self.settings = settings()
        lay = QFormLayout(self)
        fmt_row = QHBoxLayout()
        self.sf2 = QRadioButton("SF2 bank (.sf2)")
        self.sfz = QRadioButton("SFZ")
        grp = QButtonGroup(self)
        grp.addButton(self.sf2)
        grp.addButton(self.sfz)
        fmt_row.addWidget(self.sf2)
        fmt_row.addWidget(self.sfz)
        fmt_row.addStretch(1)
        lay.addRow("Format", fmt_row)
        self.layout_box = QComboBox()
        for key, label in LAYOUT_LABELS:
            self.layout_box.addItem(label, key)
        lay.addRow("SFZ layout", self.layout_box)
        self.ks = QSpinBox()
        self.ks.setRange(0, 127)
        self.ks.valueChanged.connect(lambda v: self.ks.setSuffix(f"  ({key_name(v)})"))
        self.ks.setValue(0)
        lay.addRow("First keyswitch", self.ks)
        self.bits = QComboBox()
        self.bits.addItem("Keep (16-bit, or 24-bit when sources are 24-bit)", None)
        self.bits.addItem("16-bit (smallest, every player)", 16)
        self.bits.addItem("24-bit", 24)
        lay.addRow("Sample resolution", self.bits)
        self.split = QCheckBox("Split into several .sf2 files if the bank exceeds SF2 limits (65,535 zones / 4 GB)")
        self.split.setChecked(True)
        lay.addRow("", self.split)
        prow = QHBoxLayout()
        self.path = QLineEdit()
        browse = QPushButton("Browse…")
        browse.clicked.connect(self._browse)
        prow.addWidget(self.path, 1)
        prow.addWidget(browse)
        lay.addRow("Save to", prow)
        self.hint = QLabel()
        self.hint.setWordWrap(True)
        self.hint.setStyleSheet("color: #9aa4b5")
        lay.addRow("", self.hint)
        last_dir = self.settings.value("last_export_dir", os.path.expanduser("~"))
        self.default_name = default_name
        self.base_dir = last_dir
        self.sf2.toggled.connect(self._sync)
        self.layout_box.currentIndexChanged.connect(self._sync)
        self.sf2.setChecked(True)
        self._sync()

    def _sync(self):
        """Derive the output path from base_dir + default_name for the chosen format."""
        is_sf2 = self.sf2.isChecked()
        lay = self.layout_box.currentData()
        self.layout_box.setEnabled(not is_sf2)
        self.ks.setEnabled(not is_sf2 and lay == "single-keyswitch")
        self.split.setEnabled(is_sf2)
        base, stem = self.base_dir, self.default_name
        if is_sf2:
            self.path.setText(os.path.join(base, stem + ".sf2"))
            self.hint.setText("One .sf2 file with every selected preset. Works in FluidSynth, LinuxSampler, "
                              "sfizz (SF2 import), Polyphone, DAW soundfont players…")
        elif lay == "folder":
            self.path.setText(os.path.join(base, stem))
            self.hint.setText("A folder: one .sfz per preset (named bank-program name) plus a shared samples/ "
                              "folder. Load any .sfz in sfizz, LinuxSampler, Sforzando, Sitala…")
        else:
            self.path.setText(os.path.join(base, stem, stem + ".sfz"))
            self.hint.setText("One big .sfz holding every preset as a <master> block, next to a samples/ folder. "
                              + ("Switch instruments with MIDI program change (loprog/hiprog)."
                                 if lay == "single-programs" else "Switch instruments with keyswitch notes (sw_last)."))

    def set_name(self, stem: str):
        self.default_name = stem
        self._sync()

    def _browse(self):
        if self.sf2.isChecked():
            p, _ = QFileDialog.getSaveFileName(self, "Save SF2", self.path.text(), "SoundFont 2 (*.sf2)")
            if p:
                self.base_dir, self.default_name = os.path.dirname(p), os.path.splitext(os.path.basename(p))[0]
        elif self.layout_box.currentData() == "folder":
            p = QFileDialog.getExistingDirectory(self, "Choose where the output folder is created", self.base_dir)
            if p:
                self.base_dir = p
        else:
            p, _ = QFileDialog.getSaveFileName(self, "Save SFZ", self.path.text(), "SFZ (*.sfz)")
            if p:
                self.base_dir = os.path.dirname(os.path.dirname(p))
                self.default_name = os.path.splitext(os.path.basename(p))[0]
                self._sync()
                self.path.setText(p)
                return
        if p:
            self._sync()

    def options(self) -> tuple[str, ExportOptions]:
        path = self.path.text().strip()
        self.settings.setValue("last_export_dir", os.path.dirname(path.rstrip("/\\")) or self.base_dir)
        bits = self.bits.currentData()
        if self.sf2.isChecked():
            return path, ExportOptions("sf2", bits, self.split.isChecked())
        lay = self.layout_box.currentData()
        sfz = SfzExportOptions(layout=lay, bits=bits, keyswitch_start=self.ks.value())
        if lay != "folder":
            sfz.file_name = os.path.basename(path)
            path = os.path.dirname(path)
        return path, ExportOptions("sfz", bits, True, sfz)


class MergeDialog(QDialog):
    """Pick sources (checked banks/presets) + numbering + output, then combine."""

    def __init__(self, sources: list[tuple[str, int, int]], parent=None):
        super().__init__(parent)
        self.setWindowTitle("Combine banks into one")
        self.resize(760, 720)
        lay = QVBoxLayout(self)
        tip = QLabel("Presets ticked in the workspace tree are combined into ONE bank. Identical samples and "
                     "instruments are stored once; bank/program numbers are reassigned so nothing collides.")
        tip.setWordWrap(True)
        lay.addWidget(tip)
        tree = QTreeWidget()
        tree.setHeaderLabels(["Source", "Presets selected"])
        tree.setRootIsDecorated(False)
        total = 0
        for name, chosen, count in sources:
            it = QTreeWidgetItem([name, f"{chosen} / {count}"])
            tree.addTopLevelItem(it)
            total += chosen
        tree.header().resizeSection(0, 480)
        tree.setMaximumHeight(180)
        lay.addWidget(tree)
        self.total = total
        opt = QGroupBox("Combine options")
        form = QFormLayout(opt)
        self.name = QLineEdit("Combined bank")
        form.addRow("Bank name", self.name)
        self.numbering = QComboBox()
        for key, label in NUMBERING_LABELS:
            self.numbering.addItem(label, key)
        form.addRow("Preset numbering", self.numbering)
        self.start = QSpinBox()
        self.start.setRange(0, 16383)
        form.addRow("First bank number", self.start)
        self.drums = QCheckBox("Keep drum kits in bank 128 (percussion)")
        self.drums.setChecked(True)
        self.dedupe = QCheckBox("Store identical samples / instruments once")
        self.dedupe.setChecked(True)
        self.prefix = QCheckBox("Prefix preset names with the source file name")
        self.optimize = QCheckBox("Optimize generators (lossless; keeps big SF2 banks in fewer files)")
        self.optimize.setChecked(True)
        form.addRow("", self.drums)
        form.addRow("", self.dedupe)
        form.addRow("", self.optimize)
        form.addRow("", self.prefix)
        lay.addWidget(opt)
        self.out = OutputBox("Combined bank")
        self.name.textChanged.connect(self._rename)
        lay.addWidget(self.out)
        lay.addStretch(1)
        bb = QDialogButtonBox()
        self.open_btn = bb.addButton("Combine && open in editor", QDialogButtonBox.ButtonRole.ActionRole)
        self.export_btn = bb.addButton("Combine && export", QDialogButtonBox.ButtonRole.AcceptRole)
        bb.addButton(QDialogButtonBox.StandardButton.Cancel)
        self.action = ""
        self.open_btn.clicked.connect(lambda: self._done("open"))
        self.export_btn.clicked.connect(lambda: self._done("export"))
        bb.rejected.connect(self.reject)
        lay.addWidget(bb)
        if total == 0:
            self.open_btn.setEnabled(False)
            self.export_btn.setEnabled(False)
            tip.setText("Nothing selected: tick banks or presets in the workspace tree first.")

    def _rename(self, text: str):
        stem = "".join(ch if ch.isalnum() or ch in " -_." else "_" for ch in text).strip() or "Combined bank"
        self.out.set_name(stem)

    def _done(self, action: str):
        self.action = action
        self.accept()

    def merge_options(self) -> MergeOptions:
        return MergeOptions(numbering=self.numbering.currentData(), start_bank=self.start.value(),
                            keep_drums=self.drums.isChecked(), dedupe_samples=self.dedupe.isChecked(),
                            dedupe_instruments=self.dedupe.isChecked(), prefix_names=self.prefix.isChecked(),
                            bank_name=self.name.text().strip() or "Combined bank",
                            optimize=self.optimize.isChecked())


class ExportDialog(QDialog):
    def __init__(self, bank_name: str, parent=None, only_checked: int | None = None):
        super().__init__(parent)
        self.setWindowTitle("Export bank")
        self.resize(720, 360)
        lay = QVBoxLayout(self)
        self.only = QCheckBox(f"Only the {only_checked} ticked presets" if only_checked is not None else "")
        if only_checked is not None:
            lay.addWidget(self.only)
        stem = "".join(ch if ch.isalnum() or ch in " -_." else "_" for ch in bank_name).strip() or "bank"
        self.out = OutputBox(stem)
        lay.addWidget(self.out)
        bb = QDialogButtonBox(QDialogButtonBox.StandardButton.Save | QDialogButtonBox.StandardButton.Cancel)
        bb.accepted.connect(self.accept)
        bb.rejected.connect(self.reject)
        lay.addWidget(bb)


def ask_open_files(parent: QWidget) -> list[str]:
    s = settings()
    files, _ = QFileDialog.getOpenFileNames(parent, "Open soundfonts", s.value("last_open_dir", ""),
                                            "Soundfonts (*.sf2 *.sf3 *.sfz *.SF2 *.SFZ);;All files (*)")
    if files:
        s.setValue("last_open_dir", os.path.dirname(files[0]))
    return files


def ask_open_folder(parent: QWidget) -> str:
    s = settings()
    d = QFileDialog.getExistingDirectory(parent, "Import every .sf2 / .sfz in a folder (and sub-folders)",
                                         s.value("last_open_dir", ""))
    if d:
        s.setValue("last_open_dir", d)
    return d

