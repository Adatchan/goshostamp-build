"""事件フォルダ・プロジェクト管理と永続化。

構造:
  事件フォルダ/
    .goshostamp_case.json        … 事件情報(事件番号・裁判所・当事者)
    <プロジェクト名>/
      project.json               … 作業状態(スキーマバージョン付き)
      sources/                   … 取り込みコピーした元PDF
      output/                    … 出力物(zip, xlsx)。上書きせずタイムスタンプ別名
      .lock                      … 簡易排他制御

プロジェクトファイルはJSON(可読・スキーマバージョン付き)。自動保存対応。
"""
from __future__ import annotations

import json
import os
import shutil
import socket
import time
import uuid
from dataclasses import dataclass, field, asdict
from pathlib import Path
from typing import Optional

from .numbering import GoshoNumber
from .pdf_ops import StampStyle

SCHEMA_VERSION = 1
CASE_FILE = ".goshostamp_case.json"
PROJECT_FILE = "project.json"
LOCK_FILE = ".lock"
LOCK_STALE_SEC = 6 * 3600


# ---------------------------------------------------------------- データモデル

@dataclass
class EvidenceItem:
    """キューの1行 = 書証1点。"""
    id: str = field(default_factory=lambda: uuid.uuid4().hex)
    source_path: str = ""                 # sources/ 内の取り込みコピーへの相対パス
    original_name: str = ""               # 元ファイル名(表示用)
    gosho: Optional[dict] = None          # GoshoNumber.to_dict()
    hyomoku: str = ""
    created_date: str = ""                # 自由書式テキスト
    author: str = ""
    purpose: str = ""
    note: str = ""
    page_count: int = 0
    password: str = ""                    # 暗号化PDF用(プロジェクト内保存)
    # 編集状態
    page_order: Optional[list] = None     # 残すページの元index列(None=未編集)
    rotations: dict = field(default_factory=dict)   # {元index(str): 加算角}
    redactions: dict = field(default_factory=dict)  # {元index(str): [[x0,y0,x1,y1],...]}
    stamp_pos: Optional[list] = None      # [x,y] pt。None=デフォルト位置
    strip_metadata: bool = True

    def gosho_number(self) -> Optional[GoshoNumber]:
        return GoshoNumber.from_dict(self.gosho) if self.gosho else None

    @property
    def edited(self) -> bool:
        return bool(self.page_order is not None or self.rotations or self.redactions)


@dataclass
class ProjectData:
    schema_version: int = SCHEMA_VERSION
    name: str = ""
    created_at: str = ""
    updated_at: str = ""
    items: list = field(default_factory=list)      # list[EvidenceItem asdict]
    stamp_style: dict = field(default_factory=lambda: StampStyle().to_dict())
    use_dai: bool = True                            # 「第」あり(デフォルト)
    gosho_display: str = "stamp"                    # 証拠説明書の号証欄: stamp|short
    zero_pad: int = 0
    seq_prefix: bool = False                        # zip内ファイル名の連番プレフィックス
    title_number: str = ""                          # 証拠説明書(n)


@dataclass
class CaseInfo:
    schema_version: int = SCHEMA_VERSION
    case_name: str = ""            # 事件名(フォルダ名と独立に保持)
    court: str = ""                # 例: 岡山地方裁判所
    case_number: str = ""          # 例: 令和8年(ワ)第123号
    party: str = ""                # 例: 原告
    party_name: str = ""           # 例: 山田太郎


# ---------------------------------------------------------------- 事件フォルダ

def _now() -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%S")


def is_case_folder(path: str) -> bool:
    return os.path.exists(os.path.join(path, CASE_FILE))


def create_case_folder(path: str, info: CaseInfo) -> None:
    os.makedirs(path, exist_ok=True)
    save_case_info(path, info)


def load_case_info(path: str) -> CaseInfo:
    with open(os.path.join(path, CASE_FILE), encoding="utf-8") as f:
        d = json.load(f)
    info = CaseInfo()
    for k, v in d.items():
        if hasattr(info, k):
            setattr(info, k, v)
    return info


def save_case_info(path: str, info: CaseInfo) -> None:
    _atomic_write_json(os.path.join(path, CASE_FILE), asdict(info))


def list_projects(case_path: str) -> list[dict]:
    """プロジェクト一覧(名前・更新日時・証拠点数)。"""
    result = []
    for name in sorted(os.listdir(case_path)):
        pdir = os.path.join(case_path, name)
        pfile = os.path.join(pdir, PROJECT_FILE)
        if os.path.isdir(pdir) and os.path.exists(pfile):
            try:
                with open(pfile, encoding="utf-8") as f:
                    d = json.load(f)
                result.append({"name": name, "updated_at": d.get("updated_at", ""),
                               "count": len(d.get("items", []))})
            except Exception:
                result.append({"name": name, "updated_at": "(読込エラー)", "count": 0})
    return result


def used_gosho_keys(case_path: str, exclude_project: str = "") -> set[tuple]:
    """事件フォルダ内の他プロジェクトで使用済みの号証キー集合(重複警告用)。"""
    keys: set[tuple] = set()
    for p in list_projects(case_path):
        if p["name"] == exclude_project:
            continue
        try:
            proj = ProjectStore(case_path, p["name"]).load()
            for it in proj.items:
                g = it.get("gosho")
                if g:
                    keys.add(GoshoNumber.from_dict(g).key())
        except Exception:
            pass
    return keys


# ---------------------------------------------------------------- プロジェクト

class ProjectLockedError(RuntimeError):
    pass


class ProjectStore:
    """1プロジェクトの保存・読込・取り込みコピー・排他制御を担う。"""

    def __init__(self, case_path: str, project_name: str):
        self.case_path = case_path
        self.name = project_name
        self.dir = os.path.join(case_path, project_name)
        self.sources_dir = os.path.join(self.dir, "sources")
        self.output_dir = os.path.join(self.dir, "output")

    # ---- ライフサイクル
    def create(self) -> ProjectData:
        os.makedirs(self.sources_dir, exist_ok=True)
        os.makedirs(self.output_dir, exist_ok=True)
        data = ProjectData(name=self.name, created_at=_now(), updated_at=_now())
        self.save(data)
        return data

    def load(self) -> ProjectData:
        with open(os.path.join(self.dir, PROJECT_FILE), encoding="utf-8") as f:
            d = json.load(f)
        if d.get("schema_version", 0) > SCHEMA_VERSION:
            raise RuntimeError("このプロジェクトは新しいバージョンのアプリで作成されています")
        data = ProjectData()
        for k, v in d.items():
            if hasattr(data, k):
                setattr(data, k, v)
        return data

    def save(self, data: ProjectData) -> None:
        data.updated_at = _now()
        _atomic_write_json(os.path.join(self.dir, PROJECT_FILE), asdict(data))

    def duplicate(self, new_name: str) -> "ProjectStore":
        dst = ProjectStore(self.case_path, new_name)
        shutil.copytree(self.dir, dst.dir)
        data = dst.load()
        data.name = new_name
        dst.save(data)
        return dst

    def rename(self, new_name: str) -> "ProjectStore":
        dst_dir = os.path.join(self.case_path, new_name)
        os.rename(self.dir, dst_dir)
        dst = ProjectStore(self.case_path, new_name)
        data = dst.load()
        data.name = new_name
        dst.save(data)
        return dst

    def delete(self) -> None:
        shutil.rmtree(self.dir)

    # ---- 元PDFの取り込みコピー(推奨方式: 事件フォルダの自己完結性を担保)
    def import_pdf(self, src: str) -> str:
        os.makedirs(self.sources_dir, exist_ok=True)
        base = os.path.basename(src)
        dst = os.path.join(self.sources_dir, f"{uuid.uuid4().hex[:8]}_{base}")
        shutil.copy2(src, dst)
        os.chmod(dst, 0o444) if os.name != "nt" else None
        return os.path.relpath(dst, self.dir)

    def abs_source(self, rel: str) -> str:
        return os.path.join(self.dir, rel)

    # ---- 排他制御(NAS共有を想定した簡易ロック)
    def acquire_lock(self, force: bool = False) -> None:
        lock = os.path.join(self.dir, LOCK_FILE)
        if os.path.exists(lock) and not force:
            try:
                with open(lock, encoding="utf-8") as f:
                    info = json.load(f)
                if time.time() - info.get("ts", 0) < LOCK_STALE_SEC:
                    raise ProjectLockedError(
                        f"このプロジェクトは {info.get('host','別のPC')} で開かれている可能性があります")
            except (json.JSONDecodeError, OSError):
                pass  # 壊れたロックは奪取
        _atomic_write_json(lock, {"host": socket.gethostname(), "ts": time.time()})

    def release_lock(self) -> None:
        try:
            os.remove(os.path.join(self.dir, LOCK_FILE))
        except OSError:
            pass


def _atomic_write_json(path: str, obj) -> None:
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(obj, f, ensure_ascii=False, indent=2)
    os.replace(tmp, path)


# ---------------------------------------------------------------- 最近使った事件

def recent_cases_file() -> str:
    base = os.environ.get("APPDATA") or os.path.expanduser("~/.config")
    d = os.path.join(base, "GoshoStamp")
    os.makedirs(d, exist_ok=True)
    return os.path.join(d, "recent.json")


def load_recent_cases() -> list[str]:
    try:
        with open(recent_cases_file(), encoding="utf-8") as f:
            return [p for p in json.load(f) if os.path.isdir(p)]
    except Exception:
        return []


def push_recent_case(path: str) -> None:
    lst = load_recent_cases()
    if path in lst:
        lst.remove(path)
    lst.insert(0, path)
    _atomic_write_json(recent_cases_file(), lst[:10])


def app_settings_file() -> str:
    return os.path.join(os.path.dirname(recent_cases_file()), "settings.json")


def load_app_settings() -> dict:
    try:
        with open(app_settings_file(), encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return {}


def save_app_settings(d: dict) -> None:
    _atomic_write_json(app_settings_file(), d)
