// 汎用UI部品: 要素生成・ダイアログ・トースト・処理中表示

export const $ = (s, r = document) => r.querySelector(s);
export const $$ = (s, r = document) => [...r.querySelectorAll(s)];

/** 要素生成 h("div", {class:"x", onclick}, child...) */
export function h(tag, attrs = {}, ...kids) {
  const el = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs || {})) {
    if (v == null || v === false) continue;
    if (k.startsWith("on")) el.addEventListener(k.slice(2), v);
    else if (k === "class") el.className = v;
    else if (k === "style") el.style.cssText = v;
    else if (k in el && typeof v !== "string") el[k] = v;
    else el.setAttribute(k, v === true ? "" : v);
  }
  for (const c of kids.flat()) if (c != null && c !== false) el.append(c instanceof Node ? c : String(c));
  return el;
}

let toastTimer = null;
export function toast(msg, ms = 3500) {
  const t = $("#toast");
  t.textContent = msg;
  t.hidden = false;
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => (t.hidden = true), ms);
}

export function busy(text, value = null, max = 1) {
  const b = $("#busy");
  if (text === false) { b.hidden = true; return; }
  b.hidden = false;
  $("#busy-text").textContent = text;
  const p = $("#busy-prog");
  if (value == null) { p.removeAttribute("value"); } else { p.max = max; p.value = value; }
}

/**
 * フォームダイアログ。fields: [{name,label,type,value,options,hint,min,max,step,full,placeholder}]
 * 戻り値: 値オブジェクト / キャンセル時 null
 */
export function formDialog({ title, fields = [], ok = "OK", cancel = "キャンセル", body = null, danger = false, width = null }) {
  const dlg = $("#dlg");
  const form = $("#dlg-form");
  form.innerHTML = "";
  if (width) form.style.width = width; else form.style.width = "";
  form.append(h("h3", {}, title));
  if (body) form.append(body instanceof Node ? body : h("p", { style: "white-space:pre-wrap;max-width:560px" }, body));
  const grid = h("div", { class: "fields" });
  const inputs = {};
  for (const f of fields) {
    if (f.type === "section") { grid.append(h("div", { class: "hint", style: "font-weight:bold;color:inherit;margin-top:.6em" }, f.label)); continue; }
    let inp;
    if (f.type === "select") {
      inp = h("select", { name: f.name }, (f.options || []).map(([v, l]) => h("option", { value: v, selected: String(v) === String(f.value) }, l)));
      if (f.editable) { // 候補+自由入力
        inp = h("input", { type: "text", name: f.name, value: f.value ?? "", list: `dl-${f.name}` });
        grid.append(h("datalist", { id: `dl-${f.name}` }, (f.options || []).map(([v]) => h("option", { value: v }))));
      }
    } else if (f.type === "checkbox") {
      inp = h("input", { type: "checkbox", name: f.name, checked: !!f.value });
      grid.append(h("label", { class: "full" }, inp, " ", f.label));
      inputs[f.name] = inp;
      if (f.hint) grid.append(h("div", { class: "hint" }, f.hint));
      continue;
    } else if (f.type === "radio") {
      const wrap = h("div", { class: "row-gap" });
      for (const [v, l] of f.options) wrap.append(h("label", {}, h("input", { type: "radio", name: f.name, value: v, checked: String(v) === String(f.value) }), " ", l));
      inp = wrap;
      inputs[f.name] = { radio: f.name };
    } else if (f.type === "textarea") {
      inp = h("textarea", { name: f.name, rows: f.rows || 3 });
      inp.value = f.value ?? "";
    } else if (f.type === "file") {
      inp = h("input", { type: "file", name: f.name, accept: f.accept || "" });
    } else {
      inp = h("input", { type: f.type || "text", name: f.name, value: f.value ?? "", min: f.min, max: f.max, step: f.step, placeholder: f.placeholder || "" });
    }
    if (!inputs[f.name]) inputs[f.name] = inp;
    grid.append(h("label", { for: f.name }, f.label), inp);
    if (f.hint) grid.append(h("div", { class: "hint" }, f.hint));
  }
  if (fields.length) form.append(grid);
  const okBtn = h("button", { value: "ok", class: danger ? "primary" : "primary" }, ok);
  form.append(h("div", { class: "actions" }, cancel ? h("button", { value: "cancel", formnovalidate: true }, cancel) : null, okBtn));
  return new Promise((res) => {
    const onClose = () => {
      dlg.removeEventListener("close", onClose);
      if (dlg.returnValue !== "ok") return res(null);
      const out = {};
      for (const [k, el] of Object.entries(inputs)) {
        if (el.radio) out[k] = (form.querySelector(`input[name="${el.radio}"]:checked`) || {}).value;
        else if (el.type === "checkbox") out[k] = el.checked;
        else if (el.type === "number") out[k] = el.value === "" ? null : Number(el.value);
        else if (el.type === "file") out[k] = el.files[0] || null;
        else out[k] = el.value;
      }
      res(out);
    };
    dlg.returnValue = "";
    dlg.addEventListener("close", onClose);
    dlg.showModal();
    const first = form.querySelector("input:not([type=checkbox]):not([type=radio]),select,textarea");
    if (first) first.focus();
  });
}

export const confirmDlg = (title, body, ok = "はい") => formDialog({ title, body, ok }).then((r) => r !== null);
export const alertDlg = (title, body) => formDialog({ title, body, ok: "閉じる", cancel: null });

/** ダウンロード */
export function download(bytes, name, type = "application/octet-stream") {
  const url = URL.createObjectURL(new Blob([bytes], { type }));
  const a = h("a", { href: url, download: name });
  document.body.append(a);
  a.click();
  a.remove();
  setTimeout(() => URL.revokeObjectURL(url), 60_000);
}

/** 今日の日付を和暦で(例: 令和8年12月15日) */
export function todayWareki(d = new Date()) {
  const y = d.getFullYear() - 2018;
  return `令和${y === 1 ? "元" : y}年${d.getMonth() + 1}月${d.getDate()}日`;
}

export function timestamp(d = new Date()) {
  const p = (n) => String(n).padStart(2, "0");
  return `${d.getFullYear()}${p(d.getMonth() + 1)}${p(d.getDate())}_${p(d.getHours())}${p(d.getMinutes())}`;
}
