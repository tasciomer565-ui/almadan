"""public/sitemap.xml'i app/main.py'deki gercek veri kaynaklarindan
(ALL_STORES_MAP, get_seo_price_terms) yeniden uretir.

Neden ayri script (dinamik /sitemap.xml route yerine): Vercel'de public/
altindaki statik dosyalar bazen Python fonksiyonunu hic calistirmadan
CDN'den dogrudan sunuluyor (bkz. "/" -> public/index.html davranisi) --
bu proje icin route eklemenin gercekten devreye girecegi garanti degil.
Bunun yerine mevcut GitHub Actions + statik-dosya-commit deseniyle
(catalog-crawl.yml, scraper-healthcheck.yml) tutarli sekilde, dosyayi
periyodik olarak yeniden uretip commitliyoruz.

app/main.py'yi dogrudan import ediyoruz (FastAPI app olusturma ve modul
seviyesi veri yapilari agir yan etki yapmiyor -- Supabase/ScrapingBee gibi
dis servislere sadece istek aninda, supabase_enabled() gibi kontrollerin
ardindan baglaniliyor) boylece veri iki yerde ayri ayri tutulup
senkronizasyon hatasina yol acmiyor.
"""
from __future__ import annotations

import sys
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from app.categories import CATEGORY_URL_SLUGS  # noqa: E402
from app.main import ALL_STORES_MAP, get_seo_price_terms, _seo_price_slug_map  # noqa: E402
from app.comparator import normalize_turkish_search_query  # noqa: E402
from app.cache import make_cache_key, cache_get_stale  # noqa: E402

STATIC_PAGES = [
    ("", "daily", "1.0"),
    ("rehber", "weekly", "0.7"),
    ("hakkinda", "monthly", "0.6"),
    ("gizlilik", "monthly", "0.3"),
    ("kullanim-kosullari", "monthly", "0.3"),
    ("iletisim", "monthly", "0.4"),
    ("fiyat-rehberi", "weekly", "0.5"),
    ("oneri", "monthly", "0.3"),
]


def _term_has_live_inventory(term: str, slug: str = "") -> bool:
    """app/main.py:price_landing_page'in dondurecegi sonucu ONBELLEKTEN
    (product_cache) kontrol eder -- CANLI TARAMA YAPMAZ.
    5'ten az mağazalı veya alakasız/kara listeli (ör. /fiyat/market) sayfaları
    otomatik eler."""
    try:
        from app.seo_rules import filter_price_page_products, get_category_price_rule, is_price_page_indexable
        # Kategori-adı slug'ları (/fiyat/market vb.) kendi kategori sayfasına
        # (/kategori/market) sahip; zayıf/alakasız kelime araması sitemap'e girmez.
        if get_category_price_rule(slug or term):
            return False
        query = normalize_turkish_search_query(term)
        from app.query_intelligence import correct_query
        from app.search_orchestrator import classify_intent
        try:
            corrected = correct_query(query)
        except Exception:
            corrected = query
        category = classify_intent(corrected)
        cache_key = make_cache_key(query, category)
        products = cache_get_stale(cache_key)
        if not products:
            return False
        import copy
        from app.comparator import postprocess_search_products
        shown = postprocess_search_products(query, copy.deepcopy(products))
        shown = filter_price_page_products(slug, term, shown)
        return is_price_page_indexable(shown, slug=slug, term=term)
    except Exception as exc:  # noqa: BLE001
        print(f"  envanter kontrolu basarisiz ({term!r}): {exc}", file=sys.stderr)
        return False


def _stores_with_active_campaigns() -> set[str] | None:
    """Supabase store_campaigns'ta süresi dolmamış kampanyası olan mağaza
    slug'ları. Supabase yapılandırılmamışsa/erişilemezse None."""
    try:
        import requests
        from app.main import supabase_base_url, supabase_enabled, supabase_headers
        if not supabase_enabled():
            return None
        today = date.today().isoformat()
        r = requests.get(
            f"{supabase_base_url()}/rest/v1/store_campaigns",
            headers=supabase_headers(),
            params={"select": "store_slug", "or": f"(valid_until.is.null,valid_until.gte.{today})", "limit": "5000"},
            timeout=15,
        )
        if not r.ok:
            return None
        return {row.get("store_slug") for row in r.json() if row.get("store_slug")}
    except Exception:  # noqa: BLE001 -- sitemap üretimi durmasın, eski davranış
        return None


def build_sitemap() -> str:
    lines = ['<?xml version="1.0" encoding="UTF-8"?>',
             '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">']

    def add(path: str, changefreq: str, priority: str) -> None:
        lines.append("  <url>")
        lines.append(f"    <loc>https://www.almadan.app/{path}</loc>")
        lines.append(f"    <changefreq>{changefreq}</changefreq>")
        lines.append(f"    <priority>{priority}</priority>")
        lines.append("  </url>")

    for path, freq, prio in STATIC_PAGES:
        add(path, freq, prio)

    from app.guides import SHOPPING_GUIDES
    for guide in SHOPPING_GUIDES:
        add(f"rehber/{guide.slug}", "monthly", "0.7")

    for category in ALL_STORES_MAP:
        add(f"kategori/{CATEGORY_URL_SLUGS.get(category, category)}", "weekly", "0.6")

    from app.brands import BRANDS

    add("marka", "weekly", "0.6")
    for brand_slug in BRANDS:
        add(f"marka/{brand_slug}", "weekly", "0.5")

    # Aktif kampanyası olmayan mağaza sayfaları noindex (bkz. store_page);
    # sitemap'e de yalnızca dolu olanlar girer (#44). Supabase'e ulaşılamazsa
    # (yerel çalıştırma) None döner ve eski davranış korunur.
    active = _stores_with_active_campaigns()
    seen_slugs: set[str] = set()
    skipped_empty = 0
    for slugs in ALL_STORES_MAP.values():
        for slug in slugs:
            if slug in seen_slugs:
                continue
            seen_slugs.add(slug)
            if active is not None and slug not in active:
                skipped_empty += 1
                continue
            add(f"magaza/{slug}", "weekly", "0.5")
    if active is not None:
        print(f"magaza/: {len(seen_slugs) - skipped_empty} dolu, {skipped_empty} bos (atlandi).", file=sys.stderr)

    try:
        slug_map = _seo_price_slug_map()
        included, skipped = 0, 0
        for slug, term in sorted(slug_map.items()):
            if not _term_has_live_inventory(term, slug=slug):
                skipped += 1
                continue
            add(f"fiyat/{slug}", "monthly", "0.4")
            included += 1
        print(
            f"fiyat/{{terim}}: {included} sayfa envanterli (sitemap'e eklendi), "
            f"{skipped} sayfa envantersiz (atlandi, 404 donerdi).",
            file=sys.stderr,
        )
    except Exception as exc:  # noqa: BLE001
        print(f"UYARI: fiyat/{{terim}} sayfalari uretilemedi: {exc}", file=sys.stderr)

    lines.append("</urlset>")
    lines.append("")
    return "\n".join(lines)


def main() -> None:
    out_path = ROOT / "public" / "sitemap.xml"
    new_content = build_sitemap()
    old_content = out_path.read_text(encoding="utf-8") if out_path.exists() else ""
    url_count = new_content.count("<loc>")
    if new_content.strip() == old_content.strip():
        print(f"sitemap.xml zaten guncel, degisiklik yok ({url_count} URL).")
        return
    out_path.write_text(new_content, encoding="utf-8")
    print(f"sitemap.xml yeniden uretildi: {url_count} URL ({date.today().isoformat()})")


if __name__ == "__main__":
    main()
