from __future__ import annotations

# ============================================================
# FEATURE: ORDER_IMPORT
#
# [用途] 员工/顾客抓取引擎入口：scrape_url / scrape_html_document
# [接口] POST /api/scrape  POST /api/public/scrape
# [调用] backend/app/main.py
# [代码索引] docs/CODE_INDEX.md#feature-order_import
# ============================================================
import asyncio
import html as html_lib
import re
from datetime import date, datetime, timedelta
from typing import Any, Optional
from urllib.parse import parse_qs, urljoin, urlparse

import httpx
from bs4 import BeautifulSoup

from app.ip_normalizer import IpNormalizer
from app.release_date import map_release_to_expected_ship
from app.scrapers.biccamera import is_biccamera_blocked_page, is_biccamera_url
from app.scrapers.hmv import is_hmv_empty_shell, is_hmv_url
from app.scrapers.jan import extract_jan_from_html, extract_jan_from_shopify_product
from app.scrapers.public_address import PUBLIC_SITES_ONLY
from app.scrapers.release_text import extract_release, period_of
from app.settings import get_settings

HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/122.0.0.0 Safari/537.36"
    ),
    "Accept-Language": "ja,en;q=0.8,zh;q=0.7",
}

PRICE_RE = re.compile(
    r"(?:¥|￥|JPY)\s*([\d,]+(?:\.\d+)?)|([\d,]+(?:\.\d+)?)\s*円",
    re.IGNORECASE,
)

# 标明「税込」的金额，税込写在前面或后面都有。
# 「10,000円（税込11,000円）」里前一个是税抜，税込后面紧跟着金额时取后面那个。
# 「¥31,980 〜 (税込) 290 ポイント」是几个款式里最便宜的价格
_TAX_IN_RE = re.compile(
    r"(\d[\d,]*(?:\.\d+)?)\s*円?\s*[〜～~]?\s*"
    r"(?:[(（\[]\s*税込(?!(?:み|価格)?\s*[:：]?\s*[¥￥]?\s*\d)|税込(?!(?:み|価格)?[:：]?[¥￥]?\d))"
    r"|税込(?:み|価格)?\s*[)）\]]?\s*[:：]?\s*[¥￥]?\s*(\d[\d,]*(?:\.\d+)?)"
)
# セブンネット 的税込价带小数，小数另放一个标签：「¥5,781 .60 税込」
_SPLIT_DECIMAL_RE = re.compile(r"(?<=\d)\s+(?=\.\d\d?(?!\d))")
# 打折前的价格。旁边还有别的金额时，实际售价是另一个
_LIST_PRICE_RE = re.compile(r"(?:標準|通常|希望小売|参考|メーカー)価格|定価")


# 订单里记的店名和商品页域名不同的店，统一用订单里的写法，否则同一家店会分成两个
_SHOP_NAMES = {
    "a.sofmap.com": "sofmap.com",
    "canime.jp": "ponycanyon.co.jp",
    "edith-online.com": "edith-online.jp",
}


def _shop_from_url(url: str) -> str:
    parts = urlparse(url)
    host = parts.netloc.lower()
    if host.startswith("www."):
        host = host[4:]
    if host == "store.shopping.yahoo.co.jp":
        # 一个网站里有很多家店，网址第一段才是店名
        return parts.path.strip("/").split("/")[0] or host
    if host == "official-goods-store.jp":
        # 各家店的购物车和订单是分开的
        return f"{host}/{parts.path.strip('/').split('/')[0]}".rstrip("/")
    return _SHOP_NAMES.get(host, host)


def _clean_url(url: str) -> str:
    url = url.strip()
    if not url.startswith(("http://", "https://")):
        url = "https://" + url
    return url.split("#")[0]


def _guess_ip(text: str) -> str:
    return IpNormalizer(get_settings().ip_alias_path).normalize(text)


def _guess_product_ip(name: str, context: str = "") -> str:
    """先看品名，品名里没有再看品牌、分类、说明。认不出就留空，不猜。"""
    found = _guess_ip(name)
    if found or not context.strip():
        return found
    # 「ワンピース」也是连衣裙，说明文字里要同时出现原作名才算海贼王
    if not re.search(r"ONE\s*PIECE|尾田栄一郎", context, re.I):
        context = context.replace("ワンピース", " ")
    return _guess_ip(context)


def _parse_price_text(text: str) -> Optional[float]:
    """Pick first yen amount that is not zero or a free-shipping threshold."""
    cleaned = text.replace("\u00a0", " ")
    for m in PRICE_RE.finditer(cleaned):
        after = cleaned[m.end() : m.end() + 24]
        # e.g. "8,800円 (税込)以上で" — not a product price
        if "以上" in after:
            continue
        before = cleaned[max(0, m.start() - 24) : m.start()]
        if "送料" in before and "無料" in after:
            continue
        raw = next((g for g in m.groups() if g), None)
        if not raw:
            continue
        value = _to_price(raw)
        if value is not None:
            return value
    return None


def _to_price(raw: Any) -> Optional[float]:
    """"1,980" → 1980.0。读不出或是 0 时当作没有价格。"""
    try:
        value = float(str(raw).replace(",", "").strip())
    except ValueError:
        return None
    return value if value > 0 else None


def _tax_included_price(text: str) -> Optional[float]:
    """第一个标明「税込」的售价；「11,000円(税込)以上で送料無料」这类门槛不算。"""
    list_price = None
    for m in _TAX_IN_RE.finditer(text):
        if re.match(r"\s*[)）]?\s*円?\s*(?:以上|未満)", text[m.end() :]):
            continue
        value = _to_price(m.group(1) or m.group(2))
        if value is None:
            continue
        if _LIST_PRICE_RE.search(text[max(0, m.start() - 12) : m.start()]):
            list_price = list_price or value
            continue
        return value
    return list_price


def _display_price(text: str) -> Optional[float]:
    """同一处并列税抜和税込时取税込。"""
    text = _SPLIT_DECIMAL_RE.sub("", text)
    value = _tax_included_price(text)
    return value if value is not None else _parse_price_text(text)


def _parse_price_from_page(soup: BeautifulSoup, html: str) -> Optional[float]:
    """Prefer product price nodes / analytics snippets over whole-page regex."""
    # FutureShop / asobi: main price id — never use related-item .selling_price first.
    for sel in ("#selling_price", "#selling_price_wrap dd", "#selling_price_wrap"):
        tag = soup.select_one(sel)
        if not tag:
            continue
        value = _display_price(tag.get_text(" ", strip=True))
        if value is None:
            value = _to_price(re.sub(r"[^\d.]", "", tag.get_text("", strip=True)))
        if value is not None:
            return value

    for sel in (
        ".price.new_price",
        "p.price.new_price",
        ".item_price .price",
        ".item_price p.price",
        "[itemprop='price']",
        "meta[itemprop='price']",
        ".product__price",
        ".price-item--regular",
        ".price__regular .price-item",
        "p.price",
        "span.selling_price",
    ):
        for tag in soup.select(sel):
            if tag.find_parent(
                class_=re.compile(r"area_rel_product|shopbox_wrap|related", re.I)
            ):
                continue
            value = _to_price(tag.get("content") or "")
            if value is None:
                value = _display_price(tag.get_text(" ", strip=True))
            if value is not None:
                return value

    # BASE：正文里第一个「税込」金额可能是 Pay ID 后付的上限「55,000円（税込）まで」
    value = _to_price(_meta(soup, "product:price:amount")) if "thebase.in" in html else None
    if value is not None:
        return value

    m = re.search(r"price\s*:\s*(\d+)\s*,\s*//\s*商品金額", html)
    if m:
        value = _to_price(m.group(1))
        if value is not None:
            return value

    # 先看页面上看得到的文字，最后才在整份源代码里找
    value = _display_price(soup.get_text(" ", strip=True))
    return value if value is not None else _parse_price_text(html)


def _extract_release_from_text(text: str, *, today: Optional[date] = None) -> Optional[str]:
    """发售日 / 发货时间。`text` 可以是网页源代码，也可以是分好行的文字。

    没写年份时按离 `today` 最近的一年算，默认今天。
    """
    return extract_release(text, today=today)


def _meta(soup: BeautifulSoup, key: str) -> str:
    tag = soup.find("meta", attrs={"property": key}) or soup.find(
        "meta", attrs={"name": key}
    )
    if tag and tag.get("content"):
        return str(tag["content"]).strip()
    return ""


def _absolute_or_empty(url: str) -> str:
    """粘贴的页面没写自己的网址时，站内链接和图片补不全。打不开的不留。"""
    url = url.strip()
    return url if url.startswith(("http://", "https://")) else ""


def _product_dict(
    *,
    name: str,
    source_url: str,
    shop: str = "",
    unit_cost: Optional[float] = None,
    image_url: str = "",
    ip: str = "",
    barcode: str = "",
    search_text: str = "",
    release_date: Optional[str] = None,
) -> dict[str, Any]:
    name = (name or "").strip()
    if not ip:
        ip = _guess_product_ip(name, search_text)
    ship_at, ship_period = map_release_to_expected_ship(release_date)
    source_url = _absolute_or_empty(source_url)
    return {
        "name": name,
        "shop": shop or _shop_from_url(source_url),
        "unit_cost": unit_cost,
        "image_url": _absolute_or_empty(image_url),
        "source_url": source_url,
        "ip": ip,
        "barcode": (barcode or "").strip(),
        "expected_ship_at": ship_at,
        "expected_ship_period": ship_period,
        "release_date": release_date,
    }


async def _fetch(
    client: httpx.AsyncClient, url: str, *, timeout: float = 25.0
) -> httpx.Response:
    return await client.get(url, follow_redirects=True, timeout=timeout)


MOVIC_QUEUE_RETRIES = 40
MOVIC_QUEUE_WAIT_SECONDS = 5.0


async def _fill_ecbeing_goods_images(products: list[dict[str, Any]]) -> int:
    """Order HTML has no product photo. Load each goods page and keep /img/goods/L/."""
    from app.scrapers.movic import image_url_from_goods_page

    pending = [
        product
        for product in products
        if not (product.get("image_url") or "").strip()
        and (product.get("source_url") or "").strip()
    ]
    if not pending:
        return 0

    async def one(client: httpx.AsyncClient, url: str) -> str:
        try:
            resp = await _fetch(client, url, timeout=12.0)
        except httpx.HTTPError:
            return ""
        if resp.status_code != 200:
            return ""
        return image_url_from_goods_page(resp.text, str(resp.url))

    async def one_movic(client: httpx.AsyncClient, url: str) -> dict[str, Any]:
        # movic 高峰时返回排队页（503 或「大変混みあっております」）：等一会儿再试。
        from app.scrapers.movic import is_movic_waiting_room, parse_movic_goods_html

        for attempt in range(MOVIC_QUEUE_RETRIES):
            try:
                resp = await _fetch(client, url, timeout=12.0)
            except httpx.HTTPError:
                resp = None
            if resp is not None and resp.status_code == 200 and not is_movic_waiting_room(resp.text):
                return parse_movic_goods_html(resp.text, str(resp.url)) or {}
            if resp is not None and resp.status_code not in (503, 429) and not is_movic_waiting_room(resp.text):
                return {}
            await asyncio.sleep(MOVIC_QUEUE_WAIT_SECONDS)
        return {}

    images: list[str] = [""] * len(pending)
    async with httpx.AsyncClient(headers=HEADERS, event_hooks=PUBLIC_SITES_ONLY) as client:
        # movic 串行取图和 JAN（逐个等排队），其它站并发
        for index, product in enumerate(pending):
            url = str(product.get("source_url") or "")
            if "movic.jp" in url:
                goods = await one_movic(client, url)
                images[index] = str(goods.get("image_url") or "")
                if goods.get("barcode") and not product.get("barcode"):
                    product["barcode"] = goods["barcode"]
        others = [
            (index, str(product.get("source_url") or ""))
            for index, product in enumerate(pending)
            if "movic.jp" not in str(product.get("source_url") or "")
        ]
        if others:
            fetched = await asyncio.gather(*(one(client, url) for _, url in others))
            for (index, _), image in zip(others, fetched):
                images[index] = image
    filled = 0
    for product, image in zip(pending, images):
        if image:
            product["image_url"] = image
            filled += 1
    return filled


class RetailerAccessBlockedError(RuntimeError):
    """A retailer sent a waiting-room, bot-wall, or rate-limit response."""


def _is_retailer_access_blocked(url: str, resp: httpx.Response) -> bool:
    if resp.status_code in (403, 429, 503):
        return True
    html = resp.text
    return (is_hmv_url(url) and is_hmv_empty_shell(html)) or (
        is_biccamera_url(url) and is_biccamera_blocked_page(html)
    )


async def _fetch_retailer_html(
    client: httpx.AsyncClient, url: str
) -> Optional[httpx.Response]:
    """Retry HMV/Bic Camera waiting-room and transient access responses."""
    is_hmv = is_hmv_url(url)
    is_biccamera = is_biccamera_url(url)
    if not (is_hmv or is_biccamera):
        try:
            return await _fetch(client, url)
        except (httpx.HTTPError, httpx.InvalidURL):
            return None

    for attempt in range(3):
        try:
            resp = await _fetch(client, url, timeout=12.0)
        except httpx.HTTPError:
            resp = None
        if resp is not None and not _is_retailer_access_blocked(url, resp):
            return resp
        if attempt < 2:
            await asyncio.sleep(1.5 * (attempt + 1))

    shop = "HMV.co.jp" if is_hmv else "Bic Camera"
    raise RetailerAccessBlockedError(shop)


def _is_bushiroad_host(host_or_url: str) -> bool:
    text = (host_or_url or "").lower()
    return "bushiroad-store.com" in text


def _bushiroad_tax_inclusive(price: float) -> float:
    """Bushiroad Shopify JSON price is 税抜; storefront shows 税込 (10%)."""
    return round(float(price) * 1.1, 2)


def _shopify_product_json_url(url: str) -> Optional[str]:
    """Canonical /products/{handle}.json (works for /collections/.../products/ too)."""
    parsed = urlparse(url)
    m = re.search(r"/products/([^/?#]+)", parsed.path)
    if not m:
        return None
    handle = m.group(1)
    if handle.endswith(".json"):
        handle = handle[: -len(".json")]
    if handle in ("", "detail", "list", "title"):
        # /products/detail/123 是 EC-CUBE 等系统的写法，不是 Shopify
        return None
    return f"{parsed.scheme}://{parsed.netloc}/products/{handle}.json"


def _shopify_collection_json_url(url: str) -> Optional[str]:
    parsed = urlparse(url)
    path = parsed.path.rstrip("/")
    m = re.search(r"/collections/([^/]+)", path)
    if not m:
        return None
    handle = m.group(1)
    if handle == "all":
        return f"{parsed.scheme}://{parsed.netloc}/products.json?limit={SHOPIFY_LIST_LIMIT}"
    return (
        f"{parsed.scheme}://{parsed.netloc}/collections/{handle}"
        f"/products.json?limit={SHOPIFY_LIST_LIMIT}"
    )


def _normalize_image_url(url: str, base: str = "") -> str:
    text = (url or "").strip()
    if not text:
        return ""
    if text.startswith("//"):
        return "https:" + text
    if base and not re.match(r"[a-z][a-z0-9+.-]*:", text, re.I):
        # 「/img/…」是从网站根目录算起，不是从商品页所在目录
        return urljoin(base, text)
    return text


def _shopify_image_url(item: dict[str, Any], base: str = "") -> str:
    """Shopify list/detail JSON may put the pic in images[], image, or featured_image."""
    images = item.get("images") or []
    if isinstance(images, list):
        for img in images:
            if isinstance(img, dict):
                src = _normalize_image_url(str(img.get("src") or ""), base)
                if src:
                    return src
            elif isinstance(img, str):
                src = _normalize_image_url(img, base)
                if src:
                    return src
    for key in ("image", "featured_image"):
        raw = item.get(key)
        if isinstance(raw, dict):
            src = _normalize_image_url(str(raw.get("src") or ""), base)
            if src:
                return src
        elif isinstance(raw, str):
            src = _normalize_image_url(raw, base)
            if src:
                return src
    # Some catalog payloads only expose variant featured images.
    for variant in item.get("variants") or []:
        if not isinstance(variant, dict):
            continue
        featured = variant.get("featured_image")
        if isinstance(featured, dict):
            src = _normalize_image_url(str(featured.get("src") or ""), base)
            if src:
                return src
    return ""


def _shopify_unit_cost(price: Any, shop_host: str) -> Optional[float]:
    value = _to_price(price)
    if value is not None and _is_bushiroad_host(shop_host):
        return _bushiroad_tax_inclusive(value)
    return value


def _shopify_listed_on(item: dict[str, Any]) -> Optional[date]:
    """上架日期。商品说明里只写「5月下旬」时，用它推断是哪一年。"""
    raw = str(item.get("published_at") or item.get("created_at") or "")[:10]
    try:
        return date.fromisoformat(raw)
    except ValueError:
        return None


# 一次最多读这么多个商品
SHOPIFY_LIST_LIMIT = 250
# 行数太多不好挑。超过时多款式的商品只列一行，要看款式再单独抓那个商品
SHOPIFY_ROW_LIMIT = 300


def _shopify_list_result(
    items: list[dict[str, Any]], shop_host: str, base: str, *, without_details: int = 0
) -> dict[str, Any]:
    rows = [row for item in items for row in _shopify_rows(item, shop_host, base)]
    message = f"已从 {shop_host} 读到 {len(items)} 个商品"
    if len(items) >= SHOPIFY_LIST_LIMIT:
        message += f"（一次最多 {SHOPIFY_LIST_LIMIT} 个，后面的没有读）"
    if len(rows) > SHOPIFY_ROW_LIMIT:
        rows = [_from_shopify_product(item, shop_host, base) for item in items]
        message += "，每个商品只列一行。要选款式的，请单独抓那个商品的链接"
    elif len(rows) > len(items):
        message += f"，共 {len(rows)} 个款式，每个款式一行。请勾选要的"
    else:
        message += "，请勾选要的商品"
    if without_details:
        message += f"。商品太多，有 {without_details} 个没有查 JAN，需要时单独抓那个商品的链接"
    for row in rows:
        row["needs_choice"] = True
    return {"kind": "list", "products": rows, "message": message}


# 商品页的「発売日 2026年12月25日」在接口里是标签「20261225」的店
_RELEASE_TAG_HOSTS = ("jumpshop-benelic.com",)
_RELEASE_TAG_RE = re.compile(r"(?<!\d)(20\d\d)(0[1-9]|1[0-2])(0[1-9]|[12]\d|3[01])(?!\d)")


def _release_in_tags(tags: str, shop_host: str) -> Optional[str]:
    found = _RELEASE_TAG_RE.search(tags) if shop_host.endswith(_RELEASE_TAG_HOSTS) else None
    return "-".join(found.groups()) if found else None


def _from_shopify_product(item: dict[str, Any], shop_host: str, base: str) -> dict[str, Any]:
    handle = item.get("handle") or ""
    title = str(item.get("title") or handle)
    image_url = _shopify_image_url(item, base)
    variants = item.get("variants") or []
    product_type = str(item.get("product_type") or "")
    vendor = str(item.get("vendor") or "")
    tags = item.get("tags") or []
    if isinstance(tags, str):
        tags_text = tags
    else:
        tags_text = " ".join(str(t) for t in tags)
    body_html = str(item.get("body_html") or "")
    body = BeautifulSoup(body_html, "html.parser").get_text(" ", strip=True)
    search_text = " ".join(p for p in (vendor, product_type, tags_text, body) if p)
    release_date = _extract_release_from_text(
        f"<p>{title}</p>{body_html}<p>{tags_text}</p>", today=_shopify_listed_on(item)
    ) or _release_in_tags(tags_text, shop_host)
    return _product_dict(
        name=title,
        source_url=f"{base}/products/{handle}" if handle else base,
        shop=shop_host,
        unit_cost=_shopify_unit_cost(variants[0].get("price"), shop_host) if variants else None,
        image_url=image_url,
        barcode=extract_jan_from_shopify_product(item) or "",
        search_text=search_text,
        release_date=release_date,
    )


def _shopify_variant_label(variant: dict[str, Any], variants: list[dict[str, Any]]) -> str:
    """款式名，例如「柄3(月見ヤチヨVR)」。所有款式都相同的选项（如尺寸只有 F）不写。"""
    parts: list[str] = []
    for key in ("option1", "option2", "option3"):
        value = str(variant.get(key) or "").strip()
        if value and any(str(other.get(key) or "").strip() != value for other in variants):
            parts.append(value)
    return " / ".join(parts)


def _shopify_variant_image(
    variant: dict[str, Any], item: dict[str, Any], base: str
) -> str:
    featured = variant.get("featured_image")
    if isinstance(featured, dict) and featured.get("src"):
        return _normalize_image_url(str(featured["src"]), base)
    for image in item.get("images") or []:
        if (
            isinstance(image, dict)
            and image.get("src")
            and image.get("id") is not None
            and image.get("id") == variant.get("image_id")
        ):
            return _normalize_image_url(str(image["src"]), base)
    return ""


def _shopify_rows(
    item: dict[str, Any], shop_host: str, base: str, *, variant_id: str = ""
) -> list[dict[str, Any]]:
    """一个 Shopify 商品有多个款式时每款一行，各自的价格、条码、图片和链接。

    `variant_id` 是链接里 ?variant= 指定的那一款，有就只返回它。
    """
    product = _from_shopify_product(item, shop_host, base)
    variants = [v for v in item.get("variants") or [] if isinstance(v, dict)]
    if len(variants) < 2:
        return [product]
    chosen = [v for v in variants if variant_id and str(v.get("id")) == variant_id]
    rows: list[dict[str, Any]] = []
    for variant in chosen or variants:
        label = _shopify_variant_label(variant, variants)
        rows.append(
            {
                **product,
                "name": f"{product['name']} - {label}" if label else product["name"],
                "unit_cost": _shopify_unit_cost(variant.get("price"), shop_host),
                "barcode": extract_jan_from_shopify_product({"variants": [variant]}) or "",
                "image_url": _shopify_variant_image(variant, item, base)
                or product["image_url"],
                "source_url": f"{product['source_url']}?variant={variant.get('id')}",
                "ip": product["ip"] or _guess_ip(label),
                "needs_choice": not chosen,
            }
        )
    return rows


# 发货时间只写在网页上、商品 JSON 里没有的店
_SHIP_DATE_ON_PAGE_HOSTS = (
    "bushiroad-store.com",
    "shop.anique.jp",
    "cocollabo.net",
    "fumo-collection.com",
)
# cocollabo：页面上的「2026年11月上旬〜中旬頃に発送予定」由脚本写出，源代码里是这个时间（UTC）
_SHIPPING_START_RE = re.compile(r'"shippingStart":"(20\d\d-\d\d-\d\dT\d\d:\d\d:\d\d)Z"')


async def _fill_release_from_page(
    client: httpx.AsyncClient, url: str, products: list[dict[str, Any]]
) -> None:
    """JSON 里没有发货时间时，再打开商品页读一次。"""
    if not _shop_from_url(url).endswith(_SHIP_DATE_ON_PAGE_HOSTS):
        return
    if any(product.get("expected_ship_at") for product in products):
        return
    try:
        resp = await _fetch(client, url.split("?")[0])
    except httpx.HTTPError:
        return
    if resp.status_code != 200:
        return
    found = _SHIPPING_START_RE.search(resp.text)
    if found:
        release = period_of(datetime.fromisoformat(found.group(1)) + timedelta(hours=9))
    else:
        release = _extract_release_from_text(resp.text)
    set_release(products, release)


def set_release(products: list[dict[str, Any]], release: Optional[str]) -> None:
    ship_at, ship_period = map_release_to_expected_ship(release)
    if not ship_at:
        return
    for product in products:
        product["release_date"] = release
        product["expected_ship_at"] = ship_at
        product["expected_ship_period"] = ship_period


async def _fetch_shopify_item(
    client: httpx.AsyncClient, url: str
) -> Optional[dict[str, Any]]:
    json_url = _shopify_product_json_url(url)
    if not json_url:
        return None
    try:
        resp = await _fetch(client, json_url)
        if resp.status_code != 200:
            return None
        data = resp.json()
    except Exception:
        return None
    product = data.get("product") if isinstance(data, dict) else None
    return product if isinstance(product, dict) else None


async def _scrape_shopify_product(
    client: httpx.AsyncClient, url: str
) -> list[dict[str, Any]]:
    item = await _fetch_shopify_item(client, url)
    if not item:
        return []
    parsed = urlparse(url)
    wanted = parse_qs(parsed.query).get("variant") or [""]
    return _shopify_rows(
        item,
        _shop_from_url(url),
        f"{parsed.scheme}://{parsed.netloc}",
        variant_id=wanted[0],
    )


SHOPIFY_DETAIL_LIMIT = 60
SHOPIFY_DETAIL_PROBE = 3


async def _with_shopify_details(
    client: httpx.AsyncClient, base: str, items: list[dict[str, Any]]
) -> tuple[list[dict[str, Any]], int]:
    """系列接口不带条码（有时也缺图）。逐个取商品详情补上，最多 60 个。

    先试 3 个，都没有补到东西就不再取，免得白白多发请求。
    第二个返回值是超出数量、没有去查的商品有几个。
    """
    items = list(items)
    lacking = [
        index
        for index, item in enumerate(items)
        if item.get("handle")
        and not (extract_jan_from_shopify_product(item) and _shopify_image_url(item, base))
    ]
    todo = lacking[:SHOPIFY_DETAIL_LIMIT]
    gate = asyncio.Semaphore(4)

    async def one(index: int) -> bool:
        async with gate:
            detail = await _fetch_shopify_item(
                client, f"{base}/products/{items[index]['handle']}"
            )
        if not detail:
            return False
        better = bool(
            extract_jan_from_shopify_product(detail)
            or not _shopify_image_url(items[index], base)
        )
        items[index] = detail
        return better

    if not any(await asyncio.gather(*(one(i) for i in todo[:SHOPIFY_DETAIL_PROBE]))):
        return items, 0
    await asyncio.gather(*(one(i) for i in todo[SHOPIFY_DETAIL_PROBE:]))
    return items, len(lacking) - len(todo)


async def _scrape_shopify_collection(
    client: httpx.AsyncClient, url: str
) -> Optional[dict[str, Any]]:
    json_url = _shopify_collection_json_url(url)
    if not json_url:
        return None
    try:
        resp = await _fetch(client, json_url)
        if resp.status_code != 200:
            return None
        data = resp.json()
    except Exception:
        return None
    products = data.get("products") if isinstance(data, dict) else None
    items = [p for p in products or [] if isinstance(p, dict)]
    if not items:
        return None
    parsed = urlparse(url)
    base = f"{parsed.scheme}://{parsed.netloc}"
    items, skipped = await _with_shopify_details(client, base, items)
    return _shopify_list_result(items, _shop_from_url(url), base, without_details=skipped)


async def _scrape_shopify_shop(
    client: httpx.AsyncClient, url: str
) -> Optional[dict[str, Any]]:
    """Fetch up to 250 Shopify products from a shop root or /products page."""
    parsed = urlparse(url)
    path = parsed.path.rstrip("/")
    if path not in ("", "/products"):
        return None
    base = f"{parsed.scheme}://{parsed.netloc}"
    items: list[dict[str, Any]] = []
    for page in range(1, 6):
        try:
            resp = await _fetch(
                client, f"{base}/products.json?limit=50&page={page}"
            )
            if resp.status_code != 200:
                break
            data = resp.json()
        except Exception:
            break
        batch = data.get("products") if isinstance(data, dict) else None
        if not isinstance(batch, list):
            break
        items.extend(product for product in batch if isinstance(product, dict))
        if len(batch) < 50:
            break
    if not items:
        return None
    items, skipped = await _with_shopify_details(client, base, items)
    return _shopify_list_result(items, _shop_from_url(url), base, without_details=skipped)


async def _scrape_shopify(client: httpx.AsyncClient, url: str) -> Optional[dict[str, Any]]:
    """全店、商品、系列链接，从 Shopify 的商品接口读。不是 Shopify 或接口没有时返回 None。"""
    from app.scrapers.page import product_result

    # Shop roots and /products use the Shopify catalog API, capped at 5 pages.
    shop = await _scrape_shopify_shop(client, url)
    if shop:
        return shop

    # Single product, including /collections/.../products/{handle}
    if "/products/" in urlparse(url).path:
        products = await _scrape_shopify_product(client, url)
        if not products:
            return None
        await _fill_release_from_page(client, url, products)
        return product_result(products, url)

    # Collection / series page (best for multi-character sets)
    return await _scrape_shopify_collection(client, url)


def _is_generic_site_image(url: str) -> bool:
    """JumpCS etc. put a site-wide ogp/logo into og:image — skip those."""
    text = (url or "").lower()
    if not text:
        return True
    bad_tokens = (
        "/ogp.",
        "/ogp/",
        "/ogp_",
        "og-image",
        "/logo.",
        "/logo-",
        "/assets/img/ogp",
        "apple-touch-icon",
        "favicon",
        ".svg",
    )
    return any(token in text for token in bad_tokens)


def _json_ld_nodes(soup: BeautifulSoup, type_name: str) -> list[dict[str, Any]]:
    import json

    found: list[dict[str, Any]] = []

    def walk(node: Any) -> None:
        if isinstance(node, list):
            for item in node:
                walk(item)
            return
        if not isinstance(node, dict):
            return
        type_value = node.get("@type")
        types = (
            [type_value]
            if isinstance(type_value, str)
            else list(type_value or [])
        )
        if any(str(t).lower() == type_name for t in types):
            found.append(node)
        for value in node.values():
            if isinstance(value, (dict, list)):
                walk(value)

    for script in soup.find_all("script", attrs={"type": "application/ld+json"}):
        raw = (script.string or script.get_text() or "").strip()
        if not raw:
            continue
        try:
            data = json.loads(raw)
        except Exception:
            continue
        walk(data)
    return found


def _json_ld_products(soup: BeautifulSoup) -> list[dict[str, Any]]:
    return _json_ld_nodes(soup, "product")


def _first_json_ld_image(product: dict[str, Any]) -> str:
    image = product.get("image")
    if isinstance(image, str):
        return image
    if isinstance(image, list):
        for item in image:
            if isinstance(item, str) and item.strip():
                return item
            if isinstance(item, dict):
                url = item.get("url") or item.get("contentUrl") or item.get("src")
                if url:
                    return str(url)
    if isinstance(image, dict):
        url = image.get("url") or image.get("contentUrl") or image.get("src")
        if url:
            return str(url)
    return ""


def _pick_html_product_image(soup: BeautifulSoup, page_url: str) -> str:
    candidates: list[str] = []
    for key in (
        "twitter:image",
        "twitter:image:src",
        "og:image:secure_url",
        "og:image",
    ):
        value = _meta(soup, key)
        if value:
            candidates.append(value)

    link = soup.find("link", attrs={"rel": "image_src"})
    if link and link.get("href"):
        candidates.append(str(link["href"]))

    for selector in (
        "img[src*='/img/goods/']",
        "img[data-src*='/img/goods/']",
        "img[src*='imgz.jp']",
        "img[data-src*='imgz.jp']",
        "img[src*='official-goods-store.jp/product/']",
        "img.product__media",
        "img.product-single__photo",
        "media-gallery img",
        ".product__media img",
        "img[src*='cdn.shopify.com']",
        "img[data-src*='cdn.shopify.com']",
    ):
        for tag in soup.select(selector):
            candidate = (
                tag.get("src")
                or tag.get("data-src")
                or tag.get("data-original")
                or ""
            )
            if not candidate and tag.get("srcset"):
                candidate = str(tag["srcset"]).split(",")[0].strip().split(" ")[0]
            if candidate:
                candidates.append(str(candidate))

    # Prefer goods / product paths over site-wide OGP logos.
    ranked: list[tuple[int, str]] = []
    for raw in candidates:
        absolute = _normalize_image_url(raw, page_url)
        if not absolute or _is_generic_site_image(absolute):
            continue
        score = 0
        lower = absolute.lower()
        if "/img/goods/" in lower or "/goods/" in lower or "imgz.jp" in lower:
            score += 50
        if "/l/" in lower or "/L/" in absolute:
            score += 10
        if "twitter" in lower:
            score += 5
        ranked.append((score, absolute))
    if not ranked:
        return ""
    ranked.sort(key=lambda item: item[0], reverse=True)
    return ranked[0][1]


def _clean_product_name(name: str) -> str:
    text = html_lib.unescape(name or "").strip()
    if not text:
        return ""
    # JumpCS title: "商品名: 分类|店名" or og title "商品詳細 | 店名"
    if ":" in text and "商品詳細" not in text:
        left, right = text.split(":", 1)
        if len(left.strip()) >= 4 and ("|" in right or "ストア" in right):
            text = left.strip()
    for sep in ("|", "｜"):
        if sep in text:
            head = text.split(sep, 1)[0].strip()
            if head and head not in ("商品詳細", "商品详情"):
                text = head
                break
    if text in ("商品詳細", "商品详情"):
        return ""
    # 标题里「品名 -amiami.jp-あみあみオンライン本店-」
    return re.sub(r"\s*-amiami\.jp-.*$", "", text)


_SAVED_FROM_RE = re.compile(r"<!-- saved from url=\(\d+\)(https?://\S+) -->", re.I)


def _product_url_from_form(soup: BeautifulSoup, html: str) -> str:
    """有的店网页里不写自己的网址，从「カートに入れる」的表单或分享按钮里取。"""
    actions = {str(form["action"]) for form in soup.select("form[action*='/products/add_cart/']")}
    if len(actions) == 1:  # EC-CUBE（MEDICOS）；列表页里每个商品各有一个，不能用
        return actions.pop().replace("/products/add_cart/", "/products/detail/")
    code = soup.select_one("input[name='brandcode'][value]")
    if code and "quarasmirai" in html:
        return f"https://miraithings.com/view/item/{code['value']}"
    share = soup.select("a[href*='line.me/lineit/share?url=']")
    if len(share) == 1:  # official-goods-store.jp 只在 LINE 分享按钮上写着完整网址
        return parse_qs(urlparse(str(share[0]["href"])).query)["url"][0]
    return ""


def _page_url_from_html(html: str, soup: Optional[BeautifulSoup] = None) -> str:
    """粘贴的源代码是哪个网页：og:url、canonical、JSON-LD，或浏览器「另存为」写的来源。"""
    soup = soup or BeautifulSoup(html or "", "html.parser")
    link = soup.find("link", attrs={"rel": "canonical"})
    saved = _SAVED_FROM_RE.search((html or "")[:2000])
    ld = next(iter(_json_ld_products(soup)), {})
    offers = ld.get("offers")
    found = [
        url
        for url in (
            _meta(soup, "og:url"),
            str(link.get("href") or "").strip() if link else "",
            str(ld.get("url") or ""),
            str(offers.get("url") or "") if isinstance(offers, dict) else "",
            saved.group(1) if saved else "",
            _product_url_from_form(soup, html or ""),
        )
        if url.startswith(("http://", "https://"))
    ]
    # 有的店 og:url 全站都写首页，能指到具体页面的优先
    page_url = next((url for url in found if urlparse(url).path.strip("/")), "") or (
        found[0] if found else ""
    )
    # ecbeing 的 canonical 有时写成同系列的另一件，以要放进购物车的商品编号为准
    in_cart = soup.select("input[name='goods'], select[name='goods'] option[selected]")
    goods = {str(tag.get("value") or "") for tag in in_cart} - {""}
    if len(goods) == 1:
        page_url = re.sub(r"(?<=/shop/g/g)[^/?#]+", goods.pop(), page_url)
    return page_url


def _page_heading(soup: BeautifulSoup) -> str:
    """商品标题的 h1。有的店把店名或 logo 也写成 h1，跳过。"""
    site = _meta(soup, "og:site_name")
    for h1 in soup.find_all("h1"):
        text = _clean_product_name(h1.get_text(strip=True))
        if text and text != site:
            return text
    return ""


def _ld_price(ld: dict[str, Any]) -> Optional[float]:
    offers = ld.get("offers")
    if isinstance(offers, list):
        offers = offers[0] if offers else None
    if not isinstance(offers, dict):
        return None
    return _to_price(offers.get("price")) or _to_price(offers.get("lowPrice"))


_LD_PRICE_KEYS = {"price", "lowprice", "highprice", "pricespecification", "offers"}


def _ld_leaves_price_out(ld: dict[str, Any]) -> bool:
    """卖完的商品有的店不写价格，只写库存状态（あみあみ）。这时页面上的金额都是别的商品的。"""
    offers = ld.get("offers")
    return (
        isinstance(offers, dict)
        and bool(offers)
        and _LD_PRICE_KEYS.isdisjoint(key.lower() for key in offers)
    )


def _page_release(name: str, html: str, ld: dict[str, Any]) -> Optional[str]:
    """发售日 / 发货时间。HMV 的页面文字里还有别的版本和新闻的日期，所以先看结构化数据里写的。"""
    stated = re.match(r"20\d\d-\d\d-\d\d", str(ld.get("releaseDate") or "").replace("/", "-"))
    return (
        _extract_release_from_text(name)
        or (stated.group(0) if stated else None)
        or _extract_release_from_text(html)
    )


def _page_context(soup: BeautifulSoup, ld: dict[str, Any]) -> str:
    """判断 IP 用的文字：品牌、分类、面包屑、页面说明。不看导航栏，那里有全店的作品名。"""
    brand = ld.get("brand")
    crumb = soup.select_one(
        "[class*='breadcrumb' i], [class*='topicpath' i], [class*='pankuzu' i], [id*='breadcrumb' i]"
    )
    # 东映动画每一页的 og 标签都是首页的，说明里写着「ONE PIECE・プリキュア」
    site = _meta(soup, "og:site_name")
    about_site = site and _meta(soup, "og:title") == site
    parts = [
        str(brand.get("name") or "") if isinstance(brand, dict) else str(brand or ""),
        str(ld.get("category") or ""),
        crumb.get_text(" ", strip=True)[:300] if crumb else "",
        "" if about_site else _meta(soup, "og:description"),
        _meta(soup, "description"),
    ]
    return " ".join(part for part in parts if part)


def parse_product_html(html: str, page_url: str = "") -> Optional[dict[str, Any]]:
    """Parse a product from raw HTML (fetch result or staff paste)."""
    if not (html or "").strip():
        return None

    soup = BeautifulSoup(html, "html.parser")
    page_url = page_url or _page_url_from_html(html, soup)
    page_url = _clean_url(page_url) if page_url else page_url

    ld_products = _json_ld_products(soup)
    ld = ld_products[0] if ld_products else {}

    name = _clean_product_name(str(ld.get("name") or ""))
    if not name:
        name = _page_heading(soup)
    if not name:
        name = _clean_product_name(
            (soup.title.string if soup.title else "") or ""
        )
    if not name:
        name = _clean_product_name(_meta(soup, "og:title"))

    # Prefer page gallery / twitter product shot (often /img/goods/L/) over
    # JSON-LD thumbnails (/img/goods/S/) or site-wide og:image logos.
    image_url = _pick_html_product_image(soup, page_url)
    if not image_url:
        image_url = _normalize_image_url(_first_json_ld_image(ld), page_url)
        if image_url and _is_generic_site_image(image_url):
            image_url = ""

    unit_cost = _shopify_unit_cost(_ld_price(ld), page_url)
    if unit_cost is None and not _ld_leaves_price_out(ld):
        unit_cost = _parse_price_from_page(soup, html)

    # ZOZO: shop slug + CDN image fallback when meta image missing.
    from app.scrapers.zozo import (
        goods_id_from_url,
        image_url_from_goods_id,
        is_zozo_url,
        shop_slug_from_url,
    )

    shop = _shop_from_url(page_url) if page_url else ""
    if page_url and is_zozo_url(page_url):
        slug = shop_slug_from_url(page_url)
        if slug:
            shop = f"zozo.jp/{slug}"
        if not image_url:
            gid = goods_id_from_url(page_url)
            if gid:
                image_url = image_url_from_goods_id(gid)

    if not name:
        return None
    barcode = extract_jan_from_html(html, soup) or ""
    return _product_dict(
        name=name,
        source_url=page_url,
        shop=shop,
        unit_cost=unit_cost,
        image_url=image_url,
        barcode=barcode,
        search_text=_page_context(soup, ld),
        release_date=_page_release(name, html, ld),
    )


async def scrape_html_document(html: str, source_url: str = "") -> dict[str, Any]:
    """粘贴的源代码：订单页、商品页或列表页。"""
    result = await _scrape_pasted(html, source_url)
    for product in result["products"]:
        # 订单行才有数量。订单页没写发货时间时，品名里常写着「【2027年2月発送】」
        if product.get("qty") and not product.get("expected_ship_at"):
            ship_at, ship_period = map_release_to_expected_ship(
                _extract_release_from_text(str(product.get("name") or ""))
            )
            product["expected_ship_at"], product["expected_ship_period"] = ship_at, ship_period
    return result


async def _scrape_pasted(html: str, source_url: str) -> dict[str, Any]:
    from app.scrapers.page import read_pasted_page
    from app.scrapers.page_status import undo_site_translation
    from app.scrapers.andmall import (
        detect_andmall_page_counts,
        is_andmall_order_history_html,
        looks_like_andmall_order_json,
        parse_andmall_order_history_lines,
        parse_andmall_order_skus_json,
        parse_andmall_order_payload,
    )
    from app.scrapers.vvstore import (
        is_vvstore_order_detail_html,
        parse_vvstore_order_detail_html,
    )
    from app.scrapers.sofmap import (
        is_sofmap_order_detail_html,
        parse_sofmap_order_detail_html,
    )
    from app.scrapers.cystore import (
        is_cystore_order_detail_html,
        parse_cystore_order_detail_html,
    )
    from app.scrapers.animate import (
        is_animate_order_history_html,
        parse_animate_order_history_html,
    )
    from app.scrapers.eeo import (
        is_eeo_order_detail_html,
        parse_eeo_order_detail_html,
    )
    from app.scrapers.lafary import (
        is_lafary_order_html,
        parse_lafary_order_html,
    )
    from app.scrapers.medicos import (
        is_medicos_order_detail_html,
        parse_medicos_order_detail_html,
    )
    from app.scrapers.yostar import (
        is_yostar_order_detail_html,
        is_yostar_spa_shell_html,
        looks_like_yostar_order_json,
        looks_like_yostar_product_json,
        parse_yostar_order_html,
        parse_yostar_order_json,
        parse_yostar_product_json,
    )
    from app.scrapers.storesjp import (
        is_stores_captcha_html,
        is_stores_mypage_order_shell_html,
        is_stores_order_detail_html,
        is_stores_product_html,
        looks_like_stores_order_json,
        parse_stores_order_detail_html,
        parse_stores_order_json,
    )
    from app.scrapers.zozo import (
        gone_message,
        html_looks_gone,
        is_zozo_order_detail_html,
        is_zozo_order_list_html,
        is_zozo_url,
        orders_to_scrape_products,
        parse_zozo_order_detail_html,
    )

    html = undo_site_translation(html)

    # STORES（*.stores.jp）— product SSR HTML / rendered order detail / Network JSON / SPA shell.
    if is_stores_captcha_html(html):
        raise ValueError(
            "检测到 STORES Cloudflare Captcha 页，无法解析。"
            "请在浏览器打开商品页后「查看网页源代码」整页粘贴，"
            "或注文详情用 Network→/web/customers/orders/{id} 的 JSON / 購入詳細 Elements HTML。"
        )
    if is_stores_order_detail_html(html):
        parsed = parse_stores_order_detail_html(html)
        products = parsed.get("products") or []
        if not products:
            raise ValueError(
                "检测到 STORES 購入詳細 HTML，但未能解析出商品行。"
                "请确认粘贴含 .order_history_item 的已渲染页面（Elements），"
                "或改贴 Network→/web/customers/orders/{id} 的 JSON。"
            )
        for product in products:
            if not product.get("ip"):
                product["ip"] = _guess_ip(product.get("name") or "")
        raw_n = int(parsed.get("raw_line_count") or len(products))
        merged_n = len(products)
        qty_sum = sum(int(p.get("qty") or 1) for p in products)
        fee = parsed.get("shipping_fee")
        total = parsed.get("order_total")
        order_ref = parsed.get("order_ref") or ""
        fee_text = f"，运费 ¥{int(fee)}" if fee is not None else ""
        total_text = f"，合计 ¥{int(total)}" if total is not None else ""
        ref_text = f"注文番号 {order_ref}" if order_ref else "注文详情"
        return {
            "kind": "list",
            "products": products,
            "message": (
                f"已从 STORES 購入詳細 HTML（{ref_text}）解析 {raw_n} 行，合并为 {merged_n} 种"
                f"（合计数量 {qty_sum}{fee_text}{total_text}；行金额为小计÷数量；通常无 JAN），请核对后导入"
            ),
            "order_ref": order_ref,
            "shipping_fee": fee,
            "order_total": total,
        }
    if is_stores_mypage_order_shell_html(html):
        raise ValueError(
            "检测到 STORES マイページ注文页 SPA 空壳（无商品行 DOM）。"
            "请登录后打开購入詳細，用 Elements 复制含商品行的 HTML；"
            "或 F12→Network 复制 GET /web/customers/orders/{id} 的 JSON。"
            "商品页可直接贴 /items/{id} 链接或商品页源代码。"
        )
    if looks_like_stores_order_json(html):
        parsed = parse_stores_order_json(html)
        products = parsed.get("products") or []
        if not products:
            raise ValueError(
                "检测到 STORES 注文 JSON，但未能解析出商品。"
                "请确认粘贴的是 Network→/web/customers/orders/{id} 的完整响应。"
            )
        for product in products:
            if not product.get("ip"):
                product["ip"] = _guess_ip(product.get("name") or "")
        raw_n = int(parsed.get("raw_line_count") or len(products))
        merged_n = len(products)
        qty_sum = sum(int(p.get("qty") or 1) for p in products)
        fee = parsed.get("shipping_fee")
        total = parsed.get("order_total")
        order_ref = parsed.get("order_ref") or ""
        fee_text = f"，运费 ¥{int(fee)}" if fee is not None else ""
        total_text = f"，合计 ¥{int(total)}" if total is not None else ""
        ref_text = f"注文番号 {order_ref}" if order_ref else "注文详情"
        return {
            "kind": "list",
            "products": products,
            "message": (
                f"已从 STORES {ref_text}解析 {raw_n} 行，合并为 {merged_n} 种"
                f"（合计数量 {qty_sum}{fee_text}{total_text}；行金额为小计÷数量；通常无 JAN），请核对后导入"
            ),
            "order_ref": order_ref,
            "shipping_fee": fee,
            "order_total": total,
        }
    if is_stores_product_html(html):
        # 商品页和列表页都到这里，由 page.py 分辨。先处理，免得被后面的订单页规则误认
        return await read_pasted_page(html, source_url)

    # shop.yostar.co.jp — rendered ご注文履歴, else SPA shell / Network JSON.
    if is_yostar_order_detail_html(html):
        parsed = parse_yostar_order_html(html)
        products = parsed.get("products") or []
        if not products:
            raise ValueError(
                "检测到 Yostar OFFICIAL SHOP ご注文履歴，但未能解析出商品。"
                "请确认复制的是订单详情已渲染页面（含商品行），而不是 Ctrl+U 空壳。"
            )
        for product in products:
            if not product.get("ip"):
                product["ip"] = _guess_ip(product.get("name") or "")
        raw_n = int(parsed.get("raw_line_count") or len(products))
        merged_n = len(products)
        qty_sum = sum(int(p.get("qty") or 1) for p in products)
        fee = parsed.get("shipping_fee")
        total = parsed.get("order_total")
        order_ref = parsed.get("order_ref") or ""
        fee_text = f"，运费 ¥{int(fee)}" if fee is not None else ""
        total_text = f"，合计 ¥{int(total)}" if total is not None else ""
        ref_text = f"注文番号 {order_ref}" if order_ref else "注文详情"
        return {
            "kind": "list",
            "products": products,
            "message": (
                f"已从 Yostar OFFICIAL SHOP {ref_text}解析 {raw_n} 行，合并为 {merged_n} 种"
                f"（合计数量 {qty_sum}{fee_text}{total_text}；单价取自单价行，订单页无 JAN），请核对后导入"
            ),
            "order_ref": order_ref,
            "shipping_fee": fee,
            "order_total": total,
        }
    if is_yostar_spa_shell_html(html):
        raise ValueError(
            "检测到 Yostar OFFICIAL SHOP 的 SPA 空壳源代码（#app 无商品 DOM）。"
            "请改贴商品页链接（如 https://shop.yostar.co.jp/products/detail/5232），"
            "或在浏览器 F12→Network 中复制 /api/v1/order/detail、/api/v1/product/detail 的 JSON 响应。"
        )
    if looks_like_yostar_order_json(html):
        parsed = parse_yostar_order_json(html)
        products = parsed.get("products") or []
        if not products:
            raise ValueError(
                "检测到 Yostar OFFICIAL SHOP 注文 JSON，但未能解析出商品。"
                "请确认粘贴的是 Network→/api/v1/order/detail 的完整响应。"
            )
        for product in products:
            if not product.get("ip"):
                product["ip"] = _guess_ip(product.get("name") or "")
        raw_n = int(parsed.get("raw_line_count") or len(products))
        merged_n = len(products)
        qty_sum = sum(int(p.get("qty") or 1) for p in products)
        fee = parsed.get("shipping_fee")
        total = parsed.get("order_total")
        order_ref = parsed.get("order_ref") or ""
        fee_text = f"，运费 ¥{int(fee)}" if fee is not None else ""
        total_text = f"，合计 ¥{int(total)}" if total is not None else ""
        ref_text = f"注文番号 {order_ref}" if order_ref else "注文详情"
        return {
            "kind": "list",
            "products": products,
            "message": (
                f"已从 Yostar OFFICIAL SHOP {ref_text}解析 {raw_n} 行，合并为 {merged_n} 种"
                f"（合计数量 {qty_sum}{fee_text}{total_text}；订单 JSON 通常无 JAN），请核对后导入"
            ),
            "order_ref": order_ref,
            "shipping_fee": fee,
            "order_total": total,
        }
    if looks_like_yostar_product_json(html):
        products = parse_yostar_product_json(html, page_url=source_url or "")
        if not products:
            raise ValueError(
                "检测到 Yostar OFFICIAL SHOP 商品 JSON，但未能解析出商品。"
                "请确认粘贴的是 Network→/api/v1/product/detail 的完整响应。"
            )
        for product in products:
            if not product.get("ip"):
                product["ip"] = _guess_ip(product.get("name") or "")
        return {
            "kind": "list",
            "products": products,
            "message": (
                f"已从 Yostar OFFICIAL SHOP 商品 JSON 解析 {len(products)} 件，请核对后导入"
            ),
        }

    # vvstore.jp ご注文履歴詳細 — multi-line order with unit price + shipping.
    from app.scrapers.felissimo import (
        is_felissimo_order_detail_html,
        parse_felissimo_order_detail_html,
    )

    if is_felissimo_order_detail_html(html):
        parsed = parse_felissimo_order_detail_html(html)
        products = parsed.get("products") or []
        if not products:
            raise ValueError(
                "检测到 felissimo（フェリシモ）お申し込み内容の詳細页，但未能解析出商品。"
                "请确认保存的是整页 HTML。"
            )
        for product in products:
            if not product.get("ip"):
                product["ip"] = _guess_ip(product.get("name") or "")
        qty_sum = sum(int(p.get("qty") or 1) for p in products)
        order_ref = parsed.get("order_ref") or ""
        slip = parsed.get("slip_no") or ""
        fee = parsed.get("shipping_fee")
        total = parsed.get("order_total")
        return {
            "kind": "list",
            "products": products,
            "message": (
                f"已从 felissimo 注文番号 {order_ref or '（未识别）'}解析 {len(products)} 种"
                f"（合计数量 {qty_sum}"
                + (f"，运费 ¥{int(fee)}" if fee is not None else "")
                + (f"，合计 ¥{int(total)}" if total is not None else "")
                + (f"，伝票番号 {slip}" if slip else "")
                + "）。页面没有条码，入库时请扫码补。请核对后导入"
            ),
            "order_ref": order_ref,
            "shipping_fee": fee,
            "order_total": total,
        }

    if is_vvstore_order_detail_html(html):
        parsed = parse_vvstore_order_detail_html(html)
        products = parsed.get("products") or []
        if not products:
            raise ValueError(
                "检测到 vvstore.jp（ヴィレッジヴァンガード）订单详情页，但未能解析出商品。"
                "请确认复制的是「ご注文履歴詳細」整页源代码。"
            )
        for product in products:
            if not product.get("ip"):
                product["ip"] = _guess_ip(product.get("name") or "")
        raw_n = int(parsed.get("raw_line_count") or len(products))
        merged_n = len(products)
        qty_sum = sum(int(p.get("qty") or 1) for p in products)
        fee = parsed.get("shipping_fee")
        total = parsed.get("order_total")
        order_ref = parsed.get("order_ref") or ""
        fee_text = f"，运费 ¥{int(fee)}" if fee is not None else ""
        total_text = f"，合计 ¥{int(total)}" if total is not None else ""
        ref_text = f"注文番号 {order_ref}" if order_ref else "订单详情"
        return {
            "kind": "list",
            "products": products,
            "message": (
                f"已从 vvstore {ref_text}解析 {raw_n} 行，合并为 {merged_n} 种"
                f"（合计数量 {qty_sum}{fee_text}{total_text}），请核对后导入"
            ),
            "order_ref": order_ref,
            "shipping_fee": fee,
            "order_total": total,
        }

    # sofmap.com お取引の詳細 — multi-line order; JAN often in product image URL.
    if is_sofmap_order_detail_html(html):
        parsed = parse_sofmap_order_detail_html(html)
        products = parsed.get("products") or []
        if not products:
            raise ValueError(
                "检测到 sofmap.com（アキバ☆ソフマップ）订单详情页，但未能解析出商品。"
                "请确认复制的是「お取引の詳細」整页源代码。"
            )
        for product in products:
            if not product.get("ip"):
                product["ip"] = _guess_ip(product.get("name") or "")
        raw_n = int(parsed.get("raw_line_count") or len(products))
        merged_n = len(products)
        qty_sum = sum(int(p.get("qty") or 1) for p in products)
        fee = parsed.get("shipping_fee")
        total = parsed.get("order_total")
        order_ref = parsed.get("order_ref") or ""
        fee_text = f"，运费 ¥{int(fee)}" if fee is not None else ""
        total_text = f"，合计 ¥{int(total)}" if total is not None else ""
        ref_text = f"注文番号 {order_ref}" if order_ref else "订单详情"
        jan_n = sum(1 for p in products if (p.get("barcode") or "").strip())
        jan_text = f"，已从图片识别 JAN {jan_n} 条" if jan_n else ""
        return {
            "kind": "list",
            "products": products,
            "message": (
                f"已从 sofmap {ref_text}解析 {raw_n} 行，合并为 {merged_n} 种"
                f"（合计数量 {qty_sum}{fee_text}{total_text}{jan_text}），请核对后导入"
            ),
            "order_ref": order_ref,
            "shipping_fee": fee,
            "order_total": total,
        }

    # store-gk.com（MakeShop）注文履歴 confirm.html — may contain several orders.
    from app.scrapers.storegk import (
        is_storegk_order_history_html,
        parse_order_history_html,
    )

    if is_storegk_order_history_html(html):
        orders = parse_order_history_html(html)
        if not orders or not any(order.get("lines") for order in orders):
            raise ValueError(
                "检测到 MakeShop 注文履歴，但未能解析出商品。"
                "请确认复制的是マイページ「注文履歴」整页源代码。"
            )
        products = []
        for order in orders:
            shop = order.get("shop") or "store-gk.com"
            for line in order.get("lines") or []:
                products.append(
                    {
                        "name": line.get("name") or "",
                        "shop": shop,
                        "unit_cost": line.get("unit_cost"),
                        "image_url": line.get("image_url") or "",
                        "source_url": line.get("source_url") or "",
                        "qty": line.get("qty") or 1,
                        "ip": _guess_ip(line.get("name") or ""),
                        "barcode": "",
                        "expected_ship_at": line.get("expected_ship_at"),
                        "expected_ship_period": line.get("expected_ship_period"),
                    }
                )
        qty_sum = sum(int(p.get("qty") or 1) for p in products)
        if len(orders) == 1:
            order = orders[0]
            fee = order.get("shipping_fee")
            total = order.get("order_total")
            order_ref = order.get("order_ref") or ""
            label = order.get("shop_label") or "store-gk"
            fee_text = f"，运费 ¥{int(fee)}" if fee is not None else ""
            total_text = f"，合计 ¥{int(total)}" if total is not None else ""
            price_note = (
                "单价为税込"
                if order.get("unit_tax_included")
                else "单价为税抜×1.1"
            )
            return {
                "kind": "list",
                "products": products,
                "message": (
                    f"已从 {label} 注文番号 {order_ref} 解析 {len(products)} 种"
                    f"（合计数量 {qty_sum}{fee_text}{total_text}；{price_note}），请核对后导入"
                ),
                "order_ref": order_ref,
                "shipping_fee": fee,
                "order_total": total,
            }
        refs = "、".join(str(order.get("order_ref") or "") for order in orders)
        label = orders[0].get("shop_label") or "store-gk"
        price_note = (
            "单价为税込。"
            if all(order.get("unit_tax_included") for order in orders)
            else "单价为税抜×1.1。"
        )
        return {
            "kind": "list",
            "products": products,
            "message": (
                f"{label} 注文履歴共 {len(orders)} 笔（{refs}），"
                f"已列出 {len(products)} 种、合计数量 {qty_sum}。"
                f"请只勾选同一注文番号再导入，并手填该笔订单号和运费。{price_note}"
            ),
            "order_ref": "",
            "shipping_fee": None,
            "order_total": None,
        }

    # cystore.com（CyStore）購入履歴詳細 — multi-line order; usually no JAN on order page.
    if is_cystore_order_detail_html(html):
        parsed = parse_cystore_order_detail_html(html)
        products = parsed.get("products") or []
        if not products:
            raise ValueError(
                "检测到 cystore.com（CyStore）订单详情页，但未能解析出商品。"
                "请确认复制的是「購入履歴詳細」整页源代码。"
            )
        for product in products:
            if not product.get("ip"):
                product["ip"] = _guess_ip(product.get("name") or "")
        raw_n = int(parsed.get("raw_line_count") or len(products))
        merged_n = len(products)
        qty_sum = sum(int(p.get("qty") or 1) for p in products)
        fee = parsed.get("shipping_fee")
        total = parsed.get("order_total")
        order_ref = parsed.get("order_ref") or ""
        fee_text = f"，运费 ¥{int(fee)}" if fee is not None else ""
        total_text = f"，合计 ¥{int(total)}" if total is not None else ""
        ref_text = f"注文番号 {order_ref}" if order_ref else "订单详情"
        return {
            "kind": "list",
            "products": products,
            "message": (
                f"已从 CyStore {ref_text}解析 {raw_n} 行，合并为 {merged_n} 种"
                f"（合计数量 {qty_sum}{fee_text}{total_text}；订单页通常无 JAN），请核对后导入"
            ),
            "order_ref": order_ref,
            "shipping_fee": fee,
            "order_total": total,
        }

    # gamers.co.jp（ゲーマーズ）注文履歴. JAN is on the product page, not the image name.
    from app.scrapers.gamers import (
        fill_gamers_barcodes,
        is_gamers_order_history_html,
        parse_gamers_order_history_html,
    )

    if is_gamers_order_history_html(html):
        parsed = parse_gamers_order_history_html(html)
        products = parsed.get("products") or []
        if not products:
            raise ValueError(
                "检测到 ゲーマーズ 注文履歴，但未能解析出商品。"
                "请确认复制的是マイページ「注文履歴」里展开后的一笔注文。"
            )
        for product in products:
            if not product.get("ip"):
                product["ip"] = _guess_ip(product.get("name") or "")

        async with httpx.AsyncClient(headers=HEADERS, event_hooks=PUBLIC_SITES_ONLY) as client:
            async def client_get(url: str) -> str:
                try:
                    resp = await _fetch(client, url, timeout=12.0)
                except httpx.HTTPError:
                    return ""
                if resp.status_code != 200:
                    return ""
                return resp.text

            jan_n = await fill_gamers_barcodes(products, client_get)
        qty_sum = sum(int(p.get("qty") or 1) for p in products)
        fee = parsed.get("shipping_fee")
        total = parsed.get("order_total")
        order_ref = parsed.get("order_ref") or ""
        fee_text = f"，运费 ¥{int(fee)}" if fee is not None else ""
        total_text = f"，合计 ¥{int(total)}" if total is not None else ""
        ref_text = f"注文番号 {order_ref}" if order_ref else "注文履歴"
        if jan_n == len(products):
            jan_text = "；已从商品页填入 JAN"
        elif jan_n:
            jan_text = f"；{jan_n}/{len(products)} 行已从商品页填入 JAN"
        else:
            jan_text = "；商品页未取到 JAN"
        return {
            "kind": "list",
            "products": products,
            "message": (
                f"已从 ゲーマーズ {ref_text}解析 {len(products)} 种"
                f"（合计数量 {qty_sum}{fee_text}{total_text}{jan_text}），请核对后导入"
            ),
            "order_ref": order_ref,
            "shipping_fee": fee,
            "order_total": total,
        }

    # animate-onlineshop.jp（アニメイト通販）注文履歴 — multi-line; line yen is subtotal.
    if is_animate_order_history_html(html):
        parsed = parse_animate_order_history_html(html)
        products = parsed.get("products") or []
        if not products:
            raise ValueError(
                "检测到 animate-onlineshop.jp（アニメイト通販）注文履歴，但未能解析出商品。"
                "请确认复制的是マイページ「注文履歴」整页源代码。"
            )
        for product in products:
            if not product.get("ip"):
                product["ip"] = _guess_ip(product.get("name") or "")
        raw_n = int(parsed.get("raw_line_count") or len(products))
        merged_n = len(products)
        qty_sum = sum(int(p.get("qty") or 1) for p in products)
        fee = parsed.get("shipping_fee")
        total = parsed.get("order_total")
        order_ref = parsed.get("order_ref") or ""
        fee_text = f"，运费 ¥{int(fee)}" if fee is not None else ""
        total_text = f"，合计 ¥{int(total)}" if total is not None else ""
        ref_text = f"注文番号 {order_ref}" if order_ref else "注文履歴"
        jan_n = sum(1 for p in products if (p.get("barcode") or "").strip())
        if jan_n == merged_n:
            jan_text = "；已从商品图文件名填入 JAN"
        elif jan_n:
            jan_text = f"；{jan_n}/{merged_n} 行已从商品图文件名填入 JAN"
        else:
            jan_text = "；订单页无 JAN"
        return {
            "kind": "list",
            "products": products,
            "message": (
                f"已从 アニメイト {ref_text}解析 {raw_n} 行，合并为 {merged_n} 种"
                f"（合计数量 {qty_sum}{fee_text}{total_text}{jan_text}），请核对后导入"
            ),
            "order_ref": order_ref,
            "shipping_fee": fee,
            "order_total": total,
        }

    # eeo.today（eeo Store）ご注文履歴詳細 — multi-line; mail body may include JAN.
    if is_eeo_order_detail_html(html):
        parsed = parse_eeo_order_detail_html(html)
        products = parsed.get("products") or []
        if not products:
            raise ValueError(
                "检测到 eeo.today（eeo Store）ご注文履歴詳細，但未能解析出商品。"
                "请确认复制的是マイページ「ご注文履歴詳細」整页源代码。"
            )
        for product in products:
            if not product.get("ip"):
                product["ip"] = _guess_ip(product.get("name") or "")
        raw_n = int(parsed.get("raw_line_count") or len(products))
        merged_n = len(products)
        qty_sum = sum(int(p.get("qty") or 1) for p in products)
        fee = parsed.get("shipping_fee")
        total = parsed.get("order_total")
        order_ref = parsed.get("order_ref") or ""
        fee_text = f"，运费 ¥{int(fee)}" if fee is not None else ""
        total_text = f"，合计 ¥{int(total)}" if total is not None else ""
        ref_text = f"注文番号 {order_ref}" if order_ref else "注文详情"
        jan_n = sum(1 for p in products if (p.get("barcode") or "").strip())
        jan_text = f"，已回填 JAN {jan_n} 种" if jan_n else "；主列表通常无 JAN（邮件正文有商品コード时可回填）"
        return {
            "kind": "list",
            "products": products,
            "message": (
                f"已从 eeo Store {ref_text}解析 {raw_n} 行，合并为 {merged_n} 种"
                f"（合计数量 {qty_sum}{fee_text}{total_text}{jan_text}），请核对后导入"
            ),
            "order_ref": order_ref,
            "shipping_fee": fee,
            "order_total": total,
        }

    # lafary.shop（LAFARY ONLINE）Shopify customers/order — multi-line; usually no JAN.
    if is_lafary_order_html(html):
        parsed = parse_lafary_order_html(html)
        products = parsed.get("products") or []
        if not products:
            raise ValueError(
                "检测到 lafary.shop（LAFARY ONLINE）注文详情，但未能解析出商品。"
                "请确认复制的是マイアカウント「注文 #…」整页源代码。"
            )
        for product in products:
            if not product.get("ip"):
                product["ip"] = _guess_ip(product.get("name") or "")
        raw_n = int(parsed.get("raw_line_count") or len(products))
        merged_n = len(products)
        qty_sum = sum(int(p.get("qty") or 1) for p in products)
        fee = parsed.get("shipping_fee")
        total = parsed.get("order_total")
        order_ref = parsed.get("order_ref") or ""
        fee_text = f"，运费 ¥{int(fee)}" if fee is not None else ""
        total_text = f"，合计 ¥{int(total)}" if total is not None else ""
        ref_text = f"注文 #{order_ref}" if order_ref else "注文详情"
        return {
            "kind": "list",
            "products": products,
            "message": (
                f"已从 LAFARY ONLINE {ref_text}解析 {raw_n} 行，合并为 {merged_n} 种"
                f"（合计数量 {qty_sum}{fee_text}{total_text}；订单页通常无 JAN），请核对后导入"
            ),
            "order_ref": order_ref,
            "shipping_fee": fee,
            "order_total": total,
        }

    # medicos-e-shop.net（MEDICOS ONLINE SHOP）購入履歴詳細 — multi-line; mail BOXJAN may fill JAN.
    if is_medicos_order_detail_html(html):
        parsed = parse_medicos_order_detail_html(html)
        products = parsed.get("products") or []
        if not products:
            raise ValueError(
                "检测到 medicos-e-shop.net（MEDICOS ONLINE SHOP）購入履歴詳細，但未能解析出商品。"
                "请确认复制的是マイページ「購入履歴詳細」整页源代码。"
            )
        for product in products:
            if not product.get("ip"):
                product["ip"] = _guess_ip(product.get("name") or "")
        raw_n = int(parsed.get("raw_line_count") or len(products))
        merged_n = len(products)
        qty_sum = sum(int(p.get("qty") or 1) for p in products)
        fee = parsed.get("shipping_fee")
        total = parsed.get("order_total")
        order_ref = parsed.get("order_ref") or ""
        fee_text = f"，运费 ¥{int(fee)}" if fee is not None else ""
        total_text = f"，合计 ¥{int(total)}" if total is not None else ""
        ref_text = f"注文番号 {order_ref}" if order_ref else "注文详情"
        jan_n = sum(1 for p in products if (p.get("barcode") or "").strip())
        jan_text = (
            f"，已回填 JAN {jan_n} 种"
            if jan_n
            else "；主列表通常无 JAN（邮件正文有 BOXJAN 时可回填）"
        )
        return {
            "kind": "list",
            "products": products,
            "message": (
                f"已从 MEDICOS ONLINE SHOP {ref_text}解析 {raw_n} 行，合并为 {merged_n} 种"
                f"（合计数量 {qty_sum}{fee_text}{total_text}{jan_text}），请核对后导入"
            ),
            "order_ref": order_ref,
            "shipping_fee": fee,
            "order_total": total,
        }

    # &mall（mitsui-shopping-park）注文履歴 — HTML / Elements / Network JSON。
    if looks_like_andmall_order_json(html) or is_andmall_order_history_html(html):
        products, source_kind = parse_andmall_order_payload(html)
        if source_kind == "json":
            raw_lines = parse_andmall_order_skus_json(html)
        else:
            raw_lines = parse_andmall_order_history_lines(html)
        if not products:
            raise ValueError(
                "检测到 &mall（mitsui-shopping-park）注文履歴，但未能解析出商品。"
                "请粘贴：① Elements 里加载后的列表 outerHTML，或 "
                "② Network 中 shop-order-skus 的 JSON 响应。"
                "（「查看网页源代码」点もっと見る后不会变，仍是首屏。）"
            )
        for product in products:
            if not product.get("ip"):
                product["ip"] = _guess_ip(product.get("name") or "")
        merged_n = len(products)
        raw_n = len(raw_lines)
        qty_sum = sum(int(p.get("qty") or 1) for p in products)
        shown, total = detect_andmall_page_counts(html)
        page_note = ""
        # Only warn when SSR/page counter says incomplete AND we still have few rows.
        if (
            source_kind == "html"
            and shown is not None
            and total is not None
            and shown < total
            and raw_n < total
        ):
            page_note = (
                f"；粘贴内容仅含 {shown}/{total} 件（「查看网页源代码」不含もっと見る结果）。"
                f"请改用：F12 → Elements 选中商品列表 → Copy outerHTML；"
                f"或 Network 打开 shop-order-skus → Copy response"
            )
        source_label = "JSON" if source_kind == "json" else "注文履歴"
        return {
            "kind": "list",
            "products": products,
            "message": (
                f"已从 &mall {source_label}解析 {raw_n} 行，合并为 {merged_n} 种"
                f"（合计数量 {qty_sum}）{page_note}，请核对后导入"
            ),
            "order_ref": "",
            "shipping_fee": None,
            "order_total": None,
        }

    # ZOZO 注文内容の詳細 — import as multi-line order (preferred over PDP parse).
    if is_zozo_order_detail_html(html):
        orders = parse_zozo_order_detail_html(html)
        if not orders or not orders[0].get("lines"):
            raise ValueError(
                "检测到 ZOZO 订单详情页，但未能解析出商品行。"
                "请确认复制的是「注文内容の詳細」整页源代码。"
            )
        order = orders[0]
        products = orders_to_scrape_products(orders)
        for product in products:
            if not product.get("ip"):
                product["ip"] = _guess_ip(product.get("name") or "")
        fee = order.get("shipping_fee")
        total = order.get("order_total")
        fee_text = f"，运费 ¥{int(fee)}" if fee is not None else ""
        total_text = f"，实付 ¥{int(total)}" if total is not None else ""
        return {
            "kind": "list",
            "products": products,
            "message": (
                f"已从 ZOZO 订单详情解析 {len(products)} 行"
                f"（注文番号 {order.get('order_ref')}{fee_text}{total_text}），请核对后导入"
            ),
            "order_ref": order.get("order_ref") or "",
            "shipping_fee": fee,
            "order_total": total,
        }

    if is_zozo_order_list_html(html):
        raise ValueError(
            "检测到 ZOZO 注文履歴列表页。请打开某一笔订单的「注文詳細・各種手続き」，"
            "再「查看网页源代码」全选复制粘贴（详情页含运费与分色明细）。"
        )

    page_hint = source_url or ""

    if html_looks_gone(html) and (
        is_zozo_url(page_hint) or "zozo.jp" in (html[:4000].lower())
    ):
        raise ValueError(gone_message(page_hint or "https://zozo.jp/"))

    # amnibus.com historyCard. The price beside the quantity is the tax-inclusive unit.
    from app.scrapers.amnibus import (
        is_amnibus_order_html,
        parse_amnibus_order_html,
    )

    if is_amnibus_order_html(html):
        parsed = parse_amnibus_order_html(html)
        if parsed.get("multi"):
            raise ValueError(
                "这段 HTML 里有多笔 amnibus 注文。"
                "请只粘贴一笔订单卡片（historyCard）。"
            )
        products = parsed.get("products") or []
        if not products:
            raise ValueError(
                "检测到 amnibus 订单卡片，但未能解析出商品。"
                "请确认复制的是一笔注文的 historyCard。"
            )
        for product in products:
            if not product.get("ip"):
                product["ip"] = _guess_ip(product.get("name") or "")
        qty_sum = sum(int(p.get("qty") or 1) for p in products)
        fee = parsed.get("shipping_fee")
        total = parsed.get("order_total")
        order_ref = parsed.get("order_ref") or ""
        fee_text = f"，运费 ¥{int(fee)}" if fee is not None else ""
        total_text = f"，合计 ¥{int(total)}" if total is not None else ""
        ref_text = f"注文番号 {order_ref}" if order_ref else "订单卡片"
        ship = products[0].get("expected_ship_at") or ""
        period = products[0].get("expected_ship_period") or ""
        period_label = {"early": "上旬", "mid": "中旬", "late": "下旬"}.get(period, "")
        ship_text = f"，お届け予定 {ship} {period_label}".rstrip() if ship else ""
        return {
            "kind": "list",
            "products": products,
            "message": (
                f"已从 amnibus {ref_text}解析 {len(products)} 种"
                f"（合计数量 {qty_sum}{fee_text}{total_text}；"
                f"单价为税込，无标价的景品按 0，订单页无 JAN{ship_text}），请核对后导入"
            ),
            "order_ref": order_ref,
            "shipping_fee": fee,
            "order_total": total,
        }

    # movic.jp 購入履歴詳細. Line 合計 is subtotal; 手数料 is not shipping.
    from app.scrapers.movic import (
        is_movic_order_detail_html,
        parse_movic_order_detail_html,
    )

    if is_movic_order_detail_html(html):
        parsed = parse_movic_order_detail_html(html)
        products = parsed.get("products") or []
        if not products:
            raise ValueError(
                "检测到 購入履歴詳細（ムービック / カドスト），但未能解析出商品。"
                "请确认复制的是单笔「購入履歴詳細」整页源代码。"
                "購入履歴列表没有数量和单价。"
            )
        for product in products:
            if not product.get("ip"):
                product["ip"] = _guess_ip(product.get("name") or "")
        qty_sum = sum(int(p.get("qty") or 1) for p in products)
        fee = parsed.get("shipping_fee")
        total = parsed.get("order_total")
        handling = parsed.get("handling_fee")
        order_ref = parsed.get("order_ref") or ""
        fee_text = f"，运费 ¥{int(fee)}" if fee is not None else ""
        total_text = f"，合计 ¥{int(total)}" if total is not None else ""
        handling_text = (
            f"，手续费 ¥{int(handling)}"
            if handling not in (None, 0)
            else ""
        )
        shop = (products[0].get("shop") or "") if products else ""
        store_label = (
            "カドスト" if "kadokawa" in shop
            else "TOHO ENTERTAINMENT ONLINE" if "tohoentertainment" in shop
            else "ムービック"
        )
        ref_label = "注文コード" if "kadokawa" in shop else "オーダーＩＤ"
        ref_text = f"{ref_label} {order_ref}" if order_ref else "購入履歴詳細"
        jan_before = sum(1 for product in products if product.get("barcode"))
        image_n = await _fill_ecbeing_goods_images(products)
        image_text = f"，已从商品页补 {image_n} 张主图" if image_n else ""
        jan_n = sum(1 for product in products if product.get("barcode"))
        jan_text = (
            f"{jan_n} 行已从13位商品代码填入 JAN"
            if jan_n and not jan_before
            else (f"{jan_n} 行 JAN（{jan_before} 行来自订单页，其余从商品页补）" if jan_n else "订单页无 JAN")
        )
        return {
            "kind": "list",
            "products": products,
            "message": (
                f"已从 {store_label} {ref_text}解析 {len(products)} 种"
                f"（合计数量 {qty_sum}{fee_text}{handling_text}{total_text}；"
                f"单价为行合计÷数量，税込，{jan_text}{image_text}），请核对后导入"
            ),
            "order_ref": order_ref,
            "shipping_fee": fee,
            "order_total": total,
        }

    # Yahoo!ショッピング 注文履歴詳細. Unit price is tax-inclusive; options do not merge.
    from app.scrapers.yahoo_shopping import (
        is_yahoo_shopping_order_html,
        parse_yahoo_shopping_order_html,
    )

    if is_yahoo_shopping_order_html(html):
        parsed = parse_yahoo_shopping_order_html(html)
        products = parsed.get("products") or []
        if not products:
            raise ValueError(
                "检测到 Yahoo!ショッピング 注文履歴詳細，但未能解析出商品。"
                "请确认复制的是已登录的「注文履歴詳細」整页源代码。"
            )
        for product in products:
            if not product.get("ip"):
                product["ip"] = _guess_ip(product.get("name") or "")
        qty_sum = sum(int(p.get("qty") or 1) for p in products)
        fee = parsed.get("shipping_fee")
        total = parsed.get("order_total")
        order_ref = parsed.get("order_ref") or ""
        store_name = parsed.get("store_name") or parsed.get("shop") or ""
        fee_text = f"，运费 ¥{int(fee)}" if fee is not None else ""
        total_text = f"，合计 ¥{int(total)}" if total is not None else ""
        ref_text = f"注文番号 {order_ref}" if order_ref else "注文详情"
        store_text = f"{store_name} " if store_name else ""
        return {
            "kind": "list",
            "products": products,
            "message": (
                f"已从 Yahoo!ショッピング {store_text}{ref_text}解析 {len(products)} 种"
                f"（合计数量 {qty_sum}{fee_text}{total_text}；单价为税込，订单页无 JAN），请核对后导入"
            ),
            "order_ref": order_ref,
            "shipping_fee": fee,
            "order_total": total,
        }

    # PONYCANYON STORE 注文情報詳細（商品番号 P… / 単価 / 数量、画像・リンク・JAN は無し）.
    from app.scrapers.ponycanyon import is_ponycanyon_order_html, parse_ponycanyon_order_html

    if is_ponycanyon_order_html(html):
        parsed = parse_ponycanyon_order_html(html)
        products = parsed.get("products") or []
        if not products:
            raise ValueError("检测到 PONYCANYON 注文详情，但未能解析出商品。请确认复制的是整页源代码。")
        for product in products:
            if not product.get("ip"):
                product["ip"] = _guess_ip(product.get("name") or "")
        qty_sum = sum(int(p.get("qty") or 1) for p in products)
        return {
            "kind": "list",
            "products": products,
            "order_ref": parsed.get("order_ref") or "",
            "shipping_fee": parsed.get("shipping_fee"),
            "message": (
                f"已从 PONYCANYON STORE 注文番号 {parsed.get('order_ref') or '?'} 解析 {len(products)} 种"
                f"（合计数量 {qty_sum}，商品合计 ¥{int(parsed.get('items_total') or 0)}，送料 ¥{int(parsed.get('shipping_fee') or 0)}，"
                f"注文合计 ¥{int(parsed.get('order_total') or 0)}；页面无商品图和链接，无 JAN），请核对后导入"
            ),
        }

    # EDITH ONLINE 注文履歴（一覧ページ）：商品金額 / 数量、画像あり、リンク・JAN なし.
    from app.scrapers.edith import is_edith_order_html, parse_edith_order_html

    if is_edith_order_html(html):
        parsed = parse_edith_order_html(html)
        products = parsed.get("products") or []
        if not products:
            raise ValueError("检测到 EDITH ONLINE 注文履歴，但未能解析出商品。请确认复制的是整页源代码。")
        for product in products:
            if not product.get("ip"):
                product["ip"] = _guess_ip(product.get("name") or "")
        qty_sum = sum(int(p.get("qty") or 1) for p in products)
        return {
            "kind": "list",
            "products": products,
            "order_ref": parsed.get("order_ref") or "",
            "shipping_fee": parsed.get("shipping_fee"),
            "message": (
                f"已从 EDITH ONLINE 注文番号 {parsed.get('order_ref') or '?'} 解析 {len(products)} 种"
                f"（合计数量 {qty_sum}，商品合计 ¥{int(parsed.get('items_total') or 0)}，注文合计 ¥{int(parsed.get('order_total') or 0)}；"
                "特典（抽选特典）未计入；订单页无 JAN 和商品链接）请核对后导入"
            ),
        }

    # camos store（Shopify）注文詳細：数量 / 単価 / 小計 / 送料.
    from app.scrapers.camos import is_camos_order_html, parse_camos_order_html

    if is_camos_order_html(html):
        parsed = parse_camos_order_html(html)
        products = parsed.get("products") or []
        if not products:
            raise ValueError("检测到 camos store 注文详情，但未能解析出商品。请确认复制的是整页源代码。")
        for product in products:
            if not product.get("ip"):
                product["ip"] = _guess_ip(product.get("name") or "")
        qty_sum = sum(int(p.get("qty") or 1) for p in products)
        return {
            "kind": "list",
            "products": products,
            "order_ref": parsed.get("order_ref") or "",
            "shipping_fee": parsed.get("shipping_fee"),
            "message": (
                f"已从 camos store 注文 #{parsed.get('order_ref') or '?'} 解析 {len(products)} 种"
                f"（合计数量 {qty_sum}，小计 ¥{int(parsed.get('items_total') or 0)}，送料 ¥{int(parsed.get('shipping_fee') or 0)}；单价为税込，订单页无 JAN）"
                "，请核对后导入"
            ),
        }

    # HMV&BOOKS online ご注文のまとめ / ご注文内容詳細（配送料・合計は页面に無い）.
    from app.scrapers.hmv_order import is_hmv_order_summary_html, parse_hmv_order_summary_html

    if is_hmv_order_summary_html(html):
        parsed = parse_hmv_order_summary_html(html)
        products = parsed.get("products") or []
        if not products:
            raise ValueError("检测到 HMV&BOOKS 注文内容，但未能解析出商品。请确认复制的是整页源代码。")
        for product in products:
            if not product.get("ip"):
                product["ip"] = _guess_ip(product.get("name") or "")
        qty_sum = sum(int(p.get("qty") or 1) for p in products)
        ref_text = f"注文番号 {parsed['order_ref']} " if parsed.get("order_ref") else ""
        return {
            "kind": "list",
            "products": products,
            "order_ref": parsed.get("order_ref") or "",
            "message": (
                f"已从 HMV&BOOKS {ref_text}解析 {len(products)} 种（合计数量 {qty_sum}；"
                "单价取「金額」一列，页面没有运费和合计，请自行核对；订单页无 JAN），请核对后导入"
            ),
        }

    # ホビーストック 注文内容（注文ID / 数量 / 価格（税込）、画像と商品リンク付き）.
    from app.scrapers.hobbystock import is_hobbystock_order_html, parse_hobbystock_order_html

    if is_hobbystock_order_html(html):
        parsed = parse_hobbystock_order_html(html)
        products = parsed.get("products") or []
        if not products:
            raise ValueError("检测到 ホビーストック 注文内容，但未能解析出商品。请确认复制的是整页源代码。")
        for product in products:
            if not product.get("ip"):
                product["ip"] = _guess_ip(product.get("name") or "")
        qty_sum = sum(int(p.get("qty") or 1) for p in products)
        ref_text = f"注文ID {parsed['order_ref']} " if parsed.get("order_ref") else ""
        status_text = f"（页面状态：{parsed['status']}）" if parsed.get("status") else ""
        return {
            "kind": "list",
            "products": products,
            "order_ref": parsed.get("order_ref") or "",
            "shipping_fee": parsed.get("shipping_fee"),
            "message": (
                f"已从 ホビーストック {ref_text}解析 {len(products)} 种"
                f"（合计数量 {qty_sum}，配送料 ¥{int(parsed.get('shipping_fee') or 0)}，"
                f"商品合计 ¥{int(parsed.get('items_total') or 0)}；单价为价格（税込），订单页无 JAN）{status_text}，请核对后导入"
            ),
        }

    # WEGO ONLINE STORE 注文詳細（Shopify テーマ、日文ラベル）.
    from app.scrapers.wego import is_wego_order_html, parse_wego_order_html

    if is_wego_order_html(html):
        parsed = parse_wego_order_html(html)
        products = parsed.get("products") or []
        if not products:
            raise ValueError("检测到 WEGO ONLINE STORE 注文详情，但未能解析出商品。请确认复制的是整页源代码。")
        for product in products:
            if not product.get("ip"):
                product["ip"] = _guess_ip(product.get("name") or "")
        qty_sum = sum(int(p.get("qty") or 1) for p in products)
        refund_text = (
            f"；⚠ 此订单已退款（返金済み ¥{int(parsed.get('refunded_total') or 0)}），注文合计显示 ¥{int(parsed.get('order_total') or 0)}，请确认是否还要入库"
            if parsed.get("refunded")
            else ""
        )
        ref_text = f"注文 #{parsed['order_ref']} " if parsed.get("order_ref") else ""
        return {
            "kind": "list",
            "products": products,
            "order_ref": parsed.get("order_ref") or "",
            "shipping_fee": parsed.get("shipping_fee"),
            "message": (
                f"已从 WEGO ONLINE STORE {ref_text}解析 {len(products)} 种"
                f"（合计数量 {qty_sum}，商品金额 ¥{int(parsed.get('items_total') or 0)}，单价为页面显示的税込价，订单页无 JAN）{refund_text}，请核对后导入"
            ),
        }

    # Shopify new customer accounts: rendered 注文アイテム rows. View-source has no lines.
    from app.scrapers.shopify_account import (
        is_shopify_customer_order_html,
        parse_shopify_customer_order_html,
    )

    from app.scrapers.shopify_theme_order import (
        is_shopify_theme_order_html,
        parse_shopify_theme_order_html,
    )

    from app.scrapers.pbandai_order import is_pbandai_order_html, parse_pbandai_order_html

    if is_pbandai_order_html(html):
        parsed = parse_pbandai_order_html(html)
        products = parsed.get("products") or []
        if products:
            for product in products:
                if not product.get("ip"):
                    product["ip"] = _guess_ip(product.get("name") or "")
            fee = parsed.get("shipping_fee")
            total = parsed.get("order_total")
            return {
                "kind": "list",
                "products": products,
                "message": (
                    f"已从プレミアムバンダイ 注文番号 {parsed.get('order_ref') or '?'} 解析 {len(products)} 种"
                    f"（合计数量 {sum(int(p.get('qty') or 1) for p in products)}"
                    + (f"，运费 ¥{int(fee)}" if fee is not None else "")
                    + (f"，合计 ¥{int(total)}" if total is not None else "")
                    + "，单价为税込）"
                    + ("。注意：这页被浏览器翻译过，品名是机翻中文，建议关掉翻译重新保存，或导入后改回日文名" if parsed.get("translated") else "")
                    + "。请核对后导入"
                ),
                "order_ref": parsed.get("order_ref") or "",
                "shipping_fee": fee,
                "order_total": total,
            }

    if is_shopify_theme_order_html(html):
        parsed = parse_shopify_theme_order_html(html)
        products = parsed.get("products") or []
        if products:
            for product in products:
                if not product.get("ip"):
                    product["ip"] = _guess_ip(product.get("name") or "")
            qty_sum = sum(int(p.get("qty") or 1) for p in products)
            fee = parsed.get("shipping_fee")
            total = parsed.get("order_total")
            shop = products[0].get("shop") or "Shopify"
            tax_note = "，单价已按消費税折成税込" if parsed.get("tax_factor", 1.0) != 1.0 else ""
            return {
                "kind": "list",
                "products": products,
                "message": (
                    f"已从 {shop} 注文 #{parsed.get('order_ref') or '?'} 解析 {len(products)} 种（合计数量 {qty_sum}"
                    + (f"，运费 ¥{int(fee)}" if fee is not None else "")
                    + (f"，合计 ¥{int(total)}" if total is not None else "")
                    + (f"，追跡番号 {parsed['tracking_no']}" if parsed.get("tracking_no") else "")
                    + f"{tax_note}），请核对后导入"
                ),
                "order_ref": parsed.get("order_ref") or "",
                "shipping_fee": fee,
                "order_total": total,
            }

    if is_shopify_customer_order_html(html):
        parsed = parse_shopify_customer_order_html(html)
        products = parsed.get("products") or []
        if not products:
            raise ValueError(
                "检测到 Shopify 顾客订单页的注文アイテム，但未能解析出商品。"
                "请在订单页检查元素，复制包含「注文アイテム」和「注文合計」的已渲染 HTML。"
                "查看网页源代码只有空的 #app，解析不出商品。"
            )
        for product in products:
            if not product.get("ip"):
                product["ip"] = _guess_ip(product.get("name") or "")
        qty_sum = sum(int(p.get("qty") or 1) for p in products)
        fee = parsed.get("shipping_fee")
        total = parsed.get("order_total")
        order_ref = parsed.get("order_ref") or ""
        shop = parsed.get("shop") or ""
        fee_text = f"，运费 ¥{int(fee)}" if fee is not None else ""
        total_text = f"，合计 ¥{int(total)}" if total is not None else ""
        ref_text = f"注文 ({order_ref})" if order_ref else "注文详情"
        shop_text = f"{shop} " if shop else ""
        shop_hint = "" if shop else "；片段里没有店铺域名，请手填店铺"
        return {
            "kind": "list",
            "products": products,
            "order_ref": order_ref,
            "shipping_fee": fee,
            "message": (
                f"已从 Shopify 顾客订单 {shop_text}{ref_text}解析 {len(products)} 种"
                f"（合计数量 {qty_sum}{fee_text}{total_text}；单价为税込{shop_hint}），请核对后导入"
            ),
            "order_ref": order_ref,
            "shipping_fee": fee,
            "order_total": total,
        }

    # online.aniplex.co.jp Order-Details. 単価 is tax-inclusive; line 合計 is not the unit.
    from app.scrapers.aniplex import (
        is_aniplex_order_html,
        parse_aniplex_order_html,
    )

    if is_aniplex_order_html(html):
        parsed = parse_aniplex_order_html(html)
        if parsed.get("multi"):
            raise ValueError(
                "这段 HTML 里有多笔 Aniplex 注文。"
                "请只粘贴一笔「注文詳細」整页源代码。"
            )
        products = parsed.get("products") or []
        if not products:
            raise ValueError(
                "检测到 Aniplex 注文詳細，但未能解析出商品。"
                "请确认复制的是单笔注文详情整页源代码。"
            )
        for product in products:
            if not product.get("ip"):
                product["ip"] = _guess_ip(product.get("name") or "")
        qty_sum = sum(int(p.get("qty") or 1) for p in products)
        fee = parsed.get("shipping_fee")
        total = parsed.get("order_total")
        order_ref = parsed.get("order_ref") or ""
        fee_text = f"，运费 ¥{int(fee)}" if fee is not None else ""
        total_text = f"，合计 ¥{int(total)}" if total is not None else ""
        ref_text = f"注文番号 {order_ref}" if order_ref else "注文详情"
        ship = products[0].get("expected_ship_at") or ""
        ship_text = f"，お届け予定 {ship}" if ship else ""
        return {
            "kind": "list",
            "products": products,
            "message": (
                f"已从 online.aniplex.co.jp {ref_text}解析 {len(products)} 种"
                f"（合计数量 {qty_sum}{fee_text}{total_text}；"
                f"单价为税込，订单页无 JAN{ship_text}），请核对后导入"
            ),
            "order_ref": order_ref,
            "shipping_fee": fee,
            "order_total": total,
        }

    # BASE dynamic_receipts. Unit column is tax-inclusive. Variations stay separate.
    from app.scrapers.thebase import (
        is_thebase_receipt_html,
        parse_thebase_receipt_html,
    )

    if is_thebase_receipt_html(html):
        parsed = parse_thebase_receipt_html(html)
        products = parsed.get("products") or []
        if not products:
            raise ValueError(
                "检测到 BASE 购买确认页，但未能解析出商品。"
                "请确认复制的是「ご注文情報照会」整页源代码。"
            )
        for product in products:
            if not product.get("ip"):
                product["ip"] = _guess_ip(product.get("name") or "")
        qty_sum = sum(int(p.get("qty") or 1) for p in products)
        fee = parsed.get("shipping_fee")
        total = parsed.get("order_total")
        order_ref = parsed.get("order_ref") or ""
        shop = parsed.get("shop") or ""
        fee_text = f"，运费 ¥{int(fee)}" if fee is not None else ""
        total_text = f"，合计 ¥{int(total)}" if total is not None else ""
        ref_text = f"注文ID {order_ref}" if order_ref else "购买确认页"
        shop_text = f"{shop} " if shop else ""
        return {
            "kind": "list",
            "products": products,
            "message": (
                f"已从 BASE {shop_text}{ref_text}解析 {len(products)} 种"
                f"（合计数量 {qty_sum}{fee_text}{total_text}；"
                f"单价为税込，同链接不同规格分开，订单页无 JAN），请核对后导入"
            ),
            "order_ref": order_ref,
            "shipping_fee": fee,
            "order_total": total,
        }

    # 不是订单页：按商品页或列表页读，规则和直接抓链接一样
    return await read_pasted_page(html, source_url)


async def scrape_url(url: str) -> dict[str, Any]:
    """
    Always returns a product list so every URL uses batch-import UI.
    """
    from app.scrapers.page import clear_past_ship
    from app.scrapers.page_status import clean_link

    result = await _scrape_link(clean_link(url))
    clear_past_ship(result["products"])
    return result


async def _scrape_link(url: str) -> dict[str, Any]:
    from app.scrapers.page import open_page, product_result, read_whole_page
    from app.scrapers.page_status import member_page_message
    from app.scrapers.product_links import is_known_shop, product_id_in_link
    from app.scrapers.ufotable import is_ufotable_product_url, scrape_ufotable_product
    from app.scrapers.yostar import is_yostar_url, scrape_yostar_product

    if is_yostar_url(url) and "/products/detail/" in urlparse(url).path:
        products = await scrape_yostar_product(url)
        if products:
            return product_result(products, url)
        raise ValueError(
            "Yostar OFFICIAL SHOP 商品 API 抓取失败。"
            "请确认链接形如 https://shop.yostar.co.jp/products/detail/{id}，或改贴 Network 中 product/detail JSON。"
        )

    member_page = member_page_message(url)
    if member_page:
        raise ValueError(member_page)

    async with httpx.AsyncClient(headers=HEADERS, event_hooks=PUBLIC_SITES_ONLY) as client:
        if is_ufotable_product_url(url):
            products = await scrape_ufotable_product(client, url)
            if products:
                return product_result(products, url)

        # 商品链接的写法已知的店都不是 Shopify，不用先试商品接口
        if not (is_known_shop(url) or product_id_in_link(url)):
            found = await _scrape_shopify(client, url)
            if found:
                return found

        html, final_url = await open_page(client, url)
        return await read_whole_page(client, html, final_url)
