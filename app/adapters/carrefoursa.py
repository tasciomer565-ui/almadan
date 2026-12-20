"""CarrefourSA (carrefoursa.com) mağaza adaptörü."""
from __future__ import annotations

import urllib.parse
from typing import Any

from bs4 import BeautifulSoup

from app.adapters.base import BaseStoreAdapter


class CarrefourSAAdapter(BaseStoreAdapter):
    store_slug = "carrefoursa"
    display_name = "CarrefourSA"
    base_url = "https://www.carrefoursa.com"
    timeout_seconds = 4.8

    def search(self, query: str, limit: int = 12) -> list[dict[str, Any]]:
        url = f"https://www.carrefoursa.com/search/?text={urllib.parse.quote_plus(query.strip())}"
        res = self.engine.fetch(
            url,
            store=self.store_slug,
            referer="https://www.carrefoursa.com/",
            timeout=self.timeout_seconds,
            retries=0,
            use_proxy_on_block=True,
        )
        if not res.ok or not res.text:
            return []
        return self.parse_html(res.text, fallback_url=url, limit=limit)

    def parse_html(self, html: str, fallback_url: str = "", limit: int = 12) -> list[dict[str, Any]]:
        soup = BeautifulSoup(html, "html.parser")
        results: list[dict[str, Any]] = []
        seen: set[str] = set()

        names = soup.select(".item-name")
        prices = soup.select(".item-price")
        links = soup.select("a.product-url")
        imgs = soup.select(".product-img img")

        for i, name_el in enumerate(names[:limit]):
            name = name_el.get_text(" ", strip=True)
            if not name:
                continue
            parent = name_el.find_parent("li") or name_el.find_parent("div", class_=lambda c: c and "product" in c)
            price_el = (parent.select_one(".item-price") if parent else None) or (prices[i] if i < len(prices) else None)
            if not price_el:
                continue
            orig_el = parent.select_one(".priceLineThrough") if parent else None
            link_el = (parent.select_one("a[href]") if parent else None) or (links[i] if i < len(links) else None)
            href = (link_el.get("href") or "") if link_el else ""
            prod_url = f"https://www.carrefoursa.com{href}" if href.startswith("/") else (href or fallback_url)
            if prod_url in seen:
                continue
            img_el = (parent.select_one("img") if parent else None) or (imgs[i] if i < len(imgs) else None)
            img = (img_el.get("data-src") or img_el.get("src") or "") if img_el else ""
            prod = self.make_product(
                title=name,
                price=price_el.get_text("", strip=True),
                original_price=orig_el.get_text("", strip=True) if orig_el else None,
                url=prod_url,
                image=img,
                seller_name="CarrefourSA",
            )
            if prod:
                seen.add(prod_url)
                results.append(prod)

        if results:
            return results
        return self.parse_jsonld_itemlist(html, limit=limit)


carrefoursa_adapter = CarrefourSAAdapter()
