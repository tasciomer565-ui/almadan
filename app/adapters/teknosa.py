"""Teknosa (teknosa.com) mağaza adaptörü.

Strateji sırası:
  1. Doğrudan JSON-LD ItemList / SSR kart parse
  2. Cloudflare 403 engeli durumunda yapılandırılmış proxy havuzu
"""
from __future__ import annotations

import urllib.parse
from typing import Any

from bs4 import BeautifulSoup

from app.adapters.base import BaseStoreAdapter


class TeknosaAdapter(BaseStoreAdapter):
    store_slug = "teknosa"
    display_name = "Teknosa"
    base_url = "https://www.teknosa.com"
    timeout_seconds = 4.8

    def search(self, query: str, limit: int = 12) -> list[dict[str, Any]]:
        url = f"https://www.teknosa.com/arama?s={urllib.parse.quote_plus(query.strip())}"
        res = self.engine.fetch(
            url,
            store=self.store_slug,
            referer="https://www.teknosa.com/",
            timeout=self.timeout_seconds,
            retries=0,
            use_proxy_on_block=True,
            allow_js_render=True,
        )
        if not res.ok or not res.text:
            return []
        return self.parse_html(res.text, limit=limit)

    def parse_html(self, html: str, limit: int = 12) -> list[dict[str, Any]]:
        ld = self.parse_jsonld_itemlist(html, limit=limit)
        if ld:
            return ld

        soup = BeautifulSoup(html, "html.parser")
        results: list[dict[str, Any]] = []
        for card in soup.select(".prd, [data-product-id]")[:limit]:
            name = card.get("data-product-name") or ""
            if not name:
                t_el = card.select_one(".prd-title, h3, h2")
                name = t_el.get_text(" ", strip=True) if t_el else ""
            price = card.get("data-product-price") or ""
            if not price:
                p_el = card.select_one(".prc-last, .prc, [class*='price']")
                price = p_el.get_text(" ", strip=True) if p_el else ""
            link_el = card.select_one("a.prd-link[href], a[href]")
            href = (link_el.get("href") or "") if link_el else (card.get("data-product-url") or "")
            img_el = card.select_one("img")
            img = (img_el.get("data-src") or img_el.get("src") or "") if img_el else ""
            prod = self.make_product(
                title=name,
                price=price,
                url=href,
                image=img,
                seller_name="Teknosa",
                ean=card.get("data-product-id"),
            )
            if prod:
                results.append(prod)
        return results


teknosa_adapter = TeknosaAdapter()
