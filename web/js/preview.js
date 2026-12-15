// スタンプ位置の確認・調整(Python版 preview_dialog.py 相当)
// 出力と同じ layoutStamp() でスタンプを配置するため、プレビューと出力の位置は一致する。
import { $, h, toast } from "./ui.js";
import { openPdfjs, renderPage, layoutStamp, drawStampCanvas, firstPageInfo } from "./pdfwork.js";
import { stampText } from "./numbering.js";

export function openPreview({ items, project, fm, getFile, onChange }) {
  const dlg = $("#dlg-big");
  const body = $("#dlg-big-body");
  body.innerHTML = "";
  let idx = 0;
  let changed = false;
  const title = h("h3", {});
  const stage = h("div", { class: "stage" });
  const btnPrev = h("button", { type: "button", onclick: () => nav(-1) }, "← 前のファイル");
  const btnNext = h("button", { type: "button", onclick: () => nav(1) }, "次のファイル →");
  const info = h("span", { class: "hint-bar" });
  body.append(
    h("div", { class: "big-head" }, title, btnPrev, btnNext,
      h("button", { type: "button", onclick: resetPos }, "デフォルト位置に戻す"),
      h("button", { type: "button", onclick: applyAll }, "この位置を全ファイルに適用")),
    h("div", { class: "big-body" }, stage),
    h("div", { class: "big-foot" }, info, h("span", { style: "flex:1" }),
      h("button", { type: "button", class: "primary", onclick: close }, "閉じる（位置を保存）")));

  let cur = null; // {pdf, page, rot, w, h}
  let tok = 0;
  async function load() {
    const t = ++tok;
    const it = items[idx];
    btnPrev.disabled = idx === 0;
    btnNext.disabled = idx === items.length - 1;
    title.textContent = `${idx + 1}/${items.length}　${it.gosho ? stampText(it.gosho, project.use_dai) : "（号証未入力）"}　${it.original_name}`;
    info.textContent = it.gosho ? "スタンプをドラッグして位置を調整できます（編集後の1ページ目に押されます）" : "号証が未入力のため仮の表記で表示しています";
    stage.innerHTML = "";
    if (cur) { cur.pdf.destroy(); cur = null; }
    const pdf = await openPdfjs(await getFile(it.id), it.password || "");
    if (t !== tok) { pdf.destroy(); return; }
    const fp = firstPageInfo(it, pdf.numPages);
    const page = await pdf.getPage(fp.orig + 1);
    const rot = (page.rotate + fp.add) % 360;
    const vp = page.getViewport({ scale: 1, rotation: rot });
    cur = { pdf, page, rot, w: vp.width, h: vp.height, orig: fp.orig };
    await draw();
  }

  async function draw() {
    const it = items[idx];
    const dpr = window.devicePixelRatio || 1;
    const css = Math.min((stage.clientWidth - 40) / cur.w, (stage.clientHeight - 40) / cur.h, 2.5);
    const scale = css * dpr;
    const { canvas } = await renderPage(cur.page, scale, cur.rot);
    canvas.style.width = `${cur.w * css}px`;
    // 墨消し(出力では画像化して塗りつぶされる)
    const cctx = canvas.getContext("2d");
    cctx.fillStyle = "#000";
    for (const [x0, y0, x1, y1] of (it.redactions || {})[cur.orig] || []) cctx.fillRect(x0 * scale, y0 * scale, (x1 - x0) * scale, (y1 - y0) * scale);
    const ov = h("canvas", { class: "overlay", width: canvas.width, height: canvas.height });
    ov.style.width = canvas.style.width;
    stage.replaceChildren(h("div", { class: "page-box stampmove" }, canvas, ov));
    const ctx = ov.getContext("2d");
    const text = it.gosho ? stampText(it.gosho, project.use_dai) : "甲第○号証";
    const style = project.stamp_style;
    const paint = () => {
      ctx.clearRect(0, 0, ov.width, ov.height);
      const lay = layoutStamp(text, style, fm, cur.w, it.stamp_pos);
      drawStampCanvas(ctx, lay, style, scale);
      return lay;
    };
    let lay = paint();
    let drag = null;
    const pt = (e) => { const b = ov.getBoundingClientRect(); return [(e.clientX - b.left) / css, (e.clientY - b.top) / css]; };
    ov.onpointerdown = (e) => {
      const [x, y] = pt(e);
      const b = lay.box;
      if (x >= b.x && x <= b.x + b.w && y >= b.y && y <= b.y + b.h) {
        drag = [x - b.x, y - b.y];
        ov.setPointerCapture(e.pointerId);
      }
    };
    ov.onpointermove = (e) => {
      const [x, y] = pt(e);
      const b = lay.box;
      ov.style.cursor = drag || (x >= b.x && x <= b.x + b.w && y >= b.y && y <= b.y + b.h) ? "move" : "default";
      if (!drag) return;
      const nx = Math.max(0, Math.min(cur.w - b.w, x - drag[0]));
      const ny = Math.max(0, Math.min(cur.h - b.h, y - drag[1]));
      it.stamp_pos = [Math.round(nx * 100) / 100, Math.round(ny * 100) / 100];
      changed = true;
      lay = paint();
    };
    ov.onpointerup = () => { drag = null; };
  }

  function nav(d) {
    idx = Math.max(0, Math.min(items.length - 1, idx + d));
    load();
  }
  function resetPos() {
    items[idx].stamp_pos = null;
    changed = true;
    draw();
  }
  function applyAll() {
    const pos = items[idx].stamp_pos;
    for (const it of items) it.stamp_pos = pos ? [...pos] : null;
    changed = true;
    toast(pos ? "この位置を全ファイルに適用しました" : "全ファイルをデフォルト位置に戻しました");
  }
  function close() {
    dlg.close();
    if (cur) cur.pdf.destroy();
    if (changed) onChange();
  }
  dlg.oncancel = (e) => { e.preventDefault(); close(); };
  dlg.showModal();
  requestAnimationFrame(load);
}
