"""出力パイプライン: 編集適用 → 墨消し → スタンプ → zip、および証拠説明書xlsx。

- 出力先はプロジェクトの output/ 固定。過去の出力は上書きせずタイムスタンプ別名。
- zip内ファイル名: 「{号証} {標目}.pdf」(半角スペース区切り)。禁止文字は全角置換。
- zipはUTF-8フラグ付き(zipfileは標準でUTF-8フラグを立てる)。
- 一時ファイルは finally で確実に削除。
"""
from __future__ import annotations

import os
import shutil
import tempfile
import time
import zipfile
from dataclasses import dataclass
from typing import Callable, Optional

from .numbering import GoshoNumber
from .pdf_ops import StampStyle, apply_page_ops, apply_redactions, stamp_pdf
from .excel_out import ShokoRow, CaseHeader, write_shoko_setsumeisho
from .storage import ProjectStore, ProjectData, EvidenceItem, CaseInfo

_FORBIDDEN = {'\\': '＼', '/': '／', ':': '：', '*': '＊', '?': '？',
              '"': '＂', '<': '＜', '>': '＞', '|': '｜'}


def sanitize_filename(name: str) -> tuple[str, bool]:
    """禁止文字を全角に置換。改行は半角スペースに。置換有無も返す。"""
    replaced = False
    out = []
    for ch in name.replace("\r\n", " ").replace("\n", " ").replace("\r", " "):
        if ch in _FORBIDDEN:
            out.append(_FORBIDDEN[ch])
            replaced = True
        else:
            out.append(ch)
    return "".join(out).strip(), replaced


@dataclass
class ExportResult:
    zip_path: str = ""
    xlsx_path: str = ""
    warnings: list = None


def _process_item(store: ProjectStore, item: EvidenceItem, style: StampStyle,
                  use_dai: bool, tmpdir: str) -> str:
    """1件の書証にページ編集→墨消し→スタンプを適用し、一時ファイルパスを返す。"""
    src = store.abs_source(item.source_path)
    cur = src
    pw = item.password

    idx_map = None  # 元ページindex → ページ操作後index
    if item.page_order is not None or item.rotations:
        nxt = os.path.join(tmpdir, f"{item.id}_pg.pdf")
        rot = {int(k): v for k, v in (item.rotations or {}).items()}
        apply_page_ops(cur, nxt, item.page_order, rot, password=pw)
        if item.page_order is not None:
            idx_map = {orig: i for i, orig in enumerate(item.page_order)}
        cur, pw = nxt, ""

    if item.redactions:
        nxt = os.path.join(tmpdir, f"{item.id}_rd.pdf")
        red = {}
        for k, v in item.redactions.items():
            orig = int(k)
            if idx_map is not None:
                if orig not in idx_map:
                    continue  # 削除されたページの墨消し指定は無視
                orig = idx_map[orig]
            red[orig] = [tuple(r) for r in v]
        if red:
            apply_redactions(cur, nxt, red, strip_metadata=item.strip_metadata, password=pw)
            cur, pw = nxt, ""

    g = item.gosho_number()
    text = g.stamp_text(use_dai)
    out = os.path.join(tmpdir, f"{item.id}_st.pdf")
    pos = tuple(item.stamp_pos) if item.stamp_pos else None
    stamp_pdf(cur, out, text, style, pos=pos, password=pw)
    return out


def export_project(store: ProjectStore, data: ProjectData, case: CaseInfo,
                   template_path: str,
                   selected_ids: Optional[set] = None,
                   make_xlsx: bool = True,
                   submit_date: str = "",
                   progress: Optional[Callable[[int, int, str], None]] = None) -> ExportResult:
    """プロジェクトを出力する。selected_ids=None なら全件。"""
    items = [EvidenceItem(**it) if isinstance(it, dict) else it for it in data.items]
    if selected_ids is not None:
        items = [it for it in items if it.id in selected_ids]
    if not items:
        raise ValueError("出力対象がありません")
    missing = [it.original_name for it in items if not it.gosho]
    if missing:
        raise ValueError("号証が未入力のファイルがあります: " + ", ".join(missing))

    style = StampStyle.from_dict(data.stamp_style)
    ts = time.strftime("%Y%m%d_%H%M")
    os.makedirs(store.output_dir, exist_ok=True)
    zip_path = _unique(os.path.join(store.output_dir, f"{data.name}_書証_{ts}.zip"))
    warnings: list[str] = []

    tmpdir = tempfile.mkdtemp(prefix="goshostamp_")
    try:
        with zipfile.ZipFile(zip_path, "w", zipfile.ZIP_DEFLATED) as zf:
            for i, item in enumerate(items):
                if progress:
                    progress(i, len(items), item.original_name)
                pdf = _process_item(store, item, style, data.use_dai, tmpdir)
                g = item.gosho_number()
                base, rep = sanitize_filename(f"{g.stamp_text(data.use_dai)} {item.hyomoku}".strip())
                if rep:
                    warnings.append(f"ファイル名の禁止文字を全角に置換しました: {base}")
                prefix = f"{i+1:03d}_" if data.seq_prefix else ""
                zf.write(pdf, f"{prefix}{base}.pdf")
            if progress:
                progress(len(items), len(items), "zip作成完了")
    finally:
        shutil.rmtree(tmpdir, ignore_errors=True)  # 一時ファイルの確実な削除(機密保護)

    xlsx_path = ""
    if make_xlsx:
        rows = []
        for item in items:
            g = item.gosho_number()
            gtxt = (g.stamp_text(data.use_dai) if data.gosho_display == "stamp"
                    else g.short_text(data.zero_pad))
            rows.append(ShokoRow(gosho=gtxt, hyomoku=item.hyomoku, date=item.created_date,
                                 author=item.author, purpose=item.purpose, note=item.note))
        header = CaseHeader(
            court_case_line=f"{case.court}　{case.case_number}".strip("　"),
            title_number=data.title_number, submit_date=submit_date,
            party=f"{case.party}　{case.party_name}".strip("　"))
        xlsx_path = _unique(os.path.join(store.output_dir, f"{data.name}_証拠説明書_{ts}.xlsx"))
        write_shoko_setsumeisho(template_path, xlsx_path, rows, header)

    return ExportResult(zip_path=zip_path, xlsx_path=xlsx_path, warnings=warnings)


def _unique(path: str) -> str:
    """既存ファイルを上書きしない(誤って提出済みファイルを消さないため)。"""
    if not os.path.exists(path):
        return path
    root, ext = os.path.splitext(path)
    n = 2
    while os.path.exists(f"{root}({n}){ext}"):
        n += 1
    return f"{root}({n}){ext}"
