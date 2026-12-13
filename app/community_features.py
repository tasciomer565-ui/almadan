"""Topluluk etkileşimi, alternatif öneri, kişisel enflasyon ve mağaza istek panosu
(audit #102, #103, #105, #106, #75).
"""
from __future__ import annotations

import re
from collections import defaultdict
from typing import Any
from uuid import uuid4

from app.storage import load_db, save_db, utc_now

VALID_VOTE_TYPES = ("real_deal", "out_of_stock", "price_changed")


# ── #102: Ürün Kartı Kullanıcı Oylama ─────────────────────────────────────────

def record_product_vote(
    product_key: str,
    vote_type: str,
    voter_id: str,
    title: str = "",
    source: str = "",
) -> dict[str, Any]:
    if vote_type not in VALID_VOTE_TYPES:
        raise ValueError(f"Geçersiz oy türü: {vote_type}")
    pkey = (product_key or "").strip()[:240]
    if not pkey:
        raise ValueError("product_key zorunlu")

    db = load_db()
    votes_map = db.setdefault("product_votes", {})
    entry = votes_map.setdefault(
        pkey,
        {
            "product_key": pkey,
            "title": title[:200],
            "source": source[:60],
            "counts": {k: 0 for k in VALID_VOTE_TYPES},
            "voters": {},
            "updated_at": utc_now(),
        },
    )
    voters = entry.setdefault("voters", {})
    counts = entry.setdefault("counts", {k: 0 for k in VALID_VOTE_TYPES})
    prev_vote = voters.get(voter_id)
    if prev_vote == vote_type:
        # Aynı oya tekrar basma — idempotent
        return {"product_key": pkey, "vote_type": vote_type, "counts": dict(counts), "duplicate": True}
    if prev_vote in counts and counts[prev_vote] > 0:
        counts[prev_vote] -= 1
    counts[vote_type] = int(counts.get(vote_type, 0)) + 1
    voters[voter_id] = vote_type
    entry["updated_at"] = utc_now()
    # Aşırı bellek/JSON büyümesini engelle
    if len(voters) > 2000:
        for old_k in list(voters.keys())[:-1500]:
            voters.pop(old_k, None)
    save_db(db)
    return {"product_key": pkey, "vote_type": vote_type, "counts": dict(counts), "duplicate": False}


def get_product_votes(product_key: str) -> dict[str, int]:
    db = load_db()
    entry = db.get("product_votes", {}).get((product_key or "").strip()[:240])
    if not entry:
        return {k: 0 for k in VALID_VOTE_TYPES}
    counts = entry.get("counts") or {}
    return {k: int(counts.get(k, 0)) for k in VALID_VOTE_TYPES}


# ── #103: Benzer / Muadil Alternatif Ürün Önerisi ─────────────────────────────

def _norm_words(text: str) -> set[str]:
    low = (text or "").replace("İ", "i").replace("I", "ı").lower()
    return {w for w in re.findall(r"[a-zçğıöşü0-9]+", low) if len(w) >= 3}


def find_similar_alternatives(
    query: str,
    current_products: list[dict],
    category: str = "general",
    max_price: float | None = None,
    limit: int = 3,
) -> list[dict[str, Any]]:
    """Ürün pahalıysa, stokta yoksa veya az sonuç döndüyse yerel/önbellekteki
    gerçek kayıtlı ürünlerden aynı kategori/benzer birim fiyatlı en yakın 3 muadili önerir.
    Sahte ürün veya uydurma fiyat üretmez."""
    q_words = _norm_words(query)
    if not q_words:
        return []
    existing_urls = {p.get("url") for p in (current_products or []) if p.get("url")}
    existing_titles = {(p.get("title") or "").strip().lower() for p in (current_products or [])}

    # Aday havuzu: db["products"] + varsa product_cache'ten gelenler
    db = load_db()
    candidates: list[dict[str, Any]] = []
    for p in db.get("products", []):
        price = p.get("current_price") or p.get("price") or 0
        if not price or float(price) <= 0:
            continue
        url = p.get("canonical_url") or p.get("url") or ""
        title = str(p.get("title") or "").strip()
        if not title or url in existing_urls or title.lower() in existing_titles:
            continue
        candidates.append({
            "title": title,
            "price": round(float(price), 2),
            "source": p.get("source") or "",
            "url": url,
            "image_url": p.get("image_url") or "",
            "category": p.get("category") or "general",
            "extra_info": p.get("extra_info") or {},
        })

    scored: list[tuple[float, dict[str, Any]]] = []
    for cand in candidates:
        c_words = _norm_words(cand["title"])
        overlap = len(q_words & c_words)
        same_cat = bool(category and category != "general" and cand.get("category") == category)
        if overlap == 0 and not same_cat:
            continue
        if max_price and max_price > 0 and cand["price"] > max_price * 1.15:
            continue
        score = overlap * 3.0 + (1.5 if same_cat else 0.0)
        if max_price and max_price > 0 and cand["price"] < max_price:
            score += min(2.0, (max_price - cand["price"]) / max_price * 4.0)
        scored.append((score, cand))

    scored.sort(key=lambda pair: (-pair[0], pair[1]["price"]))
    return [c for _, c in scored[:limit]]


# ── #75: Etiket Fotoğrafı OCR Metninden Ürün Adı Çıkarımı ─────────────────────

_LABEL_NOISE_RE = re.compile(
    r"(?:\b(?:kdv|fiyat|tl|türkiye|menşei|son kullanma|skt|tett|parti|lot|barkod|net|brüt|yerli üretim|üretim tarihi)\b"
    r"|\b\d{1,3}(?:[.,]\d{2})\s*(?:tl|₺)\b"
    r"|\b\d{8,14}\b)",
    re.IGNORECASE,
)


def extract_label_product_query(raw_ocr_text: str) -> str:
    """Ürün veya raf etiketi OCR çıktısından en anlamlı ürün adı sorgusunu ayıklar (#75)."""
    if not raw_ocr_text or not raw_ocr_text.strip():
        return ""
    lines = [ln.strip() for ln in raw_ocr_text.splitlines() if ln.strip()]
    best_parts: list[str] = []
    for ln in lines:
        cleaned = _LABEL_NOISE_RE.sub(" ", ln)
        cleaned = re.sub(r"[^a-zA-ZçğıöşüÇĞİÖŞÜ0-9.,%\-\s]", " ", cleaned)
        cleaned = " ".join(cleaned.split()).strip(" -.,:")
        letters = sum(ch.isalpha() for ch in cleaned)
        if letters >= 3 and len(cleaned) >= 4:
            best_parts.append(cleaned)
        if len(best_parts) >= 2:
            break
    query = " ".join(best_parts)
    words = query.split()[:7]
    return " ".join(words).strip()


# ── #105: Kişisel Enflasyonum Hesaplayıcı ─────────────────────────────────────

def _normalize_receipt_item_key(title: str) -> str:
    low = (title or "").replace("İ", "i").replace("I", "ı").lower()
    tokens = re.findall(r"[a-zçğıöşü0-9]+", low)
    return " ".join(tokens[:4])


def calculate_personal_inflation(receipts: list[dict[str, Any]]) -> dict[str, Any]:
    """Kullanıcının kendi fiş geçmişindeki tekrarlanan ürünlerin ilk ve son
    fiyatlarını kıyaslayarak kişisel enflasyon oranını hesaplar (#105).
    Sahte/tahmini veri üretmez."""
    item_history: dict[str, list[tuple[str, float, str]]] = defaultdict(list)

    for r in receipts or []:
        date_str = str(r.get("purchased_at") or r.get("created_at") or "")[:10]
        for item in r.get("items") or []:
            title = str(item.get("title") or "").strip()
            try:
                price = float(item.get("price") or 0)
            except (TypeError, ValueError):
                continue
            if not title or price <= 0:
                continue
            key = _normalize_receipt_item_key(title)
            if len(key) < 3:
                continue
            item_history[key].append((date_str, price, title))

    comparisons: list[dict[str, Any]] = []
    total_first = 0.0
    total_latest = 0.0
    for key, entries in item_history.items():
        if len(entries) < 2:
            continue
        entries.sort(key=lambda x: x[0])
        first_date, first_price, title = entries[0]
        last_date, last_price, last_title = entries[-1]
        if first_price <= 0:
            continue
        change_pct = round(((last_price - first_price) / first_price) * 100, 1)
        total_first += first_price
        total_latest += last_price
        comparisons.append({
            "key": key,
            "title": last_title or title,
            "first_price": round(first_price, 2),
            "first_date": first_date,
            "latest_price": round(last_price, 2),
            "latest_date": last_date,
            "change_pct": change_pct,
            "diff_tl": round(last_price - first_price, 2),
            "observations": len(entries),
        })

    comparisons.sort(key=lambda x: x["change_pct"], reverse=True)
    overall_pct = round(((total_latest - total_first) / total_first) * 100, 1) if total_first > 0 else None

    return {
        "ready": len(comparisons) > 0,
        "overall_change_pct": overall_pct,
        "compared_items_count": len(comparisons),
        "total_first_basket": round(total_first, 2),
        "total_latest_basket": round(total_latest, 2),
        "items": comparisons[:15],
        "message": (
            f"Takip ettiğin {len(comparisons)} tekrarlı üründe sepet değişimi: %{overall_pct:+.1f}"
            if comparisons and overall_pct is not None
            else "Kişisel enflasyon hesabı için en az 2 farklı fişte aynı ürünün geçmesi gerekir."
        ),
    }


# ── #106: Mağaza İstek Panosu ─────────────────────────────────────────────────

def list_store_requests() -> list[dict[str, Any]]:
    db = load_db()
    reqs = list(db.get("store_requests", []))
    reqs.sort(key=lambda r: (-int(r.get("votes", 0)), str(r.get("created_at", ""))))
    return [
        {
            "id": r.get("id"),
            "store_name": r.get("store_name"),
            "store_url": r.get("store_url", ""),
            "category": r.get("category", "general"),
            "votes": int(r.get("votes", 1)),
            "status": r.get("status", "open"),
            "created_at": r.get("created_at", ""),
        }
        for r in reqs[:50]
    ]


def create_store_request(store_name: str, store_url: str, category: str, voter_id: str) -> dict[str, Any]:
    clean_name = " ".join((store_name or "").split()).strip()[:80]
    if len(clean_name) < 2:
        raise ValueError("Mağaza adı en az 2 karakter olmalı.")
    clean_url = (store_url or "").strip()[:240]
    if clean_url and not clean_url.startswith(("http://", "https://")):
        clean_url = f"https://{clean_url}"

    db = load_db()
    reqs = db.setdefault("store_requests", [])
    norm_name = clean_name.casefold()
    for existing in reqs:
        if str(existing.get("store_name") or "").casefold() == norm_name:
            # Zaten varsa oy ekle
            return vote_store_request(existing["id"], voter_id)

    entry = {
        "id": str(uuid4())[:8],
        "store_name": clean_name,
        "store_url": clean_url,
        "category": (category or "general")[:30],
        "votes": 1,
        "voters": [voter_id],
        "status": "open",
        "created_at": utc_now(),
    }
    reqs.append(entry)
    if len(reqs) > 500:
        db["store_requests"] = reqs[-500:]
    save_db(db)
    return {
        "id": entry["id"],
        "store_name": entry["store_name"],
        "store_url": entry["store_url"],
        "category": entry["category"],
        "votes": entry["votes"],
        "status": entry["status"],
        "created": True,
    }


def vote_store_request(req_id: str, voter_id: str) -> dict[str, Any]:
    db = load_db()
    reqs = db.setdefault("store_requests", [])
    target = next((r for r in reqs if r.get("id") == req_id), None)
    if not target:
        raise KeyError("Mağaza isteği bulunamadı.")
    voters = target.setdefault("voters", [])
    if voter_id in voters:
        return {
            "id": target["id"],
            "store_name": target["store_name"],
            "votes": int(target.get("votes", len(voters))),
            "already_voted": True,
        }
    voters.append(voter_id)
    target["votes"] = int(target.get("votes", 0)) + 1
    save_db(db)
    return {
        "id": target["id"],
        "store_name": target["store_name"],
        "votes": target["votes"],
        "already_voted": False,
    }
