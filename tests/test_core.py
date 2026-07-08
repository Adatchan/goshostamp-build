"""コアロジックの受け入れテスト(要件定義書6章に対応)。"""
import io
import os
import sys
import zipfile

import fitz
import openpyxl
import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from goshostamp.core.numbering import GoshoNumber, assign_sequential, assign_branches, find_duplicates
from goshostamp.core.pdf_ops import (StampStyle, apply_page_ops, apply_redactions,
                                     stamp_pdf, measure_stamp, default_stamp_pos, MM_TO_PT)
from goshostamp.core.excel_out import ShokoRow, CaseHeader, write_shoko_setsumeisho, FIRST_DATA_ROW
from goshostamp.core.storage import (ProjectStore, CaseInfo, create_case_folder,
                                     load_case_info, list_projects, used_gosho_keys,
                                     EvidenceItem, ProjectLockedError)
from goshostamp.core.export import export_project, sanitize_filename

TEMPLATE = os.path.join(os.path.dirname(__file__), "..", "goshostamp", "resources",
                        "shouko_template.xlsx")

SECRET = "SECRET-1234-XYZ"


@pytest.fixture
def sample_pdf(tmp_path):
    """テキスト入り3ページPDF(2ページ目に機密文字列)。"""
    p = tmp_path / "src.pdf"
    doc = fitz.open()
    for i in range(3):
        page = doc.new_page(width=595, height=842)  # A4
        page.insert_text((72, 100), f"Page {i+1} public text", fontsize=12)
        if i == 1:
            page.insert_text((72, 200), SECRET, fontsize=12)
    doc.save(str(p))
    doc.close()
    return str(p)


# ---------------------------------------------------------------- 付番

def test_gosho_text_full_combination():
    """甲B第1号証の2 がスタンプ・短縮表記の双方で正しいこと。"""
    g = GoshoNumber("甲", "B", 1, 2)
    assert g.stamp_text(True) == "甲B第1号証の2"
    assert g.stamp_text(False) == "甲B1号証の2"
    assert g.short_text() == "甲B1-2"
    assert g.short_text(zero_pad=3) == "甲B001-2"


def test_sequential_and_branch():
    seq = assign_sequential(3, "乙", "", 4)
    assert [g.stamp_text() for g in seq] == ["乙第4号証", "乙第5号証", "乙第6号証"]
    br = assign_branches(2, "甲", "", 2)
    assert [g.stamp_text() for g in br] == ["甲第2号証の1", "甲第2号証の2"]
    assert not find_duplicates(br)  # 枝番違いは重複でない
    assert find_duplicates([GoshoNumber("甲", "", 1), GoshoNumber("甲", "", 1)])


# ---------------------------------------------------------------- ページ操作

def test_page_ops(sample_pdf, tmp_path):
    out = str(tmp_path / "ops.pdf")
    # 3ページ目削除、順序反転(1,0)、0ページ目を90度回転
    apply_page_ops(sample_pdf, out, page_order=[1, 0], rotations={0: 90})
    doc = fitz.open(out)
    assert doc.page_count == 2
    assert "Page 2" in doc[0].get_text()
    assert doc[1].rotation == 90
    doc.close()
    # 元ファイルは無変更
    doc = fitz.open(sample_pdf)
    assert doc.page_count == 3
    doc.close()


# ---------------------------------------------------------------- 墨消し(最重要)

def test_redaction_is_irreversible(sample_pdf, tmp_path):
    """墨消し後、対象文字列がテキスト抽出で一切取得できないこと。"""
    out = str(tmp_path / "red.pdf")
    apply_redactions(sample_pdf, out, {1: [(60, 185, 300, 215)]}, strip_metadata=True)
    doc = fitz.open(out)
    all_text = "".join(doc[i].get_text() for i in range(doc.page_count))
    assert SECRET not in all_text
    assert "Page 2" in all_text  # 領域外は残る
    # メタデータ除去
    assert not any((doc.metadata or {}).get(k) for k in ("author", "title", "producer", "creator"))
    doc.close()
    # 生バイト列にも残っていない(非圧縮の平文残留がないこと)
    raw = open(out, "rb").read()
    assert SECRET.encode() not in raw


def test_redaction_removes_image_pixels(tmp_path):
    """埋め込み画像に重なる墨消しで画像内容も破壊されること。"""
    src = str(tmp_path / "img.pdf")
    doc = fitz.open()
    page = doc.new_page(width=595, height=842)
    pm = fitz.Pixmap(fitz.csRGB, fitz.IRect(0, 0, 100, 100))
    pm.set_rect(pm.irect, (255, 0, 0))
    page.insert_image(fitz.Rect(100, 100, 200, 200), pixmap=pm)
    doc.save(src); doc.close()
    out = str(tmp_path / "img_red.pdf")
    apply_redactions(src, out, {0: [(120, 120, 180, 180)]})
    doc = fitz.open(out)
    pix = doc[0].get_pixmap(clip=fitz.Rect(140, 140, 160, 160))
    # 中心付近が黒(=元の赤ピクセルが破壊されている)
    px = pix.pixel(pix.width // 2, pix.height // 2)
    assert px[0] < 40 and px[1] < 40 and px[2] < 40
    doc.close()


# ---------------------------------------------------------------- スタンプ

def test_stamp_horizontal_position_10mm(sample_pdf, tmp_path):
    """右端10mm・上端10mm指定でスタンプ右上角が指定位置(±1pt)にあること。"""
    style = StampStyle(margin_right_mm=10, margin_top_mm=10)
    out = str(tmp_path / "st.pdf")
    stamp_pdf(sample_pdf, out, "甲第1号証", style)
    doc = fitz.open(out)
    page = doc[0]
    text = page.get_text()
    assert "甲第1号証" in text.replace("\n", "")
    w, h = measure_stamp("甲第1号証", style)
    x, y = default_stamp_pos(page.rect, "甲第1号証", style)
    assert abs((x + w) - (page.rect.width - 10 * MM_TO_PT)) < 0.5
    assert abs(y - 10 * MM_TO_PT) < 0.5
    # 描画位置の実測: スタンプ文字列のbboxが計算枠内にある
    hits = page.search_for("甲第1号証")
    assert hits and fitz.Rect(x, y, x + w, y + h).contains(hits[0])
    doc.close()


def test_stamp_vertical_upright(sample_pdf, tmp_path):
    """縦書きで各文字が正立して縦に積まれること(90度寝ていない)。"""
    style = StampStyle(vertical=True)
    out = str(tmp_path / "stv.pdf")
    stamp_pdf(sample_pdf, out, "甲B第3号証の2", style)
    doc = fitz.open(out)
    page = doc[0]
    # 抽出テキストに全文字が含まれる
    got = page.get_text().replace("\n", "")
    for ch in "甲B第3号証の2":
        assert ch in got
    # 各文字が縦方向に並び、dir=(1,0)=正立(回転していない)
    spans = []
    for b in page.get_text("dict")["blocks"]:
        for l in b.get("lines", []):
            spans.extend((l["dir"], s["bbox"]) for s in l["spans"])
    stamp_spans = [(d, bb) for d, bb in spans if bb[1] < 200 and bb[0] > 300]
    assert all(abs(d[0] - 1) < 0.01 and abs(d[1]) < 0.01 for d, _ in stamp_spans)
    ys = sorted(bb[1] for _, bb in stamp_spans)
    assert ys == sorted(set(ys)) and len(ys) >= 8  # 一字ずつ別の高さ=縦積み
    doc.close()


def test_stamp_font_embedded(sample_pdf, tmp_path):
    out = str(tmp_path / "stf.pdf")
    stamp_pdf(sample_pdf, out, "甲第1号証", StampStyle())
    doc = fitz.open(out)
    fonts = doc.get_page_fonts(0)
    # スタンプ用フォントがサブセット埋め込みされている
    assert any(f[4] == "JPSTAMP" and f[1] != "n/a" for f in fonts)  # 埋め込み済み(ext有り)
    doc.close()


# ---------------------------------------------------------------- Excel

def test_excel_output_and_row_expansion(tmp_path):
    rows = [ShokoRow(gosho=f"甲第{i+1}号証", hyomoku=f"書証{i+1}", date="R5.10.1",
                     author="原告", purpose="事実" + "あ" * 30, note="紙を電子化")
            for i in range(20)]  # テンプレ既定13行を超過させる
    out = str(tmp_path / "shoko.xlsx")
    header = CaseHeader(court_case_line="岡山地方裁判所　令和8年(ワ)第123号",
                        title_number="1", submit_date="令和8年7月10日", party="原告　山田太郎")
    write_shoko_setsumeisho(TEMPLATE, out, rows, header)
    wb = openpyxl.load_workbook(out)
    ws = wb["【ひな型】証拠説明書"]
    assert ws["A3"].value == "岡山地方裁判所　令和8年(ワ)第123号"
    assert "（１）" in ws["A5"].value or "（1）" in ws["A5"].value
    r_last = FIRST_DATA_ROW + 19
    assert ws.cell(row=r_last, column=1).value == "甲第20号証"
    # 作成年月日がテキストのまま(日付型に化けない)
    c = ws.cell(row=FIRST_DATA_ROW, column=3)
    assert c.value == "R5.10.1" and c.number_format == "@"
    # 追加行に罫線が引き継がれている
    assert ws.cell(row=r_last, column=2).border.top.style is not None
    wb.close()


# ---------------------------------------------------------------- ファイル名

def test_sanitize_filename():
    s, rep = sanitize_filename('契約書<最終版>/控え\nコピー')
    assert rep and "<" not in s and "/" not in s and "\n" not in s
    assert s == "契約書＜最終版＞／控え コピー"


# ---------------------------------------------------------------- 統合(事件→プロジェクト→出力)

def test_full_export_pipeline(sample_pdf, tmp_path):
    case_dir = str(tmp_path / "令和8年ワ123号")
    create_case_folder(case_dir, CaseInfo(case_name="テスト事件", court="岡山地方裁判所",
                                          case_number="令和8年(ワ)第123号",
                                          party="原告", party_name="山田太郎"))
    store = ProjectStore(case_dir, "第1回提出分")
    data = store.create()
    store.acquire_lock()

    rel = store.import_pdf(sample_pdf)
    item = EvidenceItem(source_path=rel, original_name="src.pdf", page_count=3,
                        gosho=GoshoNumber("甲", "B", 1, 2).to_dict(),
                        hyomoku="売買契約書　原本", created_date="R5.10.1",
                        author="原告・被告", purpose="契約締結の事実",
                        redactions={"1": [[60, 185, 300, 215]]},
                        page_order=[0, 1], rotations={"0": 90})
    from dataclasses import asdict
    data.items = [asdict(item)]
    data.title_number = "1"
    store.save(data)

    res = export_project(store, data, load_case_info(case_dir), TEMPLATE,
                         submit_date="令和8年7月10日")
    assert os.path.exists(res.zip_path) and os.path.exists(res.xlsx_path)

    with zipfile.ZipFile(res.zip_path) as zf:
        names = zf.namelist()
        assert names == ["甲B第1号証の2 売買契約書　原本.pdf"]
        # UTF-8フラグ
        assert zf.infolist()[0].flag_bits & 0x800
        pdf_bytes = zf.read(names[0])
    doc = fitz.open(stream=pdf_bytes, filetype="pdf")
    assert doc.page_count == 2          # 3ページ目削除
    assert doc[0].rotation == 90        # 回転
    all_text = "".join(doc[i].get_text() for i in range(2))
    assert SECRET not in all_text       # 墨消し
    assert "甲B第1号証の2" in all_text.replace("\n", "")  # スタンプ
    doc.close()
    assert SECRET.encode() not in pdf_bytes

    # 証拠説明書
    wb = openpyxl.load_workbook(res.xlsx_path)
    ws = wb.worksheets[0]
    assert ws.cell(row=FIRST_DATA_ROW, column=1).value == "甲B第1号証の2"
    wb.close()

    # 再出力で上書きされない
    res2 = export_project(store, data, load_case_info(case_dir), TEMPLATE)
    assert res2.zip_path != res.zip_path or "(2)" in res2.zip_path

    # 号証重複警告(他プロジェクト)
    keys = used_gosho_keys(case_dir, exclude_project="第2回提出分")
    assert GoshoNumber("甲", "B", 1, 2).key() in keys

    # 排他制御
    store2 = ProjectStore(case_dir, "第1回提出分")
    with pytest.raises(ProjectLockedError):
        store2.acquire_lock()
    store.release_lock()

    # プロジェクト一覧・復元
    assert list_projects(case_dir)[0]["count"] == 1
    reloaded = ProjectStore(case_dir, "第1回提出分").load()
    assert reloaded.items[0]["hyomoku"] == "売買契約書　原本"


def test_redaction_on_rotated_page(sample_pdf, tmp_path):
    """回転編集したページに表示座標で墨消し指定しても正しく消えること(編集画面の座標規約)。"""
    rotated = str(tmp_path / "rot.pdf")
    apply_page_ops(sample_pdf, rotated, rotations={1: 90})
    d = fitz.open(rotated)
    rect = d[1].search_for(SECRET)[0]  # 回転後の表示座標
    d.close()
    out = str(tmp_path / "rot_red.pdf")
    apply_redactions(rotated, out, {1: [(rect.x0 - 2, rect.y0 - 2, rect.x1 + 2, rect.y1 + 2)]})
    d = fitz.open(out)
    assert SECRET not in "".join(d[i].get_text() for i in range(d.page_count))
    d.close()
