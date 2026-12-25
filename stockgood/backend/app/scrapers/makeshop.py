"""MakeShop 商品页：GK Store、THEキャラ、ツインクル、プリンセスカフェ、一迅社、京アニショップ，以及同系统的其他店。

各店版面不同，但价格和主图的标记是 MakeShop 自带的，所以按标记读，不按店写规则。
GK Store 是旧版模板：h1 是店名，全页第一个金额是推荐商品的，只能读「価格」那一格。
miraithings.com 有自己的解析（miraithings.py）。
"""

from __future__ import annotations

import re
from copy import copy
from typing import Any, Optional
from urllib.parse import urlparse

from bs4 import BeautifulSoup

from app.scrapers.jan import canonicalize_jan, extract_jan_from_html
from app.scrapers.preview import (
    _clean_product_name,
    _display_price,
    _extract_release_from_text,
    _json_ld_products,
    _ld_price,
    _meta,
    _normalize_image_url,
    _page_context,
    _page_url_from_html,
    _product_dict,
    _to_price,
)
from app.scrapers.product_links import clean_product_url

_ITEM_RE = re.compile(r"/(?:view/item|shopdetail)/(\d{6,})", re.I)

_NAME_SELECTORS = (
    "#itemInfo h2",
    ".p-detail__title",
    ".item-detail-title",
    "h2.item-name",
    "h1.item-name",
    ".item-name",
)
_PRICE_SELECTORS = ("#M_usualValue", ".p-detail__price", ".item-price", "p.price")
# 几本书合成一套时写着每一本的条码（0_9784825103481_9784825103221），哪个都不是这一套的，不取
_CODE_RE = re.compile(r"商品コード\s*[:：]\s*(?:\d+_)?(\d{13})(?!\d|_\d{13})")


def is_makeshop_product_url(url: str) -> bool:
    return bool(_ITEM_RE.search(urlparse(url or "").path))


def _price(soup: BeautifulSoup) -> Optional[float]:
    tag = soup.select_one("[data-id^='makeshop-item-price']")
    if tag:
        value = _to_price(re.sub(r"[^\d.]", "", tag.get_text()))
        if value is not None:
            return value
    for selector in _PRICE_SELECTORS:
        tag = soup.select_one(selector)
        value = _display_price(tag.get_text(" ", strip=True)) if tag else None
        if value is not None:
            return value
    return None


def _image(soup: BeautifulSoup, page_url: str) -> str:
    """图片文件名以商品编号开头。页面里先出现的常常是别的商品，所以按编号认。"""
    match = _ITEM_RE.search(urlparse(page_url).path)
    candidates = [_meta(soup, "og:image"), _meta(soup, "twitter:image")]
    candidates += [str(tag.get("src") or "") for tag in soup.find_all("img")]
    if match:
        item_id = match.group(1)
        for pattern in (rf"/itemimages/{item_id}_", rf"/\w+images/.*{item_id}"):
            for image in candidates:
                if re.search(pattern, image):
                    return _normalize_image_url(image, page_url)
    return _normalize_image_url(
        next((image for image in candidates if "/itemimages/" in image), ""), page_url
    )


def _release_on_page(soup: BeautifulSoup) -> Optional[str]:
    """「最近チェックした商品」「おすすめ」里别的商品，品名也写着发货时间，去掉它们再找。"""
    own = copy(soup)
    for link in own.find_all("a", href=_ITEM_RE):
        link.decompose()
    return _extract_release_from_text(str(own))


def parse_makeshop_product_html(html: str, page_url: str = "") -> Optional[dict[str, Any]]:
    soup = BeautifulSoup(html or "", "html.parser")
    page_url = page_url or _page_url_from_html(html, soup)
    ld_products = _json_ld_products(soup)
    ld = ld_products[0] if ld_products else {}

    name = _clean_product_name(str(ld.get("name") or ""))
    for selector in _NAME_SELECTORS:
        if name:
            break
        tag = soup.select_one(selector)
        name = _clean_product_name(tag.get_text(" ", strip=True)) if tag else ""
    if not name:
        return None

    unit_cost = _price(soup)
    if unit_cost is None:
        unit_cost = _ld_price(ld)
    barcode = extract_jan_from_html(html, soup) or ""
    if not barcode:
        code = _CODE_RE.search(soup.get_text(" ", strip=True))
        barcode = canonicalize_jan(code.group(1)) or "" if code else ""
    return _product_dict(
        name=name,
        source_url=clean_product_url(page_url),
        unit_cost=unit_cost,
        image_url=_image(soup, page_url),
        barcode=barcode,
        search_text=_page_context(soup, ld),
        release_date=_extract_release_from_text(name) or _release_on_page(soup),
    )
