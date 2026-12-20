"""Vatan Bilgisayar (vatanbilgisayar.com) mağaza adaptörü."""
from __future__ import annotations

import urllib.parse
from typing import Any

from bs4 import BeautifulSoup

from app.adapters.base import BaseStoreAdapter


class VatanAdapter(BaseStoreAdapter):
    store_slug = "vatanbilgisayar"
    display_name = "Vatan Bilgisayar"
    base_url = "https://www.vatanbilgisayar.com"
    timeout_seconds = 4.5

    def search(self, query: str, limit: int = 12) -> list[dict[str, Any]]:
        url = f"https://www.vatanbilgisayar.com/arama/{urllib.parse.quote(query.strip())}/"
        res = self.engine.fetch(
            url,
            store=self.store_slug,
            referer="https://www.vatanbilgisayar.com/",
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
        for card in soup.select("div.product-list.product-list--list-page")[:limit * 2]:
            name_el = card.select_one(".product-list__product-name h3, .product-list__product-name")
            name = name_el.get_text(" ", strip=True) if name_el else ""
            if not name:
                continue
            price_el = card.select_one(".product-list__price")
            if not price_el:
                continue
            price = self._coerce_price(price_el.get_text(strip=True) + " TL")
            if not price:
                continue
            link_el = card.select_one("a.product-list-link[href]") or card.select_one("a[href]")
            href = (link_el.get("href") or "") if link_el else ""
            img_el = card.select_one("img[data-src]") or card.select_one("img")
            img = (img_el.get("data-src") or img_el.get("src") or "") if img_el else ""
            if "placeHolder" in img:
                img = ""
            code_el = card.select_one(".product-list__product-code")
            sku = code_el.get_text(strip=True) if code_el else None
            prod = self.make_product(
                title=name,
                price=price,
                url=href,
                image=img,
                seller_name="Vatan Bilgisayar",
                extra_info={"model_code": sku} if sku else {},
            )
            if prod:
                results.append(prod)
                if len(results) >= limit:
                    break
        if not results:
            results = self.parse_jsonld_itemlist(html, limit=limit)
        return results


vatan_adapter = VatanAdapter()
