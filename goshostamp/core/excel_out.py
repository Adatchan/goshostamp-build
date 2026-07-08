"""証拠説明書(Excel)出力モジュール。

裁判所配布のmints対応ひな型(同梱 resources/shouko_template.xlsx)に準拠。
- ひな型シート「【ひな型】証拠説明書」: 11行目ヘッダ、12行目以降データ行
  A=号証, B=標目, C=作成年月日, D=作成者, E=立証趣旨, G=備考
- テンプレート差し替え可(環境設定で自事務所テンプレートを登録)
- 書式(罫線・行高)を維持したまま行不足時は自動追加
"""
from __future__ import annotations

import copy
from dataclasses import dataclass
from typing import Optional

import openpyxl
from openpyxl.utils import get_column_letter

TEMPLATE_SHEET = "【ひな型】証拠説明書"
HEADER_ROW = 11
FIRST_DATA_ROW = 12
COLS = {"gosho": 1, "hyomoku": 2, "date": 3, "author": 4, "purpose": 5, "note": 7}
PREFERRED_FONT = "BIZ UDゴシック"


@dataclass
class ShokoRow:
    gosho: str
    hyomoku: str = ""
    date: str = ""
    author: str = ""
    purpose: str = ""
    note: str = ""


@dataclass
class CaseHeader:
    court_case_line: str = ""   # 例: 岡山地方裁判所 令和8年(ワ)第123号
    title_number: str = ""      # 「証 拠 説 明 書(1)」の1
    submit_date: str = ""       # 例: 令和8年7月10日
    party: str = ""             # 例: 原告 / 被告 の別または当事者名


def _copy_row_style(ws, src_row: int, dst_row: int, max_col: int = 8) -> None:
    ws.row_dimensions[dst_row].height = ws.row_dimensions[src_row].height
    for col in range(1, max_col + 1):
        s = ws.cell(row=src_row, column=col)
        d = ws.cell(row=dst_row, column=col)
        if s.has_style:
            d.font = copy.copy(s.font)
            d.border = copy.copy(s.border)
            d.fill = copy.copy(s.fill)
            d.alignment = copy.copy(s.alignment)
            d.number_format = s.number_format


def _template_data_rows(ws) -> int:
    """テンプレートに用意されているデータ行数を数える(C列プレースホルダ「 ・ ・」基準)。"""
    n = 0
    r = FIRST_DATA_ROW
    while r <= ws.max_row:
        c = ws.cell(row=r, column=COLS["date"]).value
        if isinstance(c, str) and "・" in c:
            n += 1
            r += 1
        else:
            break
    return max(n, 1)


def write_shoko_setsumeisho(template_path: str, out_path: str,
                            rows: list[ShokoRow],
                            header: Optional[CaseHeader] = None,
                            sheet_name: str = TEMPLATE_SHEET) -> None:
    wb = openpyxl.load_workbook(template_path)
    ws = wb[sheet_name] if sheet_name in wb.sheetnames else wb.worksheets[0]

    # ヘッダ部(値が指定された場合のみ上書き。空はテンプレート初期値を残す)
    if header:
        if header.court_case_line:
            ws["A3"] = header.court_case_line
        if header.title_number:
            ws["A5"] = f"証  拠  説  明  書（{header.title_number}）"
        if header.submit_date:
            ws["F6"] = f"　　{header.submit_date}　　"
        if header.party:
            ws["D8"] = header.party

    avail = _template_data_rows(ws)
    need = len(rows)
    # 行不足なら最終データ行の書式をコピーして挿入
    if need > avail:
        last = FIRST_DATA_ROW + avail - 1
        ws.insert_rows(last + 1, amount=need - avail)
        for i in range(need - avail):
            _copy_row_style(ws, last, last + 1 + i)

    for i, row in enumerate(rows):
        r = FIRST_DATA_ROW + i
        ws.cell(row=r, column=COLS["gosho"], value=row.gosho)
        ws.cell(row=r, column=COLS["hyomoku"], value=row.hyomoku)
        # 作成年月日はテキストとして書き込む(日付型自動変換で表記が変わるのを防止)
        c = ws.cell(row=r, column=COLS["date"])
        c.value = row.date
        c.number_format = "@"
        ws.cell(row=r, column=COLS["author"], value=row.author)
        ws.cell(row=r, column=COLS["purpose"], value=row.purpose)
        ws.cell(row=r, column=COLS["note"], value=row.note)

    # 未使用の残余データ行はプレースホルダ「 ・ ・」のまま残す(手書き追記用)
    wb.save(out_path)
    wb.close()
