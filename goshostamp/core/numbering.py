"""号証の付番・表記生成モジュール。

号証は 記号(甲/乙/丙/弁/職/検/任意) + 補助記号(A/B等、空欄可) + 番号 + 枝番(空欄可)
を分離して保持し、表記形式ごとに文字列を生成する。
"""
from __future__ import annotations

from dataclasses import dataclass, field, asdict
from typing import Optional


@dataclass
class GoshoNumber:
    """号証番号の構造体。"""
    symbol: str = "甲"          # 記号(甲・乙・丙・弁・職・検など、自由入力可)
    sub_symbol: str = ""        # 補助記号(A, B など。空欄可)
    number: int = 1             # 本番号
    branch: Optional[int] = None  # 枝番(「の1」の1。None=枝番なし)

    def stamp_text(self, use_dai: bool = True) -> str:
        """スタンプ用の正式表記。例: 甲B第3号証の2"""
        dai = "第" if use_dai else ""
        s = f"{self.symbol}{self.sub_symbol}{dai}{self.number}号証"
        if self.branch is not None:
            s += f"の{self.branch}"
        return s

    def short_text(self, zero_pad: int = 0) -> str:
        """証拠説明書用の短縮表記。例: 甲B3-2 / 甲003-2(zero_pad=3)"""
        num = str(self.number).zfill(zero_pad) if zero_pad > 0 else str(self.number)
        s = f"{self.symbol}{self.sub_symbol}{num}"
        if self.branch is not None:
            s += f"-{self.branch}"
        return s

    def key(self) -> tuple:
        """重複判定用キー。枝番が異なれば別号証。"""
        return (self.symbol, self.sub_symbol, self.number, self.branch)

    def base_key(self) -> tuple:
        """枝番を除いたキー(同一号証の枝番グループ判定用)。"""
        return (self.symbol, self.sub_symbol, self.number)

    def to_dict(self) -> dict:
        return asdict(self)

    @classmethod
    def from_dict(cls, d: dict) -> "GoshoNumber":
        return cls(
            symbol=d.get("symbol", "甲"),
            sub_symbol=d.get("sub_symbol", ""),
            number=int(d.get("number", 1)),
            branch=(int(d["branch"]) if d.get("branch") is not None else None),
        )


def assign_sequential(count: int, symbol: str, sub_symbol: str, start: int) -> list[GoshoNumber]:
    """一括連番付番。count件に start から連番を振る。"""
    return [GoshoNumber(symbol, sub_symbol, start + i, None) for i in range(count)]


def assign_branches(count: int, symbol: str, sub_symbol: str, number: int,
                    start_branch: int = 1) -> list[GoshoNumber]:
    """枝番一括付与。同一号証番号に枝番1,2,3...を振る。"""
    return [GoshoNumber(symbol, sub_symbol, number, start_branch + i) for i in range(count)]


def find_duplicates(numbers: list[GoshoNumber]) -> list[tuple]:
    """重複キーの一覧を返す(枝番が異なれば重複ではない)。"""
    seen: dict[tuple, int] = {}
    dups = []
    for n in numbers:
        k = n.key()
        seen[k] = seen.get(k, 0) + 1
    for k, c in seen.items():
        if c > 1:
            dups.append(k)
    return dups


def cross_project_conflicts(current: list[GoshoNumber],
                            used_keys: set[tuple]) -> list[GoshoNumber]:
    """同一事件フォルダ内の他プロジェクトで使用済みの号証との衝突を返す(警告用)。"""
    return [n for n in current if n.key() in used_keys]
