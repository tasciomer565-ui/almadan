"""Mağaza scraper'ları için devre kesici ve sağlık takibi (audit #68).

Her canlı aramada 20-40 mağaza paralel taranıyor. Engelli (Cloudflare/WAF)
veya çökmüş bir mağaza her seferinde zaman aşımına kadar bir iş parçacığı
tutuyor ve proxy kredisi harcıyordu. Burada:
  * art arda STORE_FAIL_LIMIT hata/zaman aşımı → STORE_COOLDOWN saniye soğuma
  * art arda STORE_EMPTY_LIMIT boş sonuç → STORE_EMPTY_COOLDOWN saniye soğuma
    (engelli mağazalar genelde hata yerine boş liste döner)
Soğumadaki mağaza çağrılmaz, anında [] döner. snapshot() yetkili sağlık
uç noktasında raporlanır.
"""
from __future__ import annotations

import logging
import os
import threading
import time
from typing import Any, Callable

logger = logging.getLogger("almadan.store_health")

STORE_FAIL_LIMIT = int(os.getenv("STORE_FAIL_LIMIT", "3"))
STORE_COOLDOWN = int(os.getenv("STORE_COOLDOWN", "600"))
STORE_EMPTY_LIMIT = int(os.getenv("STORE_EMPTY_LIMIT", "12"))
STORE_EMPTY_COOLDOWN = int(os.getenv("STORE_EMPTY_COOLDOWN", "900"))
STORE_SLOW_SECONDS = float(os.getenv("STORE_SLOW_SECONDS", "8"))

_lock = threading.Lock()
_state: dict[str, dict[str, Any]] = {}


def _entry(name: str) -> dict[str, Any]:
    e = _state.get(name)
    if e is None:
        e = {"fails": 0, "empties": 0, "open_until": 0.0, "calls": 0, "ok": 0,
             "errors": 0, "last_error": "", "last_ms": 0, "last_ok_at": 0.0, "reason": "",
             "last_status_code": 0, "blocked_count": 0}
        _state[name] = e
    return e


def record_diagnostic(name: str, *, status_code: int = 0, reason: str = "") -> None:
    """HTTP 403/429/timeout/WAF teşhislerini mağaza sağlık tablosuna yazar."""
    norm_name = store_name(name)
    with _lock:
        e = _entry(norm_name)
        if status_code:
            e["last_status_code"] = int(status_code)
        if reason:
            e["last_error"] = reason[:200]
            if status_code in (403, 429) or "waf" in reason or "timeout" in reason:
                e["blocked_count"] = e.get("blocked_count", 0) + 1


def store_name(fn: Callable | str) -> str:
    name = fn if isinstance(fn, str) else getattr(fn, "__name__", str(fn))
    for prefix in ("search_", "_search_"):
        if name.startswith(prefix):
            name = name[len(prefix):]
    for suffix in ("_direct", "_tr"):
        if name.endswith(suffix):
            name = name[: -len(suffix)]
    return name


def is_available(name: str) -> bool:
    with _lock:
        e = _state.get(name)
        return not e or time.time() >= e["open_until"]


def record(name: str, *, ok: bool, empty: bool = False, elapsed: float = 0.0, error: str = "") -> None:
    now = time.time()
    with _lock:
        e = _entry(name)
        e["calls"] += 1
        e["last_ms"] = int(elapsed * 1000)
        slow = elapsed >= STORE_SLOW_SECONDS
        if not ok or slow:
            e["errors"] += 1
            e["fails"] += 1
            e["last_error"] = (error or ("yavaş yanıt" if slow else "hata"))[:200]
            if e["fails"] >= STORE_FAIL_LIMIT:
                e["open_until"] = now + STORE_COOLDOWN
                e["reason"] = "art arda hata/zaman aşımı"
                e["fails"] = 0
                logger.warning(
                    "Circuit breaker OPEN [%s] for %ds: reason=%s last_error=%s status=%s",
                    name, STORE_COOLDOWN, e["reason"], e["last_error"], e.get("last_status_code", 0),
                )
            return
        e["fails"] = 0
        if empty:
            e["empties"] += 1
            if e["empties"] >= STORE_EMPTY_LIMIT:
                e["open_until"] = now + STORE_EMPTY_COOLDOWN
                e["reason"] = "art arda boş sonuç (engel olabilir)"
                e["empties"] = 0
                logger.warning(
                    "Circuit breaker OPEN [%s] for %ds: reason=%s last_error=%s status=%s",
                    name, STORE_EMPTY_COOLDOWN, e["reason"], e["last_error"], e.get("last_status_code", 0),
                )
        else:
            e["empties"] = 0
            e["ok"] += 1
            e["last_ok_at"] = now


def guarded_call(fn: Callable, query: str, *args: Any) -> Any:
    """Scraper'ı devre kesici arkasında çalıştırır; soğumadaysa [] döner."""
    name = store_name(fn)
    if not is_available(name):
        return []
    t0 = time.time()
    try:
        res = fn(query, *args)
    except Exception as exc:  # scraper hatası aramayı düşürmesin
        record(name, ok=False, elapsed=time.time() - t0, error=f"{type(exc).__name__}: {exc}")
        return []
    items = res[0] if isinstance(res, tuple) and res and isinstance(res[0], list) else res
    record(name, ok=True, empty=not items, elapsed=time.time() - t0)
    return res


def snapshot() -> dict[str, Any]:
    now = time.time()
    with _lock:
        stores = {}
        for name, e in sorted(_state.items()):
            stores[name] = {
                "available": now >= e["open_until"],
                "cooldown_remaining_s": max(0, int(e["open_until"] - now)),
                "reason": e["reason"] if now < e["open_until"] else "",
                "calls": e["calls"], "ok": e["ok"], "errors": e["errors"],
                "last_ms": e["last_ms"], "last_error": e["last_error"],
                "last_ok_age_s": int(now - e["last_ok_at"]) if e["last_ok_at"] else None,
            }
        return {
            "stores": stores,
            "in_cooldown": sorted(n for n, s in stores.items() if not s["available"]),
        }


def reset_for_tests() -> None:
    with _lock:
        _state.clear()
