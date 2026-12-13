"""B2B X-API-Key kota, kullanım logu ve güvenli rotasyon yönetimi (audit #79).

Ham anahtarlar hiçbir zaman kalıcı depoya yazılmaz; yalnızca SHA-256 özetleri
ve kullanım/kota sayaçları tutulur.
"""
from __future__ import annotations

import hashlib
import secrets
from datetime import datetime, timezone
from typing import Any

from fastapi import HTTPException

from app.storage import load_db, save_db, utc_now


def hash_b2b_key(raw_key: str) -> str:
    return hashlib.sha256(raw_key.encode("utf-8")).hexdigest()


def _today_key() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%d")


def create_b2b_key(
    label: str,
    daily_quota: int = 1000,
    per_minute_limit: int = 60,
    partner: str = "partner",
) -> dict[str, Any]:
    raw_key = f"alm_{secrets.token_hex(24)}"
    key_hash = hash_b2b_key(raw_key)
    db = load_db()
    keys = db.setdefault("b2b_api_keys", {})
    keys[key_hash] = {
        "key_hash": key_hash,
        "label": str(label or "Partner Key").strip()[:120],
        "partner": str(partner or "partner").strip()[:60],
        "active": True,
        "daily_quota": max(10, int(daily_quota)),
        "per_minute_limit": max(5, int(per_minute_limit)),
        "created_at": utc_now(),
        "rotated_at": None,
        "replaced_by": None,
    }
    save_db(db)
    return {
        "api_key": raw_key,
        "key_hash": key_hash,
        "label": keys[key_hash]["label"],
        "daily_quota": keys[key_hash]["daily_quota"],
        "per_minute_limit": keys[key_hash]["per_minute_limit"],
        "note": "Bu anahtar yalnızca bir kez gösterilir; güvenli biçimde sakla.",
    }


def rotate_b2b_key(old_key_hash: str) -> dict[str, Any]:
    """Eski anahtarı pasife çekip aynı kota/etiketle yeni anahtar üretir (#79)."""
    db = load_db()
    keys = db.setdefault("b2b_api_keys", {})
    old = keys.get(old_key_hash)
    if not old:
        raise KeyError("Döndürülecek API anahtarı bulunamadı.")

    raw_key = f"alm_{secrets.token_hex(24)}"
    new_hash = hash_b2b_key(raw_key)
    now = utc_now()

    old["active"] = False
    old["rotated_at"] = now
    old["replaced_by"] = new_hash

    keys[new_hash] = {
        "key_hash": new_hash,
        "label": old.get("label", "Partner Key"),
        "partner": old.get("partner", "partner"),
        "active": True,
        "daily_quota": int(old.get("daily_quota", 1000)),
        "per_minute_limit": int(old.get("per_minute_limit", 60)),
        "created_at": now,
        "rotated_from": old_key_hash,
        "rotated_at": None,
        "replaced_by": None,
    }
    save_db(db)
    return {
        "api_key": raw_key,
        "key_hash": new_hash,
        "revoked_key_hash": old_key_hash,
        "label": keys[new_hash]["label"],
        "daily_quota": keys[new_hash]["daily_quota"],
        "note": "Eski anahtar devre dışı bırakıldı. Yeni anahtar yalnızca bir kez gösterilir.",
    }


def get_active_local_b2b_key(key_hash: str) -> dict[str, Any] | None:
    db = load_db()
    row = db.get("b2b_api_keys", {}).get(key_hash)
    if row and row.get("active"):
        return dict(row)
    return None


def enforce_b2b_quota_and_log(
    key_hash: str,
    endpoint: str,
    daily_quota: int = 1000,
    per_minute_limit: int = 60,
) -> dict[str, Any]:
    """Anahtar bazlı dakikalık + günlük kotayı doğrular ve kullanım kaydı yazar (#79)."""
    from app.security import check_rate_limit_key

    check_rate_limit_key(f"b2b_min:{key_hash}", limit=max(1, int(per_minute_limit)), window_seconds=60)

    today = _today_key()
    db = load_db()
    usage_map = db.setdefault("b2b_key_usage", {})
    rec = usage_map.setdefault(
        key_hash,
        {
            "key_hash": key_hash,
            "total_requests": 0,
            "daily": {},
            "recent_endpoints": [],
            "last_used_at": None,
        },
    )
    daily = rec.setdefault("daily", {})
    today_count = int(daily.get(today, 0))
    if today_count >= max(1, int(daily_quota)):
        raise HTTPException(
            status_code=429,
            detail=f"Günlük B2B API kotası ({daily_quota} istek) doldu.",
        )

    daily[today] = today_count + 1
    # Eski gün kayıtlarını 30 günle sınırla
    if len(daily) > 30:
        for old_day in sorted(daily.keys())[:-30]:
            daily.pop(old_day, None)

    rec["total_requests"] = int(rec.get("total_requests", 0)) + 1
    rec["last_used_at"] = utc_now()
    recent = rec.setdefault("recent_endpoints", [])
    recent.append({"path": endpoint[:120], "at": rec["last_used_at"]})
    if len(recent) > 50:
        rec["recent_endpoints"] = recent[-50:]
    save_db(db)
    return {"today_used": daily[today], "daily_quota": int(daily_quota)}


def get_b2b_usage_summary() -> dict[str, Any]:
    db = load_db()
    today = _today_key()
    keys = db.get("b2b_api_keys", {})
    usage = db.get("b2b_key_usage", {})
    items = []
    for k_hash, u in usage.items():
        meta = keys.get(k_hash, {})
        items.append({
            "key_hash_prefix": k_hash[:12],
            "label": meta.get("label", "Env / Harici Anahtar"),
            "active": meta.get("active", True),
            "daily_quota": meta.get("daily_quota", 1000),
            "today_requests": int((u.get("daily") or {}).get(today, 0)),
            "total_requests": int(u.get("total_requests", 0)),
            "last_used_at": u.get("last_used_at"),
        })
    return {"date": today, "keys": items}
