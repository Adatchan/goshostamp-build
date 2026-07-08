# 号証スタンプ (GoshoStamp)

裁判所提出用書証PDFへの号証スタンプ付与・墨消し・証拠説明書(Excel)自動生成を行う
Windowsデスクトップアプリ。要件定義書に基づく実装。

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
