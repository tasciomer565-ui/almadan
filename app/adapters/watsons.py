"""Watsons Türkiye (watsons.com.tr) mağaza adaptörü.

Strateji sırası:
  1. OCC JSON arama API'si (api.watsons.com.tr)
  2. HTML arama sayfası JSON-LD / proxy fallback (Akamai 403 engeli aşımı)
"""
from __future__ import annotations

import urllib.parse
from typing import Any

from app.adapters.base import BaseStoreAdapter


class WatsonsAdapter(BaseStoreAdapter):
    store_slug = "watsons"
    display_name = "Watsons"
    base_url = "https://www.watsons.com.tr"
    timeout_seconds = 4.8

    def search(self, query: str, limit: int = 12) -> list[dict[str, Any]]:
        q_enc = urllib.parse.quote_plus(query.strip())

        # 1. OCC JSON API
        api_url = (
            "https://api.watsons.com.tr/api/v2/wtctr/products/search"
            f"?query={q_enc}&pageSize={limit}&lang=tr_TR&curr=TRY"
        )
        res_api = self.engine.fetch(
            api_url,
            store=self.store_slug,
            accept_json=True,
            referer="https://www.watsons.com.tr/",
            timeout=3.5,
            retries=0,
            use_proxy_on_block=False,
        )
        if res_api.ok and isinstance(res_api.json_data, dict):
            parsed = self._parse_occ(res_api.json_data, limit=limit)
            if parsed:
                return parsed

        # 2. HTML + Proxy fallback
        url = f"https://www.watsons.com.tr/search?text={q_enc}"
        res = self.engine.fetch(
            url,
            store=self.store_slug,
            referer="https://www.watsons.com.tr/",
            timeout=self.timeout_seconds,
            retries=0,
            use_proxy_on_block=True,
            allow_js_render=True,
        )
        if not res.ok or not res.text:
            return []
        return self.parse_jsonld_itemlist(res.text, limit=limit)

    def _parse_occ(self, data: dict[str, Any], limit: int = 12) -> list[dict[str, Any]]:
        results: list[dict[str, Any]] = []
        for p in (data.get("products") or [])[:limit]:
            if not isinstance(p, dict):
                continue
            name = p.get("name") or ""
            price_obj = p.get("price") or {}
            price = price_obj.get("value") or price_obj.get("formattedValue")
            old_obj = p.get("oldPrice") or {}
            orig = old_obj.get("value") if isinstance(old_obj, dict) else None
            url = p.get("url") or ""
            imgs = p.get("images") or []
            img = imgs[0].get("url", "") if imgs and isinstance(imgs[0], dict) else ""
            if img.startswith("/"):
                img = f"https://www.watsons.com.tr{img}"
            prod = self.make_product(
                title=name,
                price=price,
                original_price=orig,
                url=url,
                image=img,
                seller_name="Watsons",
                ean=p.get("ean") or p.get("code"),
                brand=(p.get("masterBrand") or {}).get("name") if isinstance(p.get("masterBrand"), dict) else None,
            )
            if prod:
                results.append(prod)
        return results


watsons_adapter = WatsonsAdapter()
