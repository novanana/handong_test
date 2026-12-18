"""Work out which district (분구) and which survey type a file belongs to."""
from __future__ import annotations

import json
import re
from dataclasses import dataclass
from pathlib import Path, PurePosixPath
from typing import Any

ALIASES_PATH = Path(__file__).parent / "data" / "aliases.json"


def load_aliases() -> dict[str, dict[str, list[str]]]:
    return json.loads(ALIASES_PATH.read_text(encoding="utf-8"))


def _squash(text: str) -> str:
    return re.sub(r"\s+", "", text).lower()


def _match(text: str, table: dict[str, list[str]]) -> str | None:
    """Return the canonical name whose longest alias appears in the text."""
    squashed = _squash(text)
    best, best_len = None, 0
    for canonical, aliases in table.items():
        for alias in [canonical, *aliases]:
            a = _squash(alias)
            if a and a in squashed and len(a) > best_len:
                best, best_len = canonical, len(a)
    return best


@dataclass
class DistrictGuess:
    district: str | None
    source: str  # "별칭 사전" | "파일명 추정" | "파일 내용" | "없음"
    warning: str | None = None


def guess_district(file_name: str, meta_values: list[Any], aliases: dict | None = None) -> DistrictGuess:
    table = (aliases or load_aliases())["districts"]
    stem = PurePosixPath(file_name).stem
    from_name = _match(stem, table)
    from_content = next((m for v in meta_values if isinstance(v, str) and (m := _match(v, table))), None)

    if from_name:
        warning = None
        if from_content and from_content != from_name:
            warning = f"파일명은 '{from_name}', 파일 안 처리구역은 '{from_content}'"
        return DistrictGuess(from_name, "별칭 사전", warning)
    if from_content:
        return DistrictGuess(from_content, "파일 내용")
    # unknown project: take the last name-like token, e.g. "...기술진단-둔전1" -> "둔전"
    tokens = [t for t in re.split(r"[-_)\]\(\[\s]+", stem) if t]
    if tokens:
        guess = re.sub(r"(마을)?\d*$", "", tokens[-1])
        if guess:
            return DistrictGuess(guess, "파일명 추정", "별칭 사전에 없는 분구라 파일명에서 추정했어요")
    return DistrictGuess(None, "없음", "분구를 찾지 못했어요")


def guess_category(rel_path: str, aliases: dict | None = None) -> str:
    table = (aliases or load_aliases())["categories"]
    return _match(rel_path, table) or "기타"
