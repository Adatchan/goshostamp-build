// PDF処理（Python版 pdf_ops.py / export.py の _process_item と同等）
//  - ページの並べ替え・削除・回転 (pdf-lib)
//  - 復元不可能な墨消し: 該当ページを pdf.js で画像化し黒塗りしてから画像ページに置換する。
//    元のテキスト・画像・注釈は出力PDFに一切残らない。
//  - 号証スタンプ描画 (BIZ UDゴシックをサブセット埋め込み)
// 座標系: すべて「表示どおり(回転適用後)のページ左上原点・pt単位」で扱う(Python版と同じ規約)。

import { loadSubsetter, subsetFont } from "./subset.js";

const { PDFDocument, rgb, PDFName, pushGraphicsState, popGraphicsState, concatTransformationMatrix } = window.PDFLib;

export const MM_TO_PT = 72 / 25.4;
const REDACT_DPI = 250;

export const DEFAULT_STYLE = {
  vertical: false,
  font_size: 14,
  color: [0.85, 0, 0],
  frame: true,
  white_bg: true,
  margin_right_mm: 10,
  margin_top_mm: 10,
  padding_pt: 4,
  frame_radius_pt: 3,
  frame_width_pt: 1.2,
};

// ---------------------------------------------------------------- フォント

let fontState = null;

/** BIZ UDゴシックを読み込む(スタンプ埋め込み・寸法計算・プレビュー用) */
export async function loadFont(url = "fonts/BIZUDGothic-Regular.ttf") {
  if (fontState) return fontState;
  loadSubsetter("vendor/harfbuzz-subset.wasm");
  const bytes = new Uint8Array(await (await fetch(url)).arrayBuffer());
  const fk = window.fontkit.create(bytes);
  const face = new FontFace("GoshoStampFont", bytes);
  await face.load();
  document.fonts.add(face);
  fontState = {
    bytes, fk,
    asc: fk.ascent / fk.unitsPerEm,
    dsc: Math.abs(fk.descent) / fk.unitsPerEm,
    width: (s, size) => (fk.layout(s).advanceWidth / fk.unitsPerEm) * size,
  };
  return fontState;
}

// ---------------------------------------------------------------- スタンプ寸法・配置

/** スタンプ外接矩形(枠含む)の幅・高さ(pt) */
export function measureStamp(text, style, fm) {
  const fs = style.font_size, pad = style.padding_pt;
  const lineH = fs * (fm.asc + fm.dsc);
  if (!style.vertical) return { w: fm.width(text, fs) + pad * 2, h: lineH + pad * 2 };
  const maxW = Math.max(...[...text].map((ch) => fm.width(ch, fs)));
  return { w: Math.max(maxW, fs) + pad * 2, h: lineH * [...text].length + pad * 2 };
}

/** デフォルト位置(外接矩形左上)。右上基準、右端/上端からのmm指定 */
export function defaultStampPos(pageW, text, style, fm) {
  const { w } = measureStamp(text, style, fm);
  return [pageW - style.margin_right_mm * MM_TO_PT - w, style.margin_top_mm * MM_TO_PT];
}

/** スタンプの描画要素(左上原点の表示座標)。プレビューと出力で共通に使う。 */
export function layoutStamp(text, style, fm, pageW, pos) {
  const p = pos || defaultStampPos(pageW, text, style, fm);
  const { w, h } = measureStamp(text, style, fm);
  const box = { x: p[0], y: p[1], w, h };
  const fs = style.font_size, pad = style.padding_pt;
  const lineH = fs * (fm.asc + fm.dsc);
  const glyphs = [];
  if (!style.vertical) {
    glyphs.push({ text, x: box.x + pad, baseline: box.y + pad + fs * fm.asc });
  } else {
    // 縦書き: 一字ずつ正立・中央揃えで縦積み(数字・英字も寝かせない)
    const cx = box.x + w / 2;
    let y = box.y + pad;
    for (const ch of text) {
      glyphs.push({ text: ch, x: cx - fm.width(ch, fs) / 2, baseline: y + fs * fm.asc });
      y += lineH;
    }
  }
  return { box, glyphs };
}

function roundRectPath(w, h, r) {
  r = Math.max(0, Math.min(r, w / 2, h / 2));
  return `M ${r} 0 L ${w - r} 0 Q ${w} 0 ${w} ${r} L ${w} ${h - r} Q ${w} ${h} ${w - r} ${h} ` +
    `L ${r} ${h} Q 0 ${h} 0 ${h - r} L 0 ${r} Q 0 0 ${r} 0 Z`;
}

/** Canvas にスタンプを描く(プレビュー用)。scale = px/pt */
export function drawStampCanvas(ctx, layout, style, scale) {
  const { box, glyphs } = layout;
  const [r, g, b] = style.color.map((c) => Math.round(c * 255));
  ctx.save();
  ctx.scale(scale, scale);
  ctx.translate(box.x, box.y);
  const path = new Path2D(roundRectPath(box.w, box.h, style.frame ? style.frame_radius_pt : 0));
  if (style.white_bg) { ctx.fillStyle = "#fff"; ctx.fill(path); }
  if (style.frame) { ctx.strokeStyle = `rgb(${r},${g},${b})`; ctx.lineWidth = style.frame_width_pt; ctx.stroke(path); }
  ctx.translate(-box.x, -box.y);
  ctx.fillStyle = `rgb(${r},${g},${b})`;
  ctx.font = `${style.font_size}px GoshoStampFont`;
  ctx.textBaseline = "alphabetic";
  for (const gl of glyphs) ctx.fillText(gl.text, gl.x, gl.baseline);
  ctx.restore();
}

// ---------------------------------------------------------------- ページ情報

/** 表示上の幅・高さ(回転考慮) */
export function visibleSize(page) {
  const cb = page.getCropBox();
  const rot = ((page.getRotation().angle % 360) + 360) % 360;
  return rot % 180 === 0 ? { w: cb.width, h: cb.height, rot, cb } : { w: cb.height, h: cb.width, rot, cb };
}

/** 表示座標(左下原点)→ページ生座標 の変換行列 */
function visualToRaw(cb, rot) {
  const { x: x0, y: y0, width: W, height: H } = cb;
  switch (rot) {
    case 90: return [0, 1, -1, 0, x0 + W, y0];
    case 180: return [-1, 0, 0, -1, x0 + W, y0 + H];
    case 270: return [0, -1, 1, 0, x0, y0 + H];
    default: return [1, 0, 0, 1, x0, y0];
  }
}

/** pdf-lib のページにスタンプを描画 */
export function drawStampPdf(doc, page, font, text, style, fm, pos) {
  const { w: VW, h: VH, rot, cb } = visibleSize(page);
  const { box, glyphs } = layoutStamp(text, style, fm, VW, pos);
  // 既存コンテンツを q/Q で囲み、グラフィックス状態の持ち越しを防ぐ
  const ctx = doc.context;
  const s1 = ctx.register(page.createContentStream(pushGraphicsState()));
  const s2 = ctx.register(page.createContentStream(popGraphicsState()));
  page.node.wrapContentStreams(s1, s2);

  page.pushOperators(pushGraphicsState(), concatTransformationMatrix(...visualToRaw(cb, rot)));
  const color = rgb(...style.color);
  const path = roundRectPath(box.w, box.h, style.frame ? style.frame_radius_pt : 0);
  if (style.white_bg) page.drawSvgPath(path, { x: box.x, y: VH - box.y, color: rgb(1, 1, 1), borderWidth: 0 });
  if (style.frame) page.drawSvgPath(path, { x: box.x, y: VH - box.y, borderColor: color, borderWidth: style.frame_width_pt });
  for (const g of glyphs) page.drawText(g.text, { x: g.x, y: VH - g.baseline, size: style.font_size, font, color });
  page.pushOperators(popGraphicsState());
  return box;
}

// ---------------------------------------------------------------- PDF読み込み

/** 取り込み時の検査: ページ数・暗号化の有無 */
export async function inspectPdf(bytes, password = "") {
  let encrypted = false;
  try {
    await PDFDocument.load(bytes, { updateMetadata: false });
  } catch (e) {
    if (/encrypt/i.test(String(e && e.message))) encrypted = true; else throw e;
  }
  const pdf = await openPdfjs(bytes, password);
  const n = pdf.numPages;
  await pdf.destroy();
  return { pageCount: n, encrypted };
}

export async function openPdfjs(bytes, password = "") {
  const task = window.pdfjsLib.getDocument({
    data: new Uint8Array(bytes).slice(), password,
    cMapUrl: "vendor/cmaps/", cMapPacked: true, standardFontDataUrl: "vendor/standard_fonts/",
    isEvalSupported: false,
  });
  return task.promise;
}

/** pdf.js でページを canvas に描画。rotation=表示回転角(ページ固有の回転を含む絶対値) */
export async function renderPage(pdfPage, scale, rotation, canvas = document.createElement("canvas")) {
  const vp = pdfPage.getViewport({ scale, rotation });
  canvas.width = Math.ceil(vp.width);
  canvas.height = Math.ceil(vp.height);
  const ctx = canvas.getContext("2d");
  ctx.fillStyle = "#fff";
  ctx.fillRect(0, 0, canvas.width, canvas.height);
  await pdfPage.render({ canvasContext: ctx, viewport: vp, annotationMode: window.pdfjsLib.AnnotationMode.ENABLE_FORMS }).promise;
  return { canvas, vp };
}

function canvasToJpeg(canvas) {
  return new Promise((res) => canvas.toBlob(async (b) => res(new Uint8Array(await b.arrayBuffer())), "image/jpeg", 0.92));
}

/** 墨消しページの画像化: 表示どおりに描画→黒塗り→JPEG */
async function rasterizeWithRedactions(pdfPage, rotation, rects) {
  const scale = REDACT_DPI / 72;
  const { canvas, vp } = await renderPage(pdfPage, scale, rotation);
  const ctx = canvas.getContext("2d");
  ctx.fillStyle = "#000";
  for (const [x0, y0, x1, y1] of rects || []) {
    ctx.fillRect(Math.floor(Math.min(x0, x1) * scale), Math.floor(Math.min(y0, y1) * scale),
      Math.ceil(Math.abs(x1 - x0) * scale) + 1, Math.ceil(Math.abs(y1 - y0) * scale) + 1);
  }
  const jpg = await canvasToJpeg(canvas);
  const size = { w: vp.width / scale, h: vp.height / scale };
  canvas.width = canvas.height = 0;
  return { jpg, size };
}

// ---------------------------------------------------------------- 1件の処理

/**
 * 書証1件にページ編集→墨消し→スタンプを適用し、PDFバイト列を返す。
 * item: { page_order, rotations, redactions, stamp_pos, strip_metadata, encrypted, password }
 */
export async function processItem(srcBytes, item, text, style, fm) {
  const out = await PDFDocument.create({ updateMetadata: false });
  const order = item.page_order ?? null;
  const rotations = item.rotations || {};
  const redactions = item.redactions || {};

  if (item.encrypted) {
    // pdf-lib は暗号化PDFを扱えないため、全ページを画像化して再構成する
    const pdf = await openPdfjs(srcBytes, item.password || "");
    const idx = order ?? [...Array(pdf.numPages).keys()];
    for (const orig of idx) {
      const pg = await pdf.getPage(orig + 1);
      const rot = (pg.rotate + (rotations[orig] || 0)) % 360;
      const { jpg, size } = await rasterizeWithRedactions(pg, rot, redactions[orig]);
      const img = await out.embedJpg(jpg);
      out.addPage([size.w, size.h]).drawImage(img, { x: 0, y: 0, width: size.w, height: size.h });
    }
    await pdf.destroy();
  } else {
    const src = await PDFDocument.load(srcBytes, { updateMetadata: false });
    const idx = order ?? src.getPageIndices();
    const tmp = await PDFDocument.create({ updateMetadata: false });
    const pages = await tmp.copyPages(src, idx);
    pages.forEach((p, i) => {
      const add = rotations[idx[i]] || 0;
      if (add) p.setRotation(window.PDFLib.degrees((((p.getRotation().angle + add) % 360) + 360) % 360));
      tmp.addPage(p);
    });
    const redIdx = idx.map((orig, i) => ((redactions[orig] || []).length ? i : -1)).filter((i) => i >= 0);
    let pdf = null;
    if (redIdx.length) pdf = await openPdfjs(await tmp.save());
    for (let i = 0; i < idx.length; i++) {
      const rects = redactions[idx[i]];
      if (rects && rects.length) {
        const pg = await pdf.getPage(i + 1);
        const { jpg, size } = await rasterizeWithRedactions(pg, pg.rotate, rects);
        const img = await out.embedJpg(jpg);
        out.addPage([size.w, size.h]).drawImage(img, { x: 0, y: 0, width: size.w, height: size.h });
      } else {
        const [p] = await out.copyPages(tmp, [i]);
        if (item.strip_metadata !== false) {
          p.node.delete(PDFName.of("Metadata"));
          p.node.delete(PDFName.of("PieceInfo"));
        }
        out.addPage(p);
      }
    }
    if (pdf) await pdf.destroy();
  }

  if (out.getPageCount() === 0) throw new Error("ページがありません");
  out.registerFontkit(window.fontkit);
  // スタンプ文字だけのサブセットフォントを埋め込む
  const font = await out.embedFont(await subsetFont(fm.bytes, text), { subset: false });
  drawStampPdf(out, out.getPage(0), font, text, style, fm, item.stamp_pos || null);
  return out.save({ useObjectStreams: true });
}

/** 編集後1ページ目の情報(プレビュー用): 元ページindexと表示回転角 */
export function firstPageInfo(item, pageCount) {
  const order = item.page_order ?? [...Array(pageCount).keys()];
  return order.length ? { orig: order[0], add: (item.rotations || {})[order[0]] || 0 } : null;
}
