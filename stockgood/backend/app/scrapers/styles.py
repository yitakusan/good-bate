"""同一个商品页里选的款式（颜色、尺码、角色）：款式名怎么写，从网页哪里读。

选了款式网址也不变的店，商品页读成每款一行，品名写成「品名 (款式)」。
订单页也照这个写法，订单里的同一款才对得上，所以写法的函数两边共用。
`split_styles` 按网页里的写法认，不按店名，用同一个建站系统的店都能读。

不经过这里的：款式各有自己商品页的店（movic、カドスト、GK Store、gamers 等），
和在自己的解析里分款式的店（STORES、ZOZO、Aniplex、AMNIBUS、ジャンプ）。
Shopify 从商品接口读款式（preview.py），接口打不开时才用这里的 `shopify_styles`。
"""

from __future__ import annotations

import json
import logging
import re
from itertools import product as every_combination
from math import prod
from typing import Any, Callable, Optional
from urllib.parse import urljoin

from bs4 import BeautifulSoup, Tag

from app.scrapers.jan import extract_jan_from_shopify_product
from app.scrapers.preview import (
    _clean_product_name,
    _json_ld_nodes,
    _json_ld_products,
    _ld_price,
    _shopify_unit_cost,
    _to_price,
)

logger = logging.getLogger(__name__)

# 款式名、价格、图片。网页没有分款写的留空，用商品本身的
Style = tuple[str, Optional[float], str]

# &mall 给没有颜色、尺码的商品也填一个
_NO_COLOR_RE = re.compile(r"その他\d*")
_NO_SIZES = {"サイズなし", "ONE SIZE", "FREE", "フリー", "F"}

# 一件商品最多列多少款
_MOST_STYLES = 100
# DOLK 写在选项后面的加价
_EXTRA_RE = re.compile(r"\s*\(\s*[+＋-]\s*[\d,]+\s*円\s*\)$")

_PBANDAI_AXES = ("color", "size", "taste", "kind", "amount")
_PBANDAI_CODE_RE = re.compile(r'"(\d{10}(?:_img1)?)"\s*:\s*"([^"]*)"')


class TooManyStyles(Exception):
    def __init__(self, count: int) -> None:
        super().__init__(count)
        self.count = count


def is_written(name: str, style: str) -> bool:
    """品名末尾已经写着这个款式，例如「缶バッジ（ブラック）」和「ブラック」。

    只看末尾，字母要单独成词。「S」在「T-SHIRT」里也找得到，算写过的话，
    同一商品的几个尺码会变成同名的几行，导入时只剩一行。
    """
    return bool(re.search(rf"(?<![A-Za-z0-9]){re.escape(style)}[\s)）\]】]*$", name))


def with_style(name: str, style: str) -> str:
    return f"{name} ({style})" if style and not is_written(name, style) else name


def yahoo_style(options: list[str]) -> str:
    """["ヘアクリップ:(1)MAI"] → (1)MAI。有几项时只去掉第一项的名目，订单页一直是这么记的。"""
    text = " / ".join(options)
    return re.sub(r"^[^:：]*[:：]\s*", "", text).strip() or text


def andmall_style(color: str, size: str) -> str:
    chosen = (
        "" if _NO_COLOR_RE.fullmatch(color) else color,
        "" if size.upper() in _NO_SIZES else size,
    )
    return " / ".join(filter(None, chosen))


def _text(tag: Tag) -> str:
    return " ".join(tag.get_text(" ", strip=True).split())


def _base(soup: BeautifulSoup) -> list[Style]:
    # 源代码里有两份相同的选单，只读第一份
    menu = soup.select_one("#valiationSelect")
    return [(_text(option), None, "") for option in menu.select("option")] if menu else []


def _combine(menus: list[list[Any]]) -> list[tuple[Any, ...]]:
    """几个选单 → 全部组合。每个选单都有十几项时组合多到没法勾选，也不能真的去排。"""
    count = prod(map(len, menus))
    if count > _MOST_STYLES:
        raise TooManyStyles(count)
    return list(every_combination(*menus))


def _makeshop(soup: BeautifulSoup) -> list[Style]:
    # value 0 是「選択してください」
    menus = [
        [_text(option) for option in menu.select("option") if option.get("value") != "0"]
        for menu in soup.select("select.makeshop-option-select")
    ]
    return [(" / ".join(chosen), None, "") for chosen in _combine(menus)]


def _dolk(soup: BeautifulSoup) -> list[Style]:
    """「Light Tan Skin ( + 7,300 円 )」：加价写在 title 里，商品本身的价格在隐藏的 input 里。"""
    base = float(str(soup.select_one("input.ASPrs[value]")["value"]))
    menus = [
        [
            (_EXTRA_RE.sub("", _text(option)), float(option.get("title") or 0))
            for option in menu.select("option[value]")
        ]
        for menu in soup.select("#ItemDetail select.ASOpt")
    ]
    return [
        (" / ".join(name for name, _ in chosen), base + sum(extra for _, extra in chosen), "")
        for chosen in _combine(menus)
    ]


def _felissimo(soup: BeautifulSoup) -> list[Style]:
    prices = {str(ld.get("sku")): _ld_price(ld) for ld in _json_ld_products(soup)}
    return [
        (str(size.get("data-sizetext")), prices.get(str(size.get("value"))), "")
        for size in soup.select("input[name='product-size-choise-size']")
    ]


def _reni(soup: BeautifulSoup) -> list[Style]:
    # 没有款式时这一格是隐藏的 input。value 为空的是「選択してください」
    return [
        (_text(option), None, "")
        for option in soup.select("select#product_did option")
        if option.get("value")
    ]


def _yahoo(soup: BeautifulSoup) -> list[Style]:
    page = json.loads(soup.select_one("#__NEXT_DATA__").string)["props"]["pageProps"]
    return [
        (
            yahoo_style([f"{o['name']}:{o['choiceName']}" for o in sku["optionList"]]),
            _to_price(sku.get("price")),
            "",
        )
        for sku in page["item"]["individualItemList"]
    ]


def _pbandai(soup: BeautifulSoup) -> list[Style]:
    """脚本里写着有哪些组合："0001000000" 是颜色 00、尺码 01；没有的组合写 noselect。"""
    script = next(tag.string for tag in soup("script") if "orderno_list" in (tag.string or ""))
    codes = dict(_PBANDAI_CODE_RE.findall(script))
    names = [
        {option.get("value"): _text(option) for option in soup.select(f"select#{axis} option")}
        for axis in _PBANDAI_AXES
    ]
    styles: list[Style] = []
    for key, code in codes.items():
        if key.isdigit() and code not in ("", "noselect"):
            chosen = [menu.get(part, "") for menu, part in zip(names, re.findall("..", key))]
            styles.append((" / ".join(filter(None, chosen)), None, codes.get(f"{key}_img1", "")))
    return styles


def _unpack(data: list[Any], index: int) -> Any:
    """Nuxt 把页面资料摊平成一个数组，对象和数组里写的是序号，负数是空值。"""
    value = data[index] if index >= 0 else None
    if isinstance(value, dict):
        return {key: _unpack(data, at) for key, at in value.items()}
    if isinstance(value, list):
        return [_unpack(data, at) for at in value]
    return value


def _andmall(soup: BeautifulSoup) -> list[Style]:
    data = json.loads(soup.select_one("#__NUXT_DATA__").string)
    page = next(part for part in data if isinstance(part, dict) and "productSkus" in part)
    images = {
        image.get("mallColorDetailId"): image["imageUrl"]
        for image in _unpack(data, page["productImages"])
    }
    skus = _unpack(data, page["productSkus"])
    names = [andmall_style(sku["mallColorDetailName"], sku["mallSizeName"]) for sku in skus]
    if len(set(names)) < len(names):
        # &mall 统一的尺码分不出来时（SUBU 的 2 和 3 都是 ONE SIZE），用店里自己的
        names = [andmall_style(sku["mallColorDetailName"], sku["shopSizeName"]) for sku in skus]
    return [
        (
            name,
            _to_price((sku.get("applySellingPrice") or {}).get("sellingPriceTaxIncluded")),
            images.get(sku["mallColorDetailId"], ""),
        )
        for name, sku in zip(names, skus)
    ]


# (网页里有这段文字, 读法)
_READERS: tuple[tuple[str, Callable[[BeautifulSoup], list[Style]]], ...] = (
    ('id="valiationSelect"', _base),
    ("makeshop-option-select", _makeshop),
    ("dolk-select-hidden", _dolk),
    ("product-size-choise-size", _felissimo),
    ('id="product_did"', _reni),
    ('"individualItemList"', _yahoo),
    ("orderno_list", _pbandai),
    ('"productSkus"', _andmall),
)


def split_styles(product: dict[str, Any], html: str) -> list[dict[str, Any]]:
    """一件商品 → 每款一行；没有款式可选时原样返回。"""
    read = next((read for mark, read in _READERS if mark in html), None)
    try:
        styles = read(BeautifulSoup(html, "html.parser")) if read else []
    except TooManyStyles as exc:
        return [{**product, "unsplit_styles": exc.count}]
    except (AttributeError, LookupError, StopIteration, TypeError, ValueError):
        # 网站改了页面资料的写法时，商品本身还是读得到的
        logger.warning("款式读不出来：%s", product["source_url"], exc_info=True)
        styles = []
    if len(styles) < 2:
        return [product]
    return [
        {
            **product,
            "name": with_style(product["name"], style),
            "unit_cost": price or product["unit_cost"],
            "image_url": image or product["image_url"],
            # 页面上的条码分不出是哪一款的
            "barcode": "",
            "needs_choice": True,
        }
        for style, price, image in styles
    ]


_VARIANT_LINK_RE = re.compile(r"/products/[^?#]+\?(?:[^#]*&)?variant=(\d+)")


def shopify_styles(product: dict[str, Any], html: str) -> list[dict[str, Any]]:
    """Shopify 的商品接口打不开时，从网页的结构化数据里读款式，品名和链接的写法与接口读到的相同。

    有的版面每款一个 Product（PochiMart 的 hasVariant），有的每款一个 offer（ふもコレ）。
    """
    soup = BeautifulSoup(html, "html.parser")
    wanted = _VARIANT_LINK_RE.search(product["source_url"])
    for ld in _json_ld_nodes(soup, "productgroup") + _json_ld_products(soup):
        name = _clean_product_name(str(ld.get("name") or ""))
        entries = ld.get("hasVariant") or ld.get("offers")
        rows: dict[str, dict[str, Any]] = {}
        for entry in entries if isinstance(entries, list) else []:
            offer = entry.get("offers") if isinstance(entry.get("offers"), dict) else entry
            link = _VARIANT_LINK_RE.search(str(offer.get("url") or ""))
            if not link:
                continue
            style = _clean_product_name(str(entry.get("name") or "")).removeprefix(f"{name} - ")
            codes = {"barcode": entry.get("gtin13") or entry.get("gtin"), "sku": entry.get("sku")}
            rows[link.group(1)] = {
                **product,
                "name": f"{name} - {style}" if style else name,
                "unit_cost": _shopify_unit_cost(offer.get("price"), product["source_url"]),
                "barcode": extract_jan_from_shopify_product({"variants": [codes]}) or "",
                "image_url": str(entry.get("image") or "") or product["image_url"],
                # 有的店写的链接不带域名（cocollabo）
                "source_url": urljoin(product["source_url"], str(offer["url"])),
                "needs_choice": True,
            }
        if len(rows) > 1:
            if wanted and wanted.group(1) in rows:
                return [{**rows[wanted.group(1)], "needs_choice": False}]
            return list(rows.values())
    return []
