// HarfBuzz (hb-subset, WebAssembly) によるフォントのサブセット化。
// スタンプに使う文字だけを含む小さなフォントを作り、PDFに埋め込む。
// (pdf-lib 付属の fontkit のサブセット処理は BIZ UDゴシックで一部の字形が欠けるため使わない)

let hbp = null;

/** wasm を読み込む。source: URL文字列 または wasm のバイト列 */
export function loadSubsetter(source) {
  if (hbp) return hbp;
  hbp = (async () => {
    const bytes = typeof source === "string" ? await (await fetch(source)).arrayBuffer() : source;
    const { instance } = await WebAssembly.instantiate(bytes, {});
    return instance.exports;
  })();
  return hbp;
}

/** fontBytes から text に含まれる文字のみのフォント(TTF)を作る */
export async function subsetFont(fontBytes, text) {
  const hb = await hbp;
  if (!hb) throw new Error("サブセット処理が初期化されていません");
  const heap = () => new Uint8Array(hb.memory.buffer);
  const ptr = hb.malloc(fontBytes.byteLength);
  heap().set(new Uint8Array(fontBytes), ptr);
  const blob = hb.hb_blob_create(ptr, fontBytes.byteLength, 2 /* WRITABLE */, 0, 0);
  const face = hb.hb_face_create(blob, 0);
  hb.hb_blob_destroy(blob);
  const input = hb.hb_subset_input_create_or_fail();
  if (!input) throw new Error("フォントのサブセット化に失敗しました");
  const uset = hb.hb_subset_input_unicode_set(input);
  for (const ch of new Set([...text, " "])) hb.hb_set_add(uset, ch.codePointAt(0));
  const sub = hb.hb_subset_or_fail(face, input);
  hb.hb_subset_input_destroy(input);
  if (!sub) { hb.hb_face_destroy(face); hb.free(ptr); throw new Error("フォントのサブセット化に失敗しました"); }
  const rblob = hb.hb_face_reference_blob(sub);
  const off = hb.hb_blob_get_data(rblob, 0);
  const len = hb.hb_blob_get_length(rblob);
  const out = heap().slice(off, off + len);
  hb.hb_blob_destroy(rblob);
  hb.hb_face_destroy(sub);
  hb.hb_face_destroy(face);
  hb.free(ptr);
  if (!len) throw new Error("フォントのサブセット化に失敗しました");
  return out;
}
