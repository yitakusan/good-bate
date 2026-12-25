"""ecbeing 的商品页（PARCO、LIFETUNES MALL 等）：按 ecbeing 自带的标记读，不按店名。

价格、主图、JAN 用通用规则就对，这里只管通用规则会读错的：

- 品名里有「｜」时（PARCO 的「攻殻機動隊展｜アクリルスタンド01」），后半截会被当成店名去掉，所以取 h1；
- JSON-LD 的 `releaseDate` 是开始接单的时间，LIFETUNES 还把它印成「発売日」。
  真正的日期写在价格下面，例如「2027年2月より順次発送予定」，排在「発売日」前面；
- 每个颜色、尺码有自己的商品编号和链接，都列在购物车的选单里，每款一行。

版面更旧的店（东映动画）没有这些标记，也没有读错，仍用通用规则。
movic、カドスト、ジャンプ公式 另有自己的解析。
"""

from __future__ import annotations

import re
from typing import Any, Optional

from bs4 import BeautifulSoup, Tag

from app.release_date import map_release_to_expected_ship
from app.scrapers.jan import jan_from_code
from app.scrapers.preview import (
    _display_price,
    _extract_release_from_text,
    _json_ld_products,
    _normalize_image_url,
    parse_product_html,
)
from app.scrapers.styles import Style, with_style

NAME_MARK = "block-goods-name--text"

_GOODS_CODE_RE = re.compile(r"(?<=/shop/g/g)[^/?#]+")
# 「白上フブキ2000016957020」：PARCO 有的店把店内条码接在款式名后面
_SHOP_CODE_RE = re.compile(r"\s*(\d{13})(?!\d)")


def is_ecbeing_goods_html(html: str) -> bool:
    return NAME_MARK in (html or "")


def _text(tag: Tag) -> str:
    return " ".join(tag.get_text(" ", strip=True).split())


def _image(box: Optional[Tag]) -> str:
    img = box.find("img") if box else None
    return str(img.get("data-src") or img.get("src") or "") if img else ""


def _release(name: str, soup: BeautifulSoup) -> Optional[str]:
    # 只看商品那一块，页首的通知里也有日期
    goods = soup.select_one(".block-goods-detail") or soup
    ld = next(iter(_json_ld_products(soup)), {})
    # 页面上没写时才用。带着几点几分的是开始接单的时间，不能用
    stated = str(ld.get("releaseDate") or "").replace("/", "-")
    return (
        _extract_release_from_text(name)
        or _extract_release_from_text(str(goods))
        or (stated if re.fullmatch(r"20\d\d-\d\d-\d\d", stated) else None)
    )


def _around(link: Tag, selector: str) -> tuple[Optional[Tag], Optional[Tag]]:
    """从链接往外找，不出选单 → (最里面含有它的那一格, 它)。"""
    for box in link.parents:
        if "block-variation" in (box.get("class") or []):
            break
        found = box.select_one(selector)
        if found:
            return box, found
    return None, None


def _styles(soup: BeautifulSoup) -> dict[str, Style]:
    """商品编号 → 款式。选单里每款都有一个「お気に入り」链接，写着这一款的商品编号。

    颜色写在外层的 title 里，几个尺码共用；尺码写成「M / 在庫なし」，没有尺码时「/」前面是空的。
    """
    gallery = {
        _text(caption): _image(caption.parent)
        for caption in soup.select("p.block-goods-detail--color-variation-goods-color-name")
    }
    styles: dict[str, Style] = {}
    for link in soup.select(".block-variation a[href*='bookmark.aspx']"):
        code = re.search(r"[?&]goods=([^&#]+)", str(link["href"]))
        if not code:
            continue
        own, size = _around(link, "[class*='size-item-term']")
        _, color = _around(link, "[class*='item-term'][title]")
        price = own.select_one(".block-goods-price--price") if own else None
        color_name = " ".join(str(color["title"]).split()) if color else ""
        size_name = _text(size).split("/")[0].strip() if size else ""
        image = _image(color)
        if "/goods/S/" in image:
            # 小图。同一颜色的大图在左边的图片栏里
            image = gallery.get(color_name) or image
        styles[code.group(1)] = (
            " / ".join(filter(None, (color_name, size_name))),
            _display_price(_text(price)) if price else None,
            image,
        )
    return styles


def parse_ecbeing_page(html: str, page_url: str = "") -> list[dict[str, Any]]:
    soup = BeautifulSoup(html or "", "html.parser")
    title = soup.select_one(f".{NAME_MARK}")
    product = parse_product_html(html, page_url)
    if not title or not product:
        return []
    # 全角空格留着，和通用规则一样，已经入库的品名才对得上（カラオケまねきねこ）
    name = re.sub(r"[ \t\r\n]+", " ", title.get_text(" ", strip=True))
    release = _release(name, soup)
    ship_at, ship_period = map_release_to_expected_ship(release)
    product.update(
        name=name, release_date=release, expected_ship_at=ship_at, expected_ship_period=ship_period
    )
    styles = _styles(soup)
    if len(styles) < 2:
        return [product]
    rows = []
    for code, (style, price, image) in styles.items():
        written = _SHOP_CODE_RE.search(style)
        rows.append(
            {
                **product,
                "name": with_style(name, _SHOP_CODE_RE.sub("", style)),
                "source_url": _GOODS_CODE_RE.sub(code, product["source_url"]),
                "unit_cost": price or product["unit_cost"],
                "image_url": _normalize_image_url(image, page_url) or product["image_url"],
                "barcode": jan_from_code(code) or (jan_from_code(written.group(1)) if written else ""),
                "needs_choice": True,
            }
        )
    return rows
