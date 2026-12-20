"""N11 (n11.com) mağaza adaptörü."""
from __future__ import annotations

import re
import urllib.parse
from typing import Any

from bs4 import BeautifulSoup

from app.adapters.base import BaseStoreAdapter


def _extract_corrected_query(html_content: str, default_query: str) -> str:
    spelled_match = re.search(r'"spelledQuery"\s*:\s*"([^"]*)"', html_content)
    if spelled_match and spelled_match.group(1).strip():
        return spelled_match.group(1).strip()
    search_text_match = re.search(r'"searchTextInfo"\s*:\s*"([^"]+)"', html_content)
    if search_text_match and search_text_match.group(1).strip():
        return search_text_match.group(1).strip()
    return default_query


class N11Adapter(BaseStoreAdapter):
    store_slug = "n11"
    display_name = "n11"
    base_url = "https://www.n11.com"
    timeout_seconds = 4.8

    def search_with_correction(self, query: str, limit: int = 16) -> tuple[list[dict[str, Any]], str]:
        url = f"https://www.n11.com/arama?q={urllib.parse.quote_plus(query.strip())}"
        res = self.engine.fetch(
            url,
            store=self.store_slug,
            referer="https://www.n11.com/",
            timeout=self.timeout_seconds,
            retries=0,
            use_proxy_on_block=True,
            allow_js_render=False,
        )
        if not res.ok or not res.text:
            return [], query
        return self.parse_html(res.text, query, limit=limit)

    def search(self, query: str, limit: int = 16) -> list[dict[str, Any]]:
        items, _ = self.search_with_correction(query, limit=limit)
        return items

    def parse_html(self, html: str, query: str, limit: int = 16) -> tuple[list[dict[str, Any]], str]:
        corrected = _extract_corrected_query(html, query)
        soup = BeautifulSoup(html, "html.parser")
        results: list[dict[str, Any]] = []

        # Güncel N11 kartları: a.product-item
        items = soup.select("a.product-item")
        for item in items[:limit]:
            href = item.get("href") or ""
            if not href:
                continue
            product_url = urllib.parse.urljoin(self.base_url, href)
            title_el = item.select_one(".product-item-title")
            title = title_el.get_text(" ", strip=True) if title_el else ""
            if not title:
                img_el = item.select_one("img.listing-items-image")
                title = img_el.get("alt", "") if img_el else ""
            img_el = item.select_one("img.listing-items-image") or item.select_one("img")
            image_url = ""
            if img_el:
                image_url = img_el.get("data-src") or img_el.get("src") or img_el.get("data-original") or ""
            price_el = item.select_one(".price-currency") or item.select_one("h3.price-currency")
            price = self._coerce_price(price_el.get_text(" ", strip=True)) if price_el else None
            old_price_el = item.select_one(".old-price")
            orig = self._coerce_price(old_price_el.get_text(" ", strip=True)) if old_price_el else None
            seller_el = item.select_one(".sallerName, .seller-name, .store-name")
            seller = seller_el.get_text(" ", strip=True) if seller_el else "n11"
            prod = self.make_product(
                title=title,
                price=price,
                original_price=orig,
                url=product_url,
                image=image_url,
                seller_name=seller,
                allow_zero_price_oos=True,
            )
            if prod:
                results.append(prod)

        if results:
            return results, corrected

        # Alternatif eski / masaüstü şablon: .columnContent .pro
        for item in soup.select(".columnContent .pro, .listView .pro")[:limit]:
            title_el = item.select_one(".productName")
            price_el = item.select_one(".newPrice ins, .newPrice")
            link_el = item.select_one("a.plink[href], a[href]")
            if not title_el or not price_el or not link_el:
                continue
            orig_el = item.select_one(".oldPrice del")
            img_el = item.select_one("img")
            seller_el = item.select_one(".sallerName")
            prod = self.make_product(
                title=title_el.get_text(" ", strip=True),
                price=price_el.get_text(" ", strip=True),
                original_price=orig_el.get_text(" ", strip=True) if orig_el else None,
                url=link_el.get("href", ""),
                image=(img_el.get("data-original") or img_el.get("src") or "") if img_el else "",
                seller_name=seller_el.get_text(" ", strip=True) if seller_el else "n11",
            )
            if prod:
                results.append(prod)

        if not results:
            results = self.parse_jsonld_itemlist(html, limit=limit)
        return results, corrected


n11_adapter = N11Adapter()
