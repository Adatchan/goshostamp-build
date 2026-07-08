"""PDF編集画面: サムネイル一覧でページの並べ替え(D&D)・削除・回転、墨消し矩形指定。

編集は project.json 上の指示(page_order / rotations / redactions)として保持し、
元PDFには一切手を付けない。出力時に export.py がまとめて適用する。
Undo対応(状態スナップショット方式)。
"""
from __future__ import annotations

import copy

import fitz
from PySide6.QtCore import Qt, QSize, QPoint, QRect
from PySide6.QtGui import QPixmap, QImage, QPainter, QPen, QColor, QAction, QKeySequence
from PySide6.QtWidgets import (QDialog, QVBoxLayout, QHBoxLayout, QListWidget, QListWidgetItem,
                               QLabel, QPushButton, QScrollArea, QMessageBox, QDialogButtonBox,
                               QToolBar, QWidget, QSizePolicy)

from ..core.storage import EvidenceItem

THUMB = QSize(120, 168)
PREVIEW_DPI = 110


class _RedactCanvas(QLabel):
    """ページ画像上で矩形ドラッグして墨消し領域を指定するキャンバス。"""

    def __init__(self, parent_dialog):
        super().__init__()
        self.dlg = parent_dialog
        self.setAlignment(Qt.AlignTop | Qt.AlignLeft)
        self._drag_start: QPoint | None = None
        self._drag_cur: QPoint | None = None
        self.scale = 1.0  # px per pt

    def mousePressEvent(self, e):
        if self.dlg.redact_mode and e.button() == Qt.LeftButton:
            self._drag_start = e.position().toPoint()
            self._drag_cur = self._drag_start

    def mouseMoveEvent(self, e):
        if self._drag_start:
            self._drag_cur = e.position().toPoint()
            self.update()

    def mouseReleaseEvent(self, e):
        if self._drag_start and self.dlg.redact_mode:
            r = QRect(self._drag_start, e.position().toPoint()).normalized()
            self._drag_start = self._drag_cur = None
            if r.width() > 4 and r.height() > 4:
                self.dlg.add_redaction_px(r)
            self.update()

    def paintEvent(self, e):
        super().paintEvent(e)
        p = QPainter(self)
        # 確定済み墨消し(黒・半透明で明示)
        p.setPen(QPen(QColor(200, 0, 0), 1))
        p.setBrush(QColor(0, 0, 0, 200))
        for r in self.dlg.current_redaction_px_rects():
            p.drawRect(r)
        # ドラッグ中
        if self._drag_start and self._drag_cur:
            p.setBrush(QColor(0, 0, 0, 120))
            p.drawRect(QRect(self._drag_start, self._drag_cur).normalized())
        p.end()


class EditDialog(QDialog):
    """1書証の編集。OKで item に page_order/rotations/redactions を書き戻す。"""

    def __init__(self, parent, pdf_path: str, item: EvidenceItem):
        super().__init__(parent)
        self.setWindowTitle(f"編集 - {item.original_name}")
        self.resize(1000, 700)
        self.item = item
        self.doc = fitz.open(pdf_path)
        if self.doc.needs_pass:
            self.doc.authenticate(item.password)

        # 編集状態(元index基準)
        self.order: list[int] = list(item.page_order) if item.page_order is not None \
            else list(range(self.doc.page_count))
        self.rotations: dict[int, int] = {int(k): v for k, v in (item.rotations or {}).items()}
        self.redactions: dict[int, list] = {int(k): [list(r) for r in v]
                                            for k, v in (item.redactions or {}).items()}
        self._undo: list[tuple] = []
        self.redact_mode = False
        self.current_orig: int | None = None

        lay = QVBoxLayout(self)
        tb = QToolBar()
        self.act_del = QAction("選択ページを削除", self)
        self.act_rl = QAction("左に90°回転", self)
        self.act_rr = QAction("右に90°回転", self)
        self.act_red = QAction("墨消しモード", self)
        self.act_red.setCheckable(True)
        self.act_red_clear = QAction("このページの墨消しを全て取消", self)
        self.act_undo = QAction("元に戻す", self)
        self.act_undo.setShortcut(QKeySequence.Undo)
        for a in (self.act_del, self.act_rl, self.act_rr, self.act_red,
                  self.act_red_clear, self.act_undo):
            tb.addAction(a)
        lay.addWidget(tb)
        hint = QLabel("サムネイルをドラッグで並べ替え / Ctrl・Shiftクリックで複数選択。"
                      "墨消しモード中は右のプレビュー上をドラッグして黒塗り範囲を指定します。")
        hint.setWordWrap(True)
        lay.addWidget(hint)

        body = QHBoxLayout()
        self.lst = QListWidget()
        self.lst.setViewMode(QListWidget.IconMode)
        self.lst.setIconSize(THUMB)
        self.lst.setResizeMode(QListWidget.Adjust)
        self.lst.setDragDropMode(QListWidget.InternalMove)
        self.lst.setSelectionMode(QListWidget.ExtendedSelection)
        self.lst.setFixedWidth(310)
        self.lst.model().rowsMoved.connect(self._on_reordered)
        self.lst.currentItemChanged.connect(self._on_current_changed)
        body.addWidget(self.lst)

        self.canvas = _RedactCanvas(self)
        sa = QScrollArea()
        sa.setWidget(self.canvas)
        sa.setWidgetResizable(False)
        body.addWidget(sa, 1)
        lay.addLayout(body, 1)

        bb = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        bb.button(QDialogButtonBox.Ok).setText("適用")
        bb.button(QDialogButtonBox.Cancel).setText("キャンセル（編集を破棄）")
        bb.accepted.connect(self._apply)
        bb.rejected.connect(self.reject)
        lay.addWidget(bb)

        self.act_del.triggered.connect(self._delete_selected)
        self.act_rl.triggered.connect(lambda: self._rotate(-90))
        self.act_rr.triggered.connect(lambda: self._rotate(90))
        self.act_red.toggled.connect(self._set_redact_mode)
        self.act_red_clear.triggered.connect(self._clear_redactions)
        self.act_undo.triggered.connect(self._do_undo)

        self._rebuild_thumbs()
        if self.lst.count():
            self.lst.setCurrentRow(0)

    # ---- Undo
    def _snapshot(self):
        self._undo.append((list(self.order), copy.deepcopy(self.rotations),
                           copy.deepcopy(self.redactions)))
        if len(self._undo) > 50:
            self._undo.pop(0)

    def _do_undo(self):
        if not self._undo:
            return
        self.order, self.rotations, self.redactions = self._undo.pop()
        self._rebuild_thumbs()
        self._render_current()

    # ---- サムネイル
    def _thumb_pixmap(self, orig: int) -> QPixmap:
        page = self.doc[orig]
        rot = (page.rotation + self.rotations.get(orig, 0)) % 360
        m = fitz.Matrix(0.22, 0.22).prerotate(self.rotations.get(orig, 0))
        pix = page.get_pixmap(matrix=m)
        img = QImage(pix.samples, pix.width, pix.height, pix.stride, QImage.Format_RGB888)
        return QPixmap.fromImage(img.copy())

    def _rebuild_thumbs(self):
        self.lst.blockSignals(True)
        self.lst.clear()
        for pos, orig in enumerate(self.order):
            it = QListWidgetItem(f"{pos + 1}")
            it.setIcon(self._thumb_pixmap(orig))
            it.setData(Qt.UserRole, orig)
            red = len(self.redactions.get(orig, []))
            if red:
                it.setText(f"{pos + 1}\n墨消し{red}件")
            self.lst.addItem(it)
        self.lst.blockSignals(False)

    def _on_reordered(self, *args):
        self._snapshot()
        self.order = [self.lst.item(i).data(Qt.UserRole) for i in range(self.lst.count())]
        for i in range(self.lst.count()):
            it = self.lst.item(i)
            red = len(self.redactions.get(it.data(Qt.UserRole), []))
            it.setText(f"{i + 1}" + (f"\n墨消し{red}件" if red else ""))

    def _selected_origs(self) -> list[int]:
        return [it.data(Qt.UserRole) for it in self.lst.selectedItems()]

    # ---- 操作
    def _delete_selected(self):
        sel = self._selected_origs()
        if not sel:
            return
        if len(sel) >= len(self.order):
            QMessageBox.warning(self, "エラー", "全ページは削除できません。")
            return
        self._snapshot()
        self.order = [o for o in self.order if o not in sel]
        self._rebuild_thumbs()

    def _rotate(self, deg: int):
        sel = self._selected_origs() or ([self.current_orig] if self.current_orig is not None else [])
        if not sel:
            return
        self._snapshot()
        for o in sel:
            self.rotations[o] = (self.rotations.get(o, 0) + deg) % 360
            if self.rotations[o] == 0:
                self.rotations.pop(o)
        self._rebuild_thumbs()
        self._render_current()

    def _set_redact_mode(self, on: bool):
        if on:
            QMessageBox.information(
                self, "墨消しについて",
                "指定した範囲の文字・画像は、出力時にPDFデータから物理的に削除されます。\n"
                "この操作は出力後のファイルでは復元不可能です。")
        self.redact_mode = on

    def _clear_redactions(self):
        if self.current_orig is not None and self.current_orig in self.redactions:
            self._snapshot()
            self.redactions.pop(self.current_orig)
            self.canvas.update()
            self._rebuild_thumbs()

    # ---- プレビュー・墨消し座標
    def _on_current_changed(self, cur, prev):
        self.current_orig = cur.data(Qt.UserRole) if cur else None
        self._render_current()

    def _render_current(self):
        if self.current_orig is None:
            self.canvas.clear()
            return
        page = self.doc[self.current_orig]
        m = fitz.Matrix(PREVIEW_DPI / 72, PREVIEW_DPI / 72).prerotate(
            self.rotations.get(self.current_orig, 0))
        pix = page.get_pixmap(matrix=m)
        img = QImage(pix.samples, pix.width, pix.height, pix.stride, QImage.Format_RGB888)
        self.canvas.setPixmap(QPixmap.fromImage(img.copy()))
        self.canvas.resize(pix.width, pix.height)
        self.canvas.scale = PREVIEW_DPI / 72
        self.canvas.update()

    def current_redaction_px_rects(self) -> list[QRect]:
        if self.current_orig is None:
            return []
        s = self.canvas.scale
        return [QRect(int(r[0] * s), int(r[1] * s), int((r[2] - r[0]) * s),
                      int((r[3] - r[1]) * s))
                for r in self.redactions.get(self.current_orig, [])]

    def add_redaction_px(self, r: QRect):
        """px矩形→pt矩形。座標は「表示どおり」(追加回転適用後)の座標系で保存する。
        出力時は回転を適用した後に墨消しを行うため、このまま一致する。"""
        if self.current_orig is None:
            return
        self._snapshot()
        s = self.canvas.scale
        self.redactions.setdefault(self.current_orig, []).append(
            [r.left() / s, r.top() / s, r.right() / s, r.bottom() / s])
        self.canvas.update()
        self._rebuild_thumbs()

    # ---- 確定
    def _apply(self):
        untouched = (self.order == list(range(self.doc.page_count)))
        self.item.page_order = None if untouched else self.order
        self.item.rotations = {str(k): v for k, v in self.rotations.items()}
        self.item.redactions = {str(k): v for k, v in self.redactions.items()}
        self.accept()

    def closeEvent(self, e):
        self.doc.close()
        super().closeEvent(e)
