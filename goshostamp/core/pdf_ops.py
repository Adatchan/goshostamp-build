"""PDF処理モジュール。

- ページの並べ替え・削除・回転
- 復元不可能な墨消し(PyMuPDF redaction: add_redact_annot -> apply_redactions)
- 号証スタンプの描画(横書き/縦書き、mm指定位置、フォント埋め込み)

すべて非破壊: 入力ファイルは読み取り専用で開き、出力は常に新規ファイル。
座標系: PyMuPDF はページ左上原点・ポイント単位(回転考慮済みの page.rect)。
"""
from __future__ import annotations

import os
from dataclasses import dataclass, field, asdict
from typing import Optional

import fitz  # PyMuPDF

MM_TO_PT = 72.0 / 25.4  # 1mm = 2.8346pt

# 縦書き時に正立のまま縦に積む文字(数字・英字は回転させない=一字ずつ正立)
# 長音記号などの回転が必要な文字は号証文字列には通常現れないため、全文字正立で積む。


@dataclass
class StampStyle:
    """スタンプ書式設定。環境設定で保存される。"""
    vertical: bool = False            # False=横書き(デフォルト), True=縦書き
    font_size: float = 14.0           # pt
    color: tuple = (0.85, 0.0, 0.0)   # RGB 0-1。デフォルト赤
    frame: bool = True                # 角丸枠
    white_bg: bool = True             # 背景白塗り(False=透過)
    margin_right_mm: float = 10.0     # 右端からの距離(外接矩形右上角まで)
    margin_top_mm: float = 10.0       # 上端からの距離
    font_file: str = ""               # フォントファイルパス(空=自動検出)
    padding_pt: float = 4.0           # 枠と文字の内側余白
    frame_radius_pt: float = 3.0      # 角丸半径
    frame_width_pt: float = 1.2       # 枠線太さ

    def to_dict(self) -> dict:
        d = asdict(self)
        d["color"] = list(self.color)
        return d

    @classmethod
    def from_dict(cls, d: dict) -> "StampStyle":
        obj = cls()
        for k, v in d.items():
            if hasattr(obj, k):
                setattr(obj, k, tuple(v) if k == "color" else v)
        return obj


# ---------------------------------------------------------------- フォント

_FONT_CANDIDATES = [
    # BIZ UDゴシック優先、なければ游ゴシック等へフォールバック
    r"C:\Windows\Fonts\BIZ-UDGothicR.ttc",
    r"C:\Windows\Fonts\BIZ-UDGothicB.ttc",
    r"C:\Windows\Fonts\YuGothM.ttc",
    r"C:\Windows\Fonts\YuGothR.ttc",
    r"C:\Windows\Fonts\meiryo.ttc",
    r"C:\Windows\Fonts\msgothic.ttc",
    # 開発・テスト環境(Linux)用フォールバック
    "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc",
    "/usr/share/fonts/truetype/noto/NotoSansCJK-Regular.ttc",
]


def find_japanese_font(preferred: str = "") -> str:
    """使用する日本語フォントファイルを探す。見つからなければ空文字(CJK内蔵フォント使用)。"""
    if preferred and os.path.exists(preferred):
        return preferred
    for p in _FONT_CANDIDATES:
        if os.path.exists(p):
            return p
    return ""


def _insert_font(page: fitz.Page, font_file: str) -> str:
    """ページにフォントを登録し fontname を返す。ファイルが無ければ PyMuPDF 内蔵CJK。"""
    if font_file:
        page.insert_font(fontname="JPSTAMP", fontfile=font_file)
        return "JPSTAMP"
    page.insert_font(fontname="japan", fontname_out=None) if False else None
    # 内蔵CJKフォント(埋め込みはビルド時にフォント同梱を必須とするため通常ここには来ない)
    return "japan"


def _measure_font(font_file: str) -> fitz.Font:
    return fitz.Font(fontfile=font_file) if font_file else fitz.Font("japan")


# ---------------------------------------------------------------- ページ操作

def apply_page_ops(src_path: str, dst_path: str,
                   page_order: Optional[list[int]] = None,
                   rotations: Optional[dict[int, int]] = None,
                   password: str = "") -> None:
    """並べ替え・削除・回転を適用して新規PDFを書き出す。

    page_order: 残すページの元インデックス列(0始まり)。省略時は全ページ元順。
                削除は order から除外することで表現する。
    rotations: {元ページindex: 加算回転角(90の倍数)}
    """
    doc = fitz.open(src_path)
    if doc.needs_pass:
        if not doc.authenticate(password):
            doc.close()
            raise PermissionError("パスワードが違います")
    if page_order is not None:
        doc.select(page_order)
        idx_map = {orig: i for i, orig in enumerate(page_order)}
    else:
        idx_map = {i: i for i in range(doc.page_count)}
    if rotations:
        for orig_idx, add in rotations.items():
            if orig_idx in idx_map:
                pg = doc[idx_map[orig_idx]]
                pg.set_rotation((pg.rotation + add) % 360)
    doc.save(dst_path, garbage=3, deflate=True)
    doc.close()


# ---------------------------------------------------------------- 墨消し

def apply_redactions(src_path: str, dst_path: str,
                     redactions: dict[int, list[tuple[float, float, float, float]]],
                     strip_metadata: bool = True,
                     password: str = "") -> None:
    """復元不可能な墨消しを適用して新規PDFを書き出す。

    redactions: {ページindex(0始まり): [(x0,y0,x1,y1), ...]}  座標はpt・回転考慮後のページ座標。
    実装はオーバーレイではなく、テキスト・画像・注釈をコンテンツから物理削除する
    PyMuPDF の redaction (add_redact_annot -> apply_redactions) を使用する。
    """
    doc = fitz.open(src_path)
    if doc.needs_pass:
        if not doc.authenticate(password):
            doc.close()
            raise PermissionError("パスワードが違います")
    for pno, rects in redactions.items():
        page = doc[pno]
        for r in rects:
            page.add_redact_annot(fitz.Rect(*r), fill=(0, 0, 0))
        # images=2: 領域内の画像ピクセルも消去(重なった埋め込み画像の該当部分を破壊)
        page.apply_redactions(images=fitz.PDF_REDACT_IMAGE_PIXELS)
    if strip_metadata:
        doc.set_metadata({})
        doc.del_xml_metadata()
    doc.save(dst_path, garbage=4, deflate=True)
    doc.close()


# ---------------------------------------------------------------- スタンプ

def measure_stamp(text: str, style: StampStyle) -> tuple[float, float]:
    """スタンプ外接矩形(枠含む)の幅・高さ(pt)を返す。"""
    font_file = find_japanese_font(style.font_file)
    font = _measure_font(font_file)
    fs = style.font_size
    pad = style.padding_pt
    asc, dsc = font.ascender, abs(font.descender)
    line_h = fs * (asc + dsc)
    if not style.vertical:
        w = font.text_length(text, fontsize=fs)
        return (w + pad * 2, line_h + pad * 2)
    else:
        # 縦書き: 全字正立で縦に積む。幅=最大字幅、高さ=字数×行送り
        max_w = max(font.text_length(ch, fontsize=fs) for ch in text)
        return (max(max_w, fs) + pad * 2, line_h * len(text) + pad * 2)


def default_stamp_pos(page_rect: fitz.Rect, text: str, style: StampStyle) -> tuple[float, float]:
    """デフォルト位置(外接矩形の左上座標)を返す。基準は右上、右端/上端からのmm指定。"""
    w, h = measure_stamp(text, style)
    x = page_rect.width - style.margin_right_mm * MM_TO_PT - w
    y = style.margin_top_mm * MM_TO_PT
    return (x, y)


def draw_stamp(page: fitz.Page, text: str, style: StampStyle,
               pos: Optional[tuple[float, float]] = None) -> fitz.Rect:
    """1ページにスタンプを描画する。pos=外接矩形左上(pt)。Noneならデフォルト位置。

    ページの回転(rotation)があっても見た目どおりの位置に描くため、
    morph/rotate対応の座標変換は page.derotation_matrix を用いる。
    """
    font_file = find_japanese_font(style.font_file)
    font = _measure_font(font_file)
    fontname = "JPSTAMP" if font_file else "japan"
    if font_file:
        page.insert_font(fontname=fontname, fontfile=font_file)

    rect_vis = page.rect  # 回転考慮後の可視サイズ
    if pos is None:
        pos = default_stamp_pos(rect_vis, text, style)
    w, h = measure_stamp(text, style)
    box = fitz.Rect(pos[0], pos[1], pos[0] + w, pos[1] + h)

    # ページ回転対応: 可視座標で計算し、描画時に生座標へ変換。文字は回転分rotateして正立させる
    derot = page.derotation_matrix
    rot = page.rotation

    def _pt(x, y):
        p = fitz.Point(x, y) * derot
        return (p.x, p.y)

    shape = page.new_shape()
    raw_box = fitz.Rect(box * derot)  # 正規化される
    radius = style.frame_radius_pt / min(raw_box.width, raw_box.height)
    # 背景
    if style.white_bg:
        shape.draw_rect(raw_box, radius=radius if style.frame else 0)
        shape.finish(color=None, fill=(1, 1, 1))
    # 枠(角丸)
    if style.frame:
        shape.draw_rect(raw_box, radius=radius)
        shape.finish(color=style.color, fill=None, width=style.frame_width_pt)

    fs = style.font_size
    pad = style.padding_pt
    asc = font.ascender
    dsc = abs(font.descender)
    line_h = fs * (asc + dsc)

    if not style.vertical:
        baseline_y = box.y0 + pad + fs * asc
        shape.insert_text(_pt(box.x0 + pad, baseline_y), text,
                          fontname=fontname, fontfile=font_file or None,
                          fontsize=fs, color=style.color, rotate=rot)
    else:
        # 縦書き: 一字ずつ正立で中央揃えに縦積み(数字・英字も回転させない)
        cx = (box.x0 + box.x1) / 2
        y = box.y0 + pad
        for ch in text:
            cw = font.text_length(ch, fontsize=fs)
            baseline_y = y + fs * asc
            shape.insert_text(_pt(cx - cw / 2, baseline_y), ch,
                              fontname=fontname, fontfile=font_file or None,
                              fontsize=fs, color=style.color, rotate=rot)
            y += line_h
    shape.commit()
    return box


def stamp_pdf(src_path: str, dst_path: str, text: str, style: StampStyle,
              pos: Optional[tuple[float, float]] = None, password: str = "") -> None:
    """1ページ目にスタンプを押した新規PDFを書き出す(フォント埋め込み)。"""
    doc = fitz.open(src_path)
    if doc.needs_pass:
        if not doc.authenticate(password):
            doc.close()
            raise PermissionError("パスワードが違います")
    draw_stamp(doc[0], text, style, pos)
    try:
        doc.subset_fonts()  # サブセット化(TTC等で失敗しても完全埋め込みのまま続行)
    except Exception:
        pass
    doc.save(dst_path, garbage=3, deflate=True)
    doc.close()


def render_page_preview(pdf_path: str, page_index: int = 0, dpi: int = 110,
                        password: str = "") -> bytes:
    """プレビュー用にページをPNGバイト列でレンダリング。"""
    doc = fitz.open(pdf_path)
    if doc.needs_pass:
        doc.authenticate(password)
    pix = doc[page_index].get_pixmap(dpi=dpi)
    data = pix.tobytes("png")
    doc.close()
    return data
