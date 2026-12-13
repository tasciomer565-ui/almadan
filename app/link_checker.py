"""Ölü / stoksuz ürün linkleri doğrulayıcı ve pasife çekici (audit #107).

Ürün bağlantılarını SSRF korumasıyla HEAD/GET üzerinden kontrol eder;
404/410 veya stoksuz sayfaları `active=False` / `out_of_stock=True` işaretler.
"""
from __future__ import annotations

from typing import Any, Callable

import requests

from app.parser import USER_AGENT, is_public_product_url
from app.storage import load_db, save_db, utc_now

_OOS_MARKERS = (
    "ürün tükendi",
    "stokta yok",
    "stoklarımızda kalmamıştır",
    "satışa kapalıdır",
    "out of stock",
    "currently unavailable",
)


def check_product_link(
    url: str,
    timeout: int = 8,
    http_request: Callable[..., Any] | None = None,
) -> dict[str, Any]:
    """Tek bir ürün linkinin canlı olup olmadığını HEAD (gerekirse GET) ile doğrular."""
    clean_url = (url or "").strip()
    if not clean_url or not clean_url.startswith(("http://", "https://")):
        return {"alive": False, "status_code": 0, "out_of_stock": True, "reason": "invalid_url"}
    if not is_public_product_url(clean_url):
        return {"alive": False, "status_code": 0, "out_of_stock": True, "reason": "unsafe_url"}

    req_fn = http_request or requests.request
    headers = {"User-Agent": USER_AGENT, "Accept-Language": "tr-TR,tr;q=0.9"}
    try:
        resp = req_fn("HEAD", clean_url, headers=headers, timeout=timeout, allow_redirects=True)
        code = int(getattr(resp, "status_code", 0) or 0)
        if code in (405, 403, 501):
            resp = req_fn("GET", clean_url, headers=headers, timeout=timeout, allow_redirects=True)
            code = int(getattr(resp, "status_code", 0) or 0)

        if code in (404, 410):
            return {"alive": False, "status_code": code, "out_of_stock": True, "reason": f"http_{code}"}
        if 200 <= code < 400:
            body = (getattr(resp, "text", "") or "")[:120_000].lower()
            if body and any(marker in body for marker in _OOS_MARKERS):
                return {"alive": False, "status_code": code, "out_of_stock": True, "reason": "out_of_stock_marker"}
            return {"alive": True, "status_code": code, "out_of_stock": False, "reason": "ok"}
        # 5xx / 429 geçici hata: ürünü kalıcı öldürme, yalnız raporla
        return {"alive": True, "status_code": code, "out_of_stock": False, "reason": f"transient_{code}"}
    except Exception as exc:
        return {"alive": True, "status_code": 0, "out_of_stock": False, "reason": f"network_error:{type(exc).__name__}"}


def clean_dead_product_links(
    limit: int = 40,
    timeout: int = 8,
    http_request: Callable[..., Any] | None = None,
) -> dict[str, Any]:
    """Yerel/Supabase db.products içindeki aktif ürün linklerini kontrol edip ölü olanları pasife çeker."""
    db = load_db()
    products = db.get("products", [])
    candidates = [p for p in products if p.get("active", True) is not False and (p.get("canonical_url") or p.get("url"))]
    candidates.sort(key=lambda p: str(p.get("last_link_check_at") or ""))

    checked = 0
    deactivated = 0
    alive = 0
    details: list[dict[str, Any]] = []

    for prod in candidates[: max(1, int(limit))]:
        url = prod.get("canonical_url") or prod.get("url") or ""
        res = check_product_link(url, timeout=timeout, http_request=http_request)
        checked += 1
        prod["last_link_check_at"] = utc_now()
        prod["last_link_status"] = res["status_code"]
        if not res["alive"]:
            prod["active"] = False
            prod.setdefault("extra_info", {})["out_of_stock"] = True
            prod["deactivated_reason"] = res["reason"]
            deactivated += 1
            details.append({"id": prod.get("id"), "url": url, "reason": res["reason"]})
        else:
            alive += 1

    if checked > 0:
        save_db(db)

    return {
        "checked": checked,
        "alive": alive,
        "deactivated": deactivated,
        "deactivated_items": details[:20],
    }
