"""dolk.jp（DOLK，ドール 店，自己的系统）的商品页和商品卡片。

商品页：品名里本来就有「｜」（「…Blind Box Single｜ブラインドドール」），不是店名，所以直接读 h1。
スキンカラー、メイク 这类选项和加价在 styles.py 里读。
没有的商品编号也返回 200，标题是「ページが見つかりませんでした」。

商品卡片：链接上的品名截短成「Vael Fullset + Gift (Foot...」，完整的在鼠标移上去才显示的提示里，厂商名另外写在上面。
首页「おすすめ」那一栏写的是宣传语（「…キャストドールが登場！」），没写品名，不读。
"""

from __future__ import annotations

from typing import Any, Optional
from urllib.parse import urljoin

from bs4 import BeautifulSoup

from app.scrapers.preview import _display_price, _product_dict, parse_product_html
from app.scrapers.product_links import clean_product_url, product_id_in_link, shop_host
from app.scrapers.styles import _text

BASE = "https://dolk.jp/"


def is_dolk_product_url(url: str) -> bool:
    return shop_host(url) == "dolk.jp" and bool(product_id_in_link(url))


def parse_dolk_product_html(html: str, page_url: str = "") -> Optional[dict[str, Any]]:
    heading = BeautifulSoup(html or "", "html.parser").select_one("#IDRight h1")
    product = parse_product_html(html, page_url)
    if not heading or not product:
        return None
    return {**product, "name": _text(heading)}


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
