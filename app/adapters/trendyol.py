"""Trendyol mağaza adaptörü.

Strateji sırası:
  1. Dahili arama API endpoint'i (apigw.trendyol.com)
  2. SSR HTML içi `window["__single-search-result__PROPS"]` / `window.__SEARCH_APP_INITIAL_STATE__` / JSON-LD
  3. Proxy üzerinden SSR HTML (PROXY_URL / ScraperAPI / ZenRows / ScrapingDog / ScrapingBee)
  4. Son çare: JS render proxy fallback
"""
from __future__ import annotations

import json
import re
import urllib.parse
from typing import Any

from app.adapters.base import BaseStoreAdapter


class TrendyolAdapter(BaseStoreAdapter):
    store_slug = "trendyol"
    display_name = "Trendyol"
    base_url = "https://www.trendyol.com"
    timeout_seconds = 4.8

    def search(self, query: str, limit: int = 12) -> list[dict[str, Any]]:
        q_enc = urllib.parse.quote_plus(query.strip())

        # 1. Dahili JSON arama API'si (hızlı, doğrudan veya proxy üzerinden)
        api_url = (
            "https://apigw.trendyol.com/discovery-web-searchgw-service/v2/api/infinite-scroll/sr"
            f"?q={q_enc}&pi=1&culture=tr-TR&userGenderId=1&pId=0&isLegalRequirementConfirmed=false"
            "&searchStrategyType=DEFAULT&productStampType=TypeA&scoringAlgorithmId=2"
        )
        res_api = self.engine.fetch(
            api_url,
            store=self.store_slug,
            accept_json=True,
            referer="https://www.trendyol.com/",
            timeout=3.5,
            retries=0,
            use_proxy_on_block=False,
        )
        if res_api.ok and isinstance(res_api.json_data, dict):
            prods = (res_api.json_data.get("result") or {}).get("products") or []
            parsed = self._parse_products(prods, limit=limit)
            if parsed:
                return parsed

        # 2 & 3 & 4. SSR HTML (doğrudan -> proxy -> JS render proxy)
        html_url = f"https://www.trendyol.com/sr?q={q_enc}"
        res = self.engine.fetch(
            html_url,
            store=self.store_slug,
            referer="https://www.trendyol.com/",
            timeout=self.timeout_seconds,
            retries=0,
            use_proxy_on_block=True,
            allow_js_render=True,
        )
        if not res.ok or not res.text:
            return []

        return self.parse_html(res.text, limit=limit)

    def parse_html(self, html: str, limit: int = 12) -> list[dict[str, Any]]:
        for pat in (
            r'window\["__single-search-result__PROPS"\]\s*=\s*(\{.+?\})\s*;?\s*</script>',
            r'window\.__SEARCH_APP_INITIAL_STATE__\s*=\s*(\{.+?\})\s*;?\s*</script>',
        ):
            m = re.search(pat, html, re.DOTALL)
            if not m:
                continue
            try:
                state = json.loads(m.group(1))
            except Exception:
                continue
            prods = (
                (state.get("data") or {}).get("products")
                or (state.get("result") or {}).get("products")
                or state.get("products")
                or []
            )
            parsed = self._parse_products(prods, limit=limit)
            if parsed:
                return parsed

        return self.parse_jsonld_itemlist(html, limit=limit)

    def _parse_products(self, prods: list[Any], limit: int = 12) -> list[dict[str, Any]]:
        results: list[dict[str, Any]] = []
        for p in (prods or [])[:limit]:
            if not isinstance(p, dict):
                continue
            name = p.get("name") or ""
            brand_obj = p.get("brand")
            brand_name = brand_obj.get("name") if isinstance(brand_obj, dict) else (str(brand_obj) if brand_obj else None)
            if brand_name and brand_name.lower() not in name.lower():
                name = f"{brand_name} {name}".strip()
            pi = p.get("price") or {}
            price = pi.get("discountedPrice") or pi.get("sellingPrice") or pi.get("current") or pi.get("originalPrice") or 0
            original = pi.get("original") or pi.get("originalPrice") or None
            slug = (p.get("url") or "").split("?")[0]
            prod_url = f"https://www.trendyol.com{slug}" if slug.startswith("/") else slug
            img = p.get("image") or ""
            if not img and isinstance(p.get("images"), list) and p["images"]:
                img = p["images"][0]
            if img and not str(img).startswith("http"):
                img = f"https://cdn.dsmcdn.com/{str(img).lstrip('/')}"
            merchant = p.get("merchant") or {}
            seller = merchant.get("name") if isinstance(merchant, dict) else None
            rs = p.get("ratingScore") or {}
            rating = rs.get("averageRating") if isinstance(rs, dict) else None
            reviews = rs.get("totalRatingCount") if isinstance(rs, dict) else None
            barcode = p.get("barcode") or p.get("gtin")
            item = self.make_product(
                title=name,
                price=price,
                original_price=original,
                url=prod_url,
                image=str(img),
                seller_name=seller or "Trendyol",
                in_stock=bool(price and float(price) > 0),
                ean=str(barcode) if barcode else None,
                brand=brand_name,
                rating=float(rating) if rating else None,
                review_count=int(reviews) if reviews else None,
            )
            if item:
                results.append(item)
        return results


trendyol_adapter = TrendyolAdapter()
