"""Merkezi, katı fiyat ayrıştırma ve doğrulama yardımcıları.

Tüm scraper'lar fiyat metnini buradan geçirir. Eski ayrıştırıcı bir DOM
düğümündeki bütün rakamları birleştiriyordu; Evidea'da "%10 1.999 TL 1.799 TL"
düğümü 1.019.991.799 TL'ye dönüşüyordu (/fiyat/gri-kasik). Bu modül metni önce
ayrı fiyat parçalarına böler, yüzde/indirim oranlarını atar, birden çok fiyat
varsa (eski + yeni) güncel olanı (düşüğü) seçer ve absürt değerleri reddeder.
"""

from __future__ import annotations

import re
from typing import Any

# Bir ürün için kabul edilen üst sınır (TL). Bunun üstü neredeyse her zaman
# birleşmiş/yanlış ayrıştırılmış bir fiyattır.
MAX_SANE_PRICE = 5_000_000.0
MIN_SANE_PRICE = 0.5

_PERCENT_RE = re.compile(r"%\s*\d+(?:[.,]\d+)?|\d+(?:[.,]\d+)?\s*%")
_THOUSAND_SPACE_RE = re.compile(r"(?<=\d)[ \u00a0\u202f](?=\d{3}(?!\d))")
_TOKEN_RE = re.compile(r"\d[\d.,]*\d|\d")
# Ondalık kısmı 2 haneli TR (1.019,99) veya EN (1,019.99) fiyatların art arda
# yapışması: ",99" veya ".99" sonrası hemen yeni rakam geliyorsa böl.
_TR_CONCAT_RE = re.compile(r"(?:\d{1,3}(?:\.\d{3})+|\d+),\d{2}")
_EN_CONCAT_RE = re.compile(r"(?:\d{1,3}(?:,\d{3})+|\d+)\.\d{2}")


def _parse_single(token: str) -> float | None:
    """Tek bir sayısal parçayı (ayraçlarıyla) float'a çevirir."""
    text = token
    if "," in text and "." in text:
        if text.rfind(",") > text.rfind("."):
            text = text.replace(".", "").replace(",", ".")
        else:
            text = text.replace(",", "")
    elif "," in text:
        parts = text.split(",")
        if len(parts) > 2:
            text = "".join(parts)
        else:
            text = text.replace(",", ".")
    else:
        parts = text.split(".")
        if len(parts) > 2:
            text = "".join(parts)
        elif len(parts) == 2 and len(parts[1]) == 3:
            text = "".join(parts)
    try:
        return float(text)
    except ValueError:
        return None


def _split_token(token: str) -> list[str]:
    """Yapışmış "1.019,991.799,00" gibi parçaları ayrı fiyatlara böler."""
    if re.search(r",\d{2}\d", token) and token.count(",") >= 2:
        parts = _TR_CONCAT_RE.findall(token)
        if parts and sum(len(p) for p in parts) >= len(token) - 1:
            return parts
    if re.search(r"\.\d{2}\d", token) and token.count(".") >= 2 and "," in token:
        parts = _EN_CONCAT_RE.findall(token)
        if parts and sum(len(p) for p in parts) >= len(token) - 1:
            return parts
    return [token]


def _candidates(value: Any) -> list[tuple[float, str]]:
    if value is None or isinstance(value, bool):
        return []
    if isinstance(value, int | float):
        return [(float(value), "")]
    text = str(value).replace("\xa0", " ").replace("\u202f", " ")
    text = _PERCENT_RE.sub(" ", text)
    text = _THOUSAND_SPACE_RE.sub("", text)
    out: list[tuple[float, str]] = []
    for raw in _TOKEN_RE.findall(text):
        for tok in _split_token(raw):
            v = _parse_single(tok)
            if v is not None:
                out.append((v, tok))
    return out


def price_candidates(value: Any) -> list[float]:
    """Metindeki ayrı fiyat adaylarını (yüzdeler hariç) sırayla döndürür."""
    return [v for v, _ in _candidates(value)]


def parse_price(value: Any) -> float | None:
    """Fiyat metnini tek bir float'a çevirir (sağlık kontrolü YOK).

    Birden çok fiyat varsa (eski + indirimli) ayraçlı/çok haneli adaylar
    arasından en düşüğü döner -- "3 Al 2 Öde 199,90" gibi metinlerde
    küçük adet sayıları fiyat sanılmasın diye tek haneli tamsayılar elenir.
    """
    pairs = _candidates(value)
    if not pairs:
        return None
    if len(pairs) == 1:
        return pairs[0][0]
    strong = [v for v, t in pairs if ("," in t or "." in t or len(t) >= 2)]
    return min(strong or [v for v, _ in pairs])


def is_sane_price(value: float | None) -> bool:
    """Sıfır, negatif, NaN ve absürt büyük fiyatları reddeder."""
    if value is None:
        return False
    try:
        v = float(value)
    except (TypeError, ValueError):
        return False
    if v != v:  # NaN
        return False
    return MIN_SANE_PRICE <= v <= MAX_SANE_PRICE


def parse_price_strict(value: Any) -> float | None:
    """parse_price + sağlık kontrolü: geçersizse None."""
    v = parse_price(value)
    return v if is_sane_price(v) else None
