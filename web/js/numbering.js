// 号証の付番・表記生成（Python版 goshostamp/core/numbering.py と同等）
// 号証 = 記号 + 補助記号 + 番号 + 枝番(null=なし)

export function makeGosho(symbol = "甲", sub_symbol = "", number = 1, branch = null) {
  return { symbol, sub_symbol, number: Number(number), branch: branch == null ? null : Number(branch) };
}

/** スタンプ用の正式表記。例: 甲B第3号証の2 */
export function stampText(g, useDai = true) {
  let s = `${g.symbol}${g.sub_symbol}${useDai ? "第" : ""}${g.number}号証`;
  if (g.branch != null) s += `の${g.branch}`;
  return s;
}

/** 証拠説明書用の短縮表記。例: 甲B3-2 / 甲003-2(zeroPad=3) */
export function shortText(g, zeroPad = 0) {
  const num = zeroPad > 0 ? String(g.number).padStart(zeroPad, "0") : String(g.number);
  let s = `${g.symbol}${g.sub_symbol}${num}`;
  if (g.branch != null) s += `-${g.branch}`;
  return s;
}

/** 重複判定用キー(枝番が異なれば別号証) */
export function goshoKey(g) {
  return JSON.stringify([g.symbol, g.sub_symbol, g.number, g.branch]);
}

export function assignSequential(count, symbol, sub, start) {
  return Array.from({ length: count }, (_, i) => makeGosho(symbol, sub, start + i, null));
}

export function assignBranches(count, symbol, sub, number, startBranch = 1) {
  return Array.from({ length: count }, (_, i) => makeGosho(symbol, sub, number, startBranch + i));
}

/** 重複している号証の一覧(代表オブジェクト)を返す */
export function findDuplicates(list) {
  const cnt = new Map();
  for (const g of list) {
    const k = goshoKey(g);
    cnt.set(k, (cnt.get(k) || { g, n: 0 }));
    cnt.get(k).n++;
  }
  return [...cnt.values()].filter((v) => v.n > 1).map((v) => v.g);
}

/** 他プロジェクトで使用済みの号証との衝突 */
export function crossProjectConflicts(list, usedKeys) {
  return list.filter((g) => usedKeys.has(goshoKey(g)));
}

// ---------------------------------------------------------------- ファイル名

const FORBIDDEN = { "\\": "＼", "/": "／", ":": "：", "*": "＊", "?": "？", '"': "＂", "<": "＜", ">": "＞", "|": "｜" };

/** 禁止文字を全角に置換。改行は半角スペースへ。[結果, 置換有無] */
export function sanitizeFilename(name) {
  let replaced = false;
  const s = name.replace(/\r\n|\n|\r/g, " ");
  let out = "";
  for (const ch of s) {
    if (FORBIDDEN[ch]) { out += FORBIDDEN[ch]; replaced = true; } else out += ch;
  }
  return [out.trim(), replaced];
}
