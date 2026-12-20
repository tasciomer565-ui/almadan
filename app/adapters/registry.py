"""Modüler Mağaza Adaptörü Kayıt Defteri ve Paralel Çalıştırıcı.

- Tüm adaptörleri `asyncio.gather(..., return_exceptions=True)` (Promise.allSettled)
  ile paralel çalıştırır.
- Her adaptör için ayrı zaman aşımı (~4.8s) uygular: yavaşlayan tek bir mağaza
  tüm aramayı kilitlemez.
- `app/store_health.py` devre kesiciyle (Circuit Breaker) entegredir.
"""
from __future__ import annotations

import asyncio
import logging
from concurrent.futures import ThreadPoolExecutor
from typing import Any

from app.adapters.amazon import amazon_adapter
from app.adapters.base import BaseStoreAdapter
from app.adapters.carrefoursa import carrefoursa_adapter
from app.adapters.ciceksepeti import ciceksepeti_adapter
from app.adapters.gratis import gratis_adapter
from app.adapters.hepsiburada import hepsiburada_adapter
from app.adapters.mediamarkt import mediamarkt_adapter
from app.adapters.migros import migros_adapter
from app.adapters.n11 import n11_adapter
from app.adapters.pazarama import pazarama_adapter
from app.adapters.teknosa import teknosa_adapter
from app.adapters.trendyol import trendyol_adapter
from app.adapters.vatan import vatan_adapter
from app.adapters.watsons import watsons_adapter
from app.store_health import guarded_call

logger = logging.getLogger("almadan.adapters")

_ADAPTER_EXECUTOR = ThreadPoolExecutor(max_workers=24, thread_name_prefix="adapter")

ALL_ADAPTERS: dict[str, BaseStoreAdapter] = {
    "trendyol": trendyol_adapter,
    "hepsiburada": hepsiburada_adapter,
    "amazon": amazon_adapter,
    "n11": n11_adapter,
    "pazarama": pazarama_adapter,
    "ciceksepeti": ciceksepeti_adapter,
    "mediamarkt": mediamarkt_adapter,
    "teknosa": teknosa_adapter,
    "vatanbilgisayar": vatan_adapter,
    "migros": migros_adapter,
    "carrefoursa": carrefoursa_adapter,
    "gratis": gratis_adapter,
    "watsons": watsons_adapter,
}

CATEGORY_ADAPTERS: dict[str, tuple[str, ...]] = {
    "MARKETPLACE": ("trendyol", "hepsiburada", "amazon", "n11", "pazarama", "ciceksepeti"),
    "TEKNOLOJİ": ("mediamarkt", "teknosa", "vatanbilgisayar"),
    "GIDA": ("migros", "carrefoursa"),
    "KOZMETİK": ("gratis", "watsons"),
    "EV": ("mediamarkt", "vatanbilgisayar"),
    "GENEL": ("mediamarkt", "teknosa", "vatanbilgisayar"),
}


def get_adapters_for_category(category: str) -> list[BaseStoreAdapter]:
    slugs: list[str] = list(CATEGORY_ADAPTERS["MARKETPLACE"])
    for s in CATEGORY_ADAPTERS.get(category, ()):
        if s not in slugs:
            slugs.append(s)
    return [ALL_ADAPTERS[s] for s in slugs if s in ALL_ADAPTERS]


async def _run_single_adapter(
    adapter: BaseStoreAdapter,
    query: str,
    per_store_timeout: float,
) -> list[dict[str, Any]]:
    loop = asyncio.get_running_loop()

    def _call(q: str) -> list[dict[str, Any]]:
        return adapter.search(q)

    _call.__name__ = f"search_{adapter.store_slug}"
    try:
        res = await asyncio.wait_for(
            loop.run_in_executor(_ADAPTER_EXECUTOR, guarded_call, _call, query),
            timeout=per_store_timeout,
        )
        return res if isinstance(res, list) else []
    except asyncio.TimeoutError:
        logger.warning(
            "Adapter timeout [%s] > %.1fs (q=%r)",
            adapter.store_slug, per_store_timeout, query[:50],
        )
        try:
            from app.store_health import record, record_diagnostic
            record_diagnostic(adapter.store_slug, status_code=408, reason="timeout")
            record(adapter.store_slug, ok=False, elapsed=per_store_timeout, error="timeout")
        except Exception:
            pass
        return []
    except Exception as exc:
        logger.warning("Adapter error [%s]: %s", adapter.store_slug, exc)
        return []


async def parallel_adapter_scan(
    query: str,
    category: str = "GENEL",
    per_store_timeout: float | None = None,
) -> list[dict[str, Any]]:
    """Tüm hedef adaptörleri paralel (allSettled) çalıştırır, sonuçları birleştirir."""
    if per_store_timeout is None:
        from app.adapters.http_client import store_scan_timeouts
        per_store_timeout = store_scan_timeouts()[0]
    adapters = get_adapters_for_category(category)
    settled = await asyncio.gather(
        *[_run_single_adapter(a, query, per_store_timeout) for a in adapters],
        return_exceptions=True,
    )
    products: list[dict[str, Any]] = []
    seen_urls: set[str] = set()
    for res in settled:
        if isinstance(res, Exception) or not isinstance(res, list):
            continue
        for p in res:
            if not isinstance(p, dict):
                continue
            u = str(p.get("url") or "").split("?")[0].strip()
            if u and u in seen_urls:
                continue
            if u:
                seen_urls.add(u)
            products.append(p)
    return products
