"""スタンププレビュー画面。

出力と同一のコード(draw_stamp)で1ページ目にスタンプを合成した画像を表示し、
スタンプをマウスドラッグで移動できる。位置(pt)はファイルごとに保持。
「前へ/次へ」でキュー内を連続確認できる。
"""
from __future__ import annotations

import tempfile

import fitz
from PySide6.QtCore import Qt, QRect, QPoint
from PySide6.QtGui import QPixmap, QImage, QPainter, QPen, QColor
from PySide6.QtWidgets import (QDialog, QVBoxLayout, QHBoxLayout, QLabel, QPushButton,
                               QScrollArea, QDialogButtonBox)

from ..core.pdf_ops import (StampStyle, measure_stamp, default_stamp_pos, draw_stamp)
from ..core.storage import EvidenceItem

DPI = 100


class _StampCanvas(QLabel):
    def __init__(self, dlg):
        super().__init__()
        self.dlg = dlg
        self._dragging = False
        self._offset = QPoint()

    def mousePressEvent(self, e):
        if e.button() == Qt.LeftButton and self.dlg.stamp_rect_px().contains(
                e.position().toPoint()):
            self._dragging = True
            self._offset = e.position().toPoint() - self.dlg.stamp_rect_px().topLeft()
            self.setCursor(Qt.ClosedHandCursor)

    def mouseMoveEvent(self, e):
        if self._dragging:
            self.dlg.move_stamp_px(e.position().toPoint() - self._offset)
        else:
            self.setCursor(Qt.OpenHandCursor if self.dlg.stamp_rect_px().contains(
                e.position().toPoint()) else Qt.ArrowCursor)

    def mouseReleaseEvent(self, e):
        self._dragging = False
        self.setCursor(Qt.ArrowCursor)

    def paintEvent(self, e):
        super().paintEvent(e)
        p = QPainter(self)
        p.setPen(QPen(QColor(30, 120, 255), 2, Qt.DashLine))
        p.drawRect(self.dlg.stamp_rect_px())
        p.end()


class PreviewDialog(QDialog):
    """items: 表示順のEvidenceItemリスト。編集適用後の1ページ目にスタンプを合成表示。"""

    def __init__(self, parent, store, items: list[EvidenceItem], style: StampStyle,
                 use_dai: bool, start_index: int = 0):
        super().__init__(parent)
        self.setWindowTitle("スタンプ プレビュー（スタンプをドラッグで移動できます）")
        self.resize(760, 860)
        self.store = store
        self.items = items
        self.style = style
        self.use_dai = use_dai
        self.idx = start_index
        self.scale = DPI / 72.0
        self._pos_pt: tuple[float, float] = (0, 0)
        self._size_pt: tuple[float, float] = (0, 0)
        self._page_rect = None
        self._base_img: QImage | None = None

        lay = QVBoxLayout(self)
        top = QHBoxLayout()
        self.btn_prev = QPushButton("← 前のファイル")
        self.btn_next = QPushButton("次のファイル →")
        self.lbl_title = QLabel()
        self.lbl_title.setAlignment(Qt.AlignCenter)
        top.addWidget(self.btn_prev)
        top.addWidget(self.lbl_title, 1)
        top.addWidget(self.btn_next)
        lay.addLayout(top)

        self.canvas = _StampCanvas(self)
        self.canvas.setMouseTracking(True)
        sa = QScrollArea()
        sa.setWidget(self.canvas)
        lay.addWidget(sa, 1)

        bottom = QHBoxLayout()
        self.btn_reset = QPushButton("デフォルト位置に戻す")
        bottom.addWidget(self.btn_reset)
        bottom.addStretch(1)
        bb = QDialogButtonBox(QDialogButtonBox.Close)
        bb.button(QDialogButtonBox.Close).setText("閉じる（位置を保存）")
        bb.rejected.connect(self.accept)
        bottom.addWidget(bb)
        lay.addLayout(bottom)

        self.btn_prev.clicked.connect(lambda: self._nav(-1))
        self.btn_next.clicked.connect(lambda: self._nav(1))
        self.btn_reset.clicked.connect(self._reset_pos)
        self._load()

    # ---- 表示
    def _current(self) -> EvidenceItem:
        return self.items[self.idx]

    def _first_page_doc(self) -> fitz.Document:
        """ページ編集(並べ替え・回転)を反映した1ページ目のみの一時docを返す。"""
        item = self._current()
        doc = fitz.open(self.store.abs_source(item.source_path))
        if doc.needs_pass:
            doc.authenticate(item.password)
        order = item.page_order if item.page_order is not None else list(range(doc.page_count))
        doc.select(order[:1])
        add = (item.rotations or {}).get(str(order[0]) if order else "0", 0)
        if add:
            doc[0].set_rotation((doc[0].rotation + add) % 360)
        return doc

    def _load(self):
        item = self._current()
        g = item.gosho_number()
        text = g.stamp_text(self.use_dai) if g else "（号証未設定）"
        self.lbl_title.setText(f"{self.idx + 1}/{len(self.items)}  {text}  {item.original_name}")
        doc = self._first_page_doc()
        page = doc[0]
        self._page_rect = fitz.Rect(page.rect)
        self._size_pt = measure_stamp(text, self.style)
        self._pos_pt = tuple(item.stamp_pos) if item.stamp_pos else \
            default_stamp_pos(page.rect, text, self.style)
        pix = page.get_pixmap(dpi=DPI)
        base = QImage(pix.samples, pix.width, pix.height, pix.stride,
                      QImage.Format_RGB888).copy()
        self._base_img = base
        doc.close()
        self._render_stamp()

    def _render_stamp(self):
        """draw_stamp(出力と同一コード)で現在位置に合成して表示。位置一致を保証する。"""
        item = self._current()
        g = item.gosho_number()
        text = g.stamp_text(self.use_dai) if g else "（号証未設定）"
        doc = self._first_page_doc()
        draw_stamp(doc[0], text, self.style, self._pos_pt)
        pix = doc[0].get_pixmap(dpi=DPI)
        img = QImage(pix.samples, pix.width, pix.height, pix.stride,
                     QImage.Format_RGB888).copy()
        doc.close()
        self.canvas.setPixmap(QPixmap.fromImage(img))
        self.canvas.resize(img.width(), img.height())
        self.canvas.update()

    # ---- ドラッグ連携
    def stamp_rect_px(self) -> QRect:
        s = self.scale
        return QRect(int(self._pos_pt[0] * s), int(self._pos_pt[1] * s),
                     int(self._size_pt[0] * s), int(self._size_pt[1] * s))

    def move_stamp_px(self, topleft: QPoint):
        s = self.scale
        x = max(0.0, min(topleft.x() / s, self._page_rect.width - self._size_pt[0]))
        y = max(0.0, min(topleft.y() / s, self._page_rect.height - self._size_pt[1]))
        self._pos_pt = (x, y)
        self._current().stamp_pos = [x, y]
        self._render_stamp()

    def _reset_pos(self):
        self._current().stamp_pos = None
        self._load()

    def _nav(self, d: int):
        self.idx = (self.idx + d) % len(self.items)
        self._load()
