"""dolk.jp（DOLK，ドール 店，自己的系统）的商品卡片。

链接上的品名截短成「Vael Fullset + Gift (Foot...」，完整的在鼠标移上去才显示的提示里，厂商名另外写在上面。
首页「おすすめ」那一栏写的是宣传语（「…キャストドールが登場！」），没写品名，不读。
"""

from __future__ import annotations

from typing import Any
from urllib.parse import urljoin

from bs4 import BeautifulSoup

from app.scrapers.preview import _display_price, _product_dict
from app.scrapers.product_links import clean_product_url, product_id_in_link
from app.scrapers.styles import _text

BASE = "https://dolk.jp/"


def parse_dolk_list(soup: BeautifulSoup) -> list[dict[str, Any]]:
    rows: dict[str, dict[str, Any]] = {}
    for card in soup.select("li.ItemList"):
        link = card.select_one(".ILName a[href*='ItmID=']")
        name = card.select_one(".ILName .tooltip-text")
        if not link or not name:
            continue
        url = clean_product_url(urljoin(BASE, str(link["href"])))
        price, image = card.select_one(".ILPrice"), card.select_one(".ILImg a img[src]")
        row = _product_dict(
            name=_text(name),
            source_url=url,
            unit_cost=_display_price(_text(price)) if price else None,
            image_url=urljoin(BASE, str(image["src"]).strip()) if image else "",
        )
        rows.setdefault(product_id_in_link(url), row)
    return list(rows.values())
