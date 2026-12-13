"""/fiyat/{terim} SEO sayfalari icin ortak index esigi.

app/main.py:price_landing_page (robots meta) ve scripts/generate_sitemap.py
(sitemap'e girme) AYNI kurali kullanmali -- noindex bir sayfayi sitemap'e
koymak Search Console'da tutarsizlik uyarisi verir. Esik tek yerde durur.

Gecmis: 2026-08-13'te AdSense "dusuk degerli icerik" reddi sonrasi esik
3 magaza / 5 urun yapilmisti; GSC verisinde en cok gosterim alan sayfalarin
~%90'i (nohut, kefir, tefal-kettle...) noindex'e dusup haftalik gosterim
~2.300'den ~1.300'e indi. 2026-09-29'da 2 magaza / 4 urune cekildi: tek
magazali sayfalar (gercek karsilastirma sunmayan) yine noindex kalir.
"""
from __future__ import annotations

MIN_INDEX_STORES = 2
MIN_INDEX_PRODUCTS = 4
MIN_INDEX_VALID_PRODUCTS = 3
MIN_INDEX_TREND_TERMS = 3
MIN_INDEX_COUPONS = 3
MIN_INDEX_RECORDS = 3


def valid_priced_products(products: list[dict]) -> list[dict]:
    """Geçerli pozitif fiyatı olan ürünleri döndürür."""
    return [
        p for p in (products or [])
        if isinstance(p, dict) and (p.get("price") or 0) > 0
    ]


def price_page_store_count(products: list[dict]) -> int:
    return len({p.get("source") for p in valid_priced_products(products) if p.get("source")})


def is_price_page_indexable(products: list[dict]) -> bool:
    valid = valid_priced_products(products)
    return (
        len(valid) >= max(MIN_INDEX_PRODUCTS, MIN_INDEX_VALID_PRODUCTS)
        and price_page_store_count(valid) >= MIN_INDEX_STORES
    )


def is_trend_page_indexable(terms: list) -> bool:
    return len(terms or []) >= MIN_INDEX_TREND_TERMS


def is_coupons_page_indexable(campaigns: list) -> bool:
    return len(campaigns or []) >= MIN_INDEX_COUPONS


def is_records_page_indexable(valid_cards: list) -> bool:
    return len(valid_cards or []) >= MIN_INDEX_RECORDS


def is_store_page_indexable(campaigns: list) -> bool:
    return len(campaigns or []) >= 1
