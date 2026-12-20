"""Modüler Mağaza Adaptörü Temel Sınıfı ve Standart Ürün Şeması.

Her mağaza adaptörü `BaseStoreAdapter` sınıfından miras alır ve aynı
standart ürün şemasını döndürür:
  - Standart alanlar:
      title, price, originalPrice, unitPrice, currency, store,
      sellerName, url, image, inStock, ean, fetchedAt
  - Geriye dönük uyumlu alanlar (mevcut frontend ve 1000+ test için):
      original_price, source, image_url, seller, labels, extra_info, fetched_at
"""
from __future__ import annotations

import json
import re
import urllib.parse
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any

from bs4 import BeautifulSoup

from app.adapters.http_client import FetchEngine, fetch_engine
from app.price_utils import parse_price


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def format_freshness_tr(fetched_at: str | None) -> str:
    """ISO-8601 UTC zaman damgasını okunabilir tazelik metnine çevirir."""
    if not fetched_at:
        return "Az önce doğrulandı"
    try:
        dt = datetime.fromisoformat(str(fetched_at).replace("Z", "+00:00"))
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        mins = int(max(0, (datetime.now(timezone.utc) - dt).total_seconds()) // 60)
        if mins < 2:
            return "Az önce doğrulandı"
        if mins < 60:
            return f"{mins} dk önce doğrulandı"
        hours = mins // 60
        if hours < 24:
            return f"{hours} saat önce doğrulandı"
        days = hours // 24
        return f"{days} gün önce doğrulandı"
    except Exception:
        return "Az önce doğrulandı"


@dataclass
class StandardProduct:
    title: str
    price: float
    store: str
    url: str
    original_price: float | None = None
    unit_price: float | None = None
    unit_label: str | None = None
    currency: str = "TRY"
    seller_name: str | None = None
    image: str = ""
    in_stock: bool = True
    ean: str | None = None
    brand: str | None = None
    rating: float | None = None
    review_count: int | None = None
    fetched_at: str = field(default_factory=utc_now_iso)
    labels: list[str] = field(default_factory=lambda: ["Önerilen"])
    extra_info: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        extra = dict(self.extra_info or {})
        extra["out_of_stock"] = not self.in_stock
        if self.unit_price is not None:
            extra.setdefault("unit_price", self.unit_price)
        if self.unit_label:
            extra.setdefault("unit_label", self.unit_label)
        if self.ean:
            extra.setdefault("barcode", self.ean)
        if self.rating is not None:
            extra.setdefault("rating", self.rating)
        if self.review_count is not None:
            extra.setdefault("review_count", self.review_count)

        out: dict[str, Any] = {
            # Standart yeni şema alanları
            "title": self.title,
            "price": round(float(self.price), 2),
            "originalPrice": round(float(self.original_price), 2) if self.original_price else None,
            "unitPrice": round(float(self.unit_price), 2) if self.unit_price is not None else None,
            "currency": self.currency,
            "store": self.store,
            "sellerName": self.seller_name or self.store,
            "url": self.url,
            "image": self.image,
            "inStock": bool(self.in_stock),
            "ean": self.ean,
            "fetchedAt": self.fetched_at,
            # Mevcut API/frontend/test uyumluluğu
            "original_price": round(float(self.original_price), 2) if self.original_price else None,
            "source": self.store,
            "image_url": self.image,
            "seller": self.seller_name or "",
            "fetched_at": self.fetched_at,
            "labels": list(self.labels) if self.labels else (["Stokta Yok"] if not self.in_stock else ["Önerilen"]),
            "extra_info": extra,
            "verified": True,
        }
        if self.brand:
            out["brand"] = self.brand
        return out


class BaseStoreAdapter(ABC):
    """İzole mağaza adaptörü temel sınıfı."""

    store_slug: str = ""
    display_name: str = ""
    base_url: str = ""
    timeout_seconds: float = 4.5

    def __init__(self, engine: FetchEngine | None = None):
        self.engine = engine or fetch_engine

    @abstractmethod
    def search(self, query: str, limit: int = 12) -> list[dict[str, Any]]:
        """Standart ürün dict listesi döner; hata durumunda boş liste döner."""
        ...

    def make_product(
        self,
        *,
        title: str,
        price: float | str | None,
        url: str,
        original_price: float | str | None = None,
        image: str = "",
        seller_name: str | None = None,
        in_stock: bool = True,
        ean: str | None = None,
        brand: str | None = None,
        rating: float | None = None,
        review_count: int | None = None,
        labels: list[str] | None = None,
        extra_info: dict[str, Any] | None = None,
        allow_zero_price_oos: bool = False,
    ) -> dict[str, Any] | None:
        clean_title = re.sub(r"\s+", " ", str(title or "")).strip()
        clean_url = str(url or "").strip()
        if not clean_title or len(clean_title) < 3 or not clean_url:
            return None
        if clean_url.startswith("/") and self.base_url:
            clean_url = urllib.parse.urljoin(self.base_url, clean_url)

        price_val = self._coerce_price(price)
        if price_val is None or price_val <= 0:
            if allow_zero_price_oos:
                price_val = 0.0
                in_stock = False
            else:
                return None

        orig_val = self._coerce_price(original_price)
        if orig_val is not None and (orig_val <= price_val or orig_val <= 0):
            orig_val = None

        img = str(image or "").strip()
        if img.startswith("//"):
            img = "https:" + img
        elif img and not img.startswith("http"):
            img = ""

        # Otomatik birim fiyat hesaplama (L, kg, ml, g, adet)
        unit_price = None
        unit_label = None
        if price_val > 0:
            try:
                from app.comparator import extract_volume_info
                vol = extract_volume_info(clean_title)
                if vol:
                    val, unit_str = vol
                    if val and val > 0:
                        unit_price = round(price_val / val, 2)
                        unit_label = f"{unit_price:.2f} TL / {unit_str}"
            except Exception:
                pass

        clean_ean = None
        if ean:
            digits = "".join(ch for ch in str(ean) if ch.isdigit())
            if len(digits) in (8, 12, 13, 14):
                clean_ean = digits

        sp = StandardProduct(
            title=clean_title,
            price=price_val,
            original_price=orig_val,
            unit_price=unit_price,
            unit_label=unit_label,
            currency="TRY",
            store=self.store_slug,
            seller_name=(seller_name or self.display_name or self.store_slug).strip(),
            url=clean_url,
            image=img,
            in_stock=in_stock and price_val > 0,
            ean=clean_ean,
            brand=brand.strip() if isinstance(brand, str) and brand.strip() else None,
            rating=rating,
            review_count=review_count,
            labels=labels or (["Stokta Yok"] if not in_stock else ["Önerilen"]),
            extra_info=dict(extra_info or {}),
        )
        return sp.to_dict()

    @staticmethod
    def _coerce_price(raw: float | int | str | None) -> float | None:
        if raw is None or isinstance(raw, bool):
            return None
        if isinstance(raw, (int, float)):
            return float(raw) if raw > 0 else None
        return parse_price(str(raw))

    # ── Ortak Yapılandırılmış Veri Ayrıştırıcıları ───────────────────

    def parse_jsonld_itemlist(self, html: str, limit: int = 12) -> list[dict[str, Any]]:
        """HTML içindeki schema.org ItemList / Product JSON-LD bloklarını ayrıştırır."""
        if not html or "ld+json" not in html:
            return []
        soup = BeautifulSoup(html, "html.parser")
        results: list[dict[str, Any]] = []
        seen: set[str] = set()
        for script in soup.find_all("script", type="application/ld+json"):
            raw = script.string or script.get_text() or ""
            if not raw.strip():
                continue
            try:
                data = json.loads(raw)
            except Exception:
                continue
            nodes = data if isinstance(data, list) else (data.get("@graph") or [data])
            for node in nodes:
                if not isinstance(node, dict):
                    continue
                items = node.get("itemListElement")
                if not items and node.get("@type") == "Product":
                    items = [node]
                if not isinstance(items, list):
                    continue
                for entry in items:
                    if len(results) >= limit:
                        break
                    prod = entry.get("item", entry) if isinstance(entry, dict) else None
                    if not isinstance(prod, dict):
                        continue
                    name = prod.get("name") or ""
                    offers = prod.get("offers") or {}
                    if isinstance(offers, list):
                        offers = offers[0] if offers else {}
                    if not isinstance(offers, dict):
                        continue
                    price = offers.get("price") or offers.get("lowPrice")
                    prod_url = prod.get("url") or offers.get("url") or ""
                    if not prod_url or prod_url in seen:
                        continue
                    image = prod.get("image") or ""
                    if isinstance(image, list):
                        image = image[0] if image else ""
                    if isinstance(image, dict):
                        image = image.get("url") or ""
                    avail = str(offers.get("availability") or "")
                    in_stock = "OutOfStock" not in avail
                    brand = prod.get("brand")
                    if isinstance(brand, dict):
                        brand = brand.get("name")
                    ean = prod.get("gtin13") or prod.get("gtin") or prod.get("gtin14") or prod.get("sku")
                    seller = offers.get("seller")
                    seller_name = seller.get("name") if isinstance(seller, dict) else None
                    item_dict = self.make_product(
                        title=name,
                        price=price,
                        url=prod_url,
                        image=str(image),
                        seller_name=seller_name,
                        in_stock=in_stock,
                        ean=str(ean) if ean else None,
                        brand=str(brand) if brand else None,
                    )
                    if item_dict:
                        seen.add(prod_url)
                        results.append(item_dict)
                if results:
                    return results
        return results

    @staticmethod
    def extract_next_data(html: str) -> dict[str, Any] | None:
        if not html or "__NEXT_DATA__" not in html:
            return None
        m = re.search(
            r'<script[^>]+id=["\']__NEXT_DATA__["\'][^>]*>(.*?)</script>',
            html,
            re.DOTALL | re.IGNORECASE,
        )
        if not m:
            return None
        try:
            data = json.loads(m.group(1))
            return data if isinstance(data, dict) else None
        except Exception:
            return None
