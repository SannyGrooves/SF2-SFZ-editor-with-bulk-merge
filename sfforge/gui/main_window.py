"""Main window: workspace tree of open banks on the left, editor pages on the right."""
from __future__ import annotations

import os

from PySide6.QtCore import Qt
from PySide6.QtGui import QAction, QKeySequence
from PySide6.QtWidgets import (QFileDialog, QLabel, QLineEdit, QMainWindow, QMessageBox,
                               QSplitter, QStackedWidget, QStyle, QToolBar, QTreeWidget, QTreeWidgetItem,
                               QVBoxLayout, QWidget)

from .. import __version__
from ..core.export import ExportOptions, export_bank
from ..core.importer import load_bank, scan_paths
from ..core.merge import MergeSource, merge_banks
from ..core.model import ArraySampleData, Preset, Sf2SampleData
from ..core.sfz_reader import SfzImportOptions
from .dialogs import ExportDialog, MergeDialog, ask_open_files, ask_open_folder
from .editors import BankDoc, BankPage, InstrumentPage, PresetPage, SamplePage
from .workers import run_task
from .settings import settings

ROLE = Qt.ItemDataRole.UserRole
K_BANK, K_FOLDER, K_PRESET, K_INST, K_SAMPLE, K_DUMMY = "bank", "folder", "preset", "inst", "sample", "dummy"


class MainWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle(f"SF Forge {__version__} — SF2 / SFZ editor & bank combiner")
        self.resize(1400, 860)
        self.settings = settings()
        self.docs: list[BankDoc] = []
        self._syncing = False
        self.sfz_opts = SfzImportOptions()

        # ---- tree
        left = QWidget()
        ll = QVBoxLayout(left)
        ll.setContentsMargins(4, 4, 4, 4)
        self.filter = QLineEdit()
        self.filter.setPlaceholderText("Filter presets…")
        self.filter.textChanged.connect(self._apply_filter)
        ll.addWidget(self.filter)
        self.tree = QTreeWidget()
        self.tree.setHeaderLabels(["Workspace", ""])
        self.tree.setColumnWidth(0, 270)
        self.tree.setUniformRowHeights(True)
        self.tree.itemChanged.connect(self._item_changed)
        self.tree.currentItemChanged.connect(self._current_changed)
        self.tree.itemExpanded.connect(self._expanded)
        ll.addWidget(self.tree, 1)
        self.sel_label = QLabel()
        ll.addWidget(self.sel_label)

        # ---- pages
        self.stack = QStackedWidget()
        self.empty = QLabel(
            "<h2>SF Forge</h2><p>Open or drop <b>.sf2 / .sf3 / .sfz</b> files or whole folders here.</p>"
            "<p>Tick the banks and presets you want, then press <b>Combine</b> to build one big SF2 or SFZ bank."
            "</p><p>Select any preset, instrument or sample to edit it.</p>")
        self.empty.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.empty.setWordWrap(True)
        self.bank_page = BankPage()
        self.preset_page = PresetPage()
        self.inst_page = InstrumentPage()
        self.sample_page = SamplePage()
        for w in (self.empty, self.bank_page, self.preset_page, self.inst_page, self.sample_page):
            self.stack.addWidget(w)
        for pg in (self.bank_page, self.preset_page, self.inst_page, self.sample_page):
            pg.edited.connect(self._page_edited)
            pg.structure_changed.connect(self._page_structure)
        self.bank_page.remove_unused.connect(self._remove_unused)

        split = QSplitter()
        split.addWidget(left)
        split.addWidget(self.stack)
        split.setStretchFactor(1, 1)
        split.setSizes([380, 1020])
        self.setCentralWidget(split)
        self._build_actions()
        self.setAcceptDrops(True)
        self.statusBar().showMessage("Ready")
        self._update_selection_label()

    # ------------------------------------------------------------------ actions
    def _act(self, text, slot, shortcut=None, icon=None, tip=None) -> QAction:
        a = QAction(text, self)
        if shortcut:
            a.setShortcut(QKeySequence(shortcut))
        if icon is not None:
            a.setIcon(self.style().standardIcon(icon))
        if tip:
            a.setToolTip(tip)
            a.setStatusTip(tip)
        a.triggered.connect(slot)
        return a

    def _build_actions(self):
        S = QStyle.StandardPixmap
        self.a_open = self._act("Open files…", self.open_files, "Ctrl+O", S.SP_DialogOpenButton,
                                "Open one or many .sf2 / .sf3 / .sfz files")
        self.a_folder = self._act("Import folder…", self.open_folder, "Ctrl+Shift+O", S.SP_DirOpenIcon,
                                  "Import every soundfont in a folder and its sub-folders")
        self.a_save = self._act("Save", self.save, "Ctrl+S", S.SP_DialogSaveButton, "Save the current bank")
        self.a_save_as = self._act("Save as SF2…", self.save_as, "Ctrl+Shift+S")
        self.a_export = self._act("Export (SF2 / SFZ)…", self.export, "Ctrl+E", S.SP_DriveFDIcon,
                                  "Export the current bank as SF2 or SFZ")
        self.a_close = self._act("Close bank", self.close_bank, "Ctrl+W")
        self.a_quit = self._act("Quit", self.close, "Ctrl+Q")
        self.a_undo = self._act("Undo", self.undo, QKeySequence.StandardKey.Undo, S.SP_ArrowBack)
        self.a_redo = self._act("Redo", self.redo, QKeySequence.StandardKey.Redo, S.SP_ArrowForward)
        self.a_delete = self._act("Delete element", self.delete_element, "Del", S.SP_TrashIcon)
        self.a_check_all = self._act("Tick everything", lambda: self._set_all_checks(True), "Ctrl+A")
        self.a_check_none = self._act("Untick everything", lambda: self._set_all_checks(False), "Ctrl+Shift+A")
        self.a_merge = self._act("Combine ticked → one bank…", self.combine, "Ctrl+M", S.SP_MediaSeekForward,
                                 "Combine every ticked bank/preset into one SF2 or SFZ bank")
        self.a_unused = self._act("Remove unused elements", self._remove_unused)
        self.a_optimize = self._act("Optimize generators (lossless)", self._optimize)
        self.a_sfz_opts = self._act("SFZ import options…", self._sfz_options)
        self.a_about = self._act("About", self.about)

        m = self.menuBar().addMenu("&File")
        for a in (self.a_open, self.a_folder, None, self.a_save, self.a_save_as, self.a_export, None,
                  self.a_close, None, self.a_quit):
            m.addSeparator() if a is None else m.addAction(a)
        m = self.menuBar().addMenu("&Edit")
        for a in (self.a_undo, self.a_redo, None, self.a_delete, None, self.a_check_all, self.a_check_none):
            m.addSeparator() if a is None else m.addAction(a)
        m = self.menuBar().addMenu("&Tools")
        for a in (self.a_merge, None, self.a_unused, self.a_optimize, self.a_sfz_opts):
            m.addSeparator() if a is None else m.addAction(a)
        self.menuBar().addMenu("&Help").addAction(self.a_about)

        tb = QToolBar("Main")
        tb.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        tb.setMovable(False)
        for a in (self.a_open, self.a_folder, self.a_save, self.a_export, None, self.a_undo, self.a_redo,
                  None, self.a_merge):
            tb.addSeparator() if a is None else tb.addAction(a)
        self.addToolBar(tb)

    # ------------------------------------------------------------------ opening
    def dragEnterEvent(self, e):  # noqa: N802 - Qt API
        if e.mimeData().hasUrls():
            e.acceptProposedAction()

    def dropEvent(self, e):  # noqa: N802 - Qt API
        paths = [u.toLocalFile() for u in e.mimeData().urls() if u.isLocalFile()]
        if paths:
            self.open_paths(paths)

    def open_files(self):
        files = ask_open_files(self)
        if files:
            self.open_paths(files)

    def open_folder(self):
        d = ask_open_folder(self)
        if d:
            self.open_paths([d])

    def open_paths(self, paths: list[str]):
        files = scan_paths(paths, recursive=True)
        already = {os.path.normcase(os.path.abspath(d.bank.path)) for d in self.docs if d.bank.path}
        files = [f for f in files if os.path.normcase(os.path.abspath(f)) not in already]
        if not files:
            self.statusBar().showMessage("No new .sf2 / .sf3 / .sfz files found", 5000)
            return
        opts = self.sfz_opts

        def job(progress):
            out = []
            n = len(files)
            for i, f in enumerate(files):
                def sub(fr, msg, i=i):
                    progress((i + fr) / n, f"[{i + 1}/{n}] {os.path.basename(f)}: {msg}")
                try:
                    out.append((f, load_bank(f, opts, sub), None))
                except Exception as e:  # noqa: BLE001 - collected and reported
                    out.append((f, None, str(e)))
            return out

        def done(results):
            errors = []
            first = None
            self.tree.setUpdatesEnabled(False)
            for f, bank, err in results:
                if bank is None:
                    errors.append(f"{os.path.basename(f)}: {err}")
                    continue
                doc = BankDoc(bank)
                self.docs.append(doc)
                item = self._add_doc_item(doc)
                first = first or item
            self.tree.setUpdatesEnabled(True)
            if first is not None:
                self.tree.setCurrentItem(first)
            ok = len(results) - len(errors)
            self.statusBar().showMessage(f"Opened {ok} file(s)" + (f", {len(errors)} failed" if errors else ""), 8000)
            self._update_selection_label()
            if errors:
                QMessageBox.warning(self, "Some files could not be opened", "\n".join(errors[:30]))

        run_task(self, f"Loading {len(files)} file(s)", job, done)

    # ------------------------------------------------------------------ tree
    def _add_doc_item(self, doc: BankDoc, index: int | None = None, checked: set[int] | None = None,
                      expanded: set[str] | None = None) -> QTreeWidgetItem:
        self._syncing = True
        b = doc.bank
        top = QTreeWidgetItem()
        top.setData(0, ROLE, (K_BANK, doc, b))
        top.setFlags(top.flags() | Qt.ItemFlag.ItemIsUserCheckable)
        f = top.font(0)
        f.setBold(True)
        top.setFont(0, f)
        if index is None:
            self.tree.addTopLevelItem(top)
        else:
            self.tree.insertTopLevelItem(index, top)
        pf = QTreeWidgetItem(top, ["Presets", str(len(b.presets))])
        pf.setData(0, ROLE, (K_FOLDER, doc, "presets"))
        for i, p in enumerate(sorted(b.presets, key=lambda p: (p.bank, p.program))):
            it = QTreeWidgetItem(pf, [f"{p.bank:03d}:{p.program:03d}  {p.name}", ""])
            it.setData(0, ROLE, (K_PRESET, doc, p))
            it.setFlags(it.flags() | Qt.ItemFlag.ItemIsUserCheckable)
            on = checked is None or b.presets.index(p) in checked
            it.setCheckState(0, Qt.CheckState.Checked if on else Qt.CheckState.Unchecked)
        for key, label, n in (("instruments", "Instruments", len(b.instruments)),
                              ("samples", "Samples", len(b.samples))):
            fi = QTreeWidgetItem(top, [label, str(n)])
            fi.setData(0, ROLE, (K_FOLDER, doc, key))
            d = QTreeWidgetItem(fi, ["…"])
            d.setData(0, ROLE, (K_DUMMY, doc, None))
            if expanded and key in expanded:
                fi.setExpanded(True)
        if expanded and "presets" in expanded:
            pf.setExpanded(True)
        self._refresh_doc_label(top)
        self._syncing = False
        if self.filter.text().strip():
            self._apply_filter(self.filter.text())
        return top

    def _populate(self, folder: QTreeWidgetItem):
        kind, doc, key = folder.data(0, ROLE)
        if folder.childCount() == 1 and folder.child(0).data(0, ROLE)[0] == K_DUMMY:
            folder.takeChild(0)
            if key == "instruments":
                for inst in doc.bank.instruments:
                    it = QTreeWidgetItem(folder, [inst.name, f"{len(inst.zones)} zones"])
                    it.setData(0, ROLE, (K_INST, doc, inst))
            else:
                for s in doc.bank.samples:
                    tag = {2: "R", 4: "L"}.get(int(s.stype), "")
                    it = QTreeWidgetItem(folder, [s.name, f"{s.rate} Hz {tag}".strip()])
                    it.setData(0, ROLE, (K_SAMPLE, doc, s))

    def _expanded(self, item: QTreeWidgetItem):
        d = item.data(0, ROLE)
        if d and d[0] == K_FOLDER and d[2] in ("instruments", "samples"):
            self._populate(item)

    def _doc_item(self, doc: BankDoc) -> QTreeWidgetItem | None:
        for i in range(self.tree.topLevelItemCount()):
            it = self.tree.topLevelItem(i)
            if it.data(0, ROLE)[1] is doc:
                return it
        return None

    def _preset_items(self, top: QTreeWidgetItem) -> list[QTreeWidgetItem]:
        pf = top.child(0)
        return [pf.child(i) for i in range(pf.childCount())]

    def _refresh_doc_label(self, top: QTreeWidgetItem):
        doc = top.data(0, ROLE)[1]
        items = self._preset_items(top)
        n_on = sum(1 for it in items if it.checkState(0) == Qt.CheckState.Checked)
        was = self._syncing
        self._syncing = True
        top.setText(0, ("● " if doc.dirty else "") + doc.bank.name)
        ext = os.path.splitext(doc.bank.path)[1].lower().lstrip(".") if doc.bank.path else "new"
        top.setText(1, f"{ext}  {n_on}/{len(items)}")
        top.setToolTip(0, doc.bank.path or "(combined bank, not saved yet)")
        if n_on == 0:
            top.setCheckState(0, Qt.CheckState.Unchecked)
        elif n_on == len(items):
            top.setCheckState(0, Qt.CheckState.Checked)
        else:
            top.setCheckState(0, Qt.CheckState.PartiallyChecked)
        self._syncing = was

    def _item_changed(self, item: QTreeWidgetItem, col: int):
        if self._syncing or col != 0:
            return
        d = item.data(0, ROLE)
        if not d:
            return
        if d[0] == K_BANK:
            state = item.checkState(0)
            if state == Qt.CheckState.PartiallyChecked:
                state = Qt.CheckState.Checked
            self._syncing = True
            for it in self._preset_items(item):
                if not it.isHidden():
                    it.setCheckState(0, state)
            self._syncing = False
            self._refresh_doc_label(item)
        elif d[0] == K_PRESET:
            self._refresh_doc_label(item.parent().parent())
        self._update_selection_label()

    def _set_all_checks(self, on: bool):
        self._syncing = True
        for i in range(self.tree.topLevelItemCount()):
            top = self.tree.topLevelItem(i)
            for it in self._preset_items(top):
                if not it.isHidden():
                    it.setCheckState(0, Qt.CheckState.Checked if on else Qt.CheckState.Unchecked)
            self._refresh_doc_label(top)
        self._syncing = False
        self._update_selection_label()

    def _apply_filter(self, text: str):
        t = text.lower().strip()
        for i in range(self.tree.topLevelItemCount()):
            top = self.tree.topLevelItem(i)
            for it in self._preset_items(top):
                it.setHidden(bool(t) and t not in it.text(0).lower())
            if t:
                top.setExpanded(True)
                top.child(0).setExpanded(True)

    def checked_sources(self) -> list[tuple[BankDoc, list[Preset]]]:
        out = []
        for i in range(self.tree.topLevelItemCount()):
            top = self.tree.topLevelItem(i)
            doc = top.data(0, ROLE)[1]
            chosen = [it.data(0, ROLE)[2] for it in self._preset_items(top)
                      if it.checkState(0) == Qt.CheckState.Checked]
            out.append((doc, chosen))
        return out

    def _update_selection_label(self):
        src = self.checked_sources()
        n = sum(len(c) for _, c in src)
        nb = sum(1 for _, c in src if c)
        self.sel_label.setText(f"{n} preset(s) ticked in {nb} of {len(src)} bank(s)")
        self.a_merge.setEnabled(n > 0)

    def rebuild_doc(self, doc: BankDoc, select: tuple | None = None):
        """Rebuild a bank's subtree (after undo/redo or structural edits), keeping ticks."""
        top = self._doc_item(doc)
        if top is None:
            return
        idx = self.tree.indexOfTopLevelItem(top)
        checked = {i for i, p in enumerate(doc.bank.presets)}
        old_items = self._preset_items(top)
        old_checked_names = {}
        for it in old_items:
            p = it.data(0, ROLE)[2]
            old_checked_names[(p.name, p.bank, p.program)] = it.checkState(0) == Qt.CheckState.Checked
        checked = {i for i, p in enumerate(doc.bank.presets)
                   if old_checked_names.get((p.name, p.bank, p.program), True)}
        expanded = {top.child(i).data(0, ROLE)[2] for i in range(top.childCount()) if top.child(i).isExpanded()}
        was_open = top.isExpanded()
        self.tree.takeTopLevelItem(idx)
        new = self._add_doc_item(doc, idx, checked, expanded)
        new.setExpanded(was_open)
        target = new
        if select:
            kind, obj = select
            target = self._find_item(new, kind, obj) or new
        self.tree.setCurrentItem(target)
        self._update_selection_label()

    def _find_item(self, top: QTreeWidgetItem, kind: str, obj) -> QTreeWidgetItem | None:
        folder = {K_PRESET: 0, K_INST: 1, K_SAMPLE: 2}.get(kind)
        if folder is None:
            return None
        f = top.child(folder)
        if kind != K_PRESET:
            self._populate(f)
        f.setExpanded(True)
        for i in range(f.childCount()):
            if f.child(i).data(0, ROLE)[2] is obj:
                return f.child(i)
        return None

    # ------------------------------------------------------------------ editing
    def current(self) -> tuple[str, BankDoc | None, object]:
        it = self.tree.currentItem()
        if it is None:
            return "", (self.docs[0] if len(self.docs) == 1 else None), None
        d = it.data(0, ROLE)
        return d if d else ("", None, None)

    def _current_changed(self, item, _prev):
        if item is None:
            self.stack.setCurrentWidget(self.empty)
            return
        kind, doc, obj = item.data(0, ROLE)
        if kind == K_BANK or kind == K_FOLDER:
            self.bank_page.load(doc)
            self.stack.setCurrentWidget(self.bank_page)
        elif kind == K_PRESET:
            self.preset_page.load(doc, obj)
            self.stack.setCurrentWidget(self.preset_page)
        elif kind == K_INST:
            self.inst_page.load(doc, obj)
            self.stack.setCurrentWidget(self.inst_page)
        elif kind == K_SAMPLE:
            self.sample_page.load(doc, obj)
            self.stack.setCurrentWidget(self.sample_page)
        self._update_actions()

    def _update_actions(self):
        _, doc, _ = self.current()
        self.a_undo.setEnabled(bool(doc and doc.undo))
        self.a_redo.setEnabled(bool(doc and doc.redo))

    def _page_edited(self):
        it = self.tree.currentItem()
        if it is None:
            return
        kind, doc, obj = it.data(0, ROLE)
        self._syncing = True
        if kind == K_PRESET:
            it.setText(0, f"{obj.bank:03d}:{obj.program:03d}  {obj.name}")
        elif kind in (K_INST, K_SAMPLE):
            it.setText(0, obj.name)
        self._syncing = False
        top = self._doc_item(doc)
        if top:
            self._refresh_doc_label(top)
        self._update_actions()

    def _page_structure(self):
        kind, doc, obj = self.current()
        if doc:
            self.rebuild_doc(doc, (kind, obj))
            self._update_actions()

    def _index_path(self, doc: BankDoc, kind: str, obj) -> int | None:
        lst = {K_PRESET: doc.bank.presets, K_INST: doc.bank.instruments, K_SAMPLE: doc.bank.samples}.get(kind)
        if lst is None or obj is None:
            return None
        try:
            return lst.index(obj)
        except ValueError:
            return None

    def _undo_redo(self, redo: bool):
        kind, doc, obj = self.current()
        if doc is None:
            return
        i = self._index_path(doc, kind, obj)
        if not (doc.do_redo() if redo else doc.do_undo()):
            return
        lst = {K_PRESET: doc.bank.presets, K_INST: doc.bank.instruments, K_SAMPLE: doc.bank.samples}.get(kind)
        sel = (kind, lst[i]) if lst is not None and i is not None and i < len(lst) else None
        self.rebuild_doc(doc, sel)
        self._update_actions()

    def undo(self):
        self._undo_redo(False)

    def redo(self):
        self._undo_redo(True)

    def delete_element(self):
        kind, doc, obj = self.current()
        if doc is None or kind not in (K_PRESET, K_INST, K_SAMPLE):
            return
        what = {K_PRESET: "preset", K_INST: "instrument", K_SAMPLE: "sample"}[kind]
        extra = ""
        if kind == K_INST:
            n = sum(1 for p in doc.bank.presets for z in p.zones if z.instrument is obj)
            extra = f"\nIt is used in {n} preset zone(s), which will be removed too." if n else ""
        elif kind == K_SAMPLE:
            n = sum(1 for i in doc.bank.instruments for z in i.zones if z.sample is obj)
            extra = f"\nIt is used in {n} instrument zone(s), which will be removed too." if n else ""
        if QMessageBox.question(self, "Delete", f"Delete {what} '{obj.name}'?{extra}\n(Undo is available.)") \
                != QMessageBox.StandardButton.Yes:
            return
        doc.snapshot()
        {K_PRESET: doc.bank.delete_preset, K_INST: doc.bank.delete_instrument,
         K_SAMPLE: doc.bank.delete_sample}[kind](obj)
        self.rebuild_doc(doc, None)

    def _remove_unused(self):
        _, doc, _ = self.current()
        if doc is None:
            return
        doc.snapshot()
        ni, ns = doc.bank.remove_unused()
        if ni == 0 and ns == 0:
            doc.undo.pop()
            doc.dirty = bool(doc.undo)
        self.rebuild_doc(doc, None)
        self.statusBar().showMessage(f"Removed {ni} unused instrument(s) and {ns} unused sample(s)", 8000)

    def _optimize(self):
        _, doc, _ = self.current()
        if doc is None:
            return
        from ..core.optimize import optimize_bank
        doc.snapshot()
        saved = optimize_bank(doc.bank)
        if not saved:
            doc.undo.pop()
            doc.dirty = bool(doc.undo)
        kind, _, obj = self.current()
        self.rebuild_doc(doc, (kind, obj))
        self.statusBar().showMessage(f"Removed {saved} redundant generator record(s); the sound is unchanged", 8000)

    def _sfz_options(self):
        from PySide6.QtWidgets import QCheckBox, QDialog, QDialogButtonBox
        dlg = QDialog(self)
        dlg.setWindowTitle("SFZ import options")
        lay = QVBoxLayout(dlg)
        a = QCheckBox("Split keyswitch articulations into separate presets")
        a.setChecked(self.sfz_opts.split_keyswitches)
        b = QCheckBox("Import release-trigger regions (they will sound at note-on in SF2)")
        b.setChecked(self.sfz_opts.include_release_triggers)
        c = QCheckBox("Keep only the first round-robin layer (recommended: SF2 plays all layers at once)")
        c.setChecked(self.sfz_opts.first_round_robin_only)
        for w in (a, b, c):
            lay.addWidget(w)
        bb = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        bb.accepted.connect(dlg.accept)
        bb.rejected.connect(dlg.reject)
        lay.addWidget(bb)
        if dlg.exec():
            self.sfz_opts = SfzImportOptions(a.isChecked(), b.isChecked(), c.isChecked())

    # ------------------------------------------------------------------ saving
    def _release_path(self, path: str, keep: BankDoc | None):
        """Before overwriting ``path``: pull samples other open banks read from it into memory."""
        target = os.path.normcase(os.path.abspath(path))
        for d in self.docs:
            if d is keep:
                continue
            for bank in [d.bank] + d.undo + d.redo:
                for s in bank.samples:
                    dd = s.data
                    if isinstance(dd, Sf2SampleData) and os.path.normcase(os.path.abspath(dd.path)) == target:
                        s.data = ArraySampleData(dd.load())

    def _release_unused_maps(self):
        """Unmap SF2 files no open bank reads from any more (so they can be moved/deleted)."""
        used = set()
        for d in self.docs:
            for bank in [d.bank] + d.undo + d.redo:
                for s in bank.samples:
                    if isinstance(s.data, Sf2SampleData):
                        used.add(os.path.abspath(s.data.path))
        for key in list(Sf2SampleData._maps):
            if key not in used:
                del Sf2SampleData._maps[key]

    def _export(self, doc: BankDoc, path: str, opts: ExportOptions, presets=None, mark_saved=False):
        if opts.format == "sf2":
            self._release_path(path if path.lower().endswith(".sf2") else path + ".sf2", doc)
        bank = doc.bank
        warn_before = len(bank.warnings)

        def job(progress):
            return export_bank(bank, path, presets, opts, progress)

        def done(files):
            if mark_saved and opts.format == "sf2" and len(files) == 1:
                bank.path = files[0]
                doc.dirty = False
            top = self._doc_item(doc)
            if top:
                self._refresh_doc_label(top)
            new_warn = bank.warnings[warn_before:]
            msg = "Wrote:\n" + "\n".join(files[:20]) + (f"\n… and {len(files) - 20} more" if len(files) > 20 else "")
            if new_warn:
                msg += "\n\nNotes:\n" + "\n".join(new_warn[:15])
            self.statusBar().showMessage(f"Saved {len(files)} file(s)", 8000)
            QMessageBox.information(self, "Export finished", msg)

        run_task(self, f"Writing {os.path.basename(path.rstrip('/'))}", job, done)

    def save(self):
        _, doc, _ = self.current()
        if doc is None:
            return
        if doc.bank.path.lower().endswith(".sf2"):
            self._export(doc, doc.bank.path, ExportOptions("sf2", None, False), mark_saved=True)
        else:
            self.save_as()

    def save_as(self):
        _, doc, _ = self.current()
        if doc is None:
            return
        start = os.path.splitext(doc.bank.path)[0] + ".sf2" if doc.bank.path else doc.bank.name + ".sf2"
        p, _ = QFileDialog.getSaveFileName(self, "Save as SF2", start, "SoundFont 2 (*.sf2)")
        if p:
            self._export(doc, p, ExportOptions("sf2", None, True), mark_saved=True)

    def export(self):
        _, doc, _ = self.current()
        if doc is None:
            QMessageBox.information(self, "Export", "Select a bank in the workspace first.")
            return
        chosen = next((c for d, c in self.checked_sources() if d is doc), [])
        partial = len(chosen) if 0 < len(chosen) < len(doc.bank.presets) else None
        dlg = ExportDialog(doc.bank.name, self, partial)
        if not dlg.exec():
            return
        path, opts = dlg.out.options()
        presets = chosen if partial is not None and dlg.only.isChecked() else None
        self._export(doc, path, opts, presets)

    def close_bank(self):
        _, doc, _ = self.current()
        if doc is None:
            return
        if doc.dirty and QMessageBox.question(self, "Close", f"'{doc.bank.name}' has unsaved changes. Close anyway?") \
                != QMessageBox.StandardButton.Yes:
            return
        top = self._doc_item(doc)
        if top:
            self.tree.takeTopLevelItem(self.tree.indexOfTopLevelItem(top))
        self.docs.remove(doc)
        self._release_unused_maps()
        if self.tree.topLevelItemCount() == 0:
            self.stack.setCurrentWidget(self.empty)
        self._update_selection_label()

    # ------------------------------------------------------------------ combine
    def combine(self):
        src = [(d, c) for d, c in self.checked_sources() if c]
        if not src:
            QMessageBox.information(self, "Combine", "Tick at least one bank or preset in the workspace tree.")
            return
        dlg = MergeDialog([(d.bank.name + (f"  ({os.path.basename(d.bank.path)})" if d.bank.path else ""),
                            len(c), len(d.bank.presets)) for d, c in src], self)
        if not dlg.exec():
            return
        mopts = dlg.merge_options()
        action = dlg.action
        path, eopts = dlg.out.options()
        sources = [MergeSource(d.bank, c, os.path.basename(d.bank.path) or d.bank.name) for d, c in src]
        if action == "export" and eopts.format == "sf2":
            self._release_path(path if path.lower().endswith(".sf2") else path + ".sf2", None)

        def job(progress):
            res = merge_banks(sources, mopts, lambda f, m: progress(f * (0.3 if action == "export" else 1.0), m))
            files = []
            if action == "export":
                files = export_bank(res.bank, path, None, eopts, lambda f, m: progress(0.3 + 0.7 * f, m))
            return res, files

        def done(out):
            res, files = out
            doc = BankDoc(res.bank)
            doc.bank.warnings[:0] = res.report
            self.docs.append(doc)
            item = self._add_doc_item(doc)
            item.setExpanded(True)
            self.tree.setCurrentItem(item)
            self._update_selection_label()
            text = "\n".join(res.report)
            if files:
                text += "\n\nWrote:\n" + "\n".join(files)
                extra = [w for w in res.bank.warnings if w not in res.report]
                if extra:
                    text += "\n\nNotes:\n" + "\n".join(extra[:15])
            else:
                text += "\n\nThe combined bank is open in the workspace: edit it, then Save as SF2 or Export."
            QMessageBox.information(self, "Combine finished", text)

        run_task(self, "Combining banks", job, done)

    # ------------------------------------------------------------------ misc
    def about(self):
        QMessageBox.about(self, "About SF Forge",
                          f"<h3>SF Forge {__version__}</h3>"
                          "<p>SF2 / SF3 / SFZ soundfont editor with bulk import and bank combining.</p>"
                          "<p>Design inspired by <a href='https://www.polyphone.io'>Polyphone</a> "
                          "(Davy Triponney). File formats: SoundFont 2.04 spec, SFZ v1/v2 (sfzformat.com).</p>")

    def closeEvent(self, e):  # noqa: N802 - Qt API
        dirty = [d.bank.name for d in self.docs if d.dirty]
        if dirty and QMessageBox.question(self, "Quit", "Unsaved changes in:\n" + "\n".join(dirty[:10]) +
                                          "\n\nQuit anyway?") != QMessageBox.StandardButton.Yes:
            e.ignore()
            return
        e.accept()

