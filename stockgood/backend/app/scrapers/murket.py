"""victor-store.jp（VICTOR ONLINE STORE，レコチョク 的 murket 系统）的商品页。

品名里本来就有「|」：「#7 | VICTOR ONLINE STORE限定セット | CD＋Tシャツ」，不能当成店名切掉，所以直接读 h1。
尺码、特典不同的各有自己的编号、链接和价格，列在同一页的选单里，每款一行。
选单上写着「商品を選択してください」时还没有选；写着某一款时，链接就是那一款的，只取那一款。
这时选单里有的列着全部，有的只列另外几款（112397 写着「Lサイズ」，选单里只有 M 和 XL）。
页面上没有 JAN，「商品番号」（VOSF-13877）是店里自己的。
"""

from __future__ import annotations

from typing import Any
from urllib.parse import urljoin

from bs4 import BeautifulSoup

from app.scrapers.preview import _display_price, parse_product_html
from app.scrapers.product_links import product_id_in_link, shop_host
from app.scrapers.styles import _text, is_written, with_style


def is_murket_product_url(url: str) -> bool:
    return shop_host(url) == "victor-store.jp" and bool(product_id_in_link(url))


def parse_murket_product_html(html: str, page_url: str = "") -> list[dict[str, Any]]:
    soup = BeautifulSoup(html or "", "html.parser")
    heading = soup.select_one("h1.item-detail-page-heading__text")
    product = parse_product_html(html, page_url)
    if not heading or not product:
        return []
    product["name"] = _text(heading)
    # 旧链接是 /item/100876/，现在是 /item/100876
    product["source_url"] = urljoin(page_url, f"/item/{product_id_in_link(page_url)}")

    shown = soup.select_one(".item-detail-variation-outer .item-detail-variation__text")
    chosen = _text(shown) if shown else ""
    rows = {}
    for link in soup.select(".item-detail-variation-items a[href]"):
        style = _text(link.select_one(".item-detail-variation__text"))
        rows[style] = {
            **product,
            "name": with_style(product["name"], style),
            "unit_cost": _display_price(_text(link)) or product["unit_cost"],
            "source_url": urljoin(page_url, str(link["href"])),
            "needs_choice": style != chosen,
        }
    if chosen in rows:
        return [rows[chosen]]
    if rows and chosen and not chosen.endswith("選択してください"):
        # 这时的品名本来就以尺码结尾：「…（GOATボディ）L」
        if not is_written(product["name"], chosen.removesuffix("サイズ")):
            product["name"] = with_style(product["name"], chosen)
        return [product]
    return list(rows.values()) or [product]
