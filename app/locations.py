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


# Türkiye 81 il merkezi koordinatları (tarayıcı Geolocation / IP koordinatı ile
# harici API bağımlılığı olmadan en yakın ili tespit etmek için).
_PROVINCE_CENTERS: dict[str, tuple[float, float]] = {
    "Adana": (37.00, 35.32), "Adıyaman": (37.76, 38.28), "Afyonkarahisar": (38.76, 30.54),
    "Ağrı": (39.72, 43.05), "Amasya": (40.65, 35.83), "Ankara": (39.93, 32.85),
    "Antalya": (36.89, 30.71), "Artvin": (41.18, 41.82), "Aydın": (37.85, 27.84),
    "Balıkesir": (39.65, 27.88), "Bilecik": (40.14, 29.98), "Bingöl": (38.88, 40.50),
    "Bitlis": (38.40, 42.11), "Bolu": (40.73, 31.61), "Burdur": (37.72, 30.29),
    "Bursa": (40.19, 29.06), "Çanakkale": (40.15, 26.41), "Çankırı": (40.60, 33.62),
    "Çorum": (40.55, 34.95), "Denizli": (37.77, 29.09), "Diyarbakır": (37.91, 40.24),
    "Edirne": (41.68, 26.56), "Elazığ": (38.67, 39.22), "Erzincan": (39.75, 39.49),
    "Erzurum": (39.90, 41.27), "Eskişehir": (39.78, 30.52), "Gaziantep": (37.06, 37.38),
    "Giresun": (40.91, 38.39), "Gümüşhane": (40.46, 39.48), "Hakkari": (37.57, 43.74),
    "Hatay": (36.20, 36.16), "Isparta": (37.76, 30.55), "Mersin": (36.81, 34.64),
    "İstanbul": (41.01, 28.98), "İzmir": (38.42, 27.14), "Kars": (40.60, 43.09),
    "Kastamonu": (41.38, 33.78), "Kayseri": (38.73, 35.49), "Kırklareli": (41.73, 27.22),
    "Kırşehir": (39.15, 34.16), "Kocaeli": (40.77, 29.92), "Konya": (37.87, 32.48),
    "Kütahya": (39.42, 29.98), "Malatya": (38.35, 38.31), "Manisa": (38.61, 27.43),
    "Kahramanmaraş": (37.58, 36.93), "Mardin": (37.31, 40.74), "Muğla": (37.21, 28.36),
    "Muş": (38.74, 41.49), "Nevşehir": (38.62, 34.71), "Niğde": (37.97, 34.68),
    "Ordu": (40.98, 37.88), "Rize": (41.02, 40.52), "Sakarya": (40.77, 30.40),
    "Samsun": (41.29, 36.33), "Siirt": (37.93, 41.94), "Sinop": (42.02, 35.15),
    "Sivas": (39.75, 37.02), "Tekirdağ": (40.98, 27.51), "Tokat": (40.31, 36.55),
    "Trabzon": (41.00, 39.72), "Tunceli": (39.11, 39.55), "Şanlıurfa": (37.16, 38.79),
    "Uşak": (38.68, 29.41), "Van": (38.50, 43.38), "Yozgat": (39.82, 34.81),
    "Zonguldak": (41.45, 31.79), "Aksaray": (38.37, 34.03), "Bayburt": (40.26, 40.22),
    "Karaman": (37.18, 33.22), "Kırıkkale": (39.85, 33.51), "Batman": (37.88, 41.13),
    "Şırnak": (37.52, 42.46), "Bartın": (41.63, 32.34), "Ardahan": (41.11, 42.70),
    "Iğdır": (39.92, 44.04), "Yalova": (40.65, 29.27), "Karabük": (41.20, 32.62),
    "Kilis": (36.72, 37.12), "Osmaniye": (37.07, 36.25), "Düzce": (40.84, 31.16),
}


def detect_province_by_coords(lat: float, lon: float) -> str | None:
    """Türkiye sınırları içindeki (lat, lon) koordinatına en yakın ili döner."""
    if not (35.5 <= lat <= 42.5 and 25.5 <= lon <= 45.0):
        return None
    best_name = None
    best_dist_sq = 1e9
    for name, (plat, plon) in _PROVINCE_CENTERS.items():
        d2 = (lat - plat) ** 2 + (lon - plon) ** 2
        if d2 < best_dist_sq:
            best_dist_sq = d2
            best_name = name
    return best_name


def detect_province_by_name(raw_city: str) -> str | None:
    """Vercel/Cloudflare IP şehir başlığını (ör. 'Istanbul', 'Izmir') 81 il listesiyle eşler."""
    q = _fold_tr(raw_city)
    if not q:
        return None
    for p in load_tr_provinces():
        if _fold_tr(p.get("name", "")) == q:
            return p["name"]
    for p in load_tr_provinces():
        if q in _fold_tr(p.get("name", "")):
            return p["name"]
        for d in p.get("districts", []):
            if _fold_tr(d) == q:
                return p["name"]
    return None
