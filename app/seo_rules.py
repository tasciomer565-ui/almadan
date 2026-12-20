"""/fiyat/{terim}, /barkod/{ean} ve içerik sayfaları için ortak SEO index eşiği ve kalite filtresi.

app/main.py (robots meta) ve scripts/generate_sitemap.py (sitemap'e girme)
AYNI kuralı kullanır — noindex bir sayfa asla sitemap.xml'e girmez.
"""
from __future__ import annotations

import re

# 5'ten az mağaza veya yetersiz/alakasız ürün içeren /fiyat/ sayfaları
# otomatik olarak noindex, follow alır ve sitemap.xml'den çıkarılır.
MIN_INDEX_STORES = 5
MIN_INDEX_PRODUCTS = 5
MIN_INDEX_VALID_PRODUCTS = 5
MIN_INDEX_TREND_TERMS = 3
MIN_INDEX_COUPONS = 3
MIN_INDEX_RECORDS = 3

# Kategori adı olan /fiyat/{slug} sayfaları için gerçek kategori eşlemesi ve
# alakasız ürün (ör. oyuncak market arabası, manav poşeti, terazi) kara listesi.
GROCERY_STORE_SLUGS = frozenset({
    "migros", "carrefoursa", "sokmarket", "sok", "bim", "a101",
    "tarimkredi", "bizimtoptan", "tazedirekt", "metro", "file", "hakmarekspres",
})

_MARKET_BLACKLIST_RE = re.compile(
    r"(?<![\wçğıöşü])("
    r"oyuncak\w*|oyun\s+seti|market\s+seti|pilsan|barbie|lego|playmobil|peluş|pelus|figür|figur|"
    r"manav\s+poşet\w*|manav\s+poset\w*|atlet\s+poşet\w*|atlet\s+poset\w*|market\s+poşet\w*|market\s+poset\w*|rulo\s+poşet\w*|poşet\w*|poset\w*|"
    r"pazar\s+arabas\w*|market\s+arabas\w*|alışveriş\s+arabas\w*|alisveris\s+arabas\w*|el\s+arabas\w*|merdiven\s+çıkabilen|merdiven\s+cikabilen|"
    r"dijital\s+terazi|terazi\w*|barkod\s+okuyucu|yazarkasa|yazar\s+kasa|fiş\s+rulosu|fis\s+rulosu|"
    r"etiket\s+makinesi|market\s+raf\w*|raf\s+sistemi|tezgah|stant|standı|kasiyer|para\s+çekmecesi|"
    r"\d+\s*parça\s+set|çocuk\s+mutfak|cocuk\s+mutfak"
    r")(?![\wçğıöşü])",
    re.I,
)

CATEGORY_PRICE_PAGE_RULES: dict[str, dict] = {
    "market": {
        "category_key": "market",
        "search_category": "grocery",
        "seed_queries": ("ayçiçek yağı 5 l", "tam yağlı süt 1 l", "çaykur çay 1 kg"),
        "blacklist_re": _MARKET_BLACKLIST_RE,
        "allowed_stores": GROCERY_STORE_SLUGS,
    },
    "gida": {
        "category_key": "market",
        "search_category": "grocery",
        "seed_queries": ("ayçiçek yağı 5 l", "tam yağlı süt 1 l", "makarna 500 g"),
        "blacklist_re": _MARKET_BLACKLIST_RE,
        "allowed_stores": GROCERY_STORE_SLUGS,
    },
    "aktuel": {
        "category_key": "market",
        "search_category": "grocery",
        "seed_queries": ("ayçiçek yağı 5 l", "toz deterjan", "kağıt havlu"),
        "blacklist_re": _MARKET_BLACKLIST_RE,
        "allowed_stores": GROCERY_STORE_SLUGS,
    },
}


def get_category_price_rule(slug: str) -> dict | None:
    return CATEGORY_PRICE_PAGE_RULES.get((slug or "").strip().lower())


def filter_price_page_products(slug: str, term: str, products: list[dict]) -> list[dict]:
    """/fiyat/{slug} sayfası için alakasız/oyuncak/ekipman ürünlerini temizler."""
    rule = get_category_price_rule(slug) or get_category_price_rule(term)
    valid = valid_priced_products(products)
    if not rule:
        return valid
    bl_re = rule.get("blacklist_re")
    cleaned: list[dict] = []
    for p in valid:
        title = str(p.get("title") or "")
        if bl_re and bl_re.search(title):
            continue
        cleaned.append(p)
    # Eğer gerçek market mağazalarından yeterli ürün varsa, market-dışı pazaryeri
    # eşleşmelerini (ör. kırtasiye/ekipman) geriye at veya filtrele
    allowed_stores = rule.get("allowed_stores")
    if allowed_stores:
        grocery_only = [p for p in cleaned if str(p.get("source") or "").lower() in allowed_stores]
        if len(grocery_only) >= 2:
            return grocery_only
    return cleaned


def valid_priced_products(products: list[dict]) -> list[dict]:
    """Geçerli pozitif fiyatı olan ürünleri döndürür."""
    return [
        p for p in (products or [])
        if isinstance(p, dict) and (p.get("price") or 0) > 0
    ]


def price_page_store_count(products: list[dict]) -> int:
    return len({
        str(p.get("source") or p.get("store") or "").strip().lower()
        for p in valid_priced_products(products)
        if (p.get("source") or p.get("store"))
    })


def is_price_page_indexable(products: list[dict], *, slug: str = "", term: str = "") -> bool:
    filtered = filter_price_page_products(slug, term, products) if (slug or term) else valid_priced_products(products)
    return (
        len(filtered) >= max(MIN_INDEX_PRODUCTS, MIN_INDEX_VALID_PRODUCTS)
        and price_page_store_count(filtered) >= MIN_INDEX_STORES
    )


def is_trend_page_indexable(terms: list) -> bool:
    return len(terms or []) >= MIN_INDEX_TREND_TERMS


def is_coupons_page_indexable(campaigns: list) -> bool:
    """/kuponlar yalnızca yeterli sayıda gerçek kampanya VE doğrulanmış kupon kodu
    varsa indekslenir; 'yakında' / boş / kodsuz durumda otomatik noindex alır."""
    items = campaigns or []
    if len(items) < MIN_INDEX_COUPONS:
        return False
    return any(
        isinstance(c, dict) and bool(c.get("code") or c.get("coupon_code") or c.get("discount_code"))
        for c in items
    )


def is_records_page_indexable(valid_cards: list) -> bool:
    return len(valid_cards or []) >= MIN_INDEX_RECORDS


def is_store_page_indexable(campaigns: list) -> bool:
    return len(campaigns or []) >= 1
