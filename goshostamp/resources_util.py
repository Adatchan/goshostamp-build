"""リソースパス解決(開発時 / PyInstaller onefile 両対応)。"""
import os
import sys


def resource_path(*rel) -> str:
    if hasattr(sys, "_MEIPASS"):
        return os.path.join(sys._MEIPASS, "goshostamp", "resources", *rel)
    return os.path.join(os.path.dirname(__file__), "resources", *rel)


def default_template_path() -> str:
    return resource_path("shouko_template.xlsx")
