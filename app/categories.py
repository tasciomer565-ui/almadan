"""Kategorilerin TEK kaynağı (audit #25).

Ana sayfa kategori şeridi, gizli arama kategori seçicisi, /kategori/{slug}
SSR sayfaları, /hakkinda, /marka, mağaza sınıflandırması ve sitemap.xml
aynı tanımlardan üretilir.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any


@dataclass(frozen=True)
class CategoryDef:
    key: str              # ALL_STORES_MAP iç anahtarı (market, tech, beauty, fashion, home, health, online)
    url_slug: str         # Kanonik Türkçe URL slug'ı (/kategori/{url_slug})
    display_name: str     # SSR ve genel görünüm adı
    short_label: str      # Ana sayfa hero çipi / kısa etiket
    search_key: str       # Arama API'si category parametresi (grocery, electronics, cosmetics, ...)
    intent: str | None    # search_orchestrator.classify_intent eşlemesi
    icon: str             # Lucide ikon adı
    description: str      # Kategori meta açıklaması
    aliases: tuple[str, ...] = ()
    in_hero: bool = True


CATEGORIES: tuple[CategoryDef, ...] = (
    CategoryDef(
        key="tech",
        url_slug="teknoloji",
        display_name="Teknoloji",
        short_label="Teknoloji",
        search_key="electronics",
        intent="TEKNOLOJİ",
        icon="cpu",
        description="Teknosa, MediaMarkt, Vatan Bilgisayar ve daha fazla teknoloji mağazasından fiyat karşılaştırması.",
        aliases=("teknoloji", "elektronik", "electronics", "tech"),
    ),
    CategoryDef(
        key="market",
        url_slug="market",
        display_name="Market / Gıda",
        short_label="Market & Gıda",
        search_key="grocery",
        intent="GIDA",
        icon="shopping-basket",
        description="BİM, A101, ŞOK, Migros ve daha fazla marketten güncel kampanyalar ve fiyat karşılaştırması.",
        aliases=("market", "gida", "gıda", "grocery", "supermarket"),
    ),
    CategoryDef(
        key="fashion",
        url_slug="moda",
        display_name="Moda",
        short_label="Moda & Giyim",
        search_key="fashion",
        intent="MODA",
        icon="shirt",
        description="LC Waikiki, Mavi, Boyner, Zara ve daha fazla moda mağazasından fiyat karşılaştırması.",
        aliases=("moda", "giyim", "fashion"),
    ),
    CategoryDef(
        key="beauty",
        url_slug="kozmetik",
        display_name="Kozmetik",
        short_label="Kozmetik",
        search_key="cosmetics",
        intent="KOZMETİK",
        icon="sparkles",
        description="Gratis, Watsons, Rossmann ve daha fazla kozmetik mağazasından fiyat karşılaştırması.",
        aliases=("kozmetik", "guzellik", "güzellik", "cosmetics", "beauty"),
    ),
    CategoryDef(
        key="home",
        url_slug="ev-yasam",
        display_name="Ev / Yaşam",
        short_label="Ev & Mutfak",
        search_key="home",
        intent="EV",
        icon="sofa",
        description="Karaca, English Home, IKEA ve daha fazla ev/yaşam mağazasından fiyat karşılaştırması.",
        aliases=("ev", "ev-yasam", "ev-yaşam", "yasam", "yaşam", "home"),
    ),
    CategoryDef(
        key="health",
        url_slug="saglik",
        display_name="Sağlık / Bebek",
        short_label="Sağlık & Bebek",
        search_key="health",
        intent=None,
        icon="heart-pulse",
        description="e-bebek, optik zincirleri ve daha fazla sağlık/bebek mağazasından fiyat karşılaştırması.",
        aliases=("saglik", "sağlık", "bebek", "health"),
        in_hero=False,
    ),
    CategoryDef(
        key="online",
        url_slug="pazaryeri",
        display_name="Pazaryeri",
        short_label="Pazaryeri",
        search_key="general",
        intent=None,
        icon="store",
        description="Trendyol, Hepsiburada, Amazon, n11 gibi büyük pazaryerlerinden fiyat karşılaştırması.",
        aliases=("pazaryeri", "online", "general"),
        in_hero=False,
    ),
)

CATEGORIES_BY_KEY: dict[str, CategoryDef] = {c.key: c for c in CATEGORIES}

CATEGORY_URL_SLUGS: dict[str, str] = {c.key: c.url_slug for c in CATEGORIES}
CATEGORY_URL_SLUGS_REV: dict[str, str] = {c.url_slug: c.key for c in CATEGORIES}

CATEGORY_DISPLAY: dict[str, tuple[str, str]] = {
    c.key: (c.display_name, c.description) for c in CATEGORIES
}

CATEGORY_TR_ALIASES: dict[str, str] = {
    alias: c.key
    for c in CATEGORIES
    for alias in c.aliases
}

STORE_CAT_TO_INTENT: dict[str, str] = {
    c.key: c.intent for c in CATEGORIES if c.intent
}

HERO_CATEGORIES: tuple[dict[str, str], ...] = (
    {"search_key": "general", "label": "Tümü", "url_slug": ""},
    *(
        {"search_key": c.search_key, "label": c.short_label, "url_slug": c.url_slug}
        for c in CATEGORIES
        if c.in_hero
    ),
)


def get_category(key_or_slug: str) -> CategoryDef | None:
    raw = (key_or_slug or "").strip().lower()
    if raw in CATEGORIES_BY_KEY:
        return CATEGORIES_BY_KEY[raw]
    if raw in CATEGORY_URL_SLUGS_REV:
        return CATEGORIES_BY_KEY[CATEGORY_URL_SLUGS_REV[raw]]
    mapped = CATEGORY_TR_ALIASES.get(raw)
    return CATEGORIES_BY_KEY.get(mapped) if mapped else None


def categories_public_payload() -> list[dict[str, Any]]:
    """Frontend, sitemap ve dokümantasyon için standart kategori listesi."""
    return [
        {
            "key": c.key,
            "url_slug": c.url_slug,
            "href": f"/kategori/{c.url_slug}",
            "display_name": c.display_name,
            "short_label": c.short_label,
            "search_key": c.search_key,
            "icon": c.icon,
            "description": c.description,
            "in_hero": c.in_hero,
        }
        for c in CATEGORIES
    ]
