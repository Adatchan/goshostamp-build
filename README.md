# 号証スタンプ (GoshoStamp)

裁判所提出用書証PDFへの号証スタンプ付与・墨消し・証拠説明書(Excel)自動生成を行う
Windowsデスクトップアプリ（およびブラウザ版 `web/`）。要件定義書に基づく実装。

## 構成

- main.py                     エントリポイント
- goshostamp/core/            コアロジック(GUI非依存・テスト済み)
  - numbering.py              号証の構造・付番・重複チェック
  - pdf_ops.py                ページ操作 / 復元不可能な墨消し / スタンプ描画
  - excel_out.py              証拠説明書xlsx出力(mints対応ひな型準拠)
  - storage.py                事件フォルダ / プロジェクト永続化・排他制御
  - export.py                 出力パイプライン(編集→墨消し→スタンプ→zip)
- goshostamp/ui/              PySide6 GUI
- goshostamp/resources/       同梱テンプレート(shouko_template.xlsx)
- tests/test_core.py          受け入れテスト(要件定義書6章対応・12件)
- goshostamp.spec             PyInstaller設定
- build_scripts/build.bat     Windowsビルド一括スクリプト
- build_scripts/installer.iss Inno Setupスクリプト
- インストール手順書.md        事務員向け(SmartScreen対応込み)

## ブラウザ版（web/）

インストール不要で、ブラウザだけで同じ作業（スタンプ付与・ページ編集・墨消し・証拠説明書の自動作成）ができる版です。
GitHub Pages で公開します（`.github/workflows/pages.yml`）。

- PDFや入力内容はすべてブラウザ内で処理し、外部のサーバーへは送信しません（CSPで外部への通信を禁止）。
- 作業内容はブラウザ内（IndexedDB）に自動保存します。別のPCへの移行や控えには「バックアップ保存」（zip）を使います。
- スタンプのフォントは BIZ UDゴシック を同梱し、使う文字だけをサブセット化してPDFに埋め込みます。
- 墨消ししたページは出力時に画像化して黒塗りするため、塗った部分の文字・画像はPDFに残りません
  （そのページの文字検索はできなくなります）。パスワード付きPDFは全ページ画像化して出力します。
- 証拠説明書は同梱のmints対応ひな型（または登録した自事務所テンプレート）のXMLを直接書き換え、書式を維持します。

構成:

- web/index.html, web/css/      画面
- web/js/app.js                 メイン画面（事件・プロジェクト・一覧表・出力）
- web/js/editor.js              ページ編集（並べ替え・削除・回転・墨消し）
- web/js/preview.js             スタンプ位置の確認・調整
- web/js/pdfwork.js             PDF処理（ページ操作・墨消し・スタンプ描画）
- web/js/numbering.js           号証の付番・表記・ファイル名
- web/js/excel.js               証拠説明書xlsx出力
- web/js/storage.js             ブラウザ内保存（IndexedDB）
- web/js/subset.js              フォントのサブセット化（HarfBuzz/WebAssembly）
- web/vendor/, web/fonts/       同梱ライブラリ・フォント（web/THIRD_PARTY_LICENSES.md）
- tests/web/                    コアロジックのテスト（`node --test tests/web/*.test.mjs`）

ローカルで試すには `cd web && python -m http.server 8000` を実行し、http://localhost:8000/ を開きます
（ファイルを直接開く file:// では動きません）。

## 開発環境での実行

    pip install PySide6 PyMuPDF openpyxl
    python main.py

## テスト

    pip install pytest
    python -m pytest tests

## Windows向けビルド

1. Windows機で build_scripts\build.bat を実行 → dist\GoshoStamp.exe
2. Inno Setup 6 で build_scripts\installer.iss をコンパイル → GoshoStampSetup.exe

## 設計メモ

- 墨消しは PyMuPDF の add_redact_annot → apply_redactions(images=PDF_REDACT_IMAGE_PIXELS)
  によりテキスト・画像をPDFデータから物理削除。テストで生バイト列への残留なしを確認済み。
- 墨消し座標は「表示どおり(追加回転適用後)」の座標で保存し、出力時はページ操作(回転含む)
  を先に適用してから墨消しする規約で統一。
- スタンプはプレビューと出力で同一の draw_stamp() を使用し、位置の一致を保証。
- ページ回転があるPDFへも derotation_matrix による座標変換で正位置・正立描画。
- 縦書きスタンプは一字ずつ正立で縦積み(数字・英字を寝かせない)。
- プロジェクトはJSON(スキーマバージョン付き)、原子的書き込み、NAS向け簡易ロック付き。
