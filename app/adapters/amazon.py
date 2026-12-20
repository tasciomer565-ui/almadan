"""Amazon Türkiye (amazon.com.tr) mağaza adaptörü."""
from __future__ import annotations

import re
import urllib.parse
from typing import Any

from bs4 import BeautifulSoup

from app.adapters.base import BaseStoreAdapter


class AmazonAdapter(BaseStoreAdapter):
    store_slug = "amazon"
    display_name = "Amazon"
    base_url = "https://www.amazon.com.tr"
    timeout_seconds = 4.8

    def search(self, query: str, limit: int = 12) -> list[dict[str, Any]]:
        url = f"https://www.amazon.com.tr/s?k={urllib.parse.quote_plus(query.strip())}&language=tr_TR"
        res = self.engine.fetch(
            url,
            store=self.store_slug,
            referer="https://www.google.com/",
            timeout=self.timeout_seconds,
            retries=1,
            use_proxy_on_block=True,
            allow_js_render=False,
        )
        if not res.ok or not res.text:
            return []

        html = res.text
        # Meta-refresh yönlendirmesini takip et
        if 'meta http-equiv="refresh"' in html or "meta http-equiv='refresh'" in html:
            m_url = re.search(r'content=["\'][^"\']*URL=["\']?([^"\'>\s]+)', html, re.IGNORECASE)
            if m_url:
                redir = m_url.group(1)
                if redir.startswith("/"):
                    redir = self.base_url + redir
                res2 = self.engine.fetch(
                    redir,
                    store=self.store_slug,
                    referer=url,
                    timeout=self.timeout_seconds,
                    retries=0,
                    use_proxy_on_block=True,
                )
                if res2.ok and res2.text:
                    html = res2.text

        return self.parse_html(html, limit=limit)

    def parse_html(self, html: str, limit: int = 12) -> list[dict[str, Any]]:
        soup = BeautifulSoup(html, "html.parser")
        items = soup.select("div[data-component-type='s-search-result']")
        results: list[dict[str, Any]] = []
        for item in items[:limit]:
            # Moda kartlarında iki h2 (marka + ad) bulunur -> birleştir
            h2_parts: list[str] = []
            for h2 in item.select("h2"):
                part = h2.get_text(" ", strip=True)
                if part and part not in h2_parts:
                    h2_parts.append(part)
            name = " ".join(h2_parts)
            if not name:
                name_el = item.select_one("h2 span")
                name = name_el.get_text(strip=True) if name_el else ""
            if not name:
                continue

            price = None
            offscreen = item.select_one(".a-price:not(.a-text-price) .a-offscreen") or item.select_one(".a-price .a-offscreen")
            if offscreen:
                price = self._coerce_price(offscreen.get_text(strip=True))
            if not price:
                pw = item.select_one(".a-price-whole")
                pf = item.select_one(".a-price-fraction")
                if pw:
                    w = pw.get_text(strip=True).replace(".", "").replace(",", "")
                    f = pf.get_text(strip=True).replace(",", "") if pf else "0"
                    try:
                        price = float(f"{w}.{f}")
                    except ValueError:
                        price = None

            orig_el = item.select_one(".a-text-price .a-offscreen")
            orig_price = self._coerce_price(orig_el.get_text(strip=True)) if orig_el else None

            asin = item.get("data-asin", "")
            prod_url = f"https://www.amazon.com.tr/dp/{asin}" if asin else ""
            if not prod_url:
                link_el = item.select_one("h2 a")
                href = link_el.get("href", "") if link_el else ""
                prod_url = f"https://www.amazon.com.tr{href}" if href.startswith("/") else href

            img_el = item.select_one("img.s-image")
            img = img_el.get("src", "") if img_el else ""

            rating = None
            rating_el = item.select_one(".a-icon-alt")
            if rating_el:
                mr = re.search(r"([\d,.]+)", rating_el.get_text(strip=True))
                if mr:
                    try:
                        rating = float(mr.group(1).replace(",", "."))
                    except ValueError:
                        pass

            prod = self.make_product(
                title=name,
                price=price,
                original_price=orig_price,
                url=prod_url,
                image=img,
                seller_name="Amazon.com.tr",
                rating=rating,
                allow_zero_price_oos=False,
            )
            if prod:
                results.append(prod)
        return results


amazon_adapter = AmazonAdapter()
