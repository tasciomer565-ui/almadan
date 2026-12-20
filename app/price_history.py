"""
Fiyat geçmişi kaydı ve analizi.

Her başarılı arama sonucunda ürün fiyatları price_history tablosuna
kaydedilir. Bir sonraki aramada aynı ürünün son 7 günlük trendi
hesaplanıp ürün kartına eklenir.
"""
from __future__ import annotations

import logging
import os
import re
from datetime import datetime, timezone
from typing import Optional

import requests

logger = logging.getLogger(__name__)

SUPABASE_URL = os.getenv("SUPABASE_URL", "").strip().rstrip("/")
SUPABASE_KEY = "".join(os.getenv("SUPABASE_SERVICE_KEY", "").split())

from app.text_utils import normalize_turkish


def _norm(text: str) -> str:
    return re.sub(r"\s+", " ", normalize_turkish(text)).strip()


def _headers() -> dict:
    return {
        "apikey": SUPABASE_KEY,
        "Authorization": f"Bearer {SUPABASE_KEY}",
        "Content-Type": "application/json",
    }


def _enabled() -> bool:
    return bool(SUPABASE_URL and SUPABASE_KEY)


def make_product_key(title: str, source: str) -> str:
    return _norm(title[:80]) + "|" + _norm(source)


def record_prices(products: list[dict]) -> None:
    """Ürün listesindeki fiyatları price_history'e toplu kaydet."""
    if not _enabled() or not products:
        return
    rows = []
    for p in products:
        if not p.get("title") or not p.get("price") or not p.get("source"):
            continue
        if p.get("stale_cache"):  # Eski veriyi tekrar kaydetme
            continue
        rows.append({
            "product_key": make_product_key(p["title"], p["source"]),
            "title": p["title"][:200],
            "source": p["source"],
            "price": float(p["price"]),
            "url": (p.get("url") or "")[:500],
        })
    if not rows:
        return
    try:
        url = f"{SUPABASE_URL}/rest/v1/price_history"
        resp = requests.post(url, headers=_headers(), json=rows, timeout=4)
        if not resp.ok:
            logger.warning("record_prices failed: %s", resp.text[:200])
    except Exception as exc:
        logger.warning("record_prices error: %s", exc)


def get_price_trends(products: list[dict], days: int = 7) -> dict[str, dict]:
    """
    Ürün listesi için fiyat trendini döndür.
    Returns: { product_key: { change_pct: float, direction: 'up'|'down'|'stable', first_price: float } }
    """
    if not _enabled() or not products:
        return {}

    keys = list({make_product_key(p["title"], p["source"]) for p in products if p.get("title") and p.get("source")})
    if not keys:
        return {}

    try:
        # Son 7 gün içindeki en eski ve en yeni fiyatı çek
        from datetime import timedelta
        since = (datetime.now(timezone.utc) - timedelta(days=days)).isoformat()

        # Tek sorguda tüm key'lerin verilerini al
        keys_filter = "(" + ",".join(f'"{k}"' for k in keys[:20]) + ")"
        url = (
            f"{SUPABASE_URL}/rest/v1/price_history"
            f"?product_key=in.{keys_filter}"
            f"&recorded_at=gt.{since}"
            f"&select=product_key,price,recorded_at"
            f"&order=recorded_at.asc"
            f"&limit=500"
        )
        resp = requests.get(url, headers=_headers(), timeout=4)
        rows = resp.json() if resp.ok else []

        # Her key için ilk ve son fiyatı hesapla
        by_key: dict[str, list[float]] = {}
        for row in rows:
            k = row.get("product_key", "")
            p = row.get("price")
            if k and p is not None:
                by_key.setdefault(k, []).append(float(p))

        trends: dict[str, dict] = {}
        for k, prices in by_key.items():
            if len(prices) < 2:
                continue
            first, last = prices[0], prices[-1]
            pct = round((last - first) / first * 100, 1)
            trends[k] = {
                "change_pct": pct,
                "direction": "up" if pct > 1 else ("down" if pct < -1 else "stable"),
                "first_price": first,
                "last_price": last,
                "data_points": len(prices),
            }
        return trends
    except Exception as exc:
        logger.warning("get_price_trends error: %s", exc)
        return {}


def enrich_with_trends(products: list[dict]) -> list[dict]:
    """Ürünlere price_trend alanı ekle."""
    trends = get_price_trends(products)
    for p in products:
        key = make_product_key(p.get("title", ""), p.get("source", ""))
        if key in trends:
            p["price_trend"] = trends[key]
    return products


def get_daily_histories(products: list[dict], days: int = 90, max_keys: int = 20) -> dict[str, list[dict]]:
    """Birden çok ürünün gün bazında fiyat geçmişi, TEK Supabase isteğiyle.

    Dönüş: {product_key: [{"date": "YYYY-MM-DD", "price": float}, ...]} (eskiden
    yeniye; aynı gün birden çok kayıt varsa günün son fiyatı). /fiyat sayfası
    eskiden geçmişi yerel JSON'dan (Render'da her deploy'da sıfırlanan dosya)
    okuyordu; canlıda grafik hiç çizilmiyordu."""
    if not _enabled() or not products:
        return {}
    keys: list[str] = []
    for p in products:
        if p.get("title") and p.get("source"):
            k = make_product_key(p["title"], p["source"])
            if k not in keys and '"' not in k:
                keys.append(k)
    keys = keys[:max_keys]
    if not keys:
        return {}
    from datetime import timedelta
    since = (datetime.now(timezone.utc) - timedelta(days=days)).isoformat()
    params = {
        "product_key": "in.(" + ",".join(f'"{k}"' for k in keys) + ")",
        "recorded_at": f"gt.{since}",
        "select": "product_key,price,recorded_at",
        "order": "recorded_at.asc",
        "limit": "5000",
    }
    try:
        resp = requests.get(f"{SUPABASE_URL}/rest/v1/price_history", headers=_headers(),
                            params=params, timeout=4)
        rows = resp.json() if resp.ok else []
    except Exception as exc:
        logger.warning("get_daily_histories error: %s", exc)
        return {}
    by_key: dict[str, dict[str, float]] = {}
    for row in rows if isinstance(rows, list) else []:
        k, price, at = row.get("product_key"), row.get("price"), str(row.get("recorded_at") or "")
        if not k or price is None or len(at) < 10:
            continue
        try:
            by_key.setdefault(k, {})[at[:10]] = float(price)
        except (TypeError, ValueError):
            continue
    return {
        k: [{"date": d, "price": v} for d, v in sorted(days_map.items())]
        for k, days_map in by_key.items()
    }


def get_price_list(title: str, source: str, limit: int = 90) -> list[float]:
    """Bir ürünün kronolojik (eskiden yeniye) fiyat listesini döndür."""
    if not _enabled() or not title or not source:
        return []
    key = make_product_key(title, source)
    try:
        url = (
            f"{SUPABASE_URL}/rest/v1/price_history"
            f"?product_key=eq.{key}"
            f"&select=price,recorded_at"
            f"&order=recorded_at.asc"
            f"&limit={int(limit)}"
        )
        resp = requests.get(url, headers=_headers(), timeout=4)
        rows = resp.json() if resp.ok else []
        return [float(r["price"]) for r in rows if r.get("price") is not None]
    except Exception as exc:
        logger.warning("get_price_list error: %s", exc)
        return []



# Gerçek indirim kuralı (audit #10): "şu anki fiyat" bir önceki FARKLI kayıttan
# düşük olmalı ve ürün kendi kayıtlı en düşük seviyesine yakın olmalı. Eskiden
# en yüksek fiyata göre düşüş hesaplanıyor, "En düşük ₺225 · Şimdi ₺354 ·
# %59 düşüş" gibi, aslında fiyatı ARTMIŞ ürünler listeleniyordu.
MAX_PLAUSIBLE_DROP_PCT = 80.0


def _real_drop(points: list[tuple[float, str]]) -> dict | None:
    """points: en yeniden eskiye (fiyat, kayıt zamanı)."""
    if len(points) < 2:
        return None
    latest, latest_at = points[0]
    prev = next(((p, t) for p, t in points[1:] if abs(p - latest) > 0.009), None)
    if not prev:
        return None
    prev_price, prev_at = prev
    if latest >= prev_price:
        return None
    prices = [p for p, _ in points]
    lowest = min(prices)
    if latest > lowest * 1.02:  # şu an kayıtlı dibinde değil → "rekor" değil
        return None
    drop_pct = round((prev_price - latest) / prev_price * 100, 1)
    if drop_pct < 1.0 or drop_pct > MAX_PLAUSIBLE_DROP_PCT:
        return None  # kuruşluk oynama veya büyük olasılıkla hatalı kayıt
    return {
        "first_price": prices[-1],
        "last_price": latest,
        "previous_price": prev_price,
        "previous_at": prev_at,
        "last_at": latest_at,
        "min_price": lowest,
        "max_price": max(prices),
        "change_pct": drop_pct,
        "data_points": len(points),
    }


def balance_movers(movers: list[dict], limit: int, luxury_threshold: float = 20000.0,
                   max_luxury: int = 4, max_per_store: int = 6) -> list[dict]:
    """Lüks ürünlerin ve tek mağazanın listeyi domine etmesini engeller (#11)."""
    out: list[dict] = []
    lux = 0
    per_store: dict[str, int] = {}
    for m in movers:
        if len(out) >= limit:
            break
        src = m.get("source") or ""
        if per_store.get(src, 0) >= max_per_store:
            continue
        if (m.get("last_price") or 0) >= luxury_threshold:
            if lux >= max_luxury:
                continue
            lux += 1
        per_store[src] = per_store.get(src, 0) + 1
        out.append(m)
    return out


def get_biggest_movers(limit: int = 20, sample: int = 2000, days: int = 90) -> list[dict]:
    """Son 30-90 günün en büyük gerçek fiyat düşüşlerini hesaplar.

    Yalnızca güncel fiyatı bir önceki farklı kayıttan düşük VE son `days`
    günün en düşük fiyatına en fazla %2 yakın olan ürünler listelenir (dip
    fiyatı 225 TL olup şu an 354 TL olan ürün asla bu listede çıkmaz).
    """
    if not _enabled():
        return []
    try:
        from datetime import timedelta
        since = (datetime.now(timezone.utc) - timedelta(days=max(30, min(days, 90)))).isoformat()
        url = (
            f"{SUPABASE_URL}/rest/v1/price_history"
            f"?select=product_key,title,source,price,recorded_at"
            f"&recorded_at=gte.{since}"
            f"&order=recorded_at.desc"
            f"&limit={int(sample)}"
        )
        resp = requests.get(url, headers=_headers(), timeout=6)
        rows = resp.json() if resp.ok else []
    except Exception as exc:
        logger.warning("get_biggest_movers error: %s", exc)
        return []

    if not rows:
        return []

    by_key: dict[str, dict] = {}
    for row in rows:
        k = row.get("product_key")
        p = row.get("price")
        if not k or p is None:
            continue
        try:
            pf = float(p)
        except (TypeError, ValueError):
            continue
        if pf <= 0:
            continue
        entry = by_key.setdefault(k, {
            "title": row.get("title", ""),
            "source": row.get("source", ""),
            "points": [],
        })
        entry["points"].append((pf, row.get("recorded_at") or ""))

    movers = []
    for k, entry in by_key.items():
        movers_entry = _real_drop(entry["points"])
        if not movers_entry:
            continue
        movers_entry.update(title=entry["title"], source=entry["source"])
        movers.append(movers_entry)

    movers.sort(key=lambda m: m["change_pct"], reverse=True)
    return balance_movers(movers, limit)


def get_category_price_change(store_slugs: list[str], days: int = 30, sample: int = 1000) -> dict | None:
    """Verilen kategori mağazaları için son N gündeki ortalama fiyat değişim yüzdesi.

    Returns None if data unavailable (caller should render a 'yakında' placeholder).
    """
    if not _enabled() or not store_slugs:
        return None
    try:
        from datetime import timedelta
        since = (datetime.now(timezone.utc) - timedelta(days=days)).isoformat()
        sources_filter = "(" + ",".join(f'"{s}"' for s in store_slugs) + ")"
        url = (
            f"{SUPABASE_URL}/rest/v1/price_history"
            f"?source=in.{sources_filter}"
            f"&recorded_at=gt.{since}"
            f"&select=product_key,price,recorded_at"
            f"&order=recorded_at.asc"
            f"&limit={int(sample)}"
        )
        resp = requests.get(url, headers=_headers(), timeout=6)
        rows = resp.json() if resp.ok else []
    except Exception as exc:
        logger.warning("get_category_price_change error: %s", exc)
        return None

    if not rows:
        return None

    by_key: dict[str, list[float]] = {}
    for row in rows:
        k = row.get("product_key")
        p = row.get("price")
        if k and p is not None:
            by_key.setdefault(k, []).append(float(p))

    pcts = []
    for prices in by_key.values():
        if len(prices) < 2 or prices[0] <= 0:
            continue
        pcts.append((prices[-1] - prices[0]) / prices[0] * 100)

    if not pcts:
        return None

    avg_pct = round(sum(pcts) / len(pcts), 1)
    return {"avg_change_pct": avg_pct, "sample_size": len(pcts), "days": days}


def get_recent_price_rows(sample: int = 2000) -> list[dict]:
    """En yeni `sample` price_history satırı (yeniden eskiye). Veri yoksa/kapalıysa boş liste."""
    if not _enabled():
        return []
    try:
        url = (
            f"{SUPABASE_URL}/rest/v1/price_history"
            f"?select=product_key,title,source,price,url,recorded_at"
            f"&order=recorded_at.desc"
            f"&limit={int(sample)}"
        )
        resp = requests.get(url, headers=_headers(), timeout=6)
        rows = resp.json() if resp.ok else []
        return rows if isinstance(rows, list) else []
    except Exception as exc:
        logger.warning("get_recent_price_rows error: %s", exc)
        return []
