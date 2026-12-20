"""
Upstash Redis cache katmanı — Supabase cache'in önünde çalışır.
GET/SET: REST API üzerinden (serverless uyumlu, pip paketi gerekmez).
"""
from __future__ import annotations

import json
import logging
import os
import urllib.parse
import requests as _req

logger = logging.getLogger(__name__)

_URL   = os.getenv("UPSTASH_REDIS_REST_URL", "").rstrip("/")
_TOKEN = os.getenv("UPSTASH_REDIS_REST_TOKEN", "")
_TTL   = int(os.getenv("CACHE_TTL_HOURS", "6")) * 3600  # saniye


def _enabled() -> bool:
    return bool(_URL and _TOKEN)


def _headers() -> dict:
    return {"Authorization": f"Bearer {_TOKEN}"}


def _safe_key(key: str) -> str:
    """Redis key'de boşluk/özel karakter olmaması için temizle."""
    import re
    return re.sub(r'[^\w\-|.]', '_', key)[:200]


def rget(key: str) -> list[dict] | None:
    if not _enabled():
        return None
    try:
        k = _safe_key(key)
        r = _req.get(f"{_URL}/get/{urllib.parse.quote(k, safe='')}", headers=_headers(), timeout=2)
        if r.ok:
            val = r.json().get("result")
            if val:
                return json.loads(val)
    except Exception as exc:
        logger.warning("Redis GET hata: %s", exc)
    return None


def rset(key: str, data: list[dict], ttl_seconds: int | None = None) -> None:
    if not _enabled() or not data:
        return
    try:
        k = _safe_key(key)
        payload = json.dumps(data, ensure_ascii=False)
        # Upstash REST SET: deger request body'de RAW olarak gonderilmeli.
        # `json=payload` kullanmak payload'i (zaten bir JSON string) BIR KEZ
        # DAHA JSON-encode eder (disariya fazladan tirnak ekler) -- rget()
        # bunu json.loads() ile tek katman coz(er) ama sonuc yine string
        # kalir (liste degil), boylece "cache HIT" hicbir zaman gerceklesmez
        # ve her istek Supabase/scraper'a dusup gereksiz kredi harcar.
        ex = int(ttl_seconds) if ttl_seconds and ttl_seconds > 0 else _TTL
        _req.post(
            f"{_URL}/set/{urllib.parse.quote(k, safe='')}",
            headers={**_headers(), "Content-Type": "text/plain"},
            data=payload.encode("utf-8"),
            params={"EX": ex},
            timeout=2
        )
    except Exception as exc:
        logger.warning("Redis SET hata: %s", exc)


def rdel(key: str) -> None:
    if not _enabled():
        return
    try:
        k = _safe_key(key)
        _req.get(f"{_URL}/del/{urllib.parse.quote(k, safe='')}", headers=_headers(), timeout=2)
    except Exception:
        pass


def rincrby(key: str, amount: int, ttl_seconds: int = 0) -> int | None:
    """Atomik sayaç artır (INCRBY). Yeni değeri döndürür; Redis yoksa None.

    Süreçler/yeniden başlatmalar arasında paylaşılan sayaçlar için (ör. günlük
    proxy kredi bütçesi): bellek içi sayaç Render her uyandığında sıfırlanıyordu."""
    if not _enabled():
        return None
    try:
        k = urllib.parse.quote(_safe_key(key), safe="")
        r = _req.get(f"{_URL}/incrby/{k}/{int(amount)}", headers=_headers(), timeout=2)
        if not r.ok:
            return None
        val = int(r.json().get("result"))
        if ttl_seconds and val == int(amount):
            _req.get(f"{_URL}/expire/{k}/{int(ttl_seconds)}", headers=_headers(), timeout=2)
        return val
    except Exception as exc:
        logger.warning("Redis INCRBY hata: %s", exc)
        return None


def rget_int(key: str) -> int | None:
    if not _enabled():
        return None
    try:
        k = urllib.parse.quote(_safe_key(key), safe="")
        r = _req.get(f"{_URL}/get/{k}", headers=_headers(), timeout=2)
        if r.ok:
            val = r.json().get("result")
            return int(val) if val is not None else 0
    except Exception as exc:
        logger.warning("Redis GET(int) hata: %s", exc)
    return None
