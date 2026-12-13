"""Resmi affiliate XML/CSV/JSON beslemeleri için FeedProvider arayüzü ve
Affiliate Link Sarmalayıcı (wrapper) servisi (audit #89, #98).
"""
from __future__ import annotations

import csv
import io
import json
import os
import xml.etree.ElementTree as ET
from abc import ABC, abstractmethod
from dataclasses import asdict, dataclass
from typing import Any
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

from app.comparator import sanitize_product_title
from app.price_utils import is_sane_price, parse_price_strict


@dataclass
class FeedProduct:
    title: str
    price: float
    url: str
    source: str
    original_price: float | None = None
    image_url: str = ""
    brand: str = ""
    gtin: str = ""
    category: str = "general"
    in_stock: bool = True

    def to_offer_dict(self) -> dict[str, Any]:
        d = asdict(self)
        return {
            "title": d["title"],
            "price": d["price"],
            "original_price": d["original_price"],
            "url": d["url"],
            "source": d["source"],
            "image_url": d["image_url"],
            "category": d["category"],
            "verified": True,
            "labels": ["Resmi Besleme"],
            "extra_info": {
                "brand": d["brand"],
                "gtin": d["gtin"],
                "out_of_stock": not d["in_stock"],
                "feed_verified": True,
            },
        }


def _normalize_row(row: dict[str, Any], default_source: str) -> FeedProduct | None:
    raw_title = row.get("title") or row.get("name") or row.get("product_name") or ""
    title = sanitize_product_title(str(raw_title).strip())
    if not title or len(title) < 3:
        return None

    url = str(row.get("url") or row.get("link") or row.get("product_url") or "").strip()
    if not url.startswith(("http://", "https://")):
        return None

    price = parse_price_strict(row.get("sale_price") or row.get("price"))
    if not price or not is_sane_price(price):
        return None

    orig = parse_price_strict(row.get("original_price") or row.get("list_price"))
    if orig and (not is_sane_price(orig) or orig <= price):
        orig = None

    stock_raw = str(row.get("availability") or row.get("in_stock") or "in stock").strip().lower()
    in_stock = stock_raw not in {"out of stock", "false", "0", "no", "yok", "tükendi"}

    gtin = "".join(ch for ch in str(row.get("gtin") or row.get("barcode") or row.get("ean") or "") if ch.isdigit())
    if len(gtin) not in (8, 12, 13, 14):
        gtin = ""

    source = str(row.get("source") or row.get("merchant") or default_source or "feed").strip().lower()
    return FeedProduct(
        title=title,
        price=round(float(price), 2),
        original_price=round(float(orig), 2) if orig else None,
        url=url,
        source=source,
        image_url=str(row.get("image_url") or row.get("image") or "").strip(),
        brand=str(row.get("brand") or "").strip()[:80],
        gtin=gtin,
        category=str(row.get("category") or "general").strip().lower()[:40],
        in_stock=in_stock,
    )


class FeedProvider(ABC):
    """Genişletilebilir resmi ürün besleme sağlayıcı arayüzü (#89)."""

    format_name: str = "base"

    def __init__(self, source: str = "feed"):
        self.source = source

    @abstractmethod
    def parse(self, raw_payload: str) -> list[FeedProduct]:
        """Ham XML/CSV/JSON verisini doğrulanmış FeedProduct listesine çevirir."""


class JsonFeedProvider(FeedProvider):
    format_name = "json"

    def parse(self, raw_payload: str) -> list[FeedProduct]:
        data = json.loads(raw_payload)
        rows = data if isinstance(data, list) else (data.get("products") or data.get("items") or [])
        out: list[FeedProduct] = []
        for row in rows:
            if not isinstance(row, dict):
                continue
            item = _normalize_row(row, self.source)
            if item:
                out.append(item)
        return out


class CsvFeedProvider(FeedProvider):
    format_name = "csv"

    def parse(self, raw_payload: str) -> list[FeedProduct]:
        reader = csv.DictReader(io.StringIO(raw_payload.strip()))
        out: list[FeedProduct] = []
        for row in reader:
            cleaned = {(k or "").strip().lower(): v for k, v in row.items()}
            item = _normalize_row(cleaned, self.source)
            if item:
                out.append(item)
        return out


class XmlFeedProvider(FeedProvider):
    format_name = "xml"

    def parse(self, raw_payload: str) -> list[FeedProduct]:
        root = ET.fromstring(raw_payload.strip())
        out: list[FeedProduct] = []
        nodes = root.findall(".//product") or root.findall(".//item") or list(root)
        for node in nodes:
            row: dict[str, Any] = {}
            for child in node:
                tag = child.tag.split("}")[-1].strip().lower()
                row[tag] = (child.text or "").strip()
            item = _normalize_row(row, self.source)
            if item:
                out.append(item)
        return out


FEED_PROVIDERS: dict[str, type[FeedProvider]] = {
    "json": JsonFeedProvider,
    "csv": CsvFeedProvider,
    "xml": XmlFeedProvider,
}


def get_feed_provider(fmt: str, source: str = "feed") -> FeedProvider:
    cls = FEED_PROVIDERS.get((fmt or "").strip().lower())
    if not cls:
        raise ValueError(f"Desteklenmeyen besleme formatı: {fmt}. Desteklenenler: json, csv, xml")
    return cls(source=source)


# ── #98: Affiliate Link Sarmalayıcı (Wrapper) Servisi ─────────────────────────

class AffiliateLinkWrapper:
    """Resmi ortaklık (affiliate) parametrelerini ortam değişkenlerinden okuyarak
    giden ürün URL'lerini güvenli biçimde sarmalar. Tanımlı tag yoksa URL'ye dokunmaz."""

    @staticmethod
    def wrap(url: str, store_slug: str = "") -> str:
        clean = (url or "").strip()
        if not clean.startswith(("http://", "https://")):
            return clean
        parts = urlsplit(clean)
        host = (parts.netloc or "").lower()
        store = (store_slug or "").strip().lower()
        params = dict(parse_qsl(parts.query, keep_blank_values=True))

        if "amazon." in host or store == "amazon":
            tag = os.getenv("AFFILIATE_TAG_AMAZON", "").strip()
            if tag and "tag" not in params:
                params["tag"] = tag
        elif "trendyol.com" in host or store == "trendyol":
            aid = os.getenv("AFFILIATE_TRENDYOL_ID", "").strip()
            if aid and "utm_source" not in params:
                params["utm_source"] = "almadan"
                params["utm_medium"] = "affiliate"
                params["utm_campaign"] = aid
        elif "hepsiburada.com" in host or store == "hepsiburada":
            aid = os.getenv("AFFILIATE_HEPSIBURADA_ID", "").strip()
            if aid and "utm_source" not in params:
                params["utm_source"] = "almadan"
                params["utm_medium"] = "affiliate"
                params["utm_campaign"] = aid
        elif "n11.com" in host or store == "n11":
            aid = os.getenv("AFFILIATE_N11_ID", "").strip()
            if aid and "utm_source" not in params:
                params["utm_source"] = "almadan"
                params["utm_campaign"] = aid

        return urlunsplit((parts.scheme, parts.netloc, parts.path, urlencode(params), parts.fragment))
