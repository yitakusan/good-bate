"""读一张商店网页：商品页给出商品（有款式时每款一行），列表页给出这一页的全部商品。

链接抓取和粘贴源代码都走这里，结果一样。Shopify 的商品接口、各店的订单页在 preview.py。

一家店的商品页用通用规则读错时，写一个 parse(html, page_url)，加进 `_PARSERS`；
其余的店不用写，先看 product_links.py 认不认得它的商品链接。
"""

from __future__ import annotations

import re
from typing import Any, Callable, Optional, Union
from urllib.parse import urljoin, urlparse

import httpx
from bs4 import BeautifulSoup

from app.release_date import map_release_to_expected_ship
from app.scrapers.amnibus import (
    fill_ship_date,
    is_amnibus_product_url,
    parse_amnibus_product_html,
)
from app.scrapers.aniplex import (
    fill_editions,
    is_aniplex_product_url,
    parse_aniplex_product_html,
)
from app.scrapers.asobistore import is_asobi_url, parse_asobi_product_html
from app.scrapers.curl_fetch import fetch_with_curl
from app.scrapers.dolk import is_dolk_product_url, parse_dolk_product_html
from app.scrapers.ecbeing import is_ecbeing_goods_html, parse_ecbeing_page
from app.scrapers.edith import is_edith_product_url, parse_edith_product_html
from app.scrapers.futureshop import is_futureshop_product_url, parse_futureshop_page
from app.scrapers.hobbysearch import is_1999_url, parse_1999_html
from app.scrapers.jan import jan_in_image
from app.scrapers.listing import LIST_LIMIT, is_series_page, parse_listing_html
from app.scrapers.makeshop import is_makeshop_product_url, parse_makeshop_product_html
from app.scrapers.medicos import is_medicos_product_url, parse_medicos_product_html
from app.scrapers.miraithings import is_miraithings_url, parse_miraithings_product_html
from app.scrapers.movic import is_movic_goods_url, parse_movic_goods_html
from app.scrapers.murket import is_murket_product_url, parse_murket_product_html
from app.scrapers.page_status import (
    ELEMENTS_HINT,
    PASTE_HINT,
    TRANSLATED_HINT,
    age_check_message,
    closed_message,
    gone_message,
    is_browser_translated,
    is_closed_page,
    is_gone_page,
    is_notice_page,
    is_site_address,
    looks_like_order_page,
    no_answer_message,
    refusal_message,
    unreadable_message,
)
from app.scrapers.preview import (
    HEADERS,
    RetailerAccessBlockedError,
    _fetch_retailer_html,
    _json_ld_products,
    _ld_price,
    _meta,
    _page_url_from_html,
    _product_dict,
    _scrape_shopify,
    parse_product_html,
)
from app.scrapers.product_links import (
    clean_product_url,
    is_known_shop,
    is_product_link,
    link_used_in_orders,
    product_id_in_link,
    shop_host,
)
from app.scrapers.public_address import PUBLIC_SITES_ONLY
from app.scrapers.release_text import today_jst
from app.scrapers.skiyaki import is_skiyaki_product_url, parse_skiyaki_product_html
from app.scrapers.sofmap import is_sofmap_product_url, parse_sofmap_product_html
from app.scrapers.storesjp import (
    ITEM_OPTIONS_ATTR,
    is_stores_url,
    item_id_from_url,
    parse_stores_product_html,
)
from app.scrapers.styles import shopify_styles, split_styles
from app.scrapers.zozo import (
    classify_fetch,
    fetch_failure_message,
    is_zozo_url,
    parse_zozo_product_html,
)

Product = dict[str, Any]
Parser = Callable[[str, str], Union[Optional[Product], list[Product]]]


def _parse_movic(html: str, page_url: str) -> Optional[Product]:
    found = parse_movic_goods_html(html, page_url)
    if not found:
        return None
    return _product_dict(
        name=found["name"],
        source_url=found["source_url"],
        shop=found["shop"],
        unit_cost=found["unit_cost"],
        image_url=found["image_url"],
        barcode=found["barcode"],
        release_date=found["release_date"],
    )


# (这个链接归不归它管, 解析函数)
_PARSERS: tuple[tuple[Callable[[str], bool], Parser], ...] = (
    (is_movic_goods_url, _parse_movic),
    (is_futureshop_product_url, parse_futureshop_page),
    (is_sofmap_product_url, parse_sofmap_product_html),
    (is_asobi_url, parse_asobi_product_html),
    (is_miraithings_url, parse_miraithings_product_html),
    (is_makeshop_product_url, parse_makeshop_product_html),
    (is_medicos_product_url, parse_medicos_product_html),
    (is_amnibus_product_url, parse_amnibus_product_html),
    (is_edith_product_url, parse_edith_product_html),
    (is_aniplex_product_url, parse_aniplex_product_html),
    (is_murket_product_url, parse_murket_product_html),
    (is_skiyaki_product_url, parse_skiyaki_product_html),
    (is_dolk_product_url, parse_dolk_product_html),
    (is_1999_url, parse_1999_html),
    (is_stores_url, parse_stores_product_html),
    (is_zozo_url, parse_zozo_product_html),
)


# 网站标的是 Shift_JIS / EUC-JP，实际用的是带扩展字的版本。
# 照标的读，品名里的「髙」「①」「Ⅱ」会变成乱码
_WIDER_CHARSETS = {
    "shift_jis": "cp932",
    "shift-jis": "cp932",
    "sjis": "cp932",
    "x-sjis": "cp932",
    "euc-jp": "euc_jis_2004",
}


def _page_text(resp: httpx.Response) -> str:
    wider = _WIDER_CHARSETS.get((resp.charset_encoding or "").lower())
    return resp.content.decode(wider, "replace") if wider else resp.text


def _opens_with_curl(url: str) -> bool:
    return is_1999_url(url) or (is_stores_url(url) and item_id_from_url(url) is not None)


async def open_page(client: httpx.AsyncClient, url: str) -> tuple[str, str]:
    """打开网页 → (源代码, 最后到达的网址)。打不开、被拒绝、已下架时报错并写明原因。"""
    try:
        if _opens_with_curl(url):
            resp = await fetch_with_curl(url)
        else:
            resp = await _fetch_retailer_html(client, url)
    except RetailerAccessBlockedError as exc:
        if str(exc) == "HMV.co.jp":
            raise ValueError(
                "HMV.co.jp 返回空白 NetFunnel 等候页（访问过频）。"
                "已自动重试，请稍后 1–2 分钟再试。"
            ) from exc
        raise ValueError(f"Bic Camera 没有响应或拒绝了自动访问，重试也不行。请{PASTE_HINT}") from exc
    if resp is None:
        raise ValueError(no_answer_message(url))
    html = _page_text(resp)
    if is_zozo_url(url):
        kind = classify_fetch(status_code=resp.status_code, body=html, page_url=str(resp.url))
        if kind != "ok":
            raise ValueError(fetch_failure_message(kind, url=url, status_code=resp.status_code))
    message = refusal_message(url, status=resp.status_code, final_url=str(resp.url), html=html)
    if message:
        raise ValueError(message)
    return html, str(resp.url)


def _says_product(soup: BeautifulSoup) -> bool:
    """页面自己标明是单个商品。列表页有的写 product.group，有的给每个商品各一段，都不算。"""
    if _meta(soup, "og:type").lower() in ("product", "og:product"):
        return True
    if sum(_ld_price(ld) is not None for ld in _json_ld_products(soup)) == 1:
        return True
    return bool(soup.select_one("[data-id^='makeshop-item-price']"))


def _is_product_page(soup: BeautifulSoup, page_url: str) -> bool:
    if is_series_page(soup):
        return False
    if is_product_link(page_url):
        return True
    if is_known_shop(page_url) and urlparse(page_url).path.strip("/"):
        # 商品链接的写法已知，而这个网址不是。フェリシモ的分类页也自称是单个商品，不能信
        return False
    return _says_product(soup)


# 用这几个建站系统的店，商品链接的写法是固定的
_PLATFORM_RE = re.compile(r"cdn\.shopify\.com|static\.thebase\.in|assets\.stores\.jp")


def _is_other_page(soup: BeautifulSoup, page_url: str) -> bool:
    """首页，或这家店的商品链接是另一种写法，所以这一页肯定不是商品页（专题页、关于本店）。"""
    if page_url and not urlparse(page_url).path.strip("/"):
        return True
    if is_known_shop(page_url) or _PLATFORM_RE.search(str(soup.head or "")):
        return True
    return any(
        shop_host(link) == shop_host(page_url) and product_id_in_link(link)
        for link in (urljoin(page_url, str(a["href"])) for a in soup.find_all("a", href=True))
    )


def parse_product_page(html: str, page_url: str = "") -> list[Product]:
    """一个商品页 → 一件，或同一商品的几个款式。先用该店的规则，读不出价格再用通用规则。"""
    page_url = page_url or _page_url_from_html(html)
    products: list[Product] = []
    parse = next((parse for matches, parse in _PARSERS if matches(page_url)), None)
    if not parse and ITEM_OPTIONS_ATTR in html:
        # 用自有域名的 STORES 店（internetangel.shop），从网址认不出来
        parse = parse_stores_product_html
    elif not parse and is_ecbeing_goods_html(html):
        parse = parse_ecbeing_page
    if parse:
        found = parse(html, page_url)
        products = found if isinstance(found, list) else [found] if found else []
    if len(products) < 2 and not any(product.get("unit_cost") is not None for product in products):
        # 有几个款式时不能换成通用规则的结果，那只有一行，价格也分不出是哪一款的
        generic = parse_product_html(html, page_url)
        # 价格、图片、条码都没有的是「页面不存在」这类页面，读到的只是标题
        if generic and (
            generic["unit_cost"] is not None
            or (not products and (generic["image_url"] or generic["barcode"]))
        ):
            products = [generic]
    if len(products) == 1:
        products = shopify_styles(products[0], html) or split_styles(products[0], html)
    if len(products) == 1 and not products[0]["barcode"]:
        # 有几个款式时主图是共用的，不能当成每一款的条码
        products[0]["barcode"] = jan_in_image(products[0]["image_url"])
    for product in products:
        product["source_url"] = clean_product_url(product["source_url"])
    return products


def clear_past_ship(products: list[Product]) -> None:
    """已经发售的商品不用等发货：发售日留着，预计发货时间不填，否则新订单一建就显示「已过」。"""
    month = today_jst().strftime("%Y-%m")
    for product in products:
        ship_at, _ = map_release_to_expected_ship(product.get("release_date"))
        if ship_at and ship_at < month:
            product["expected_ship_at"] = None
            product["expected_ship_period"] = None


def product_result(products: list[Product], page_url: str) -> dict[str, Any]:
    clear_past_ship(products)
    shop = shop_host(page_url) or products[0].get("shop") or "粘贴的页面"
    unsplit = products[0].pop("unsplit_styles", 0)
    if len(products) > 1:
        what = f"已从 {shop} 商品页读到 {len(products)} 个款式，请勾选要的款式"
    else:
        what = f"已从 {shop} 商品页读到 1 件，请核对后导入"
    missing = [
        label
        for key, label in (("unit_cost", "价格"), ("barcode", "JAN"), ("release_date", "发货时间"))
        if not any(product.get(key) for product in products)
    ]
    return {
        "kind": "list",
        "products": products,
        "message": what
        + (f"。没读到：{'、'.join(missing)}" if missing else "")
        + (
            f"。选项有 {unsplit} 种组合，太多了，没有分开列。价格没算选项的加价，请自己核对"
            if unsplit
            else ""
        ),
    }


def list_result(rows: list[Product], page_url: str, unnamed: int = 0) -> dict[str, Any]:
    clear_past_ship(rows)
    shop = shop_host(page_url) or rows[0].get("shop") or "粘贴的页面"
    for row in rows:
        row["needs_choice"] = True
    sold_out = sum(bool(row.pop("sold_out", False)) for row in rows)
    unpriced = sum(row.get("unit_cost") is None for row in rows)
    cut = sum(row["name"].endswith(("...", "…")) for row in rows)
    notes = [
        text
        for count, text in (
            (sold_out, f"{sold_out} 件标着已售完"),
            (unpriced, f"{unpriced} 件没写价格"),
            (cut, f"{cut} 件的品名被网站截短了，要完整品名请单独抓那个商品"),
        )
        if count
    ]
    message = f"已从 {shop} 列表页读到 {len(rows)} 件（只含这一页），请勾选要的商品"
    if len(rows) >= LIST_LIMIT:
        message += f"。一次最多读 {LIST_LIMIT} 件，后面的没有读"
    if notes:
        message += f"。其中 {'，'.join(notes)}"
    if unnamed:
        message += (
            f"。另有 {unnamed} 件在源代码里没写品名，没有读。"
            f"可以先把网页拉到底，再{ELEMENTS_HINT.rstrip('。')}"
        )
    if not any(row["barcode"] for row in rows):
        message += "。列表页没写 JAN，需要时再单独抓那个商品的链接"
    return {"kind": "list", "products": rows, "message": message}


def read_page(html: str, page_url: str = "", *, pasted: bool = False) -> dict[str, Any]:
    """网页源代码 → 抓取结果。里面没有商品时报错并写明原因。"""
    soup = BeautifulSoup(html or "", "html.parser")
    page_url = link_used_in_orders(page_url, _page_url_from_html(html, soup))
    headings = " ".join(tag.get_text(" ", strip=True) for tag in soup.find_all(["title", "h1", "h2"]))
    if pasted and looks_like_order_page(headings):
        raise ValueError(
            "这看起来是订单页，但没认出是哪家店的格式。"
            "请确认复制的是单笔订单详情页的整页源代码。"
        )
    if is_gone_page(html):
        raise ValueError(gone_message(page_url))
    if is_closed_page(html):
        raise ValueError(closed_message(page_url, pasted=pasted))
    age_check = age_check_message(page_url, soup, pasted=pasted)
    if age_check:
        raise ValueError(age_check)
    products: list[Product] = []
    if _is_product_page(soup, page_url):
        products = parse_product_page(html, page_url)
    else:
        rows, unnamed = parse_listing_html(html, page_url)
        if rows:
            return list_result(rows, page_url, unnamed)
        if not _is_other_page(soup, page_url):
            products = parse_product_page(html, page_url)
    # 网址和价格都没有时，读到的「品名」只是网页标题。
    # 网址是商品链接，内容却是「404 Not Found」、验证页时也一样
    priced = any(p["unit_cost"] is not None for p in products)
    if priced or (products and page_url and not is_notice_page(html)):
        return product_result(products, page_url)
    raise ValueError(unreadable_message(page_url, html, pasted=pasted))


async def read_whole_page(
    client: httpx.AsyncClient, html: str, page_url: str = "", *, pasted: bool = False
) -> dict[str, Any]:
    """read_page，再补上要另外打开才有的内容：Aniplex 的价格和条码、AMNIBUS 的发货时间。"""
    result = read_page(html, page_url, pasted=pasted)
    products = result["products"]
    if any("edition_url" in product for product in products):
        await fill_editions(client, products)
        result = product_result(products, page_url)
    elif is_amnibus_product_url(page_url):
        await fill_ship_date(client, products)
        result = product_result(products, page_url)
    if pasted and is_browser_translated(html):
        result["message"] += f"。注意：这一页被浏览器翻译过，品名可能不是原文。{TRANSLATED_HINT}"
    return result


async def read_pasted_page(html: str, page_url: str = "") -> dict[str, Any]:
    """粘贴的源代码 → 抓取结果。"""
    page_url = page_url or _page_url_from_html(html)
    async with httpx.AsyncClient(headers=HEADERS, event_hooks=PUBLIC_SITES_ONLY) as client:
        if (
            "cdn.shopify.com" in html
            and is_site_address(page_url)
            and re.search(r"/(?:products|collections)/", urlparse(page_url).path)
        ):
            # Shopify 的网页里没有各款式的条码，用页面写的网址去商品接口取；取不到再读网页
            found = await _scrape_shopify(client, page_url)
            if found:
                return found
        return await read_whole_page(client, html, page_url, pasted=True)
