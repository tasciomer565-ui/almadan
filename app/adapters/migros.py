"""Migros Sanal Market (migros.com.tr) mağaza adaptörü.

Güncel doğrudan JSON API:
  https://www.migros.com.tr/rest/search/screens/products?q={query}
Not: `shownPrice` ve `regularPrice` kuruş cinsindendir (örn. 49995 → 499.95 TL).
"""
from __future__ import annotations

import urllib.parse
from typing import Any

from app.adapters.base import BaseStoreAdapter


class MigrosAdapter(BaseStoreAdapter):
    store_slug = "migros"
    display_name = "Migros"
    base_url = "https://www.migros.com.tr"
    timeout_seconds = 4.5

    def search(self, query: str, limit: int = 12) -> list[dict[str, Any]]:
        q_enc = urllib.parse.quote_plus(query.strip())
        api_url = f"https://www.migros.com.tr/rest/search/screens/products?q={q_enc}"
        res = self.engine.fetch(
            api_url,
            store=self.store_slug,
            accept_json=True,
            referer="https://www.migros.com.tr/",
            timeout=self.timeout_seconds,
            retries=0,
            use_proxy_on_block=True,
        )
        if not res.ok or not isinstance(res.json_data, dict):
            return []
        return self.parse_screens_json(res.json_data, limit=limit)

    def parse_screens_json(self, data: dict[str, Any], limit: int = 12) -> list[dict[str, Any]]:
        search_info = (data.get("data") or {}).get("searchInfo") or {}
        items = search_info.get("storeProductInfos") or (data.get("data") or {}).get("products") or []
        results: list[dict[str, Any]] = []
        for item in items[:limit]:
            if not isinstance(item, dict):
                continue
            name = item.get("name") or item.get("title") or ""
            if not name:
                continue

            # Migros screens API fiyatları kuruş cinsinden (tamsayı) döner
            shown_raw = item.get("shownPrice") or item.get("salePrice") or item.get("regularPrice") or 0
            regular_raw = item.get("regularPrice") or item.get("listPrice") or 0
            price = self._migros_price_to_tl(shown_raw)
            original = self._migros_price_to_tl(regular_raw)
            if not price:
                continue

            pretty = item.get("prettyName") or item.get("url") or item.get("slug") or ""
            prod_url = (
                f"https://www.migros.com.tr/{pretty.lstrip('/')}"
                if pretty and not pretty.startswith("http")
                else (pretty or self.base_url)
            )
            img = ""
            images = item.get("images") or []
            if isinstance(images, list) and images:
                first = images[0]
                if isinstance(first, dict):
                    urls = first.get("urls") or {}
                    img = urls.get("PRODUCT_DETAIL") or urls.get("PRODUCT_LIST") or urls.get("PRODUCT_HD") or first.get("url") or ""
                elif isinstance(first, str):
                    img = first
            elif item.get("imageUrl"):
                img = str(item.get("imageUrl"))

            brand_obj = item.get("brand")
            brand_name = brand_obj.get("name") if isinstance(brand_obj, dict) else None
            in_stock = str(item.get("status", "IN_SALE")).upper() in ("IN_SALE", "ACTIVE", "IN_STOCK")
            labels = ["Kampanyalı"] if (item.get("discountRate") or 0) > 0 else ["Online Sipariş"]

            prod = self.make_product(
                title=name,
                price=price,
                original_price=original,
                url=prod_url,
                image=img,
                seller_name="Migros",
                in_stock=in_stock,
                brand=brand_name,
                labels=labels,
                extra_info={"sku": str(item.get("sku") or "")},
            )
            if prod:
                results.append(prod)
        return results

    @staticmethod
    def _migros_price_to_tl(raw: Any) -> float | None:
        if raw is None or isinstance(raw, bool):
            return None
        try:
            if isinstance(raw, int):
                return round(raw / 100.0, 2) if raw > 0 else None
            val = float(str(raw).replace(",", ".").replace("TL", "").strip())
            # Kuruş tam sayı olarak string/float gelmişse (örn. 49995.0)
            if val >= 1000 and val.is_integer() and isinstance(raw, (int, float)):
                return round(val / 100.0, 2)
            return round(val, 2) if val > 0 else None
        except (ValueError, TypeError):
            return None


migros_adapter = MigrosAdapter()
