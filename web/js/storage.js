// ブラウザ内保存(IndexedDB)。データは端末内にのみ保存され、外部には送信しない。
//   cases    … 事件情報
//   projects … プロジェクト(証拠説明書1通の単位)の作業状態
//   files    … 取り込んだ元PDF(書証1件ごと)

const DB_NAME = "goshostamp";
const DB_VER = 1;
export const SCHEMA_VERSION = 1;

let dbp = null;
function db() {
  if (dbp) return dbp;
  dbp = new Promise((res, rej) => {
    const rq = indexedDB.open(DB_NAME, DB_VER);
    rq.onupgradeneeded = () => {
      const d = rq.result;
      if (!d.objectStoreNames.contains("cases")) d.createObjectStore("cases", { keyPath: "id" });
      if (!d.objectStoreNames.contains("projects")) d.createObjectStore("projects", { keyPath: "id" }).createIndex("case_id", "case_id");
      if (!d.objectStoreNames.contains("files")) d.createObjectStore("files", { keyPath: "id" });
    };
    rq.onsuccess = () => res(rq.result);
    rq.onerror = () => rej(rq.error);
  });
  return dbp;
}

async function tx(store, mode, fn) {
  const d = await db();
  return new Promise((res, rej) => {
    const t = d.transaction(store, mode);
    let result;
    Promise.resolve(fn(t.objectStore(store))).then((r) => (result = r));
    t.oncomplete = () => res(result);
    t.onerror = () => rej(t.error);
    t.onabort = () => rej(t.error || new Error("保存に失敗しました(容量不足の可能性があります)"));
  });
}

const reqP = (rq) => new Promise((res, rej) => { rq.onsuccess = () => res(rq.result); rq.onerror = () => rej(rq.error); });

export const uid = () => (crypto.randomUUID ? crypto.randomUUID().replace(/-/g, "") : Math.random().toString(16).slice(2) + Date.now().toString(16));
export const now = () => new Date().toISOString().slice(0, 19);

export const getAll = (store) => tx(store, "readonly", (s) => reqP(s.getAll()));
export const get = (store, id) => tx(store, "readonly", (s) => reqP(s.get(id)));
export const put = (store, obj) => tx(store, "readwrite", (s) => reqP(s.put(obj)));
export const del = (store, id) => tx(store, "readwrite", (s) => reqP(s.delete(id)));

export function newCase(info = {}) {
  return { schema_version: SCHEMA_VERSION, id: uid(), case_name: "", court: "", case_number: "", party: "", party_name: "", created_at: now(), ...info };
}

export function newProject(caseId, name, style) {
  return {
    schema_version: SCHEMA_VERSION, id: uid(), case_id: caseId, name,
    created_at: now(), updated_at: now(), items: [],
    stamp_style: { ...style }, use_dai: true, gosho_display: "stamp", zero_pad: 0, seq_prefix: false, title_number: "",
  };
}

export function newItem(name, pageCount, encrypted) {
  return {
    id: uid(), original_name: name, gosho: null, hyomoku: name.replace(/\.pdf$/i, ""),
    created_date: "", author: "", purpose: "", note: "", page_count: pageCount,
    password: "", encrypted: !!encrypted,
    page_order: null, rotations: {}, redactions: {}, stamp_pos: null, strip_metadata: true,
  };
}

export async function saveProject(p) {
  p.updated_at = now();
  await put("projects", p);
}

export async function deleteProject(p) {
  for (const it of p.items) await del("files", it.id);
  await del("projects", p.id);
}

export async function putFile(id, bytes) { await put("files", { id, bytes }); }
export async function getFile(id) {
  const r = await get("files", id);
  if (!r) throw new Error("元PDFが見つかりません");
  return r.bytes;
}

/** 永続化(ブラウザによる自動削除の防止)を要求 */
export async function requestPersist() {
  try { if (navigator.storage && navigator.storage.persist) return await navigator.storage.persist(); } catch { /* noop */ }
  return false;
}
