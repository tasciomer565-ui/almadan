"""Türkiye 81 il ve ilçe veri seti erişim modülü (audit #56).

Yalnızca aranabilir il/ilçe seçici ve bölgesel katalog tercihi için kullanılır;
kesinlikle sahte şube koordinatı veya uydurma mesafe hesaplamaz.
"""
from __future__ import annotations

import json
from functools import lru_cache
from pathlib import Path
from typing import Any

_DATA_PATH = Path(__file__).resolve().parent.parent / "public" / "static" / "tr-cities.json"


def _fold_tr(text: str) -> str:
    return (
        (text or "")
        .replace("İ", "i")
        .replace("I", "ı")
        .replace("Ş", "ş")
        .replace("Ğ", "ğ")
        .replace("Ü", "ü")
        .replace("Ö", "ö")
        .replace("Ç", "ç")
        .lower()
        .replace("ı", "i")
        .replace("ş", "s")
        .replace("ğ", "g")
        .replace("ü", "u")
        .replace("ö", "o")
        .replace("ç", "c")
        .strip()
    )


@lru_cache(maxsize=1)
def load_tr_provinces() -> list[dict[str, Any]]:
    raw = json.loads(_DATA_PATH.read_text(encoding="utf-8"))
    return raw if isinstance(raw, list) else []


def search_tr_locations(query: str = "") -> list[dict[str, Any]]:
    provinces = load_tr_provinces()
    q = _fold_tr(query)
    if not q:
        return provinces
    out: list[dict[str, Any]] = []
    for p in provinces:
        pname = _fold_tr(p.get("name", ""))
        code = str(p.get("code", ""))
        if q in pname or q == code:
            out.append(p)
            continue
        matched_districts = [d for d in p.get("districts", []) if q in _fold_tr(d)]
        if matched_districts:
            out.append({**p, "districts": matched_districts})
    return out
