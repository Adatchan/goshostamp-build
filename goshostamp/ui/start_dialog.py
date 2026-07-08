"""スタート画面: 事件フォルダの新規作成/選択 → プロジェクト一覧 → 開く/新規作成。"""
from __future__ import annotations

import os

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (QDialog, QVBoxLayout, QHBoxLayout, QLabel, QPushButton,
                               QListWidget, QListWidgetItem, QTableWidget, QTableWidgetItem,
                               QFileDialog, QInputDialog, QMessageBox, QLineEdit,
                               QFormLayout, QDialogButtonBox, QGroupBox, QHeaderView)

from ..core import storage
from ..core.storage import CaseInfo, ProjectStore, ProjectLockedError


class CaseInfoDialog(QDialog):
    """事件情報の入力(新規作成・編集共用)。証拠説明書ヘッダに転記される。"""

    def __init__(self, parent=None, info: CaseInfo | None = None):
        super().__init__(parent)
        self.setWindowTitle("事件情報")
        info = info or CaseInfo()
        form = QFormLayout(self)
        self.ed_name = QLineEdit(info.case_name)
        self.ed_court = QLineEdit(info.court)
        self.ed_number = QLineEdit(info.case_number)
        self.ed_party = QLineEdit(info.party)
        self.ed_party_name = QLineEdit(info.party_name)
        self.ed_court.setPlaceholderText("例: 岡山地方裁判所")
        self.ed_number.setPlaceholderText("例: 令和8年(ワ)第123号")
        self.ed_party.setPlaceholderText("例: 原告")
        form.addRow("事件名", self.ed_name)
        form.addRow("裁判所", self.ed_court)
        form.addRow("事件番号", self.ed_number)
        form.addRow("当事者(原告/被告等)", self.ed_party)
        form.addRow("当事者氏名", self.ed_party_name)
        bb = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        bb.accepted.connect(self.accept)
        bb.rejected.connect(self.reject)
        form.addRow(bb)

    def result_info(self) -> CaseInfo:
        return CaseInfo(case_name=self.ed_name.text(), court=self.ed_court.text(),
                        case_number=self.ed_number.text(), party=self.ed_party.text(),
                        party_name=self.ed_party_name.text())


class StartDialog(QDialog):
    """起動時に表示。確定すると selected_store にProjectStoreが入る。"""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("号証スタンプ - 事件フォルダとプロジェクトの選択")
        self.resize(720, 480)
        self.case_path: str | None = None
        self.selected_store: ProjectStore | None = None

        lay = QVBoxLayout(self)

        # --- 事件フォルダ
        gb1 = QGroupBox("1. 事件フォルダ")
        v1 = QVBoxLayout(gb1)
        h = QHBoxLayout()
        self.btn_new_case = QPushButton("事件フォルダを新規作成…")
        self.btn_open_case = QPushButton("既存の事件フォルダを開く…")
        self.btn_edit_case = QPushButton("事件情報を編集…")
        self.btn_edit_case.setEnabled(False)
        h.addWidget(self.btn_new_case)
        h.addWidget(self.btn_open_case)
        h.addWidget(self.btn_edit_case)
        h.addStretch(1)
        v1.addLayout(h)
        self.lbl_case = QLabel("（未選択）")
        v1.addWidget(self.lbl_case)
        v1.addWidget(QLabel("最近使った事件フォルダ（ダブルクリックで開く）:"))
        self.lst_recent = QListWidget()
        self.lst_recent.setMaximumHeight(90)
        for p in storage.load_recent_cases():
            self.lst_recent.addItem(QListWidgetItem(p))
        v1.addWidget(self.lst_recent)
        lay.addWidget(gb1)

        # --- プロジェクト
        gb2 = QGroupBox("2. プロジェクト（証拠説明書1通の単位）")
        v2 = QVBoxLayout(gb2)
        self.tbl = QTableWidget(0, 3)
        self.tbl.setHorizontalHeaderLabels(["プロジェクト名", "最終更新", "証拠点数"])
        self.tbl.horizontalHeader().setSectionResizeMode(0, QHeaderView.Stretch)
        self.tbl.setSelectionBehavior(QTableWidget.SelectRows)
        self.tbl.setEditTriggers(QTableWidget.NoEditTriggers)
        v2.addWidget(self.tbl)
        h2 = QHBoxLayout()
        self.btn_open = QPushButton("選択したプロジェクトを開く")
        self.btn_new = QPushButton("新規プロジェクト…")
        self.btn_dup = QPushButton("複製")
        self.btn_ren = QPushButton("名前変更")
        self.btn_del = QPushButton("削除")
        for b in (self.btn_open, self.btn_new, self.btn_dup, self.btn_ren, self.btn_del):
            h2.addWidget(b)
        h2.addStretch(1)
        v2.addLayout(h2)
        lay.addWidget(gb2)

        self.btn_new_case.clicked.connect(self._new_case)
        self.btn_open_case.clicked.connect(self._open_case)
        self.btn_edit_case.clicked.connect(self._edit_case)
        self.lst_recent.itemDoubleClicked.connect(lambda it: self._set_case(it.text()))
        self.btn_open.clicked.connect(self._open_project)
        self.tbl.itemDoubleClicked.connect(lambda _: self._open_project())
        self.btn_new.clicked.connect(self._new_project)
        self.btn_dup.clicked.connect(self._dup_project)
        self.btn_ren.clicked.connect(self._ren_project)
        self.btn_del.clicked.connect(self._del_project)

    # ---- 事件フォルダ
    def _new_case(self):
        parent = QFileDialog.getExistingDirectory(self, "事件フォルダを作成する場所を選択")
        if not parent:
            return
        name, ok = QInputDialog.getText(self, "事件フォルダ名",
                                        "フォルダ名（例: 令和8年(ワ)123号 ○○事件）:")
        if not (ok and name.strip()):
            return
        dlg = CaseInfoDialog(self)
        dlg.ed_name.setText(name.strip())
        if dlg.exec() != QDialog.Accepted:
            return
        path = os.path.join(parent, name.strip())
        try:
            storage.create_case_folder(path, dlg.result_info())
        except OSError as e:
            QMessageBox.warning(self, "エラー", f"フォルダを作成できませんでした。\n{e}")
            return
        self._set_case(path)

    def _open_case(self):
        path = QFileDialog.getExistingDirectory(self, "事件フォルダを選択")
        if path:
            self._set_case(path)

    def _set_case(self, path: str):
        if not storage.is_case_folder(path):
            r = QMessageBox.question(
                self, "確認",
                "このフォルダには事件情報がありません。事件フォルダとして初期化しますか？")
            if r != QMessageBox.Yes:
                return
            dlg = CaseInfoDialog(self)
            dlg.ed_name.setText(os.path.basename(path))
            if dlg.exec() != QDialog.Accepted:
                return
            storage.create_case_folder(path, dlg.result_info())
        self.case_path = path
        self.lbl_case.setText(path)
        self.btn_edit_case.setEnabled(True)
        storage.push_recent_case(path)
        self._reload_projects()

    def _edit_case(self):
        info = storage.load_case_info(self.case_path)
        dlg = CaseInfoDialog(self, info)
        if dlg.exec() == QDialog.Accepted:
            storage.save_case_info(self.case_path, dlg.result_info())

    def _reload_projects(self):
        self.tbl.setRowCount(0)
        for p in storage.list_projects(self.case_path):
            r = self.tbl.rowCount()
            self.tbl.insertRow(r)
            self.tbl.setItem(r, 0, QTableWidgetItem(p["name"]))
            self.tbl.setItem(r, 1, QTableWidgetItem(p["updated_at"]))
            self.tbl.setItem(r, 2, QTableWidgetItem(str(p["count"])))

    # ---- プロジェクト
    def _selected_name(self) -> str | None:
        r = self.tbl.currentRow()
        return self.tbl.item(r, 0).text() if r >= 0 else None

    def _require_case(self) -> bool:
        if not self.case_path:
            QMessageBox.information(self, "案内", "先に事件フォルダを選択してください。")
            return False
        return True

    def _open_project(self):
        if not self._require_case():
            return
        name = self._selected_name()
        if not name:
            QMessageBox.information(self, "案内", "プロジェクトを選択してください。")
            return
        self._finish(ProjectStore(self.case_path, name))

    def _new_project(self):
        if not self._require_case():
            return
        name, ok = QInputDialog.getText(self, "新規プロジェクト",
                                        "プロジェクト名（例: 第1回提出分）:")
        if not (ok and name.strip()):
            return
        store = ProjectStore(self.case_path, name.strip())
        if os.path.exists(store.dir):
            QMessageBox.warning(self, "エラー", "同名のプロジェクトが既にあります。")
            return
        store.create()
        self._finish(store)

    def _dup_project(self):
        name = self._selected_name()
        if not name:
            return
        new, ok = QInputDialog.getText(self, "複製", "複製後の名前:", text=name + " のコピー")
        if ok and new.strip():
            ProjectStore(self.case_path, name).duplicate(new.strip())
            self._reload_projects()

    def _ren_project(self):
        name = self._selected_name()
        if not name:
            return
        new, ok = QInputDialog.getText(self, "名前変更", "新しい名前:", text=name)
        if ok and new.strip() and new.strip() != name:
            ProjectStore(self.case_path, name).rename(new.strip())
            self._reload_projects()

    def _del_project(self):
        name = self._selected_name()
        if not name:
            return
        r = QMessageBox.warning(self, "削除の確認",
                                f"プロジェクト「{name}」を出力物ごと完全に削除します。\n"
                                "この操作は元に戻せません。削除しますか？",
                                QMessageBox.Yes | QMessageBox.No, QMessageBox.No)
        if r == QMessageBox.Yes:
            ProjectStore(self.case_path, name).delete()
            self._reload_projects()

    def _finish(self, store: ProjectStore):
        try:
            store.acquire_lock()
        except ProjectLockedError as e:
            r = QMessageBox.question(self, "警告", f"{e}\nそれでも開きますか？")
            if r != QMessageBox.Yes:
                return
            store.acquire_lock(force=True)
        self.selected_store = store
        self.accept()
