"""team-ec.jp（ティームストア，SKIYAKI 的系统）的商品页。

选角色、选「パッケージ版 / ボックス版」时网址不变，每款各有一个加入购物车的表单，写着款式名和税込价。
JAN 逐款写在商品说明里，按那一行的款式名对上；对不上的留空。

    ビジュアルタオル【桜 遥】【すたんどるちぇ】：4573691028272
    【ボックス版】
    JAN：4573691049031

每款的图片只按顺序排着，没写是哪一款的，所以都用主图。
"""

from __future__ import annotations

import re
import unicodedata
from typing import Any

from bs4 import BeautifulSoup, Tag

from app.scrapers.jan import jan_from_code
from app.scrapers.preview import _meta, _to_price, parse_product_html
from app.scrapers.product_links import product_id_in_link, shop_host
from app.scrapers.styles import _text, with_style

# 「ボックス版　4,000円+税」：款式名后面多写的税抜价
_PRICE_TAIL_RE = re.compile(r"\s*[\d,]+円\s*[+＋]\s*税$")
_JAN_LINE_RE = re.compile(r"^(.*?)(?:JAN(?:コード)?)?:?(\d{13})$")


def is_skiyaki_product_url(url: str) -> bool:
    return shop_host(url) == "team-ec.jp" and bool(product_id_in_link(url))


def _hidden(stock: Tag, name: str) -> str:
    field = stock.select_one(f"input[name='{name}'][value]")
    return " ".join(str(field["value"]).split()) if field else ""


def _style(stock: Tag) -> str:
    """「カラー」栏写角色名，「サイズ」栏写尺码或「ボックス版」。"""
    options = [_PRICE_TAIL_RE.sub("", _hidden(stock, key)) for key in ("color_name", "size_name")]
    return " / ".join(filter(None, options))


def _plain(text: str) -> str:
    return re.sub(r"\s", "", unicodedata.normalize("NFKC", text))


def _labelled_jans(soup: BeautifulSoup) -> list[tuple[str, str]]:
    """说明里的每个 JAN → (前面写的文字, JAN)。同一行没写是哪一款时，看上一行。"""
    text = soup.select_one(".product-description")
    found, previous = [], ""
    for line in map(_plain, text.get_text("\n", strip=True).splitlines() if text else []):
        match = _JAN_LINE_RE.match(line)
        if match and jan_from_code(match[2]):
            found.append((match[1] or previous, match[2]))
        previous = line
    return found


def _jans_by_style(styles: list[str], labelled: list[tuple[str, str]]) -> dict[str, str]:
    jans: dict[str, set[str]] = {}
    for label, jan in labelled:
        # 字母要单独成词：「S」在「T-SHIRT」里也找得到。「桜」和「桜 遥」都找得到时是长的那个
        written = [
            style
            for style in filter(None, styles)
            if re.search(rf"(?<![A-Za-z0-9]){re.escape(_plain(style))}(?![A-Za-z0-9])", label)
        ]
        if written:
            jans.setdefault(max(written, key=len), set()).add(jan)
    return {style: found.pop() for style, found in jans.items() if len(found) == 1}


def parse_skiyaki_product_html(html: str, page_url: str = "") -> list[dict[str, Any]]:
    soup = BeautifulSoup(html or "", "html.parser")
    heading = soup.select_one("#js-product-text .product-name")
    product = parse_product_html(html, page_url)
    if not heading or not product:
        return []
    product["name"] = _text(heading)
    # 只写编号的链接也能打开。统一成网页自己写的、带品名的那种，列表页上也是那种
    own_url = _meta(soup, "og:url")
    if product_id_in_link(own_url) == product_id_in_link(page_url):
        product["source_url"] = own_url
    labelled = _labelled_jans(soup)
    stocks = soup.select(".stock-container .stock")
    if len(stocks) < 2:
        product["barcode"] = labelled[0][1] if len(labelled) == 1 else ""
        return [product]
    jans = _jans_by_style([_style(stock) for stock in stocks], labelled)
    return [
        {
            **product,
            "name": with_style(product["name"], _style(stock)),
            "unit_cost": _to_price(_hidden(stock, "stock_price")) or product["unit_cost"],
            "barcode": jans.get(_style(stock), ""),
            "needs_choice": True,
        }
        for stock in stocks
    ]
