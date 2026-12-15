// ブラウザ版コアロジックのテスト(依存なし: node --test tests/web)
import { test } from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import { createRequire } from "node:module";
import { makeGosho, stampText, shortText, assignSequential, assignBranches, findDuplicates, sanitizeFilename, goshoKey } from "../../web/js/numbering.js";
import { writeShokoSetsumeisho } from "../../web/js/excel.js";
import { loadSubsetter, subsetFont } from "../../web/js/subset.js";

const require = createRequire(import.meta.url);
const JSZip = require("../../web/vendor/jszip.min.js");
const root = new URL("../../web/", import.meta.url);

test("号証の表記", () => {
  const g = makeGosho("甲", "B", 3, 2);
  assert.equal(stampText(g), "甲B第3号証の2");
  assert.equal(stampText(g, false), "甲B3号証の2");
  assert.equal(shortText(g), "甲B3-2");
  assert.equal(shortText(makeGosho("乙", "", 7, null), 3), "乙007");
});

test("一括付番・枝番", () => {
  assert.deepEqual(assignSequential(3, "甲", "", 5).map((g) => stampText(g)), ["甲第5号証", "甲第6号証", "甲第7号証"]);
  assert.deepEqual(assignBranches(2, "乙", "", 4).map((g) => stampText(g)), ["乙第4号証の1", "乙第4号証の2"]);
});

test("重複判定(枝番違いは別号証)", () => {
  const a = makeGosho("甲", "", 1, null), b = makeGosho("甲", "", 1, 1), c = makeGosho("甲", "", 1, null);
  const d = findDuplicates([a, b, c]);
  assert.equal(d.length, 1);
  assert.equal(goshoKey(d[0]), goshoKey(a));
});

test("ファイル名の禁止文字は全角に置換", () => {
  assert.deepEqual(sanitizeFilename("甲第1号証 契約書/写し:1?\n"), ["甲第1号証 契約書／写し：1？", true]);
  assert.deepEqual(sanitizeFilename("甲第2号証 領収書"), ["甲第2号証 領収書", false]);
});

async function readSheet(bytes) {
  const z = await JSZip.loadAsync(bytes);
  return { sheet: await z.file("xl/worksheets/sheet1.xml").async("string"), wb: await z.file("xl/workbook.xml").async("string") };
}

test("証拠説明書: ひな型の行数以内", async () => {
  const tpl = fs.readFileSync(new URL("assets/shouko_template.xlsx", root));
  const out = await writeShokoSetsumeisho(JSZip, tpl, [{ gosho: "甲第1号証", hyomoku: "契約書<原本>", date: "令和8年1月2日", author: "A&B", purpose: "成立", note: "" }],
    { court_case_line: "岡山地方裁判所　令和8年(ワ)第123号", title_number: "2", submit_date: "令和8年7月10日", party: "原告" });
  const { sheet } = await readSheet(out);
  assert.match(sheet, /<c r="A12" s="11" t="inlineStr"><is><t xml:space="preserve">甲第1号証<\/t>/);
  assert.match(sheet, /契約書&lt;原本&gt;/);
  assert.match(sheet, /A&amp;B/);
  assert.match(sheet, /証  拠  説  明  書（2）/);
  assert.match(sheet, /<c r="C13" s="12" t="s">/); // 未使用行のプレースホルダは残す
});

test("証拠説明書: 行不足時は書式を複製して追加", async () => {
  const tpl = fs.readFileSync(new URL("assets/shouko_template.xlsx", root));
  const rows = Array.from({ length: 20 }, (_, i) => ({ gosho: `甲第${i + 1}号証`, hyomoku: "x" }));
  const { sheet, wb } = await readSheet(await writeShokoSetsumeisho(JSZip, tpl, rows, null));
  assert.match(sheet, /<row r="31"[^>]*ht="93"[^>]*><c r="A31" s="11" t="inlineStr"><is><t xml:space="preserve">甲第20号証/);
  assert.match(sheet, /<mergeCell ref="E31:F31"\/>/);
  assert.match(sheet, /<row r="32"[^>]*ht="21"/); // 後続行は下へずれる
  assert.match(wb, /\$A\$1:\$G\$31</);
});

test("スタンプ用フォントのサブセット化", async () => {
  await loadSubsetter(fs.readFileSync(new URL("vendor/harfbuzz-subset.wasm", root)));
  const font = fs.readFileSync(new URL("fonts/BIZUDGothic-Regular.ttf", root));
  const sub = await subsetFont(font, "甲第1号証の2");
  assert.ok(sub.length > 1000 && sub.length < 50000, `size ${sub.length}`);
  assert.equal(new DataView(sub.buffer, sub.byteOffset).getUint32(0), 0x00010000); // TrueType
});
