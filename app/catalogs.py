from __future__ import annotations

import hashlib
import re
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import asdict, dataclass
from typing import Any


@dataclass(frozen=True)
class AktuelCatalogCard:
    """Aranabilir aktüel katalog kartı veri modeli (audit #97)."""
    id: str
    store: str
    store_name: str
    title: str
    catalog_title: str
    catalog_url: str
    price: float | None = None
    unit_price: float | None = None
    unit: str = ""
    valid_from: str = ""
    valid_until: str = ""
    category: str = "market"
    synced_at: str = ""

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def search_aktuel_catalog(
    db: dict[str, Any],
    query: str = "",
    store: str = "",
    category: str = "",
    limit: int = 30,
) -> list[dict[str, Any]]:
    """Kayıtlı aktüel kataloglardan (db['aktuel_items'] ve db['catalogs']) arama yapar (#97).
    Sahte/uydurma aktüel ürün üretmez; yalnızca gerçek kayıtlı öğeleri döndürür."""
    from app.store_names import store_display_name

    q = (query or "").replace("İ", "i").replace("I", "ı").lower().strip()
    st_filter = (store or "").strip().lower()
    cat_filter = (category or "").strip().lower()
    cards: list[AktuelCatalogCard] = []

    # 1. Yapılandırılmış aktuel_items kayıtları
    for idx, row in enumerate(db.get("aktuel_items") or []):
        if not isinstance(row, dict):
            continue
        st_slug = str(row.get("store") or "").strip().lower()
        title = str(row.get("title") or "").strip()
        if not title:
            continue
        cat = str(row.get("category") or "market").strip().lower()
        if st_filter and st_slug != st_filter:
            continue
        if cat_filter and cat != cat_filter:
            continue
        if q and q not in title.replace("İ", "i").replace("I", "ı").lower() and q not in st_slug:
            continue
        cards.append(AktuelCatalogCard(
            id=str(row.get("id") or f"akt-{idx}"),
            store=st_slug,
            store_name=store_display_name(st_slug),
            title=title,
            catalog_title=str(row.get("catalog_title") or ""),
            catalog_url=str(row.get("catalog_url") or ""),
            price=float(row["price"]) if row.get("price") else None,
            unit_price=float(row["unit_price"]) if row.get("unit_price") else None,
            unit=str(row.get("unit") or ""),
            valid_from=str(row.get("valid_from") or ""),
            valid_until=str(row.get("valid_until") or ""),
            category=cat,
            synced_at=str(row.get("synced_at") or ""),
        ))

    # 2. Çekilmiş katalog başlıkları (db['catalogs'])
    for cat_entry in db.get("catalogs") or []:
        if not isinstance(cat_entry, dict):
            continue
        st_slug = str(cat_entry.get("store") or "").strip().lower()
        if st_filter and st_slug != st_filter:
            continue
        cat_name = str(cat_entry.get("category") or "market").strip().lower()
        if cat_filter and cat_name != cat_filter:
            continue
        for item_idx, item_title in enumerate(cat_entry.get("items") or []):
            t = str(item_title or "").strip()
            if not t:
                continue
            if q and q not in t.replace("İ", "i").replace("I", "ı").lower() and q not in st_slug:
                continue
            cards.append(AktuelCatalogCard(
                id=f"cat-{st_slug}-{item_idx}",
                store=st_slug,
                store_name=store_display_name(st_slug),
                title=t,
                catalog_title=str(cat_entry.get("title") or ""),
                catalog_url=str(cat_entry.get("url") or ""),
                category=cat_name,
                synced_at=str(cat_entry.get("synced_at") or ""),
            ))

    return [c.to_dict() for c in cards[: max(1, min(int(limit), 100))]]

import requests
def BeautifulSoup(markup, features="html.parser", **kwargs):
    from bs4 import BeautifulSoup as _BS
    return _BS(markup, features, **kwargs)

from app.parser import USER_AGENT
from app.storage import utc_now


@dataclass(frozen=True)
class CatalogSource:
    store: str
    title: str
    url: str
    keywords: tuple[str, ...]


CATALOG_SOURCES = (
    CatalogSource(
        "bim",
        "BİM Aktüel Ürünler",
        "https://www.bim.com.tr/categories/100/aktuel-urunler.aspx",
        ("yağ", "şeker", "un", "bakliyat", "makarna", "pirinç", "süt", "peynir"),
    ),
    CatalogSource(
        "a101",
        "A101 Aldın Aldın",
        "https://www.a101.com.tr/aldin-aldin-bu-hafta-brosuru",
        ("deterjan", "sabun", "temizlik", "kağıt", "su", "çay", "kahve"),
    ),
    CatalogSource(
        "a101_yildiz",
        "A101 Haftanın Yıldızları",
        "https://www.a101.com.tr/afisler-haftanin-yildizlari",
        ("yağ", "süt", "peynir", "kahve", "çay", "atıştırmalık", "temizlik"),
    ),
    CatalogSource(
        "sok",
        "Şok Haftanın Fırsatları",
        "https://kurumsal.sokmarket.com.tr/firsatlar/haftanin-firsatlari",
        ("yağ", "süt", "peynir", "yumurta", "deterjan", "makarna", "kahve"),
    ),
    CatalogSource(
        "file",
        "File Market Fırsatları",
        "https://www.file.com.tr/",
        ("et", "tavuk", "süt", "peynir", "zeytin", "kahvaltı", "temizlik"),
    ),
    CatalogSource(
        "metro",
        "Metro Güncel Promosyonlar",
        "https://www.metro-tr.com/promosyonlar",
        ("kg", "litre", "paket", "koli", "deterjan", "kahve", "içecek"),
    ),
    CatalogSource(
        "carrefoursa",
        "CarrefourSA Katalogları",
        "https://www.carrefoursa.com/kataloglar",
        ("meyve", "sebze", "et", "süt", "peynir", "atıştırmalık", "temizlik"),
    ),
    CatalogSource(
        "migros",
        "Migroskop Fırsatları",
        "https://www.migros.com.tr/migroskop-urunleri-dt-3",
        ("money", "yağ", "şeker", "kahve", "çay", "deterjan", "kişisel bakım"),
    ),
    CatalogSource(
        "gratis",
        "Gratis Kampanyaları",
        "https://www.gratis.com/kampanyalar",
        ("şampuan", "krem", "parfüm", "makyaj", "ruj", "maskara", "saç", "bakım"),
    ),
)


def normalize_catalog_text(value: str) -> str:
    return re.sub(r"\s+", " ", value).strip()


def extract_catalog_items(html: str, limit: int = 80) -> list[str]:
    soup = BeautifulSoup(html, "lxml")
    for tag in soup(("script", "style", "noscript", "svg")):
        tag.decompose()

    candidates: list[str] = []
    selectors = (
        "h1",
        "h2",
        "h3",
        "h4",
        "[class*='product-name']",
        "[class*='productName']",
        "[class*='title']",
        "[class*='campaign']",
        "[class*='catalog']",
    )
    for selector in selectors:
        for node in soup.select(selector):
            text = normalize_catalog_text(node.get_text(" ", strip=True))
            if 4 <= len(text) <= 140:
                candidates.append(text)

    if not candidates:
        text = normalize_catalog_text(soup.get_text(" ", strip=True))
        candidates = [
            part.strip()
            for part in re.split(r"[|•\n]", text)
            if 4 <= len(part.strip()) <= 140
        ]

    unique: list[str] = []
    seen = set()
    for item in candidates:
        key = item.casefold()
        if key in seen:
            continue
        seen.add(key)
        unique.append(item)
        if len(unique) >= limit:
            break
    return unique


def fetch_catalog(
    source: CatalogSource,
    *,
    timeout: int = 15,
    session: requests.Session | None = None,
) -> dict[str, Any]:
    client = session or requests
    response = client.get(
        source.url,
        headers={
            "User-Agent": USER_AGENT,
            "Accept-Language": "tr-TR,tr;q=0.9,en;q=0.7",
        },
        timeout=timeout,
    )
    response.raise_for_status()
    items = extract_catalog_items(response.text)
    normalized = "\n".join(item.casefold() for item in items)
    fingerprint = hashlib.sha256(normalized.encode("utf-8")).hexdigest()
    return {
        "store": source.store,
        "title": source.title,
        "url": str(response.url or source.url),
        "items": items,
        "keywords": list(source.keywords),
        "fingerprint": fingerprint,
        "checked_at": utc_now(),
        "ok": bool(items),
    }


def fetch_all_catalogs() -> list[dict[str, Any]]:
    snapshots_by_store: dict[str, dict[str, Any]] = {}

    def fetch_one(source: CatalogSource) -> dict[str, Any]:
        try:
            return fetch_catalog(source, timeout=8)
        except requests.RequestException as exc:
            return {
                "store": source.store,
                "title": source.title,
                "url": source.url,
                "items": [],
                "keywords": list(source.keywords),
                "fingerprint": None,
                "checked_at": utc_now(),
                "ok": False,
                "error": str(exc),
            }

    with ThreadPoolExecutor(max_workers=5) as executor:
        futures = {
            executor.submit(fetch_one, source): source.store
            for source in CATALOG_SOURCES
        }
        for future in as_completed(futures):
            snapshots_by_store[futures[future]] = future.result()

    return [
        snapshots_by_store[source.store]
        for source in CATALOG_SOURCES
    ]


def catalog_matches_product(snapshot: dict[str, Any], product_title: str) -> bool:
    title = product_title.casefold()
    catalog_text = " ".join(snapshot.get("items", [])).casefold()
    significant_words = {
        word
        for word in re.findall(r"[\wçğıöşüÇĞİÖŞÜ]+", title)
        if len(word) >= 4
    }
    if significant_words and sum(word in catalog_text for word in significant_words) >= min(
        2, len(significant_words)
    ):
        return True
    return any(keyword.casefold() in title for keyword in snapshot.get("keywords", []))
