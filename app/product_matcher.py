"""Farklı mağazalardan gelen aynı ürünleri eşleştirme, gruplama ve aksesuar ayıklama.

Örnekler:
  - "iPhone 17 256GB Siyah" (Vatan) ↔ "Apple iPhone 17 256 GB Black" (Amazon)
    → Aynı match_group_id altında gruplanır, en ucuz teklif işaretlenir.
  - "iPhone 17 Şeffaf Silikon Kılıf 199 TL" → Negatif kelime filtresiyle elenir.
"""
from __future__ import annotations

import re
from typing import Any

from app.text_utils import normalize_turkish

# Türkçe ↔ İngilizce renk normalizasyonu (farklı mağazalardaki renk yazımlarını birleştirir)
_COLOR_CANONICAL: dict[str, str] = {
    "siyah": "black", "black": "black", "midnight": "black", "gece yarisi": "black", "uzay siyahi": "black",
    "beyaz": "white", "white": "white", "starlight": "white", "yildiz isigi": "white",
    "mavi": "blue", "blue": "blue", "sis mavisi": "blue", "lacivert": "navy", "navy": "navy", "koyu mavi": "navy",
    "yesil": "green", "green": "green", "adacayi": "green", "sage": "green",
    "kirmizi": "red", "red": "red",
    "pembe": "pink", "pink": "pink", "rose": "pink",
    "mor": "purple", "purple": "purple", "lavanta": "purple", "lavender": "purple",
    "sari": "yellow", "yellow": "yellow",
    "turuncu": "orange", "orange": "orange", "kozmik turuncu": "orange",
    "gri": "gray", "gray": "gray", "grey": "gray", "uzay grisi": "gray", "titanyum": "titanium", "titanium": "titanium",
    "gumus": "silver", "silver": "silver",
    "altin": "gold", "gold": "gold",
    "bej": "beige", "beige": "beige", "krem": "cream", "cream": "cream",
    "kahverengi": "brown", "brown": "brown", "bordo": "burgundy",
}

# Mağaza başlıklarında gürültü yaratan ek ifadeler
_NOISE_PATTERNS = (
    re.compile(r"\([^)]*(?:garanti|ithalat|distribütör|turkiye|türkiye|tr)[^)]*\)", re.I),
    re.compile(r"\b(?:apple\s+türkiye|resmi\s+distribütör|garantili|akıllı\s+telefon|cep\s+telefonu|"
               r"sıfır|orijinal|yeni|kampanyalı|fırsat|ücretsiz\s+kargo|hızlı\s+teslimat)\b", re.I),
)

_CAPACITY_RE = re.compile(r"\b(\d+(?:[.,]\d+)?)\s*(gb|tb|ml|cl|lt|l|kg|gr|g)\b", re.I)
_MODEL_CODE_RE = re.compile(r"\b([a-z]{1,4}\d{2,5}[a-z0-9/\-]{0,6})\b", re.I)

# Ana ürün aramasında (telefon, tablet, laptop, airfryer vb.) asla ana ürün olarak
# dönmemesi gereken aksesuar / sahte rozet kalıpları
_PHONE_TECH_ACCESSORY_RE = re.compile(
    r"(?<![\wçğıöşü])("
    r"kılıf\w*|kilif\w*|kapak|case|silikon\s+kılıf\w*|silikon\s+kilif\w*|silikon\s+kapak|"
    r"magsafe\s+halka|lens\s+koruyucu|kamera\s+koruyucu|"
    r"ekran\s+koruyucu|kırılmaz\s+cam|kirilmaz\s+cam|hayalet\s+cam|tamperli\s+cam|temperli\s+cam|"
    r"cam\s+film\w*|şarj\s+kablosu|sarj\s+kablosu|data\s+kablosu|şarj\s+adaptör\w*|sarj\s+adaptor\w*|"
    r"powerbank|araç\s+tutucu|arac\s+tutucu|telefon\s+tutucu|stand[ıi]?|tripod|askı\s+aparat\w*|aski\s+aparat\w*|"
    r"sticker|çıkartma|cikartma|temizleme\s+kiti|kartlık|kartlik|cüzdan\s+kılıf|flash\s+ürün\s+badge|"
    r"ızgara\s+ustas\w*|izgara\s+ustas\w*|ızgara\s+seti|izgara\s+seti|pişirme\s+kağıd\w*|pisirme\s+kagid\w*|"
    r"silikon\s+kalıp|silikon\s+kalip|yedek\s+sepet"
    r")(?![\wçğıöşü])",
    re.I,
)

_JUNK_TITLES = frozenset({
    "flash ürün badge", "flash urun badge", "kampanya", "indirim", "yeni ürün", "yeni urun",
    "sepete ekle", "hızlı teslimat", "ücretsiz kargo", "stokta yok",
})


def is_junk_or_unwanted_accessory(query: str, title: str) -> bool:
    """Kırık rozet başlıkları veya sorguda istenmeyen telefon/cihaz aksesuarlarını tespit eder."""
    t_norm = re.sub(r"\s+", " ", (title or "").strip()).lower()
    if not t_norm or len(t_norm) < 3 or t_norm in _JUNK_TITLES:
        return True
    q_norm = re.sub(r"\s+", " ", (query or "").strip()).lower()
    if _PHONE_TECH_ACCESSORY_RE.search(t_norm) and not _PHONE_TECH_ACCESSORY_RE.search(q_norm):
        return True
    return False


def _normalize_capacity(val: str, unit: str) -> str:
    num = float(val.replace(",", "."))
    u = unit.lower()
    if u == "tb":
        return f"{int(round(num * 1024))}gb"
    if u == "lt":
        u = "l"
    if u == "gr":
        u = "g"
    if u == "l" and num < 1:
        return f"{int(round(num * 1000))}ml"
    if u == "kg" and num < 1:
        return f"{int(round(num * 1000))}g"
    if u == "ml" and num >= 1000 and num % 1000 == 0:
        return f"{int(num // 1000)}l"
    if u == "g" and num >= 1000 and num % 1000 == 0:
        return f"{int(num // 1000)}kg"
    num_s = str(int(num)) if num.is_integer() else f"{num:g}"
    return f"{num_s}{u}"


def _extract_canonical_color(norm_text: str) -> str | None:
    padded = f" {norm_text} "
    # Önce çok kelimeli renkler
    for k, v in sorted(_COLOR_CANONICAL.items(), key=lambda kv: -len(kv[0])):
        if f" {k} " in padded:
            return v
    return None


def build_product_fingerprint(product: dict[str, Any]) -> dict[str, Any]:
    """Ürün başlığı + EAN/barkoddan eşleştirme imzası çıkarır."""
    ean = str(product.get("ean") or (product.get("extra_info") or {}).get("barcode") or "").strip()
    ean = "".join(ch for ch in ean if ch.isdigit())
    if len(ean) not in (8, 12, 13, 14):
        ean = ""

    raw_title = str(product.get("title") or "")
    cleaned = raw_title
    for pat in _NOISE_PATTERNS:
        cleaned = pat.sub(" ", cleaned)
    norm = normalize_turkish(cleaned)

    caps = sorted({_normalize_capacity(v, u) for v, u in _CAPACITY_RE.findall(norm)})
    color = _extract_canonical_color(norm)

    # Model kodları (örn. HD9650, MG6J4TU/A, S24, 17)
    raw_codes = _MODEL_CODE_RE.findall(norm)
    model_codes = {c for c in raw_codes if not re.match(r"^\d+(gb|tb|ml|lt|l|kg|gr|g)$", c)}

    # Kapasite/hacim ifadeleri çıkarıldıktan sonra çekirdek token'lar
    # ("256GB" ile "256 GB" aynı caps=("256gb",) imzasını taşır, token farkı yaratmaz)
    norm_no_cap = _CAPACITY_RE.sub(" ", norm)
    tokens = set(re.findall(r"[a-z0-9]+", norm_no_cap))
    stop = {"apple", "ve", "ile", "icin", "yeni", "seti", "adet", "paket", "turkiye", "garantili"}
    color_words = set(_COLOR_CANONICAL.keys())
    core_tokens = {
        t for t in tokens
        if len(t) >= 2 and t not in stop and t not in color_words
    }
    # Varyant belirteçleri (Pro / Max / Plus / Air / Ultra / Mini / Lite) çakışmamalı
    tier_words = core_tokens & {"pro", "max", "plus", "air", "ultra", "mini", "lite", "xxl", "xl", "fe", "se"}

    return {
        "ean": ean,
        "caps": tuple(caps),
        "color": color,
        "model_codes": model_codes,
        "core_tokens": core_tokens,
        "tiers": frozenset(tier_words),
    }


def _fingerprints_match(a: dict[str, Any], b: dict[str, Any]) -> bool:
    # 1. Kesin EAN eşleşmesi
    if a["ean"] and b["ean"] and a["ean"] == b["ean"]:
        return True
    # 2. Varyant seviyesi çakışması (iPhone 17 ≠ iPhone 17 Pro ≠ iPhone 17 Pro Max)
    if a["tiers"] != b["tiers"]:
        return False
    # 3. Kapasite/hacim çakışması (256GB ≠ 512GB, 1L ≠ 5L)
    if a["caps"] and b["caps"] and a["caps"] != b["caps"]:
        return False
    # 4. Renk her ikisinde de varsa ve farklıysa (aynı ürünün farklı rengi -> opsiyonel ayrı/aynı)
    # Farklı mağazalarda "Siyah" vs "Black" zaten aynı canonical color ("black") verir!
    if a["color"] and b["color"] and a["color"] != b["color"]:
        return False
    # 5. Model kodu tam eşleşmesi (uzun MPN/model kodu >= 5 karakter, örn. HD9650, MG6J4TU/A)
    long_codes_a = {c for c in a["model_codes"] if len(c) >= 5}
    long_codes_b = {c for c in b["model_codes"] if len(c) >= 5}
    if long_codes_a and long_codes_b and (long_codes_a & long_codes_b):
        return True
    # 6. Sayısal model numarası çakışması (iPhone 17 ≠ iPhone 16)
    nums_a = {t for t in a["core_tokens"] if t.isdigit()}
    nums_b = {t for t in b["core_tokens"] if t.isdigit()}
    if nums_a and nums_b and not (nums_a & nums_b):
        return False
    # 7. Çekirdek token benzerliği (Jaccard / overlap katsayısı)
    ta, tb = a["core_tokens"], b["core_tokens"]
    if not ta or not tb:
        return False
    inter = ta & tb
    smaller = min(len(ta), len(tb))
    union = len(ta | tb)
    overlap = len(inter) / smaller if smaller else 0.0
    jaccard = len(inter) / union if union else 0.0
    return (overlap >= 0.75 and len(inter) >= 2) or jaccard >= 0.60


def group_matching_products(products: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Farklı mağazalardan gelen aynı ürünleri `match_group_id` altında gruplar.

    Listeyi yerinde (ve döndürerek) zenginleştirir:
      - `match_group_id`: yalnızca 2+ mağaza/teklif eşleştiğinde atanır (int)
      - `group_store_count`: aynı gruptaki benzersiz mağaza sayısı
      - `is_group_cheapest`: grubun en ucuz stoktaki teklifi mi (bool)
    """
    if not products or len(products) < 2:
        return products

    fps = [build_product_fingerprint(p) for p in products]
    groups: list[list[int]] = []

    for idx, fp in enumerate(fps):
        placed = False
        for grp in groups:
            if _fingerprints_match(fp, fps[grp[0]]):
                grp.append(idx)
                placed = True
                break
        if not placed:
            groups.append([idx])

    group_id = 1
    for grp in groups:
        if len(grp) < 2:
            continue
        stores = {products[i].get("source") or products[i].get("store") for i in grp}
        if len(stores) < 2:
            continue
        in_stock_indices = [
            i for i in grp
            if not (products[i].get("extra_info") or {}).get("out_of_stock")
            and (products[i].get("price") or 0) > 0
        ]
        cheapest_idx = min(in_stock_indices, key=lambda i: products[i]["price"]) if in_stock_indices else -1
        for i in grp:
            products[i]["match_group_id"] = group_id
            products[i]["group_store_count"] = len(stores)
            products[i]["is_group_cheapest"] = (i == cheapest_idx)
        group_id += 1

    return products
