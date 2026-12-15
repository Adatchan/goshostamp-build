// 号証スタンプ ブラウザ版 — メイン画面
import * as pdfjsLib from "../vendor/pdf.min.mjs";
import { $, $$, h, toast, busy, formDialog, confirmDlg, alertDlg, download, todayWareki, timestamp } from "./ui.js";
import * as st from "./storage.js";
import { makeGosho, stampText, shortText, goshoKey, assignSequential, assignBranches, findDuplicates, sanitizeFilename } from "./numbering.js";
import { DEFAULT_STYLE, loadFont, inspectPdf, processItem } from "./pdfwork.js";
import { writeShokoSetsumeisho } from "./excel.js";
import { openEditor } from "./editor.js";
import { openPreview } from "./preview.js";

pdfjsLib.GlobalWorkerOptions.workerSrc = new URL("../vendor/pdf.worker.min.mjs", import.meta.url).href;
window.pdfjsLib = pdfjsLib;

const SYMBOLS = ["甲", "乙", "丙", "丁", "弁", "職", "検"];
const S = { cases: [], projects: [], case: null, project: null, fm: null, sel: new Set() };
window.__GS = S; // デバッグ・自動テスト用

// ---------------------------------------------------------------- 起動

async function init() {
  bindMain();
  $("#btn-help").onclick = showHelp;
  $("#btn-new-case").onclick = () => editCase(null);
  $("#inp-import").onchange = (e) => { importBackup(e.target.files[0]); e.target.value = ""; };
  try {
    S.fm = await loadFont();
  } catch (e) {
    alertDlg("フォントの読み込みに失敗しました", String(e));
  }
  st.requestPersist();
  if (navigator.storage && navigator.storage.estimate) {
    const est = await navigator.storage.estimate();
    $("#storage-note").textContent = `ブラウザ内の保存領域: 使用 ${(est.usage / 1048576).toFixed(1)} MB / 上限目安 ${(est.quota / 1048576 / 1024).toFixed(1)} GB。` +
      "ブラウザの閲覧履歴・サイトデータを消去すると作業内容も消えます。大切なプロジェクトは「バックアップ保存」をしてください。";
  }
  await showStart();
  window.addEventListener("beforeunload", () => { if (saveTimer) flushSave(); });
}

// ---------------------------------------------------------------- 開始画面

async function showStart() {
  await flushSave();
  S.project = null; S.case = null;
  $("#view-main").hidden = true;
  $("#view-start").hidden = false;
  $("#crumb").textContent = "";
  S.cases = (await st.getAll("cases")).sort((a, b) => (a.created_at < b.created_at ? 1 : -1));
  S.projects = await st.getAll("projects");
  const list = $("#case-list");
  list.innerHTML = "";
  if (!S.cases.length) {
    list.append(h("div", { class: "empty" }, "まだ事件がありません。「＋ 事件を新規作成」から始めてください。"));
    return;
  }
  for (const c of S.cases) {
    const projs = S.projects.filter((p) => p.case_id === c.id).sort((a, b) => (a.created_at > b.created_at ? 1 : -1));
    list.append(h("div", { class: "case-card" },
      h("div", { class: "head" },
        h("div", { style: "flex:1" },
          h("h3", {}, c.case_name || "(事件名未設定)"),
          h("div", { class: "meta" }, [c.court, c.case_number, [c.party, c.party_name].filter(Boolean).join(" ")].filter(Boolean).join("　/　") || "事件情報未入力")),
        h("button", { onclick: () => newProjectDlg(c), class: "primary" }, "＋ プロジェクト"),
        h("button", { onclick: () => editCase(c) }, "事件情報"),
        h("button", { class: "danger", onclick: () => deleteCase(c, projs) }, "削除")),
      projs.length ? h("ul", { class: "proj-list" }, projs.map((p) => h("li", {},
        h("span", { class: "name", onclick: () => openProject(c, p) }, p.name),
        h("span", { class: "muted small" }, `${p.items.length}点　更新 ${p.updated_at.replace("T", " ").slice(0, 16)}`),
        h("span", { class: "spacer" }),
        h("button", { onclick: () => openProject(c, p) }, "開く"),
        h("button", { onclick: () => renameProject(p) }, "名前変更"),
        h("button", { class: "danger", onclick: () => deleteProjectDlg(p) }, "削除"))))
        : h("p", { class: "muted small" }, "プロジェクトがありません")));
  }
}

const CASE_FIELDS = (c = {}) => [
  { name: "case_name", label: "事件名", value: c.case_name, placeholder: "例: ○○事件" },
  { name: "court", label: "裁判所", value: c.court, placeholder: "例: 岡山地方裁判所" },
  { name: "case_number", label: "事件番号", value: c.case_number, placeholder: "例: 令和8年(ワ)第123号" },
  { name: "party", label: "当事者(原告/被告等)", type: "select", editable: true, value: c.party, options: [["原告"], ["被告"], ["申立人"], ["相手方"], ["控訴人"], ["被控訴人"]] },
  { name: "party_name", label: "当事者氏名", value: c.party_name, placeholder: "例: 山田太郎" },
  { name: "_h", type: "section", label: "裁判所・事件番号・当事者は証拠説明書に自動で記載されます。" },
];

async function editCase(c) {
  const r = await formDialog({ title: c ? "事件情報の編集" : "事件を新規作成", fields: CASE_FIELDS(c || {}), ok: c ? "保存" : "作成" });
  if (!r) return;
  delete r._h;
  if (!r.case_name.trim()) r.case_name = r.case_number || "新しい事件";
  if (c) { Object.assign(c, r); await st.put("cases", c); }
  else {
    const nc = st.newCase(r);
    await st.put("cases", nc);
    await showStart();
    return newProjectDlg(nc);
  }
  if (S.project) updateCrumb(); else showStart();
}

async function deleteCase(c, projs) {
  if (!(await confirmDlg("事件の削除", `「${c.case_name}」と、その中のプロジェクト ${projs.length} 件・取り込んだPDFをこのブラウザから削除します。元に戻せません。よろしいですか？`, "削除する"))) return;
  for (const p of projs) await st.deleteProject(p);
  await st.del("cases", c.id);
  showStart();
}

async function newProjectDlg(c) {
  const n = S.projects.filter((p) => p.case_id === c.id).length + 1;
  const r = await formDialog({ title: "プロジェクトを新規作成", fields: [{ name: "name", label: "プロジェクト名", value: `第${n}回提出分` }], ok: "作成",
    body: "プロジェクトは証拠説明書1通の単位です。" });
  if (!r || !r.name.trim()) return;
  // 直前のプロジェクトの書式設定を引き継ぐ
  const prev = S.projects.filter((p) => p.case_id === c.id).sort((a, b) => (a.updated_at < b.updated_at ? 1 : -1))[0];
  const p = st.newProject(c.id, r.name.trim(), prev ? prev.stamp_style : DEFAULT_STYLE);
  if (prev) Object.assign(p, { use_dai: prev.use_dai, gosho_display: prev.gosho_display, zero_pad: prev.zero_pad, seq_prefix: prev.seq_prefix });
  p.title_number = String(n);
  await st.saveProject(p);
  S.projects.push(p);
  openProject(c, p);
}

async function renameProject(p) {
  const r = await formDialog({ title: "プロジェクト名の変更", fields: [{ name: "name", label: "プロジェクト名", value: p.name }], ok: "変更" });
  if (!r || !r.name.trim()) return;
  p.name = r.name.trim();
  await st.saveProject(p);
  showStart();
}

async function deleteProjectDlg(p) {
  if (!(await confirmDlg("プロジェクトの削除", `「${p.name}」と取り込んだPDF ${p.items.length} 件をこのブラウザから削除します。元に戻せません。よろしいですか？`, "削除する"))) return;
  await st.deleteProject(p);
  showStart();
}

// ---------------------------------------------------------------- 作業画面

function updateCrumb() {
  $("#crumb").textContent = `${S.case.case_name}　›　${S.project.name}`;
}

function openProject(c, p) {
  S.case = c; S.project = p; S.sel.clear();
  p.stamp_style = { ...DEFAULT_STYLE, ...p.stamp_style };
  $("#view-start").hidden = true;
  $("#view-main").hidden = false;
  updateCrumb();
  render();
}

let saveTimer = null;
function save(immediate = false) {
  clearTimeout(saveTimer);
  $("#status").textContent = "保存中…";
  saveTimer = setTimeout(flushSave, immediate ? 0 : 600);
}
async function flushSave() {
  if (!saveTimer) return;
  clearTimeout(saveTimer); saveTimer = null;
  if (!S.project) return;
  try {
    await st.saveProject(S.project);
    $("#status").textContent = `自動保存しました（${new Date().toLocaleTimeString()}）`;
  } catch (e) {
    $("#status").textContent = "保存に失敗しました: " + e.message;
  }
}

function dupKeys() {
  const items = S.project.items.filter((i) => i.gosho);
  return new Set(findDuplicates(items.map((i) => i.gosho)).map(goshoKey));
}

function otherProjectKeys() {
  const keys = new Map();
  for (const p of S.projects) {
    if (p.case_id !== S.case.id || p.id === S.project.id) continue;
    for (const it of p.items) if (it.gosho) keys.set(goshoKey(it.gosho), p.name);
  }
  return keys;
}

function render() {
  const p = S.project;
  const tb = $("#tbl tbody");
  tb.innerHTML = "";
  const dups = dupKeys();
  const others = otherProjectKeys();
  p.items.forEach((it, i) => {
    const sel = S.sel.has(it.id);
    const key = it.gosho ? goshoKey(it.gosho) : null;
    const isDup = key && dups.has(key);
    const other = key && others.get(key);
    const inp = (field, multi = false) => {
      const el = multi ? h("textarea", { rows: 2 }) : h("input", { type: "text" });
      el.value = it[field] || "";
      el.oninput = () => { it[field] = el.value; save(); };
      return el;
    };
    const pages = it.page_order ? it.page_order.length : it.page_count;
    const nRed = Object.values(it.redactions || {}).reduce((a, r) => a + r.length, 0);
    tb.append(h("tr", { class: sel ? "sel" : "", "data-id": it.id },
      h("td", { class: "c-chk" }, h("input", { type: "checkbox", checked: sel, onchange: (e) => { e.target.checked ? S.sel.add(it.id) : S.sel.delete(it.id); render(); } })),
      h("td", { class: "c-no" }, i + 1),
      h("td", { class: "c-gosho" },
        h("button", { type: "button", class: `gosho-btn ${it.gosho ? "" : "unset"} ${isDup || other ? "dup" : ""}`, onclick: () => editGosho(it),
          title: isDup ? "このプロジェクト内で重複しています" : other ? `プロジェクト「${other}」で使用済みです` : "クリックして号証を編集" },
          it.gosho ? stampText(it.gosho, p.use_dai) : "未入力（クリック）"),
        (isDup || other) ? h("div", { class: "badges" }, h("span", { class: "badge warn" }, isDup ? "重複" : `「${other}」で使用済`)) : null),
      h("td", {}, inp("hyomoku", true)),
      h("td", { class: "c-date" }, inp("created_date")),
      h("td", { class: "c-author" }, inp("author")),
      h("td", {}, inp("purpose", true)),
      h("td", { class: "c-note" }, inp("note", true)),
      h("td", { class: "c-file" }, h("div", { title: it.original_name, style: "word-break:break-all" }, it.original_name),
        h("div", { class: "badges" },
          h("span", { class: "badge" }, `${pages}頁`),
          it.page_order || Object.keys(it.rotations || {}).length ? h("span", { class: "badge warn" }, "ページ編集済") : null,
          nRed ? h("span", { class: "badge red" }, `墨消し${nRed}`) : null,
          it.encrypted ? h("span", { class: "badge warn", title: "保護されたPDFのため、出力時は全ページ画像化されます" }, "保護PDF") : null,
          it.stamp_pos ? h("span", { class: "badge" }, "位置調整済") : null)),
      h("td", { class: "c-act" }, h("button", { type: "button", onclick: () => editPdf(it), title: "並べ替え・削除・回転・墨消し" }, "✎ 編集"))));
  });
  $("#empty").hidden = p.items.length > 0;
  $("#chk-all").checked = p.items.length > 0 && S.sel.size === p.items.length;
  const unset = p.items.filter((i) => !i.gosho).length;
  if (!saveTimer) $("#status").textContent = `${p.items.length}点` + (unset ? `（号証未入力 ${unset}点）` : "") + (S.sel.size ? `　選択 ${S.sel.size}点` : "");
}

function selectedItems() {
  return S.project.items.filter((i) => S.sel.has(i.id));
}

function bindMain() {
  $("#btn-back").onclick = showStart;
  $("#inp-pdf").onchange = (e) => { addFiles([...e.target.files]); e.target.value = ""; };
  $("#chk-all").onchange = (e) => { S.sel = new Set(e.target.checked ? S.project.items.map((i) => i.id) : []); render(); };
  $("#btn-batch").onclick = batchNumber;
  $("#btn-dup").onclick = checkDuplicates;
  $("#btn-up").onclick = () => moveSel(-1);
  $("#btn-down").onclick = () => moveSel(1);
  $("#btn-remove").onclick = removeSel;
  $("#btn-preview").onclick = () => {
    const items = S.sel.size ? selectedItems() : S.project.items;
    if (!items.length) return toast("PDFがありません");
    openPreview({ items, project: S.project, fm: S.fm, getFile: st.getFile, onChange: () => { save(); render(); } });
  };
  $("#btn-settings").onclick = settingsDlg;
  $("#btn-export").onclick = exportDlg;
  $("#btn-backup").onclick = exportBackup;
  const drop = $("#drop");
  drop.addEventListener("dragover", (e) => { if ([...e.dataTransfer.types].includes("Files")) { e.preventDefault(); drop.classList.add("dragover"); } });
  drop.addEventListener("dragleave", (e) => { if (e.target === drop) drop.classList.remove("dragover"); });
  drop.addEventListener("drop", (e) => {
    e.preventDefault(); drop.classList.remove("dragover");
    addFiles([...e.dataTransfer.files]);
  });
  document.addEventListener("dragover", (e) => e.preventDefault());
  document.addEventListener("drop", (e) => e.preventDefault());
}

async function addFiles(files) {
  if (!S.project) return;
  const pdfs = files.filter((f) => /\.pdf$/i.test(f.name) || f.type === "application/pdf");
  if (pdfs.length < files.length) toast("PDF以外のファイルは取り込みませんでした");
  const errors = [];
  for (let i = 0; i < pdfs.length; i++) {
    const f = pdfs[i];
    busy(`取り込み中… ${f.name}`, i, pdfs.length);
    try {
      const bytes = new Uint8Array(await f.arrayBuffer());
      let info, password = "";
      try {
        info = await inspectPdf(bytes);
      } catch (e) {
        if (e && e.name === "PasswordException") {
          busy(false);
          const r = await formDialog({ title: "パスワード付きPDF", body: `「${f.name}」はパスワードで保護されています。開くためのパスワードを入力してください。`, fields: [{ name: "pw", label: "パスワード", type: "password" }] });
          if (!r) continue;
          password = r.pw;
          info = await inspectPdf(bytes, password);
        } else throw e;
      }
      const it = st.newItem(f.name, info.pageCount, info.encrypted);
      it.password = password;
      await st.putFile(it.id, bytes);
      S.project.items.push(it);
    } catch (e) {
      errors.push(`${f.name}: ${e && e.name === "PasswordException" ? "パスワードが違います" : (e.message || e)}`);
    }
  }
  busy(false);
  save(true);
  render();
  if (errors.length) alertDlg("取り込めなかったファイル", errors.join("\n"));
  else if (pdfs.length) toast(`${pdfs.length}件を取り込みました。号証は「一括付番」か号証欄のクリックで入力します。`);
}

function moveSel(d) {
  const items = S.project.items;
  const idx = items.map((it, i) => (S.sel.has(it.id) ? i : -1)).filter((i) => i >= 0);
  if (!idx.length) return toast("移動する行にチェックを付けてください");
  const order = d < 0 ? idx : idx.reverse();
  for (const i of order) {
    const j = i + d;
    if (j < 0 || j >= items.length || S.sel.has(items[j].id)) continue;
    [items[i], items[j]] = [items[j], items[i]];
  }
  save(); render();
}

async function removeSel() {
  const its = selectedItems();
  if (!its.length) return toast("削除する行にチェックを付けてください");
  if (!(await confirmDlg("削除の確認", `${its.length}件をプロジェクトから削除します（元のPDFファイル自体は消えません）。`, "削除する"))) return;
  for (const it of its) await st.del("files", it.id);
  S.project.items = S.project.items.filter((i) => !S.sel.has(i.id));
  S.sel.clear();
  save(true); render();
}

const symbolOptions = () => SYMBOLS.map((s) => [s]);

async function editGosho(it) {
  const g = it.gosho || guessNext();
  const r = await formDialog({
    title: "号証の編集", ok: "決定",
    body: `ファイル: ${it.original_name}`,
    fields: [
      { name: "symbol", label: "記号", type: "select", editable: true, value: g.symbol, options: symbolOptions(), hint: "甲・乙・丙・弁・職・検のほか自由に入力できます" },
      { name: "sub", label: "補助記号", value: g.sub_symbol, placeholder: "例: A（空欄可）" },
      { name: "number", label: "番号", type: "number", min: 1, value: g.number },
      { name: "branch", label: "枝番（「の1」等）", type: "number", min: 1, value: g.branch ?? "", hint: "空欄なら枝番なし" },
      { name: "clear", label: "号証を未入力に戻す", type: "checkbox" },
    ],
  });
  if (!r) return;
  it.gosho = r.clear ? null : makeGosho(r.symbol.trim() || "甲", r.sub.trim(), Math.max(1, r.number || 1), r.branch ? Math.max(1, r.branch) : null);
  save(); render();
}

function guessNext() {
  const gs = S.project.items.filter((i) => i.gosho).map((i) => i.gosho);
  if (!gs.length) return makeGosho(S.case.party === "被告" ? "乙" : "甲", "", 1, null);
  const last = gs[gs.length - 1];
  return makeGosho(last.symbol, last.sub_symbol, Math.max(...gs.filter((g) => g.symbol === last.symbol && g.sub_symbol === last.sub_symbol).map((g) => g.number)) + 1, null);
}

async function batchNumber() {
  const its = S.sel.size ? selectedItems() : S.project.items;
  if (!its.length) return toast("PDFがありません");
  const g = guessNext();
  const r = await formDialog({
    title: `一括付番（${its.length}件${S.sel.size ? "・選択中" : "・全件"}）`, ok: "付番する",
    fields: [
      { name: "symbol", label: "記号", type: "select", editable: true, value: g.symbol, options: symbolOptions() },
      { name: "sub", label: "補助記号", value: "", placeholder: "空欄可" },
      { name: "mode", label: "付番方法", type: "radio", value: "seq", options: [["seq", "連番（第1号証、第2号証…）"], ["branch", "枝番（第3号証の1、の2…）"]] },
      { name: "start", label: "開始番号 / 号証番号", type: "number", min: 1, value: g.number },
      { name: "sb", label: "開始枝番（枝番のとき）", type: "number", min: 1, value: 1 },
    ],
  });
  if (!r) return;
  const sym = r.symbol.trim() || "甲";
  const list = r.mode === "branch" ? assignBranches(its.length, sym, r.sub.trim(), r.start || 1, r.sb || 1) : assignSequential(its.length, sym, r.sub.trim(), r.start || 1);
  its.forEach((it, i) => (it.gosho = list[i]));
  save(); render();
  toast(`${its.length}件に付番しました`);
}

function duplicateReport() {
  const p = S.project;
  const lines = [];
  const dups = dupKeys();
  for (const it of p.items) if (it.gosho && dups.has(goshoKey(it.gosho))) lines.push(`重複: ${stampText(it.gosho, p.use_dai)}（${it.original_name}）`);
  const others = otherProjectKeys();
  for (const it of p.items) if (it.gosho && others.has(goshoKey(it.gosho))) lines.push(`他プロジェクト「${others.get(goshoKey(it.gosho))}」で使用済: ${stampText(it.gosho, p.use_dai)}`);
  return lines;
}

function checkDuplicates() {
  const lines = duplicateReport();
  const unset = S.project.items.filter((i) => !i.gosho).length;
  if (unset) lines.push(`号証未入力: ${unset}件`);
  if (!lines.length) return toast("重複はありません");
  alertDlg("重複チェックの結果", h("div", { class: "warnlist" }, lines.join("\n")));
}

async function editPdf(it) {
  const bytes = await st.getFile(it.id);
  openEditor({ item: it, bytes, onApply: () => { save(true); render(); } });
}

// ---------------------------------------------------------------- 環境設定

async function settingsDlg() {
  const p = S.project, s = p.stamp_style;
  const colors = [["0.85,0,0", "赤"], ["0,0,0", "黒"], ["0,0.2,0.7", "青"]];
  const hasTpl = !!(await st.get("files", "__template__"));
  const r = await formDialog({
    title: "環境設定（このプロジェクト）", ok: "保存", width: "560px",
    fields: [
      { type: "section", label: "スタンプ書式" },
      { name: "vertical", label: "向き", type: "radio", value: s.vertical ? "v" : "h", options: [["h", "横書き"], ["v", "縦書き"]] },
      { name: "mr", label: "デフォルト位置: 右端から (mm)", type: "number", min: 0, step: 0.5, value: s.margin_right_mm },
      { name: "mt", label: "デフォルト位置: 上端から (mm)", type: "number", min: 0, step: 0.5, value: s.margin_top_mm },
      { name: "size", label: "文字サイズ (pt)", type: "number", min: 6, max: 48, step: 0.5, value: s.font_size },
      { name: "color", label: "文字色", type: "select", value: s.color.join(","), options: colors.some((c) => c[0] === s.color.join(",")) ? colors : [...colors, [s.color.join(","), "（現在の色）"]] },
      { name: "frame", label: "角丸の枠を付ける", type: "checkbox", value: s.frame },
      { name: "bg", label: "背景を白で塗る（オフで透過）", type: "checkbox", value: s.white_bg },
      { type: "section", label: "号証の表記・出力" },
      { name: "dai", label: "「第」を付ける（甲第1号証）", type: "checkbox", value: p.use_dai },
      { name: "disp", label: "証拠説明書の号証欄", type: "select", value: p.gosho_display, options: [["stamp", "スタンプと同じ（甲第1号証）"], ["short", "短縮表記（甲1）"]] },
      { name: "pad", label: "短縮表記のゼロ埋め桁数", type: "number", min: 0, max: 5, value: p.zero_pad, hint: "0=なし。例: 3 → 甲001" },
      { name: "seq", label: "zip内ファイル名の先頭に連番（001_）を付ける", type: "checkbox", value: p.seq_prefix },
      { type: "section", label: `証拠説明書テンプレート（現在: ${hasTpl ? "登録した自事務所テンプレート" : "同梱のmints対応ひな型"}）` },
      { name: "tpl", label: "自事務所テンプレートを登録", type: "file", accept: ".xlsx" },
      { name: "tplreset", label: "同梱のひな型に戻す", type: "checkbox", value: false },
    ],
  });
  if (!r) return;
  Object.assign(s, {
    vertical: r.vertical === "v", margin_right_mm: r.mr ?? 10, margin_top_mm: r.mt ?? 10, font_size: r.size || 14,
    color: r.color.split(",").map(Number), frame: r.frame, white_bg: r.bg,
  });
  Object.assign(p, { use_dai: r.dai, gosho_display: r.disp, zero_pad: r.pad || 0, seq_prefix: r.seq });
  if (r.tplreset) await st.del("files", "__template__");
  else if (r.tpl) await st.putFile("__template__", new Uint8Array(await r.tpl.arrayBuffer()));
  save(true); render();
  toast("設定を保存しました");
}

// ---------------------------------------------------------------- 出力

async function exportDlg() {
  const p = S.project;
  if (!p.items.length) return toast("PDFがありません");
  const r = await formDialog({
    title: "出力", ok: "出力する",
    fields: [
      { name: "title", label: "証拠説明書の号数", value: p.title_number, hint: "「証拠説明書（1）」の1" },
      { name: "date", label: "提出日", value: todayWareki() },
      { name: "xlsx", label: "証拠説明書（Excel）も作成する", type: "checkbox", value: true },
      { name: "selonly", label: `チェックした行だけ出力する（${S.sel.size}件）`, type: "checkbox", value: false },
    ],
  });
  if (!r) return;
  p.title_number = r.title; save();
  const items = r.selonly ? selectedItems() : p.items;
  if (!items.length) return toast("出力対象がありません");
  const missing = items.filter((i) => !i.gosho);
  if (missing.length) return alertDlg("号証が未入力です", "次のファイルの号証を入力してから出力してください。\n\n" + missing.map((i) => i.original_name).join("\n"));
  const dup = duplicateReport();
  if (dup.length && !(await confirmDlg("号証の重複があります", h("div", {}, h("div", { class: "warnlist" }, dup.join("\n")), h("p", {}, "このまま出力しますか？")), "出力する"))) return;

  const warnings = [];
  const JSZip = window.JSZip;
  const zip = new JSZip();
  const ts = timestamp();
  try {
    for (let i = 0; i < items.length; i++) {
      const it = items[i];
      const text = stampText(it.gosho, p.use_dai);
      busy(`出力中… ${i + 1}/${items.length}　${text}`, i, items.length);
      const out = await processItem(await st.getFile(it.id), it, text, p.stamp_style, S.fm);
      const [base, rep] = sanitizeFilename(`${text} ${it.hyomoku}`.trim());
      if (rep) warnings.push(`ファイル名の禁止文字を全角に置換しました: ${base}`);
      const prefix = p.seq_prefix ? String(i + 1).padStart(3, "0") + "_" : "";
      zip.file(`${prefix}${base}.pdf`, out, { binary: true, date: new Date() });
    }
    busy("zipを作成中…", items.length, items.length);
    const zbytes = await zip.generateAsync({ type: "uint8array", compression: "DEFLATE", compressionOptions: { level: 6 } });
    download(zbytes, `${p.name}_書証_${ts}.zip`, "application/zip");

    if (r.xlsx) {
      busy("証拠説明書を作成中…");
      const tplRec = await st.get("files", "__template__");
      const tpl = tplRec ? tplRec.bytes : await (await fetch("assets/shouko_template.xlsx")).arrayBuffer();
      const rows = items.map((it) => ({
        gosho: p.gosho_display === "stamp" ? stampText(it.gosho, p.use_dai) : shortText(it.gosho, p.zero_pad),
        hyomoku: it.hyomoku, date: it.created_date, author: it.author, purpose: it.purpose, note: it.note,
      }));
      const c = S.case;
      const header = {
        court_case_line: [c.court, c.case_number].filter(Boolean).join("　"),
        title_number: p.title_number, submit_date: r.date,
        party: [c.party, c.party_name].filter(Boolean).join("　"),
      };
      const x = await writeShokoSetsumeisho(JSZip, tpl, rows, header);
      setTimeout(() => download(x, `${p.name}_証拠説明書_${ts}.xlsx`, "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"), 400);
    }
  } catch (e) {
    console.error(e);
    busy(false);
    return alertDlg("出力に失敗しました", `作業内容は保存されています。\n\n内容: ${e.message || e}`);
  }
  busy(false);
  alertDlg("出力しました", h("div", {},
    h("p", {}, `${items.length}件のPDFをzipにまとめてダウンロードしました${r.xlsx ? "。証拠説明書（Excel）もダウンロードしました" : ""}。ブラウザのダウンロードフォルダを確認してください。`),
    warnings.length ? h("div", { class: "warnlist" }, warnings.join("\n")) : null));
}

// ---------------------------------------------------------------- バックアップ

async function exportBackup() {
  const p = S.project;
  busy("バックアップを作成中…");
  try {
    const zip = new window.JSZip();
    zip.file("goshostamp_backup.json", JSON.stringify({ format: "goshostamp-backup", schema_version: st.SCHEMA_VERSION, case: S.case, project: p }, null, 1));
    for (const it of p.items) zip.file(`sources/${it.id}.pdf`, await st.getFile(it.id));
    const bytes = await zip.generateAsync({ type: "uint8array", compression: "DEFLATE" });
    download(bytes, `${S.case.case_name}_${p.name}_バックアップ_${timestamp()}.zip`, "application/zip");
    toast("バックアップをダウンロードしました。別のPCでは開始画面の「バックアップを読み込む」で復元できます。", 6000);
  } finally { busy(false); }
}

async function importBackup(file) {
  if (!file) return;
  busy("バックアップを読み込み中…");
  try {
    const zip = await window.JSZip.loadAsync(file);
    const meta = JSON.parse(await zip.file("goshostamp_backup.json").async("string"));
    if (meta.format !== "goshostamp-backup") throw new Error("号証スタンプのバックアップではありません");
    let c = (await st.getAll("cases")).find((x) => x.id === meta.case.id);
    if (!c) { c = meta.case; await st.put("cases", c); }
    const p = meta.project;
    if (await st.get("projects", p.id)) {
      busy(false);
      if (!(await confirmDlg("同じプロジェクトがあります", `「${p.name}」は既にこのブラウザにあります。コピーとして読み込みますか？`, "コピーとして読み込む"))) return;
      p.id = st.uid(); p.name += "（コピー）";
      busy("バックアップを読み込み中…");
      for (const it of p.items) { const old = it.id; it.id = st.uid(); it._src = old; }
    }
    for (const it of p.items) {
      const f = zip.file(`sources/${it._src || it.id}.pdf`);
      if (!f) throw new Error(`PDFが欠けています: ${it.original_name}`);
      await st.putFile(it.id, await f.async("uint8array"));
      delete it._src;
    }
    await st.saveProject(p);
    toast(`「${p.name}」を読み込みました`);
  } catch (e) {
    alertDlg("読み込みに失敗しました", e.message || String(e));
  } finally { busy(false); showStart(); }
}

// ---------------------------------------------------------------- ヘルプ

function showHelp() {
  alertDlg("使い方", h("div", { class: "help" },
    h("p", {}, "裁判所提出用の書証PDFに「甲第1号証」などのスタンプを押し、証拠説明書（Excel）を自動で作ります。"),
    h("h4", {}, "1. 事件とプロジェクトを作る"),
    h("p", {}, "事件ごとに裁判所・事件番号・当事者を入力し、証拠説明書1通ごとにプロジェクトを作ります。"),
    h("h4", {}, "2. PDFを取り込み、号証を付ける"),
    h("p", {}, "PDFを画面にドラッグします。「一括付番」で連番・枝番をまとめて付けるか、号証欄をクリックして個別に入力します。標目・作成年月日・作成者・立証趣旨・備考は表に直接入力します。行はチェックを付けて▲▼で並べ替えます。"),
    h("h4", {}, "3. 必要ならページ編集・墨消し"),
    h("p", {}, "「✎ 編集」でページの並べ替え・削除・回転、墨消し（黒塗り）ができます。墨消ししたページは出力時に画像化され、塗った部分の文字や画像はPDFデータから完全に削除されます（コピーや検索でも取り出せません）。"),
    h("h4", {}, "4. スタンプ位置を確認して出力"),
    h("p", {}, "「スタンプ位置の確認」で1ページ目のスタンプをドラッグして位置を調整できます。「出力」でスタンプ済みPDFのzipと証拠説明書をダウンロードします。"),
    h("h4", {}, "データの扱い"),
    h("p", {}, "PDFや入力内容はすべてこのブラウザの中だけで処理・保存され、インターネット上のサーバーには送信されません。保存データはこのPC・このブラウザにだけ残るため、別のPCで続けるときや念のための控えには「バックアップ保存」を使ってください。")));
}

init();
