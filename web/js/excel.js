// 証拠説明書(Excel)出力（Python版 excel_out.py と同等）
// 裁判所配布のmints対応ひな型を、XMLを直接書き換えて書式を完全に維持したまま埋める。
//   ひな型シート「【ひな型】証拠説明書」: 11行目ヘッダ、12行目以降データ行
//   A=号証, B=標目, C=作成年月日, D=作成者, E=立証趣旨(E:F結合), G=備考
// JSZip は引数で受け取る(ブラウザ/Node 両対応)。

export const TEMPLATE_SHEET = "【ひな型】証拠説明書";
const FIRST_DATA_ROW = 12;
const COLS = { gosho: "A", hyomoku: "B", date: "C", author: "D", purpose: "E", note: "G" };

const esc = (s) => String(s).replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;").replace(/"/g, "&quot;");
const unesc = (s) => s.replace(/&lt;/g, "<").replace(/&gt;/g, ">").replace(/&quot;/g, '"').replace(/&apos;/g, "'").replace(/&amp;/g, "&");
const colNum = (c) => [...c].reduce((n, ch) => n * 26 + ch.charCodeAt(0) - 64, 0);

function rowRegex(r) {
  return new RegExp(`<row r="${r}"(?:\\s[^>]*)?(?:/>|>[\\s\\S]*?</row>)`);
}

function sharedStrings(xml) {
  if (!xml) return [];
  return [...xml.matchAll(/<si>([\s\S]*?)<\/si>/g)].map((m) =>
    unesc([...m[1].matchAll(/<t(?:\s[^>]*)?>([\s\S]*?)<\/t>/g)].map((t) => t[1]).join("")));
}

function getCellText(sheet, ref, sst) {
  const m = sheet.match(new RegExp(`<c r="${ref}"([^>]*?)(?:/>|>([\\s\\S]*?)</c>)`));
  if (!m || !m[2]) return null;
  if (/t="s"/.test(m[1])) {
    const v = m[2].match(/<v>(\d+)<\/v>/);
    return v ? sst[Number(v[1])] : null;
  }
  const t = [...m[2].matchAll(/<t(?:\s[^>]*)?>([\s\S]*?)<\/t>/g)].map((x) => x[1]).join("");
  return t ? unesc(t) : (m[2].match(/<v>([\s\S]*?)<\/v>/) || [])[1] ?? null;
}

/** セルに文字列(インライン文字列=テキスト扱い)を設定。スタイル(s)は維持。 */
function setCell(sheet, ref, text) {
  const r = Number(ref.match(/\d+/)[0]);
  const col = ref.match(/[A-Z]+/)[0];
  const cellRe = new RegExp(`<c r="${ref}"([^>]*?)(?:/>|>[\\s\\S]*?</c>)`);
  const build = (attrs) => {
    const s = (attrs.match(/\ss="\d+"/) || [""])[0];
    if (text === "" || text == null) return `<c r="${ref}"${s}/>`;
    return `<c r="${ref}"${s} t="inlineStr"><is><t xml:space="preserve">${esc(text)}</t></is></c>`;
  };
  if (cellRe.test(sheet)) return sheet.replace(cellRe, (_, a) => build(a));
  // セルが無い → 行内の列順に挿入
  const rr = rowRegex(r);
  let m = sheet.match(rr);
  if (!m) {
    // 行が無い → 行番号順に挿入
    const rows = [...sheet.matchAll(/<row r="(\d+)"/g)];
    const after = rows.find((x) => Number(x[1]) > r);
    const newRow = `<row r="${r}">${build("")}</row>`;
    if (after) return sheet.slice(0, after.index) + newRow + sheet.slice(after.index);
    return sheet.replace("</sheetData>", newRow + "</sheetData>");
  }
  let row = m[0];
  if (row.endsWith("/>")) row = row.slice(0, -2) + "></row>";
  const cells = [...row.matchAll(/<c r="([A-Z]+)\d+"/g)];
  const next = cells.find((x) => colNum(x[1]) > colNum(col));
  const cellXml = build("");
  row = next ? row.slice(0, next.index) + cellXml + row.slice(next.index) : row.replace("</row>", cellXml + "</row>");
  return sheet.replace(rr, row);
}

function shiftRef(ref, from, n) {
  return ref.replace(/([A-Z]+)(\d+)/g, (_, c, r) => (Number(r) >= from ? `${c}${Number(r) + n}` : `${c}${r}`));
}

/** last 行の直後に、last 行の書式を複製した行を n 行挿入する。後続行・結合セルはずらす。 */
function insertRowsAfter(sheet, last, n) {
  const from = last + 1;
  // 後続行を下へ(大きい行番号から)
  const rows = [...sheet.matchAll(/<row r="(\d+)"/g)].map((m) => Number(m[1])).filter((r) => r >= from).sort((a, b) => b - a);
  for (const r of rows) {
    sheet = sheet.replace(rowRegex(r), (x) =>
      x.replace(`<row r="${r}"`, `<row r="${r + n}"`).replace(/<c r="([A-Z]+)(\d+)"/g, (_, c) => `<c r="${c}${r + n}"`));
  }
  const tpl = sheet.match(rowRegex(last))[0];
  let add = "";
  for (let i = 1; i <= n; i++) {
    const r = last + i;
    add += tpl.replace(`<row r="${last}"`, `<row r="${r}"`).replace(/<c r="([A-Z]+)\d+"/g, (_, c) => `<c r="${c}${r}"`);
  }
  sheet = sheet.replace(tpl, tpl + add);
  // 結合セル
  sheet = sheet.replace(/<mergeCell ref="([^"]+)"\/>/g, (_, ref) => `<mergeCell ref="${shiftRef(ref, from, n)}"/>`);
  const lastMerges = [...sheet.matchAll(/<mergeCell ref="([A-Z]+)(\d+):([A-Z]+)(\d+)"\/>/g)]
    .filter((m) => Number(m[2]) === last && Number(m[4]) === last);
  let extra = "";
  for (let i = 1; i <= n; i++) for (const m of lastMerges) extra += `<mergeCell ref="${m[1]}${last + i}:${m[3]}${last + i}"/>`;
  sheet = sheet.replace("</mergeCells>", extra + "</mergeCells>");
  sheet = sheet.replace(/<mergeCells count="\d+">/, () => `<mergeCells count="${(sheet.match(/<mergeCell ref=/g) || []).length}">`);
  sheet = sheet.replace(/<dimension ref="([^"]+)"\/>/, (_, ref) => `<dimension ref="${shiftRef(ref, from, n)}"/>`);
  return sheet;
}

/**
 * @param JSZip JSZip コンストラクタ
 * @param templateBytes ひな型xlsx (ArrayBuffer/Uint8Array)
 * @param rows [{gosho, hyomoku, date, author, purpose, note}]
 * @param header {court_case_line, title_number, submit_date, party}
 * @returns Uint8Array (xlsx)
 */
export async function writeShokoSetsumeisho(JSZip, templateBytes, rows, header = null) {
  const zip = await JSZip.loadAsync(templateBytes);
  let wbXml = await zip.file("xl/workbook.xml").async("string");
  const rels = await zip.file("xl/_rels/workbook.xml.rels").async("string");
  const sheets = [...wbXml.matchAll(/<sheet name="([^"]+)" sheetId="\d+" r:id="([^"]+)"\/>/g)];
  const target = sheets.find((s) => unesc(s[1]) === TEMPLATE_SHEET) || sheets[0];
  const sheetIndex = sheets.indexOf(target);
  const relTarget = rels.match(new RegExp(`Id="${target[2]}"[^>]*Target="([^"]+)"`)) ||
    rels.match(new RegExp(`Target="([^"]+)"[^>]*Id="${target[2]}"`));
  const sheetPath = "xl/" + relTarget[1].replace(/^\/?xl\//, "").replace(/^\.\//, "");
  let sheet = await zip.file(sheetPath).async("string");
  const sstFile = zip.file("xl/sharedStrings.xml");
  const sst = sharedStrings(sstFile ? await sstFile.async("string") : "");

  if (header) {
    if (header.court_case_line) sheet = setCell(sheet, "A3", header.court_case_line);
    if (header.title_number) sheet = setCell(sheet, "A5", `証  拠  説  明  書（${header.title_number}）`);
    if (header.submit_date) sheet = setCell(sheet, "F6", `　　${header.submit_date}　　`);
    if (header.party) sheet = setCell(sheet, "D8", header.party);
  }

  // ひな型に用意されたデータ行数(C列プレースホルダ「・」基準)
  let avail = 0;
  for (let r = FIRST_DATA_ROW; ; r++) {
    const t = getCellText(sheet, `C${r}`, sst);
    if (typeof t === "string" && t.includes("・")) avail++; else break;
  }
  avail = Math.max(avail, 1);
  const need = rows.length;
  if (need > avail) sheet = insertRowsAfter(sheet, FIRST_DATA_ROW + avail - 1, need - avail);

  rows.forEach((row, i) => {
    const r = FIRST_DATA_ROW + i;
    sheet = setCell(sheet, `${COLS.gosho}${r}`, row.gosho || "");
    sheet = setCell(sheet, `${COLS.hyomoku}${r}`, row.hyomoku || "");
    // 作成年月日はテキストとして書き込む(日付型への自動変換を防止)
    sheet = setCell(sheet, `${COLS.date}${r}`, row.date || "");
    sheet = setCell(sheet, `${COLS.author}${r}`, row.author || "");
    sheet = setCell(sheet, `${COLS.purpose}${r}`, row.purpose || "");
    sheet = setCell(sheet, `${COLS.note}${r}`, row.note || "");
  });
  zip.file(sheetPath, sheet);

  // 印刷範囲をデータ最終行まで広げる
  const lastRow = FIRST_DATA_ROW + Math.max(need, avail) - 1;
  wbXml = wbXml.replace(
    new RegExp(`(<definedName name="_xlnm.Print_Area" localSheetId="${sheetIndex}">[^<]*?\\$[A-Z]+\\$)(\\d+)(</definedName>)`),
    (_, a, r, b) => `${a}${Math.max(Number(r), lastRow)}${b}`);
  zip.file("xl/workbook.xml", wbXml);

  return zip.generateAsync({ type: "uint8array", compression: "DEFLATE", mimeType: "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet" });
}
