"""Hepsiburada mağaza adaptörü.

Strateji sırası:
  1. SSR HTML içi `window.MORIA.VERTICALFILTER` STATE JSON bloğu
  2. JSON-LD ItemList / DOM kart seçicileri fallback
  3. Proxy üzerinden SSR HTML -> JS render fallback
"""
from __future__ import annotations

import json
import re
import urllib.parse
from typing import Any

from bs4 import BeautifulSoup

from app.adapters.base import BaseStoreAdapter


def _extract_balanced_escaped_json(text: str, start_idx: int) -> str | None:
    if start_idx < 0 or start_idx >= len(text) or text[start_idx] != "{":
        return None
    depth = 0
    i = start_idx
    n = len(text)
    while i < n:
        ch = text[i]
        if ch == "\\" and i + 1 < n:
            i += 2
            continue
        if ch == "{":
            depth += 1
        elif ch == "}":
            depth -= 1
            if depth == 0:
                return text[start_idx: i + 1]
        i += 1
    return None


class HepsiburadaAdapter(BaseStoreAdapter):
    store_slug = "hepsiburada"
    display_name = "Hepsiburada"
    base_url = "https://www.hepsiburada.com"
    timeout_seconds = 4.8

    def search(self, query: str, limit: int = 12) -> list[dict[str, Any]]:
        url = f"https://www.hepsiburada.com/ara?q={urllib.parse.quote_plus(query.strip())}"
        res = self.engine.fetch(
            url,
            store=self.store_slug,
            referer="https://www.hepsiburada.com/",
            timeout=self.timeout_seconds,
            retries=0,
            use_proxy_on_block=True,
            allow_js_render=True,
        )
        if not res.ok or not res.text:
            return []
        return self.parse_html(res.text, limit=limit)

    def parse_html(self, html: str, limit: int = 12) -> list[dict[str, Any]]:
        # 1. MORIA.VERTICALFILTER STATE bloğu
        products = None
        search_pos = 0
        while True:
            idx = html.find("VERTICALFILTER", search_pos)
            if idx == -1:
                break
            search_pos = idx + 1
            state_idx = html.find("'STATE':", idx)
            if state_idx == -1 or state_idx - idx > 500:
                continue
            brace_idx = html.find("{", state_idx)
            if brace_idx == -1:
                continue
            json_str = _extract_balanced_escaped_json(html, brace_idx)
            if not json_str:
                continue
            cleaned = re.sub(
                r'\\\\|\\"',
                lambda m: "\\" if m.group(0) == "\\\\" else '"',
                json_str,
            )
            try:
                data = json.loads(cleaned)
            except Exception:
                continue
            prods = (data.get("data") or {}).get("products")
            if prods:
                products = prods
                break

        results: list[dict[str, Any]] = []
        if products:
            for p in products[:limit]:
                if not isinstance(p, dict):
                    continue
                variants = p.get("variantList") or [p]
                v = variants[0] if isinstance(variants[0], dict) else p
                name = v.get("name") or p.get("name") or ""
                listing = v.get("listing") or {}
                price_info = listing.get("priceInfo") or v.get("price") or {}
                price = price_info.get("price") or price_info.get("value") or v.get("rawPrice") or 0
                original = price_info.get("originalPrice") or price_info.get("oldValue")
                slug = (v.get("url") or p.get("url") or "").split("?")[0]
                prod_url = f"https://www.hepsiburada.com{slug}" if slug.startswith("/") else slug
                imgs = v.get("images") or v.get("image") or ""
                if isinstance(imgs, dict):
                    img = imgs.get("0") or (list(imgs.values())[0] if imgs else "")
                elif isinstance(imgs, list):
                    img = imgs[0] if imgs else ""
                else:
                    img = imgs
                if isinstance(img, dict):
                    img = img.get("link") or img.get("url") or ""
                if isinstance(img, str) and "{size}" in img:
                    img = img.replace("{size}", "216x216")
                merchant = listing.get("merchantName") or (v.get("merchant") or {}).get("name") or "Hepsiburada"
                item = self.make_product(
                    title=name,
                    price=price,
                    original_price=original,
                    url=prod_url,
                    image=str(img),
                    seller_name=str(merchant),
                    brand=v.get("brand") or p.get("brand"),
                    ean=v.get("gtin") or v.get("sku"),
                )
                if item:
                    results.append(item)
            if results:
                return results

        # 2. JSON-LD fallback
        ld_results = self.parse_jsonld_itemlist(html, limit=limit)
        if ld_results:
            return ld_results

        # 3. DOM kart fallback
        soup = BeautifulSoup(html, "html.parser")
        cards = soup.select("[data-test-id='product-card-item']") or soup.select("li[id^='i']")
        for card in cards[:limit]:
            title_el = card.select_one("h2, h3, [data-test-id='product-card-name']")
            price_el = card.select_one("[data-test-id='price-current-price']")
            if not title_el or not price_el:
                continue
            link_el = card.select_one("a[href]")
            href = link_el.get("href", "") if link_el else ""
            img_el = card.select_one("img[src]")
            item = self.make_product(
                title=title_el.get_text(" ", strip=True),
                price=price_el.get_text(" ", strip=True),
                url=href,
                image=img_el.get("src", "") if img_el else "",
                seller_name="Hepsiburada",
            )
            if item:
                results.append(item)
        return results


hepsiburada_adapter = HepsiburadaAdapter()
