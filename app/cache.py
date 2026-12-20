"""
Lazy-loading product cache — Supabase product_cache tablosunu kullanır.

Akış:
  1. cache_get(key) → hit ise ürünleri döndür
  2. Miss ise scraper çalıştır
  3. cache_set(key, products) → Supabase'e kaydet
"""
from __future__ import annotations

import json
import logging
import os
import re
from datetime import datetime, timedelta, timezone
from typing import Optional

import requests

logger = logging.getLogger(__name__)

# Render panelinde degerler tirnak icinde girilmis ('"https://..."') --
# requests bunu InvalidSchema ile reddediyordu, cache canlida hic calismiyordu
# (/fiyat X-Price-Source: cache-miss:exc:InvalidSchema, 2026-09-29).
# storage.py ile ayni temizlik.
SUPABASE_URL = os.getenv("SUPABASE_URL", "").strip().strip("\"'").rstrip("/")
SUPABASE_KEY = "".join(os.getenv("SUPABASE_SERVICE_KEY", "").strip().strip("\"'").split())

CACHE_TTL_HOURS = int(os.getenv("CACHE_TTL_HOURS", "6"))
# Canlı arama önbellek süresi: 15-30 dk arası (varsayılan 20 dk).
# 2'den az mağaza dönen tek-mağazalı sonuçlar asla kalıcı önbelleğe (Redis/Supabase)
# yazılmaz, en fazla 60 sn yerel hot cache'te tutulur.
SEARCH_CACHE_TTL_MINUTES = max(15, min(30, int(os.getenv("SEARCH_CACHE_TTL_MINUTES", "20"))))
MIN_STORES_FOR_PERSISTENT_CACHE = 2
CACHE_TABLE = "product_cache"
# cache_set'e verilebilecek en uzun TTL (toplu isitma 48 saat kullanir).
MAX_TTL_HOURS = 72

# In-memory hot cache (in-process hot cache)
_HOT_CACHE: dict[str, tuple[list[dict], float]] = {}
_HOT_CACHE_TTL = 60.0  # 60 seconds

# Son cache_get_stale denemesinin sonucu (teshis): "empty", "http:<kod>" ya da
# "exc:<Tip>". Hata mesaji degil sadece tipi -- mesajda URL/anahtar olabilir.
# /fiyat sayfasinin X-Price-Source basligina eklenir.
LAST_STALE_DIAG = ""
# Son cache_set Supabase yazmasinin sonucu (teshis): "ok", "http:<kod>", "exc:<Tip>".
LAST_SET_DIAG = ""

from app.text_utils import normalize_turkish


def _norm(text: str) -> str:
    return re.sub(r"\s+", " ", normalize_turkish(text)).strip()


def make_cache_key(query: str, category: str = "GENEL") -> str:
    return f"{_norm(query)}|{category.upper()}"


def _headers() -> dict:
    return {
        "apikey": SUPABASE_KEY,
        "Authorization": f"Bearer {SUPABASE_KEY}",
        "Content-Type": "application/json",
    }


def _enabled() -> bool:
    return bool(SUPABASE_URL and SUPABASE_KEY)


def cache_get(cache_key: str, query: str = "", category: str = "") -> Optional[list[dict]]:
    """Cache'de taze (süresi dolmamış) veri varsa döndür, yoksa None."""
    import time as _time

    # 0. In-memory hot cache check (Task 47: local memory hot cache)
    now_ts = _time.monotonic()
    if cache_key in _HOT_CACHE:
        products, expires_at = _HOT_CACHE[cache_key]
        if now_ts < expires_at:
            logger.info("Hot Memory HIT: %s (%d ürün)", cache_key, len(products))
            return products
        else:
            del _HOT_CACHE[cache_key]

    # 1. Redis önce — çok daha hızlı
    try:
        from app.redis_cache import rget
        hit = rget(cache_key)
        if hit is not None:
            logger.info("Redis HIT: %s (%d ürün)", cache_key, len(hit))
            try:
                from app.admin_metrics import record_event
                record_event("cache_hit", query=query, category=category, duration_ms=1)
            except Exception:
                pass
            return hit
    except Exception as exc:
        logger.warning("Redis cache_get hata: %s", exc)

    if not _enabled():
        return None
    import time as _time
    t0 = _time.monotonic()
    try:
        now = datetime.now(timezone.utc).isoformat()
        url = (
            f"{SUPABASE_URL}/rest/v1/{CACHE_TABLE}"
            f"?cache_key=eq.{requests.utils.quote(cache_key)}"
            f"&expires_at=gt.{now}"
            f"&select=products,source_count"
            f"&limit=1"
        )
        resp = requests.get(url, headers=_headers(), timeout=3)
        rows = resp.json() if resp.ok else []
        if rows:
            duration_ms = int((_time.monotonic() - t0) * 1000)
            logger.info("Cache HIT: %s (%d ürün)", cache_key, rows[0].get("source_count", 0))
            try:
                from app.admin_metrics import record_event
                record_event("cache_hit", query=query, category=category, duration_ms=duration_ms)
            except Exception:
                pass
            return rows[0]["products"]
    except Exception as exc:
        logger.warning("cache_get error: %s", exc)
    return None


def cache_get_stale(cache_key: str) -> Optional[list[dict]]:  # noqa: C901
    """Süresi dolmuş olsa bile son başarılı veriyi döndür (fault-tolerance fallback).
    Dönen ürünlere 'stale': True etiketi eklenir — frontend uyarı gösterir.
    """
    global LAST_STALE_DIAG
    if not _enabled():
        return None
    try:
        url = (
            f"{SUPABASE_URL}/rest/v1/{CACHE_TABLE}"
            f"?cache_key=eq.{requests.utils.quote(cache_key)}"
            f"&select=products,source_count,expires_at,created_at"
            f"&order=created_at.desc"
            f"&limit=1"
        )
        resp = requests.get(url, headers=_headers(), timeout=3)
        rows = resp.json() if resp.ok else []
        LAST_STALE_DIAG = "empty" if resp.ok else f"http:{resp.status_code}"
        if rows and rows[0].get("products"):
            products = rows[0]["products"]
            created_at = rows[0].get("created_at", "")
            # Kaç saat önce kaydedildiğini hesapla
            try:
                from datetime import timedelta
                cached_time = datetime.fromisoformat(created_at.replace("Z", "+00:00"))
                age_hours = (datetime.now(timezone.utc) - cached_time).total_seconds() / 3600
                age_label = f"{int(age_hours)} saat" if age_hours >= 1 else f"{int(age_hours * 60)} dakika"
            except Exception:
                age_label = "birkaç saat"
            for p in products:
                p["stale_cache"] = True
                p["stale_age"] = age_label
                if "Eski veri (önbellek)" not in p.get("labels", []):
                    p.setdefault("labels", []).append("Eski veri (önbellek)")
            logger.warning("Stale cache fallback: %s (%d ürün, %s önce)", cache_key, len(products), age_label)
            return products
    except Exception as exc:
        LAST_STALE_DIAG = f"exc:{type(exc).__name__}"
        logger.warning("cache_get_stale error: %s", exc)
    return None


def cache_get_latest(cache_key: str) -> Optional[tuple[list[dict], bool, float]]:
    """Tek sorguda en son kayit: (urunler, taze_mi, yas_saat) ya da None.

    cache_get + cache_get_stale iki ayri Supabase istegi (canlida 0.7-1.4s)
    atiyordu. Yas created_at'ten hesaplanir (cache_set her yazmada gunceller);
    created_at expires_at'ten sonra/gecersizse (eski kayitlar upsert'te
    created_at'i guncellemiyordu) expires_at - CACHE_TTL_HOURS kullanilir."""
    global LAST_STALE_DIAG
    if not _enabled():
        return None
    try:
        url = (
            f"{SUPABASE_URL}/rest/v1/{CACHE_TABLE}"
            f"?cache_key=eq.{requests.utils.quote(cache_key)}"
            f"&select=products,expires_at,created_at"
            f"&order=expires_at.desc"
            f"&limit=1"
        )
        resp = requests.get(url, headers=_headers(), timeout=3)
        rows = resp.json() if resp.ok else []
        LAST_STALE_DIAG = "empty" if resp.ok else f"http:{resp.status_code}"
        if not rows or not rows[0].get("products"):
            return None
        from datetime import timedelta
        expires_at = datetime.fromisoformat(rows[0]["expires_at"].replace("Z", "+00:00"))
        now = datetime.now(timezone.utc)
        fallback_written = expires_at - timedelta(hours=CACHE_TTL_HOURS)
        try:
            written_at = datetime.fromisoformat(rows[0]["created_at"].replace("Z", "+00:00"))
            # Eski kayitlarda created_at ilk eklenme zamani kalmis olabilir
            # (upsert guncellemiyordu) -- bitisten MAX_TTL_HOURS'tan daha
            # eskiyse gercek yazma zamani olamaz, guvenme.
            if written_at > expires_at or written_at < expires_at - timedelta(hours=MAX_TTL_HOURS):
                written_at = fallback_written
        except Exception:
            written_at = fallback_written
        age_hours = max(0.0, (now - written_at).total_seconds() / 3600)
        return rows[0]["products"], expires_at > now, age_hours
    except Exception as exc:
        LAST_STALE_DIAG = f"exc:{type(exc).__name__}"
        logger.warning("cache_get_latest error: %s", exc)
    return None


def cache_set(cache_key: str, query: str, category: str, products: list[dict],
              ttl_hours: int | None = None) -> None:
    """Sonuçları cache'e kaydet / varsa güncelle.

    ttl_hours: kaydin kac saat "taze" sayilacagi. None ise canlı arama modu
    devreye girer:
      - 2'den az benzersiz mağaza varsa kalıcı (Redis/Supabase) cache'e
        YAZILMAZ (en fazla 60 sn yerel hot cache), böylece anlık engel
        nedeniyle tek mağaza takılı kalmaz.
      - 2+ mağaza varsa SEARCH_CACHE_TTL_MINUTES (15-30 dk, varsayılan 20 dk)
        TTL ile Redis + Supabase'e yazılır.
    Toplu isitma (scripts/warm_price_cache.py) açıkça `ttl_hours` vererek
    uzun süreli TTL kullanmaya devam eder.
    """
    global LAST_SET_DIAG
    import time as _time

    # Aykırı/absürt fiyatlar cache'e (ve oradan /fiyat sayfalarına) yazılmasın.
    try:
        from app.comparator import reject_price_outliers
        products = reject_price_outliers([p for p in products if isinstance(p, dict)])
    except Exception as exc:  # pragma: no cover - savunma amaçlı
        logger.warning("cache_set outlier filtresi atlandi: %s", exc)

    now = datetime.now(timezone.utc)
    now_iso = now.replace(microsecond=0).isoformat().replace("+00:00", "Z")
    for p in products:
        if isinstance(p, dict):
            ts = p.get("fetchedAt") or p.get("fetched_at") or now_iso
            p["fetchedAt"] = ts
            p["fetched_at"] = ts

    # Write to local in-memory hot cache (en fazla 60 sn)
    try:
        _HOT_CACHE[cache_key] = (products, _time.monotonic() + _HOT_CACHE_TTL)
    except Exception:
        pass

    distinct_stores = len({
        (p.get("source") or p.get("store") or "").strip().lower()
        for p in products
        if isinstance(p, dict) and (p.get("source") or p.get("store"))
    })

    # Kural: Canlı aramada (ttl_hours=None) 2'den az mağaza varsa 15-30 dk
    # kalıcı cache'leme yapma -> anlık engel yüzünden tek mağaza takılı kalmasın.
    if ttl_hours is None and distinct_stores < MIN_STORES_FOR_PERSISTENT_CACHE:
        logger.info(
            "Cache SKIP persistent (<%d mağaza, gelen=%d): %s",
            MIN_STORES_FOR_PERSISTENT_CACHE, distinct_stores, cache_key,
        )
        return

    ttl_seconds = (
        int(min(ttl_hours, MAX_TTL_HOURS) * 3600)
        if ttl_hours is not None
        else int(SEARCH_CACHE_TTL_MINUTES * 60)
    )

    # Redis'e de yaz (hızlı okuma için)
    try:
        from app.redis_cache import rset
        rset(cache_key, products, ttl_seconds=ttl_seconds)
    except Exception as exc:
        logger.warning("Redis cache_set hata: %s", exc)

    if not _enabled() or not products:
        return
    try:
        expires = (now + timedelta(seconds=ttl_seconds)).isoformat()

        payload = {
            "cache_key": cache_key,
            "query": query,
            "category": category,
            "products": products,
            "source_count": len(products),
            "expires_at": expires,
            # Upsert'te created_at kendiliginden guncellenmiyor; acikca
            # yaziyoruz ki "son guncelleme" yasi TTL'den bagimsiz dogru olsun.
            "created_at": now.isoformat(),
        }
        # Upsert — aynı key varsa güncelle. on_conflict=cache_key sart: PK
        # "id" (BIGSERIAL), UNIQUE kisit cache_key'de -- parametre olmadan
        # PostgREST PK'ya bakiyor, var olan anahtar 409 Conflict aliyordu ve
        # cache hic tazelenmiyordu (canlida teshis: 2026-09-29).
        url = f"{SUPABASE_URL}/rest/v1/{CACHE_TABLE}?on_conflict=cache_key"
        resp = requests.post(
            url,
            headers={**_headers(), "Prefer": "resolution=merge-duplicates"},
            json=payload,
            timeout=5,
        )
        LAST_SET_DIAG = "ok" if resp.ok else f"http:{resp.status_code}"
        if resp.ok:
            logger.info("Cache SET: %s → %d ürün", cache_key, len(products))
        else:
            logger.warning("cache_set failed: %s %s", resp.status_code, resp.text[:200])
    except Exception as exc:
        LAST_SET_DIAG = f"exc:{type(exc).__name__}"
        logger.warning("cache_set error: %s", exc)


def cache_invalidate(cache_key: str) -> None:
    """Belirli bir cache kaydını sil (Redis + Supabase + Hot Cache)."""
    # Remove from local in-memory hot cache
    try:
        if cache_key in _HOT_CACHE:
            del _HOT_CACHE[cache_key]
    except Exception:
        pass

    try:
        from app.redis_cache import rdel
        rdel(cache_key)
    except Exception as exc:
        logger.warning("Redis cache_invalidate hata: %s", exc)

    if not _enabled():
        return
    try:
        url = (
            f"{SUPABASE_URL}/rest/v1/{CACHE_TABLE}"
            f"?cache_key=eq.{requests.utils.quote(cache_key)}"
        )
        requests.delete(url, headers=_headers(), timeout=3)
    except Exception as exc:
        logger.warning("cache_invalidate error: %s", exc)


def recent_verified_offers(limit: int = 8, max_age_hours: float = 48.0,
                           min_stores: int = 2) -> list[dict]:
    """Son max_age_hours içinde tazelenmiş, en az min_stores mağazada GERÇEK
    fiyatı olan önbellek kayıtları: [{query, cheapest(product), store_count,
    refreshed_at}]. Sabit/uydurma veri yok; Supabase kapalıysa [] döner.
    Tazelik expires_at - CACHE_TTL_HOURS ile hesaplanır (created_at upsert'te
    güncellenmiyordu)."""
    if not _enabled():
        return []
    try:
        r = requests.get(
            f"{SUPABASE_URL}/rest/v1/{CACHE_TABLE}",
            headers=_headers(),
            params={"select": "query,products,expires_at", "order": "expires_at.desc",
                    "limit": str(max(limit * 6, 30))},
            timeout=6,
        )
        rows = r.json() if r.ok else []
    except Exception as exc:
        logger.warning("recent_verified_offers okunamadı: %s", exc)
        return []
    now = datetime.now(timezone.utc)
    out: list[dict] = []
    seen: set[str] = set()
    for row in rows if isinstance(rows, list) else []:
        try:
            refreshed = (datetime.fromisoformat(str(row["expires_at"]).replace("Z", "+00:00"))
                         - timedelta(hours=CACHE_TTL_HOURS))
        except Exception:
            continue
        if (now - refreshed).total_seconds() > max_age_hours * 3600:
            continue
        query = str(row.get("query") or "").strip()
        key = _norm(query)
        if not query or key in seen:
            continue
        offers = [p for p in (row.get("products") or [])
                  if isinstance(p, dict) and float(p.get("price") or 0) > 0
                  and not (p.get("extra_info") or {}).get("out_of_stock")]
        stores = {str(p.get("source") or "").lower() for p in offers if p.get("source")}
        if len(stores) < min_stores:
            continue
        seen.add(key)
        out.append({"query": query, "cheapest": min(offers, key=lambda p: float(p["price"])),
                    "store_count": len(stores), "refreshed_at": refreshed.isoformat()})
        if len(out) >= limit:
            break
    return out

