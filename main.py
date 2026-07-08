"""号証スタンプ - エントリポイント。

例外はスタックトレースを見せず、平易な日本語ダイアログで表示する。
"""
import sys
import traceback

from PySide6.QtGui import QFont
from PySide6.QtWidgets import QApplication, QDialog, QMessageBox

from goshostamp.ui.start_dialog import StartDialog
from goshostamp.ui.main_window import MainWindow


def _excepthook(etype, value, tb):
    traceback.print_exception(etype, value, tb)
    try:
        QMessageBox.critical(
            None, "エラー",
            "予期しないエラーが発生しました。作業内容は自動保存されています。\n"
            "アプリを再起動して同じプロジェクトを開くと続きから再開できます。\n\n"
            f"内容: {value}")
    except Exception:
        pass


def main() -> int:
    sys.excepthook = _excepthook
    app = QApplication(sys.argv)
    app.setApplicationName("号証スタンプ")
    for family in ("BIZ UDGothic", "BIZ UDゴシック", "Yu Gothic UI", "Meiryo UI"):
        f = QFont(family, 10)
        if f.exactMatch() or family.startswith("BIZ"):
            app.setFont(f)
            break

    while True:
        start = StartDialog()
        if start.exec() != QDialog.Accepted or not start.selected_store:
            return 0
        store = start.selected_store
        try:
            data = store.load()
        except Exception as e:
            QMessageBox.warning(None, "エラー", f"プロジェクトを開けませんでした。\n{e}")
            store.release_lock()
            continue
        win = MainWindow(store, data)
        win.show()
        app.exec()
        return 0


if __name__ == "__main__":
    sys.exit(main())
