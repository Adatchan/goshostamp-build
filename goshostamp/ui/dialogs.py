"""環境設定ダイアログ・一括付番ダイアログ・号証編集ダイアログ。"""
from __future__ import annotations

from PySide6.QtWidgets import (QDialog, QFormLayout, QDialogButtonBox, QComboBox, QLineEdit,
                               QSpinBox, QDoubleSpinBox, QCheckBox, QPushButton, QHBoxLayout,
                               QFileDialog, QLabel, QGroupBox, QVBoxLayout, QRadioButton)

from ..core.numbering import GoshoNumber
from ..core.pdf_ops import StampStyle

SYMBOLS = ["甲", "乙", "丙", "弁", "職", "検"]


def _symbol_combo(current: str = "甲") -> QComboBox:
    cb = QComboBox()
    cb.setEditable(True)  # プルダウン+自由入力
    cb.addItems(SYMBOLS)
    cb.setCurrentText(current)
    return cb


class SettingsDialog(QDialog):
    """環境設定: スタンプ書式・向き・デフォルト位置(mm)・表記・テンプレート。"""

    def __init__(self, parent, style: StampStyle, use_dai: bool,
                 gosho_display: str, zero_pad: int, seq_prefix: bool, template_path: str):
        super().__init__(parent)
        self.setWindowTitle("環境設定")
        lay = QVBoxLayout(self)

        gb1 = QGroupBox("スタンプ")
        f1 = QFormLayout(gb1)
        self.rb_h = QRadioButton("横向き（横書き）")
        self.rb_v = QRadioButton("縦向き（縦書き）")
        (self.rb_v if style.vertical else self.rb_h).setChecked(True)
        hv = QHBoxLayout()
        hv.addWidget(self.rb_h)
        hv.addWidget(self.rb_v)
        f1.addRow("向き", hv)
        self.sp_right = QDoubleSpinBox()
        self.sp_right.setRange(0, 200)
        self.sp_right.setSuffix(" mm")
        self.sp_right.setValue(style.margin_right_mm)
        self.sp_top = QDoubleSpinBox()
        self.sp_top.setRange(0, 200)
        self.sp_top.setSuffix(" mm")
        self.sp_top.setValue(style.margin_top_mm)
        f1.addRow("デフォルト位置: 右端から", self.sp_right)
        f1.addRow("デフォルト位置: 上端から", self.sp_top)
        self.sp_size = QDoubleSpinBox()
        self.sp_size.setRange(6, 72)
        self.sp_size.setSuffix(" pt")
        self.sp_size.setValue(style.font_size)
        f1.addRow("フォントサイズ", self.sp_size)
        self.cb_color = QComboBox()
        self.cb_color.addItems(["赤", "黒"])
        self.cb_color.setCurrentIndex(0 if style.color[0] > 0.5 else 1)
        f1.addRow("文字色", self.cb_color)
        self.ck_frame = QCheckBox("角丸の枠を付ける")
        self.ck_frame.setChecked(style.frame)
        self.ck_bg = QCheckBox("背景を白で塗りつぶす（OFF=透過）")
        self.ck_bg.setChecked(style.white_bg)
        f1.addRow(self.ck_frame)
        f1.addRow(self.ck_bg)
        h = QHBoxLayout()
        self.ed_font = QLineEdit(style.font_file)
        self.ed_font.setPlaceholderText("空欄=自動（BIZ UDゴシック→游ゴシック等）")
        btn = QPushButton("参照…")
        btn.clicked.connect(self._pick_font)
        h.addWidget(self.ed_font)
        h.addWidget(btn)
        f1.addRow("フォントファイル", h)
        lay.addWidget(gb1)

        gb2 = QGroupBox("表記・出力")
        f2 = QFormLayout(gb2)
        self.ck_dai = QCheckBox("「第」を入れる（甲第1号証 / OFF: 甲1号証）")
        self.ck_dai.setChecked(use_dai)
        f2.addRow(self.ck_dai)
        self.cb_disp = QComboBox()
        self.cb_disp.addItems(["スタンプと同じ表記（甲第2号証の1）", "短縮表記（甲2-1）"])
        self.cb_disp.setCurrentIndex(0 if gosho_display == "stamp" else 1)
        f2.addRow("証拠説明書の号証欄", self.cb_disp)
        self.sp_pad = QSpinBox()
        self.sp_pad.setRange(0, 4)
        self.sp_pad.setValue(zero_pad)
        f2.addRow("短縮表記のゼロ埋め桁数（0=なし）", self.sp_pad)
        self.ck_seq = QCheckBox("zip内ファイル名に連番プレフィックスを付ける")
        self.ck_seq.setChecked(seq_prefix)
        f2.addRow(self.ck_seq)
        h2 = QHBoxLayout()
        self.ed_tpl = QLineEdit(template_path)
        btn2 = QPushButton("参照…")
        btn2.clicked.connect(self._pick_tpl)
        h2.addWidget(self.ed_tpl)
        h2.addWidget(btn2)
        f2.addRow("証拠説明書テンプレート(xlsx)", h2)
        lay.addWidget(gb2)

        bb = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        bb.accepted.connect(self.accept)
        bb.rejected.connect(self.reject)
        lay.addWidget(bb)

    def _pick_font(self):
        p, _ = QFileDialog.getOpenFileName(self, "フォント", "", "フォント (*.ttf *.ttc *.otf)")
        if p:
            self.ed_font.setText(p)

    def _pick_tpl(self):
        p, _ = QFileDialog.getOpenFileName(self, "テンプレート", "", "Excel (*.xlsx)")
        if p:
            self.ed_tpl.setText(p)

    def result_style(self, base: StampStyle) -> StampStyle:
        s = StampStyle.from_dict(base.to_dict())
        s.vertical = self.rb_v.isChecked()
        s.margin_right_mm = self.sp_right.value()
        s.margin_top_mm = self.sp_top.value()
        s.font_size = self.sp_size.value()
        s.color = (0.85, 0.0, 0.0) if self.cb_color.currentIndex() == 0 else (0.0, 0.0, 0.0)
        s.frame = self.ck_frame.isChecked()
        s.white_bg = self.ck_bg.isChecked()
        s.font_file = self.ed_font.text().strip()
        return s


class BatchNumberDialog(QDialog):
    """一括付番: 連番モード / 枝番モード。"""

    def __init__(self, parent, count: int):
        super().__init__(parent)
        self.setWindowTitle(f"一括付番（対象 {count} 件）")
        lay = QVBoxLayout(self)
        f = QFormLayout()
        self.cb_symbol = _symbol_combo()
        self.ed_sub = QLineEdit()
        self.ed_sub.setPlaceholderText("例: B（甲B第1号証）。通常は空欄")
        self.ed_sub.setMaximumWidth(120)
        f.addRow("記号", self.cb_symbol)
        f.addRow("補助記号", self.ed_sub)
        self.rb_seq = QRadioButton("連番を振る（開始番号から1ずつ）")
        self.rb_br = QRadioButton("同一号証番号に枝番を振る（の1, の2, …）")
        self.rb_seq.setChecked(True)
        lay.addLayout(f)
        lay.addWidget(self.rb_seq)
        h1 = QHBoxLayout()
        h1.addSpacing(24)
        h1.addWidget(QLabel("開始番号:"))
        self.sp_start = QSpinBox()
        self.sp_start.setRange(1, 9999)
        h1.addWidget(self.sp_start)
        h1.addStretch(1)
        lay.addLayout(h1)
        lay.addWidget(self.rb_br)
        h2 = QHBoxLayout()
        h2.addSpacing(24)
        h2.addWidget(QLabel("号証番号:"))
        self.sp_num = QSpinBox()
        self.sp_num.setRange(1, 9999)
        h2.addWidget(self.sp_num)
        h2.addWidget(QLabel("開始枝番:"))
        self.sp_branch = QSpinBox()
        self.sp_branch.setRange(1, 999)
        h2.addWidget(self.sp_branch)
        h2.addStretch(1)
        lay.addLayout(h2)
        bb = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        bb.accepted.connect(self.accept)
        bb.rejected.connect(self.reject)
        lay.addWidget(bb)


class GoshoEditDialog(QDialog):
    """1件分の号証を個別編集。"""

    def __init__(self, parent, g: GoshoNumber | None):
        super().__init__(parent)
        self.setWindowTitle("号証の編集")
        g = g or GoshoNumber()
        f = QFormLayout(self)
        self.cb_symbol = _symbol_combo(g.symbol)
        self.ed_sub = QLineEdit(g.sub_symbol)
        self.sp_num = QSpinBox()
        self.sp_num.setRange(1, 9999)
        self.sp_num.setValue(g.number)
        self.ck_branch = QCheckBox("枝番あり")
        self.sp_branch = QSpinBox()
        self.sp_branch.setRange(1, 999)
        if g.branch is not None:
            self.ck_branch.setChecked(True)
            self.sp_branch.setValue(g.branch)
        self.sp_branch.setEnabled(g.branch is not None)
        self.ck_branch.toggled.connect(self.sp_branch.setEnabled)
        f.addRow("記号", self.cb_symbol)
        f.addRow("補助記号", self.ed_sub)
        f.addRow("番号", self.sp_num)
        f.addRow(self.ck_branch, self.sp_branch)
        bb = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        bb.accepted.connect(self.accept)
        bb.rejected.connect(self.reject)
        f.addRow(bb)

    def result_gosho(self) -> GoshoNumber:
        return GoshoNumber(self.cb_symbol.currentText().strip() or "甲",
                           self.ed_sub.text().strip(), self.sp_num.value(),
                           self.sp_branch.value() if self.ck_branch.isChecked() else None)
