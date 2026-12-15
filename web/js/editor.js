// ページ編集ダイアログ: 並べ替え・削除・回転・墨消し(Python版 edit_dialog.py 相当)
// 墨消し座標は「表示どおり(追加回転適用後)」のpt座標で保存する。
import { $, h, toast } from "./ui.js";
import { openPdfjs, renderPage } from "./pdfwork.js";

const THUMB_W = 118;

/** 回転に合わせて墨消し矩形を変換(deg=+90/-90/180, w,h=回転前の表示サイズpt) */
function rotateRects(rects, deg, w, hh) {
  const d = ((deg % 360) + 360) % 360;
  const pt = (x, y) => (d === 90 ? [hh - y, x] : d === 270 ? [y, w - x] : d === 180 ? [w - x, hh - y] : [x, y]);
  return rects.map(([x0, y0, x1, y1]) => {
    const [a, b] = pt(x0, y0), [c, e] = pt(x1, y1);
    return [Math.min(a, c), Math.min(b, e), Math.max(a, c), Math.max(b, e)];
  });
}

export async function openEditor({ item, bytes, onApply }) {
  const dlg = $("#dlg-big");
  const body = $("#dlg-big-body");
  body.innerHTML = "";
  let pdf;
  try {
    pdf = await openPdfjs(bytes, item.password || "");
  } catch (e) {
    toast("PDFを開けませんでした: " + e.message);
    return;
  }
  const n = pdf.numPages;
  const pages = [];
  for (let i = 0; i < n; i++) pages.push(await pdf.getPage(i + 1));

  const S = {
    order: item.page_order ? [...item.page_order] : [...Array(n).keys()],
    rot: Object.fromEntries(Object.entries(item.rotations || {}).map(([k, v]) => [Number(k), v])),
    red: Object.fromEntries(Object.entries(item.redactions || {}).map(([k, v]) => [Number(k), v.map((r) => [...r])])),
    sel: new Set(), cur: null, redact: false, hist: [],
  };
  S.cur = S.order[0] ?? null;
  const absRot = (o) => (pages[o].rotate + (S.rot[o] || 0)) % 360;
  const visSize = (o) => {
    const vp = pages[o].getViewport({ scale: 1, rotation: absRot(o) });
    return [vp.width, vp.height];
  };
  const snapshot = () => {
    S.hist.push(JSON.stringify({ order: S.order, rot: S.rot, red: S.red }));
    if (S.hist.length > 50) S.hist.shift();
  };
  const undo = () => {
    const s = S.hist.pop();
    if (!s) return toast("元に戻す操作はありません");
    Object.assign(S, JSON.parse(s));
    S.rot = Object.fromEntries(Object.entries(S.rot).map(([k, v]) => [Number(k), v]));
    S.red = Object.fromEntries(Object.entries(S.red).map(([k, v]) => [Number(k), v]));
    if (!S.order.includes(S.cur)) S.cur = S.order[0] ?? null;
    S.sel = new Set([...S.sel].filter((o) => S.order.includes(o)));
    thumbCache.clear();
    rebuildThumbs(); renderMain();
  };

  // ---- UI
  const btnRedact = h("button", { type: "button", onclick: () => setRedact(!S.redact), title: "ページ上をドラッグして黒塗りする範囲を指定" }, "■ 墨消しモード");
  const head = h("div", { class: "big-head" },
    h("h3", {}, `ページ編集: ${item.original_name}`),
    h("button", { type: "button", onclick: () => rotateSel(-90) }, "⟲ 左に回転"),
    h("button", { type: "button", onclick: () => rotateSel(90) }, "⟳ 右に回転"),
    h("button", { type: "button", class: "danger", onclick: deleteSel }, "ページ削除"),
    h("span", { class: "sep", style: "width:1px;height:22px;background:#d0d7de;margin:0 .3em" }),
    btnRedact,
    h("button", { type: "button", onclick: clearRed }, "このページの墨消しを全て解除"),
    h("button", { type: "button", onclick: undo }, "↶ 元に戻す"),
    h("span", { class: "spacer", style: "flex:1" }),
    h("label", { class: "small" }, h("input", { type: "checkbox", id: "ed-meta", checked: item.strip_metadata !== false }), " 出力時にメタデータ（作成者情報等）を削除"));
  const thumbs = h("div", { class: "thumbs" });
  const stage = h("div", { class: "stage" });
  const hint = h("span", { class: "hint-bar" });
  const foot = h("div", { class: "big-foot" }, hint, h("span", { style: "flex:1" }),
    h("button", { type: "button", onclick: () => close(false) }, "キャンセル（編集を破棄）"),
    h("button", { type: "button", class: "primary", onclick: () => close(true) }, "適用"));
  body.append(head, h("div", { class: "big-body" }, thumbs, stage), foot);

  const setHint = () => {
    hint.textContent = S.redact
      ? "墨消しモード: 右のページ上をドラッグして黒塗り範囲を指定します。黒塗りをクリックすると解除できます。"
      : "サムネイルをドラッグで並べ替え / Ctrl・Shift+クリックで複数選択 / Deleteキーで削除 / Ctrl+Zで元に戻す";
  };
  function setRedact(on) {
    S.redact = on;
    btnRedact.classList.toggle("on", on);
    setHint(); renderMain();
  }

  // ---- サムネイル
  const thumbCache = new Map();
  async function thumbCanvas(o) {
    const key = `${o}:${absRot(o)}`;
    if (thumbCache.has(key)) return thumbCache.get(key);
    const [w] = visSize(o);
    const p = renderPage(pages[o], THUMB_W / w, absRot(o)).then((r) => r.canvas);
    thumbCache.set(key, p);
    return p;
  }
  let dragFrom = null;
  function rebuildThumbs() {
    thumbs.innerHTML = "";
    S.order.forEach((o, pos) => {
      const holder = h("div", { style: `width:${THUMB_W}px;height:${Math.round(THUMB_W * 1.414)}px;display:flex;align-items:center;justify-content:center` });
      const nRed = (S.red[o] || []).length;
      const el = h("div", {
        class: `thumb ${S.sel.has(o) ? "sel" : ""} ${S.cur === o ? "cur" : ""}`, draggable: "true",
        onclick: (e) => select(o, e),
        ondragstart: (e) => { dragFrom = pos; el.classList.add("dragging"); e.dataTransfer.effectAllowed = "move"; e.dataTransfer.setData("text/plain", String(pos)); },
        ondragend: () => el.classList.remove("dragging"),
        ondragover: (e) => { e.preventDefault(); e.stopPropagation(); },
        ondrop: (e) => { e.preventDefault(); e.stopPropagation(); moveTo(dragFrom, pos); },
      }, holder, `${pos + 1}（元p.${o + 1}）`, nRed ? h("span", { class: "badge red rd" }, `墨${nRed}`) : null);
      thumbs.append(el);
      thumbCanvas(o).then((c) => {
        const cc = h("canvas", { width: c.width, height: c.height });
        cc.getContext("2d").drawImage(c, 0, 0);
        const sc = Math.min(1, (THUMB_W * 1.414) / c.height);
        cc.style.width = `${c.width * sc}px`;
        holder.replaceChildren(cc);
      });
    });
    if (!S.order.length) thumbs.append(h("p", { class: "muted" }, "ページがありません"));
  }
  function moveTo(from, to) {
    if (from == null || from === to) return;
    snapshot();
    const moving = S.sel.has(S.order[from]) && S.sel.size > 1 ? S.order.filter((o) => S.sel.has(o)) : [S.order[from]];
    const target = S.order[to];
    const rest = S.order.filter((o) => !moving.includes(o));
    let idx = moving.includes(target) ? rest.length : rest.indexOf(target);
    if (to > from && !moving.includes(target)) idx += 1;
    rest.splice(idx, 0, ...moving);
    S.order = rest;
    rebuildThumbs();
  }
  let anchor = null;
  function select(o, e) {
    if (e.shiftKey && anchor != null) {
      const a = S.order.indexOf(anchor), b = S.order.indexOf(o);
      S.sel = new Set(S.order.slice(Math.min(a, b), Math.max(a, b) + 1));
    } else if (e.ctrlKey || e.metaKey) {
      S.sel.has(o) ? S.sel.delete(o) : S.sel.add(o);
      anchor = o;
    } else {
      S.sel = new Set([o]);
      anchor = o;
    }
    S.cur = o;
    rebuildThumbs(); renderMain();
  }
  const targets = () => (S.sel.size ? [...S.sel] : S.cur != null ? [S.cur] : []);
  function rotateSel(deg) {
    const t = targets();
    if (!t.length) return;
    snapshot();
    for (const o of t) {
      const [w, hh] = visSize(o);
      if (S.red[o]) S.red[o] = rotateRects(S.red[o], deg, w, hh);
      S.rot[o] = ((((S.rot[o] || 0) + deg) % 360) + 360) % 360;
      if (!S.rot[o]) delete S.rot[o];
    }
    rebuildThumbs(); renderMain();
  }
  function deleteSel() {
    const t = targets();
    if (!t.length) return;
    if (t.length >= S.order.length) return toast("すべてのページは削除できません");
    snapshot();
    const firstPos = Math.min(...t.map((o) => S.order.indexOf(o)));
    S.order = S.order.filter((o) => !t.includes(o));
    S.sel.clear();
    S.cur = S.order[Math.min(firstPos, S.order.length - 1)] ?? null;
    rebuildThumbs(); renderMain();
  }
  function clearRed() {
    if (S.cur == null || !(S.red[S.cur] || []).length) return;
    snapshot();
    delete S.red[S.cur];
    rebuildThumbs(); renderMain();
  }

  // ---- メイン表示
  let mainTok = 0;
  async function renderMain() {
    const tok = ++mainTok;
    stage.innerHTML = "";
    const o = S.cur;
    if (o == null) return;
    const [w, hh] = visSize(o);
    const avail = Math.max(300, stage.clientWidth - 40), availH = Math.max(300, stage.clientHeight - 40);
    const scale = Math.min(avail / w, availH / hh, 2.5) * (window.devicePixelRatio || 1);
    const css = scale / (window.devicePixelRatio || 1);
    const { canvas } = await renderPage(pages[o], scale, absRot(o));
    if (tok !== mainTok) return;
    canvas.style.width = `${w * css}px`;
    const ov = h("canvas", { class: "overlay", width: canvas.width, height: canvas.height });
    ov.style.width = `${w * css}px`;
    const box = h("div", { class: `page-box ${S.redact ? "redact" : ""}` }, canvas, ov);
    stage.append(box);
    const ctx = ov.getContext("2d");
    const draw = (tmp) => {
      ctx.clearRect(0, 0, ov.width, ov.height);
      for (const r of [...(S.red[o] || []), ...(tmp ? [tmp] : [])]) {
        const [x0, y0, x1, y1] = r.map((v) => v * scale);
        ctx.fillStyle = r === tmp ? "rgba(0,0,0,.5)" : "rgba(0,0,0,.85)";
        ctx.fillRect(x0, y0, x1 - x0, y1 - y0);
        ctx.strokeStyle = "#e5534b"; ctx.lineWidth = 2;
        ctx.strokeRect(x0, y0, x1 - x0, y1 - y0);
      }
    };
    draw();
    const toPt = (e) => {
      const b = ov.getBoundingClientRect();
      return [Math.max(0, Math.min(w, (e.clientX - b.left) / css)), Math.max(0, Math.min(hh, (e.clientY - b.top) / css))];
    };
    let start = null;
    ov.onpointerdown = (e) => {
      if (!S.redact) return;
      const p = toPt(e);
      const hit = (S.red[o] || []).findIndex(([x0, y0, x1, y1]) => p[0] >= x0 && p[0] <= x1 && p[1] >= y0 && p[1] <= y1);
      if (hit >= 0) {
        snapshot();
        S.red[o].splice(hit, 1);
        if (!S.red[o].length) delete S.red[o];
        draw(); rebuildThumbs();
        return;
      }
      start = p;
      ov.setPointerCapture(e.pointerId);
    };
    ov.onpointermove = (e) => {
      if (!start) return;
      const p = toPt(e);
      draw([Math.min(start[0], p[0]), Math.min(start[1], p[1]), Math.max(start[0], p[0]), Math.max(start[1], p[1])]);
    };
    ov.onpointerup = (e) => {
      if (!start) return;
      const p = toPt(e);
      const r = [Math.min(start[0], p[0]), Math.min(start[1], p[1]), Math.max(start[0], p[0]), Math.max(start[1], p[1])];
      start = null;
      if (r[2] - r[0] < 2 || r[3] - r[1] < 2) { draw(); return; }
      snapshot();
      (S.red[o] ||= []).push(r.map((v) => Math.round(v * 100) / 100));
      draw(); rebuildThumbs();
    };
  }

  const onKey = (e) => {
    if (e.target.tagName === "INPUT") return;
    if (e.key === "Delete" || e.key === "Backspace") { e.preventDefault(); deleteSel(); }
    if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "z") { e.preventDefault(); undo(); }
  };
  const onResize = () => renderMain();

  function close(apply) {
    if (apply) {
      const identity = S.order.length === n && S.order.every((o, i) => o === i);
      item.page_order = identity ? null : [...S.order];
      item.rotations = Object.fromEntries(Object.entries(S.rot).filter(([k, v]) => v && S.order.includes(Number(k))));
      item.redactions = Object.fromEntries(Object.entries(S.red).filter(([k, v]) => v.length && S.order.includes(Number(k))));
      item.strip_metadata = $("#ed-meta").checked;
      // ページ構成が変わったらスタンプ位置は既定に戻す
      if (item._first !== `${S.order[0]}:${S.rot[S.order[0]] || 0}`) item.stamp_pos = null;
    }
    delete item._first;
    document.removeEventListener("keydown", onKey);
    window.removeEventListener("resize", onResize);
    dlg.close();
    pdf.destroy();
    if (apply) onApply();
  }
  item._first = `${S.order[0]}:${S.rot[S.order[0]] || 0}`;
  dlg.onclose = null;
  dlg.oncancel = (e) => { e.preventDefault(); close(false); };
  document.addEventListener("keydown", onKey);
  window.addEventListener("resize", onResize);
  setHint();
  dlg.showModal();
  rebuildThumbs();
  requestAnimationFrame(renderMain);
}
