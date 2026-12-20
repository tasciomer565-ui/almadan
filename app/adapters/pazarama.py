"""Pazarama (pazarama.com) mağaza adaptörü."""
from __future__ import annotations

import re
import urllib.parse
from typing import Any

from bs4 import BeautifulSoup

from app.adapters.base import BaseStoreAdapter


class PazaramaAdapter(BaseStoreAdapter):
    store_slug = "pazarama"
    display_name = "Pazarama"
    base_url = "https://www.pazarama.com"
    timeout_seconds = 4.5

    def search(self, query: str, limit: int = 12) -> list[dict[str, Any]]:
        url = f"https://www.pazarama.com/arama?q={urllib.parse.quote_plus(query.strip())}"
        res = self.engine.fetch(
            url,
            store=self.store_slug,
            referer="https://www.pazarama.com/",
            timeout=self.timeout_seconds,
            retries=0,
            use_proxy_on_block=True,
        )
        if not res.ok or not res.text:
            return []
        return self.parse_html(res.text, limit=limit)

    def parse_html(self, html: str, limit: int = 12) -> list[dict[str, Any]]:
        soup = BeautifulSoup(html, "html.parser")
        results: list[dict[str, Any]] = []
        seen: set[str] = set()

        for card in soup.select(".product-card, [class*='product-card']")[:limit * 2]:
            link_el = card.select_one("a[href]") or (card if card.name == "a" else None)
            href = (link_el.get("href") or "") if link_el else ""
            if not href or href in seen:
                continue
            title_el = card.select_one(
                "[data-testid='product-card-title'], .line-clamp-2, [class*='product-name'], h2, h3"
            )
            title = title_el.get_text(" ", strip=True) if title_el else (link_el.get("title", "") if link_el else "")
            price_el = card.select_one(
                "[data-testid='base-product-card-price-container'], [class*='leading-tight'], .text-huge, [class*='price']"
            )
            if not title or not price_el:
                continue
            price_txt = price_el.get_text(" ", strip=True)
            matches = re.findall(r"\d{1,3}(?:\.\d{3})*(?:,\d{1,2})?|\d+(?:,\d{1,2})?", price_txt)
            parsed_prices = [p for p in (self._coerce_price(m + " TL") for m in matches) if p and p > 0]
            if not parsed_prices:
                continue
            price = min(parsed_prices)
            orig = max(parsed_prices) if len(parsed_prices) > 1 and max(parsed_prices) > price else None

            img_el = card.select_one("img")
            img = ""
            if img_el:
                ds = img_el.get("data-src") or ""
                src = img_el.get("src") or ""
                img = ds if ds.startswith("http") else (src if src.startswith("http") else ds or src)
            prod = self.make_product(
                title=title,
                price=price,
                original_price=orig,
                url=href,
                image=img,
                seller_name="Pazarama",
            )
            if prod:
                seen.add(href)
                results.append(prod)
                if len(results) >= limit:
                    break

        if not results:
            results = self.parse_jsonld_itemlist(html, limit=limit)
        return results


pazarama_adapter = PazaramaAdapter()
