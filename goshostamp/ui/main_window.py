"""メインウィンドウ: ファイルキュー(D&D登録)・付番・編集・プレビュー・出力。

- キュー列: 順番/元ファイル名/号証/標目/作成年月日/作成者/立証趣旨/備考/頁/編集/位置
- 操作の区切りごとに自動保存(project.json)
- 出力は別スレッド(QThread)でプログレスバー表示
"""
from __future__ import annotations

import os
import subprocess
import sys
from dataclasses import asdict

import fitz
from PySide6.QtCore import Qt, QThread, Signal
from PySide6.QtWidgets import (QMainWindow, QTableWidget, QTableWidgetItem, QToolBar,
                               QMessageBox, QFileDialog, QInputDialog, QProgressDialog,
                               QHeaderView, QStyledItemDelegate, QPlainTextEdit, QLineEdit,
                               QDialog, QVBoxLayout, QFormLayout, QDialogButtonBox, QCheckBox)
from PySide6.QtGui import QAction, QKeySequence

from ..core import storage
from ..core.numbering import GoshoNumber, assign_sequential, assign_branches, find_duplicates
from ..core.pdf_ops import StampStyle
from ..core.storage import EvidenceItem, ProjectStore, ProjectData
from ..core.export import export_project, ExportResult
from ..resources_util import default_template_path
from .dialogs import SettingsDialog, BatchNumberDialog, GoshoEditDialog
from .edit_dialog import EditDialog
from .preview_dialog import PreviewDialog

COL_NO, COL_FILE, COL_GOSHO, COL_HYOMOKU, COL_DATE, COL_AUTHOR, COL_PURPOSE, \
    COL_NOTE, COL_PAGES, COL_EDITED, COL_POS = range(11)
EDITABLE = {COL_HYOMOKU, COL_DATE, COL_AUTHOR, COL_PURPOSE, COL_NOTE}


class _MultilineDelegate(QStyledItemDelegate):
    """立証趣旨など長文セル用の複数行エディタ。"""

    def createEditor(self, parent, option, index):
        if index.column() == COL_PURPOSE:
            ed = QPlainTextEdit(parent)
            ed.setMinimumHeight(90)
            return ed
        return QLineEdit(parent)

    def setEditorData(self, editor, index):
        v = index.data() or ""
        if isinstance(editor, QPlainTextEdit):
            editor.setPlainText(v)
        else:
            editor.setText(v)

    def setModelData(self, editor, model, index):
        v = editor.toPlainText() if isinstance(editor, QPlainTextEdit) else editor.text()
        model.setData(index, v)


class _ExportWorker(QThread):
    progressed = Signal(int, int, str)
    finished_ok = Signal(object)
    failed = Signal(str)

    def __init__(self, store, data, case, template, submit_date, make_xlsx):
        super().__init__()
        self.args = (store, data, case, template, submit_date, make_xlsx)

    def run(self):
        store, data, case, template, submit_date, make_xlsx = self.args
        try:
            res = export_project(store, data, case, template, submit_date=submit_date,
                                 make_xlsx=make_xlsx,
                                 progress=lambda i, n, s: self.progressed.emit(i, n, s))
            self.finished_ok.emit(res)
        except Exception as e:
            self.failed.emit(str(e))


class _ExportOptionsDialog(QDialog):
    def __init__(self, parent, title_number: str):
        super().__init__(parent)
        self.setWindowTitle("出力")
        f = QFormLayout(self)
        self.ed_title_no = QLineEdit(title_number)
        self.ed_title_no.setPlaceholderText("例: 1（証拠説明書（1）の数字）")
        self.ed_date = QLineEdit()
        self.ed_date.setPlaceholderText("例: 令和8年7月10日")
        self.ck_xlsx = QCheckBox("証拠説明書(Excel)も出力する")
        self.ck_xlsx.setChecked(True)
        self.ck_selected = QCheckBox("チェックした行のみ出力する（OFF=全件）")
        f.addRow("証拠説明書の号数", self.ed_title_no)
        f.addRow("提出日", self.ed_date)
        f.addRow(self.ck_xlsx)
        f.addRow(self.ck_selected)
        bb = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        bb.button(QDialogButtonBox.Ok).setText("出力する")
        bb.accepted.connect(self.accept)
        bb.rejected.connect(self.reject)
        f.addRow(bb)


class MainWindow(QMainWindow):
    def __init__(self, store: ProjectStore, data: ProjectData):
        super().__init__()
        self.store = store
        self.data = data
        self.case = storage.load_case_info(store.case_path)
        app_set = storage.load_app_settings()
        self.template_path = app_set.get("template_path") or default_template_path()
        self.items: list[EvidenceItem] = [EvidenceItem(**d) for d in data.items]
        self.setWindowTitle(f"号証スタンプ - {self.case.case_name} / {data.name}")
        self.resize(1200, 640)
        self.setAcceptDrops(True)

        tb = QToolBar("メイン")
        tb.setMovable(False)
        self.addToolBar(tb)

        def act(text, slot, tip="", shortcut=None):
            a = QAction(text, self)
            a.triggered.connect(slot)
            if tip:
                a.setToolTip(tip)
            if shortcut:
                a.setShortcut(shortcut)
            tb.addAction(a)
            return a

        act("ファイル追加…", self._add_files, "PDFをキューに追加（ウィンドウへのドラッグ&ドロップも可）")
        act("行を上へ", lambda: self._move_row(-1))
        act("行を下へ", lambda: self._move_row(1))
        act("行を削除", self._remove_rows, "選択した行をキューから外します（元PDFは消えません）")
        tb.addSeparator()
        act("一括付番…", self._batch_number, "選択行(なければ全行)に連番または枝番を付けます")
        act("号証を編集…", self._edit_gosho, "選択行の号証を個別に編集します")
        tb.addSeparator()
        act("PDFを編集…", self._edit_pdf, "ページの並べ替え・削除・回転・墨消し")
        act("プレビュー / 位置調整…", self._preview, "スタンプ位置をドラッグで調整できます")
        tb.addSeparator()
        act("出力…", self._export, "スタンプ済みzipと証拠説明書を出力します")
        act("環境設定…", self._settings)

        self.tbl = QTableWidget(0, 11)
        self.tbl.setHorizontalHeaderLabels(
            ["", "元ファイル名", "号証", "標目", "作成年月日", "作成者",
             "立証趣旨", "備考", "頁", "編集", "位置"])
        self.tbl.setItemDelegate(_MultilineDelegate(self.tbl))
        hh = self.tbl.horizontalHeader()
        hh.setSectionResizeMode(COL_PURPOSE, QHeaderView.Stretch)
        hh.setSectionResizeMode(COL_HYOMOKU, QHeaderView.Interactive)
        self.tbl.setColumnWidth(COL_FILE, 170)
        self.tbl.setColumnWidth(COL_GOSHO, 130)
        self.tbl.setColumnWidth(COL_HYOMOKU, 170)
        self.tbl.setSelectionBehavior(QTableWidget.SelectRows)
        self.tbl.itemChanged.connect(self._on_item_changed)
        self.tbl.itemDoubleClicked.connect(self._on_double_clicked)
        self.setCentralWidget(self.tbl)
        self._reload_table()
        self.statusBar().showMessage(f"事件フォルダ: {store.case_path}")

    # ---------------------------------------------------------------- D&D
    def dragEnterEvent(self, e):
        if e.mimeData().hasUrls():
            e.acceptProposedAction()

    def dropEvent(self, e):
        paths = [u.toLocalFile() for u in e.mimeData().urls()]
        self._add_paths(paths)

    def _add_files(self):
        paths, _ = QFileDialog.getOpenFileNames(self, "PDFを追加", "", "PDF (*.pdf)")
        self._add_paths(paths)

    def _add_paths(self, paths: list[str]):
        errors = []
        for p in paths:
            if not p.lower().endswith(".pdf"):
                errors.append(f"{os.path.basename(p)}: PDFではありません")
                continue
            try:
                doc = fitz.open(p)
                pw = ""
                if doc.needs_pass:
                    pw, ok = QInputDialog.getText(
                        self, "パスワード", f"{os.path.basename(p)} のパスワード:",
                        QLineEdit.Password)
                    if not (ok and doc.authenticate(pw)):
                        doc.close()
                        errors.append(f"{os.path.basename(p)}: パスワードが未入力または不一致です")
                        continue
                n = doc.page_count
                doc.close()
            except Exception:
                errors.append(f"{os.path.basename(p)}: PDFとして開けませんでした")
                continue
            rel = self.store.import_pdf(p)
            self.items.append(EvidenceItem(source_path=rel, original_name=os.path.basename(p),
                                           page_count=n, password=pw))
        if errors:
            QMessageBox.warning(self, "追加できなかったファイル", "\n".join(errors))
        self._reload_table()
        self._autosave()

    # ---------------------------------------------------------------- 表
    def _reload_table(self):
        self.tbl.blockSignals(True)
        self.tbl.setRowCount(0)
        for i, it in enumerate(self.items):
            r = self.tbl.rowCount()
            self.tbl.insertRow(r)
            chk = QTableWidgetItem(str(i + 1))
            chk.setFlags(Qt.ItemIsEnabled | Qt.ItemIsSelectable | Qt.ItemIsUserCheckable)
            chk.setCheckState(Qt.Unchecked)
            self.tbl.setItem(r, COL_NO, chk)
            g = it.gosho_number()
            vals = {
                COL_FILE: it.original_name,
                COL_GOSHO: g.stamp_text(self.data.use_dai) if g else "（未設定）",
                COL_HYOMOKU: it.hyomoku, COL_DATE: it.created_date,
                COL_AUTHOR: it.author, COL_PURPOSE: it.purpose, COL_NOTE: it.note,
                COL_PAGES: str(self._effective_pages(it)),
                COL_EDITED: "済" if it.edited else "",
                COL_POS: "調整済" if it.stamp_pos else "",
            }
            for c, v in vals.items():
                item = QTableWidgetItem(v)
                if c not in EDITABLE:
                    item.setFlags(item.flags() & ~Qt.ItemIsEditable)
                self.tbl.setItem(r, c, item)
        self.tbl.blockSignals(False)

    def _effective_pages(self, it: EvidenceItem) -> int:
        return len(it.page_order) if it.page_order is not None else it.page_count

    def _on_item_changed(self, item: QTableWidgetItem):
        r, c = item.row(), item.column()
        it = self.items[r]
        v = item.text()
        if c == COL_HYOMOKU:
            it.hyomoku = v
        elif c == COL_DATE:
            it.created_date = v
        elif c == COL_AUTHOR:
            it.author = v
        elif c == COL_PURPOSE:
            it.purpose = v
        elif c == COL_NOTE:
            it.note = v
        else:
            return
        self._autosave()

    def _selected_rows(self) -> list[int]:
        return sorted({i.row() for i in self.tbl.selectedIndexes()})

    def _checked_ids(self) -> set:
        return {self.items[r].id for r in range(self.tbl.rowCount())
                if self.tbl.item(r, COL_NO).checkState() == Qt.Checked}

    def _move_row(self, d: int):
        rows = self._selected_rows()
        if len(rows) != 1:
            return
        r = rows[0]
        nr = r + d
        if 0 <= nr < len(self.items):
            self.items[r], self.items[nr] = self.items[nr], self.items[r]
            self._reload_table()
            self.tbl.selectRow(nr)
            self._autosave()

    def _remove_rows(self):
        rows = self._selected_rows()
        if not rows:
            return
        if QMessageBox.question(self, "確認",
                                f"{len(rows)}件をキューから外しますか？（元のPDFは削除されません）") \
                != QMessageBox.Yes:
            return
        for r in reversed(rows):
            del self.items[r]
        self._reload_table()
        self._autosave()

    # ---------------------------------------------------------------- 付番
    def _batch_number(self):
        rows = self._selected_rows() or list(range(len(self.items)))
        if not rows:
            return
        dlg = BatchNumberDialog(self, len(rows))
        if dlg.exec() != QDialog.Accepted:
            return
        sym = dlg.cb_symbol.currentText().strip() or "甲"
        sub = dlg.ed_sub.text().strip()
        if dlg.rb_seq.isChecked():
            nums = assign_sequential(len(rows), sym, sub, dlg.sp_start.value())
        else:
            nums = assign_branches(len(rows), sym, sub, dlg.sp_num.value(),
                                   dlg.sp_branch.value())
        for r, g in zip(rows, nums):
            self.items[r].gosho = g.to_dict()
        self._check_duplicates()
        self._reload_table()
        self._autosave()

    def _edit_gosho(self):
        rows = self._selected_rows()
        if len(rows) != 1:
            QMessageBox.information(self, "案内", "1行だけ選択してください。")
            return
        it = self.items[rows[0]]
        dlg = GoshoEditDialog(self, it.gosho_number())
        if dlg.exec() == QDialog.Accepted:
            it.gosho = dlg.result_gosho().to_dict()
            self._check_duplicates()
            self._reload_table()
            self._autosave()

    def _check_duplicates(self):
        nums = [it.gosho_number() for it in self.items if it.gosho]
        dups = find_duplicates(nums)
        if dups:
            names = ", ".join(GoshoNumber(*k).stamp_text(self.data.use_dai) for k in dups)
            QMessageBox.warning(self, "号証の重複",
                                f"このプロジェクト内で号証が重複しています: {names}")
        used = storage.used_gosho_keys(self.store.case_path, exclude_project=self.data.name)
        conflicts = [n for n in nums if n.key() in used]
        if conflicts:
            names = ", ".join(n.stamp_text(self.data.use_dai) for n in conflicts)
            QMessageBox.warning(self, "他プロジェクトとの重複（警告）",
                                f"同じ事件フォルダ内の別プロジェクトで使用済みの号証があります: {names}\n"
                                "過去の提出分との二重付番にご注意ください（このまま続行は可能です）。")

    # ---------------------------------------------------------------- 編集・プレビュー
    def _on_double_clicked(self, item: QTableWidgetItem):
        if item.column() in (COL_FILE, COL_EDITED):
            self._edit_pdf()
        elif item.column() in (COL_GOSHO,):
            self._edit_gosho()
        elif item.column() in (COL_POS,):
            self._preview()

    def _edit_pdf(self):
        rows = self._selected_rows()
        if len(rows) != 1:
            QMessageBox.information(self, "案内", "1行だけ選択してください。")
            return
        it = self.items[rows[0]]
        dlg = EditDialog(self, self.store.abs_source(it.source_path), it)
        if dlg.exec() == QDialog.Accepted:
            self._reload_table()
            self._autosave()

    def _preview(self):
        if not self.items:
            return
        missing = [it.original_name for it in self.items if not it.gosho]
        if missing:
            QMessageBox.information(self, "案内",
                                    "先に号証を付番してください（未設定: " + ", ".join(missing[:3]) +
                                    ("…" if len(missing) > 3 else "") + "）")
            return
        rows = self._selected_rows()
        start = rows[0] if rows else 0
        style = StampStyle.from_dict(self.data.stamp_style)
        dlg = PreviewDialog(self, self.store, self.items, style, self.data.use_dai, start)
        dlg.exec()
        self._reload_table()
        self._autosave()

    # ---------------------------------------------------------------- 設定・出力
    def _settings(self):
        style = StampStyle.from_dict(self.data.stamp_style)
        dlg = SettingsDialog(self, style, self.data.use_dai, self.data.gosho_display,
                             self.data.zero_pad, self.data.seq_prefix, self.template_path)
        if dlg.exec() != QDialog.Accepted:
            return
        self.data.stamp_style = dlg.result_style(style).to_dict()
        self.data.use_dai = dlg.ck_dai.isChecked()
        self.data.gosho_display = "stamp" if dlg.cb_disp.currentIndex() == 0 else "short"
        self.data.zero_pad = dlg.sp_pad.value()
        self.data.seq_prefix = dlg.ck_seq.isChecked()
        self.template_path = dlg.ed_tpl.text().strip() or default_template_path()
        s = storage.load_app_settings()
        s["template_path"] = self.template_path
        storage.save_app_settings(s)
        self._reload_table()
        self._autosave()

    def _export(self):
        if not self.items:
            QMessageBox.information(self, "案内", "キューが空です。")
            return
        dlg = _ExportOptionsDialog(self, self.data.title_number)
        if dlg.exec() != QDialog.Accepted:
            return
        self.data.title_number = dlg.ed_title_no.text().strip()
        self._autosave()
        selected = self._checked_ids() if dlg.ck_selected.isChecked() else None
        if dlg.ck_selected.isChecked() and not selected:
            QMessageBox.information(self, "案内", "出力する行にチェックを入れてください。")
            return

        data = ProjectData(**{**asdict(self.data)})
        data.items = [asdict(it) for it in self.items]
        if selected is not None:
            data.items = [d for d in data.items if d["id"] in selected]

        prog = QProgressDialog("出力しています…", None, 0, len(data.items), self)
        prog.setWindowModality(Qt.WindowModal)
        prog.setMinimumDuration(0)
        self._worker = _ExportWorker(self.store, data, self.case, self.template_path,
                                     dlg.ed_date.text().strip(), dlg.ck_xlsx.isChecked())
        self._worker.progressed.connect(
            lambda i, n, s: (prog.setMaximum(n), prog.setValue(i), prog.setLabelText(s)))
        self._worker.failed.connect(lambda msg: (prog.close(), QMessageBox.warning(
            self, "出力エラー", f"出力できませんでした。\n{msg}")))
        self._worker.finished_ok.connect(lambda res: (prog.close(), self._done(res)))
        self._worker.start()

    def _done(self, res: ExportResult):
        msg = f"出力が完了しました。\n\nzip: {os.path.basename(res.zip_path)}"
        if res.xlsx_path:
            msg += f"\n証拠説明書: {os.path.basename(res.xlsx_path)}"
        if res.warnings:
            msg += "\n\n注意:\n" + "\n".join(res.warnings)
        box = QMessageBox(QMessageBox.Information, "完了", msg,
                          QMessageBox.Ok, self)
        btn = box.addButton("フォルダを開く", QMessageBox.ActionRole)
        box.exec()
        if box.clickedButton() is btn:
            self._open_folder(self.store.output_dir)

    @staticmethod
    def _open_folder(path: str):
        if sys.platform.startswith("win"):
            os.startfile(path)  # noqa
        elif sys.platform == "darwin":
            subprocess.Popen(["open", path])
        else:
            subprocess.Popen(["xdg-open", path])

    # ---------------------------------------------------------------- 保存
    def _autosave(self):
        self.data.items = [asdict(it) for it in self.items]
        self.store.save(self.data)

    def closeEvent(self, e):
        self._autosave()
        self.store.release_lock()
        super().closeEvent(e)
