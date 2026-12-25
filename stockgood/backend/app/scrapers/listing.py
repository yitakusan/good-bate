"""列表页（分类、作品、搜索结果）→ 这一页上的全部商品。

Shopify 的系列页走商品接口（preview.py），能带出款式和条码；它的搜索结果页、专题页没有接口，
和其他系统的列表页一样在这里读网页。不按店写规则：

1. 用各系统固定的商品链接写法（product_links.py）找出页面上所有商品链接；
2. 每个商品取「只含它自己」的最大一块当作它的卡片；
3. 放在同一种容器里、带价格的卡片最多的那一组才是列表本身，侧栏、页脚、最近浏览不要。
   卖完后不写价格、只写「SOLD OUT」的店，整页都卖完时按这个标记认；
   一个列表分成几段时（プレミアムバンダイ 的新着按日期分），各段都要；
4. 从卡片里读品名、税込价、图片、发售时间。

只读这一页，不自动翻页。
"""

from __future__ import annotations

import re
from collections import Counter
from copy import copy
from typing import Any, Callable, Iterator, Optional
from urllib.parse import urljoin

from bs4 import BeautifulSoup, Tag

from app.scrapers.dolk import parse_dolk_list
from app.scrapers.jan import extract_jan_from_labeled_text, jan_from_code, jan_in_image
from app.scrapers.preview import (
    PRICE_RE,
    _clean_product_name,
    _display_price,
    _extract_release_from_text,
    _guess_product_ip,
    _is_generic_site_image,
    _json_ld_nodes,
    _json_ld_products,
    _meta,
    _normalize_image_url,
    _page_heading,
    _product_dict,
)
from app.scrapers.product_links import (
    clean_product_url,
    is_known_shop,
    product_id_in_link,
    shop_host,
    shopify_handle,
)
from app.scrapers.storegk import makeshop_shop_in
from app.scrapers.zozo import parse_zozo_list

LIST_LIMIT = 300

# 卡片外面这几层只是排版，再往外的容器才说明它属于哪个列表
_ROW_TAGS = {"a", "li", "tr", "td", "th", "tbody", "thead", "dl", "dt", "dd"}
_OUTSIDE_TAGS = ("header", "footer", "nav", "aside")
_FOOTER_IDS = re.compile(r"^foot(?:er)?$", re.I)  # 页脚写成 <div id="Foot"> 的店（DOLK）
_SIDE_RE = re.compile(r"viewed|history|checked|recent", re.I)

# 「artist-name」「category-name」是作品名和分类，不是品名（ティームストア、VICTOR）
_NAME_CLASS_RE = re.compile(r"(?<!artist-)(?<!category-)(?:name|title|ttl)", re.I)
# 品名里本来就有「|」的店：「#7 | VICTOR ONLINE STORE限定セット | CD＋Tシャツ」。别的店「|」后面是店名
_BAR_IN_NAMES = ("victor-store.jp",)
_IMAGE_TAGS = ("img", "st-lazy-image")  # 后一个是 STORES 自己的标签
_IMAGE_ATTRS = ("data-src", "data-original", "data-lazy", "data-lazy-src", "src")
# src 是一张空图，商品图写成背景（VICTOR）
_BACKGROUND_RE = re.compile(r"background-image:\s*url\(\s*['\"]?([^'\")]+)")
_PLACEHOLDER_RE = re.compile(
    r"loading|spacer|blank(?!et)|dummy|noimage|no_image|/img/(?:sys|category)/|/icons?[/_]|/new\.\w+|\.svg|^data:",
    re.I,
)
_TEMPLATE_RE = re.compile(r"(</?)template\b", re.I)
_LABEL_RE = re.compile(
    r"NEW|予約|再販|在庫|カート|詳細|もっと見る|すべて見る|お気に入り|SOLD|店舗受取", re.I
)
# 特典名和活动名，class 里也有 title、ttl，写在品名前面（メロンブックス）
_BADGES = ".privilege_title, .item-ttl.pop"
# 打折前的价格
_OLD_PRICES = (
    "del, s, strike, .original_price, .org-price, [class*='compare' i], [class*='strike' i]"
)
# 价格、按钮、状态这类短文字不是品名
_NOT_NAME_RE = re.compile(
    rf"^[\s¥￥\d,.%()（）円]*$|^(?:{_LABEL_RE.pattern}).{{0,8}}$|^.{{0,8}}\d+\s*[%％]\s*OFF$", re.I
)
_SOLD_OUT_RE = re.compile(
    r"sold\s*out|売り?切れ|品切れ?|完売|在庫(?:なし|切れ)|販売終了|商品入荷待ち", re.I
)
# 几个款式价格不同：「550円 - 4,400円(税込)」
_PRICE_RANGE_RE = re.compile(r"([\d,]+)\s*円\s*[-~〜～]\s*[\d,]+\s*円")
# 有的店把库存、价格和品名写在同一个标签里
_NAME_TAIL_RE = re.compile(r"\s*(?:在庫\s*[◎○△×]|(?:特別|販売|通常)?価格|[¥￥]\s*\d|\d[\d,]*\s*円).*$", re.S)


def _product_anchors(soup: BeautifulSoup, page_url: str) -> dict[str, list[Tag]]:
    host = shop_host(page_url)
    found: dict[str, list[Tag]] = {}
    for anchor in soup.find_all("a", href=True):
        url = urljoin(page_url, str(anchor["href"]))
        # 搜索页有的在子域名上（search.p-bandai.jp），商品在主域名上
        if shop_host(url) != host and not host.endswith(f".{shop_host(url)}"):
            continue
        product_id = product_id_in_link(url) or shopify_handle(url)
        if (
            product_id
            and not anchor.find_parent(_OUTSIDE_TAGS)
            and not anchor.find_parent(id=_FOOTER_IDS)
        ):
            found.setdefault(product_id, []).append(anchor)
    return found


def _cards(anchors: dict[str, list[Tag]]) -> Iterator[tuple[str, Tag]]:
    """从每个商品链接往上找，直到再往上就会包含别的商品为止。"""
    ids_under: dict[int, set[str]] = {}
    for product_id, tags in anchors.items():
        for tag in tags:
            for node in (tag, *tag.parents):
                ids_under.setdefault(id(node), set()).add(product_id)
    seen: set[int] = set()
    for product_id, tags in anchors.items():
        for tag in tags:
            card = tag
            while card.parent is not None and len(ids_under[id(card.parent)]) == 1:
                card = card.parent
            if id(card) not in seen:
                seen.add(id(card))
                yield product_id, card


def _container(card: Tag) -> Optional[Tag]:
    node = card.parent
    while node is not None and node.name in _ROW_TAGS:
        node = node.parent
    return node


def _main_cards(anchors: dict[str, list[Tag]]) -> list[tuple[str, Tag]]:
    groups: dict[tuple[str, ...], list[tuple[str, Tag]]] = {}
    for product_id, card in _cards(anchors):
        box = _container(card)
        if box is None:
            continue
        key = (box.name, *sorted(box.get("class") or []))
        if not _SIDE_RE.search(" ".join(key)):
            groups.setdefault(key, []).append((product_id, card))

    def count(key: tuple[str, ...], shows: Callable[[str], Any]) -> int:
        return len({pid for pid, card in groups[key] if shows(card.get_text(" ", strip=True))})

    best = max(groups, key=lambda key: count(key, _display_price), default=None)
    if best is not None and not count(best, _display_price):
        # 整页都卖完了，写价格的地方只写着「SOLD OUT」（一迅社）
        best = max(groups, key=lambda key: count(key, _SOLD_OUT_RE.search))
        if not count(best, _SOLD_OUT_RE.search):
            return []
    # 只有一件有价格时，其他的是卖完后不写价格的（STORES）
    if best is None or len({pid for pid, _ in groups[best]}) < 2:
        return []

    def parents(key: tuple[str, ...]) -> set[int]:
        return {id(_container(card).parent) for _, card in groups[key]}

    def same_list(key: tuple[str, ...]) -> bool:
        """就是这个列表，或它的另一段：并排放着，标签相同，class 有共同的。"""
        if key == best:
            return True
        alike = key[0] == best[0] and set(key[1:]) & set(best[1:])
        return bool(alike and parents(key) & parents(best))

    return [item for key, group in groups.items() if same_list(key) for item in group]


def _card_name(card: Tag, own_links: list[Tag], clean: Callable[[str], str]) -> str:
    # 店名、厂商那一格的 class 也带「name」（LIFETUNES MALL），但里面没有商品链接，排在后面
    linked = {id(node) for a in own_links for node in (a, *a.parents, *a.descendants)}
    named = sorted(card.find_all(class_=_NAME_CLASS_RE), key=lambda tag: id(tag) not in linked)
    tags = [*named, *own_links]
    texts = [tag.get_text(" ", strip=True) for tag in tags]
    texts += [str(link.get("title") or "") for link in own_links]
    alts = [str(img.get("alt") or "") for img in card.find_all(_IMAGE_TAGS)]
    names = [clean(re.sub(r"\s+", " ", text)) for text in texts + alts]
    alts = names[len(texts) :]
    # 先挑只有品名的，都带价格时再把后面的价格去掉。
    # 链接文字和图片说明一样时整个都是品名，里面的「0円販売」不是价格（ドルフィー）
    whole = [n for n in names[: len(texts)] if n in alts or not PRICE_RE.search(n)]
    whole += [n for n in alts if not PRICE_RE.search(n)]
    names = whole + [_NAME_TAIL_RE.sub("", n) for n in names]
    names = [n for n in names if len(n) >= 2 and not _NOT_NAME_RE.search(n)]
    # 「再販：…」这样以状态开头的、「うちわ」这样很短的，没有别的可选时才用
    name = min(names, key=lambda n: (len(n) < 4, bool(_LABEL_RE.match(n))), default="")
    # 品名前面多写了厂商或作品名（Bic Camera、CyStore），图片说明里只有品名
    return next((alt for alt in alts if len(alt) >= 8 and name.endswith(f" {alt}")), name)


def _card_image(card: Tag, own_links: list[Tag], page_url: str) -> str:
    # 链接里面的图是商品图，外面的常常是「予約」「限定」这类小图标
    for img in [img for box in (*own_links, card) for img in box.find_all(_IMAGE_TAGS)]:
        background = _BACKGROUND_RE.findall(str(img.get("style") or ""))
        for src in background + [str(img.get(attr) or "").strip() for attr in _IMAGE_ATTRS]:
            if src and not _PLACEHOLDER_RE.search(src) and not _is_generic_site_image(src):
                # Shopify 的图片宽度由脚本填
                return _normalize_image_url(src.replace("{width}", "600"), page_url)
    return ""


def _card_price(card: Tag) -> Optional[float]:
    """打折的商品旁边还写着原价，取现在的价格。"""
    current = copy(card)
    for tag in current.select(_OLD_PRICES):
        tag.decompose()
    # 几个款式价格不同时取开始的那个，和只写「550円～」的店一样
    price = _display_price(_PRICE_RANGE_RE.sub(r"\1円", current.get_text(" ", strip=True)))
    return price if price is not None else _display_price(card.get_text(" ", strip=True))


def _card_release(name: str, card: Tag) -> Optional[str]:
    text = card.get_text("\n", strip=True)
    found = _extract_release_from_text(f"{name}\n{text}")
    if found:
        return found
    # 角川有的卡片只写「2027年3月31日」，前后没有「発売」
    dates = re.findall(r"^(20\d\d)年(\d{1,2})月(\d{1,2})日$", text, re.M)
    return "{}-{:0>2}-{:0>2}".format(*dates[0]) if len(dates) == 1 else None


def _from_cards(soup: BeautifulSoup, page_url: str) -> tuple[list[dict[str, Any]], int]:
    for badge in soup.select(_BADGES):
        badge.decompose()
    anchors = _product_anchors(soup, page_url)
    heading = _page_heading(soup)
    clean = str.strip if shop_host(page_url) in _BAR_IN_NAMES else _clean_product_name
    rows: dict[str, dict[str, Any]] = {}
    image_jans: dict[str, str] = {}
    unnamed: set[str] = set()
    cards = _main_cards(anchors)
    with_text = {id(_container(card)) for _, card in cards if card.get_text(strip=True)}
    for product_id, card in cards:
        if product_id in rows or len(rows) >= LIST_LIMIT:
            continue
        links = [a for a in anchors[product_id] if a is card or card in a.parents]
        name = _card_name(card, links, clean)
        if not name:
            unnamed.add(product_id)
            continue
        if id(_container(card)) not in with_text:
            # 整栏只有图片，是顶部的轮播广告（京アニショップ），图片说明不是品名
            continue
        text = card.get_text(" ", strip=True)
        image_url = _card_image(card, links, page_url)
        image_jans[product_id] = jan_in_image(image_url)
        rows[product_id] = _product_dict(
            name=name,
            source_url=clean_product_url(urljoin(page_url, str(anchors[product_id][0]["href"]))),
            unit_cost=_card_price(card),
            image_url=image_url,
            ip=_guess_product_ip(name, heading),
            barcode=jan_from_code(product_id) or extract_jan_from_labeled_text(text) or "",
            release_date=_card_release(name, card),
        )
        rows[product_id]["sold_out"] = bool(_SOLD_OUT_RE.search(text))
    used = Counter(image_jans.values())
    for product_id, row in rows.items():
        # 几个尺码共用一张图时（JUMP SHOP），文件名是其中一件的条码，分不出是哪一件
        if not row["barcode"] and used[image_jans[product_id]] == 1:
            row["barcode"] = image_jans[product_id]
    return list(rows.values()), len(unnamed - rows.keys())


def is_series_page(soup: BeautifulSoup) -> bool:
    """链接像商品页，其实是系列页：结构化数据里只有一份商品清单（Yahoo!ショッピング）。"""
    listed = [
        entry["item"]
        for node in _json_ld_nodes(soup, "itemlist")
        for entry in node.get("itemListElement") or []
        if isinstance(entry, dict)
        and isinstance(entry.get("item"), dict)
        and str(entry["item"].get("@type")).lower() == "product"
    ]
    return len(listed) >= 2 and len(listed) == len(_json_ld_products(soup))


def _guess_page_url(soup: BeautifulSoup, html: str) -> str:
    """粘贴的列表页没写自己的网址时，用页面里指向最多的商品链接所在的网站。

    MakeShop 的店站内链接都不带域名，从图片服务器上的店铺编号认。
    animate、プレミアムバンダイ 的商品链接不带域名，看导航里的完整链接指向哪家认识的店。
    """
    links = [str(a["href"]) for a in soup.find_all("a", href=re.compile("^https?://"))]
    products = Counter(urljoin(link, "/") for link in links if product_id_in_link(link))
    if products:
        return products.most_common(1)[0][0]
    shop = makeshop_shop_in(html) if "makeshop" in html.lower() else None
    if shop:
        return shop["base"]
    # 指向自己以外的网站的链接也可能更多（ZUTOMAYO MART 的公式サイト）
    for site, count in Counter(urljoin(link, "/") for link in links).most_common():
        if count >= 5 and is_known_shop(site):
            return site
    site = f"https://{_meta(soup, 'twitter:domain')}/"  # ティームストア
    return site if is_known_shop(site) else ""


def parse_listing_html(html: str, page_url: str = "") -> tuple[list[dict[str, Any]], int]:
    """→ (商品, 有链接但源代码里没写品名的件数)。"""
    soup = BeautifulSoup(html or "", "html.parser")
    rows = parse_zozo_list(soup) or parse_dolk_list(soup)
    if rows:
        return rows[:LIST_LIMIT], 0
    page_url = page_url or _guess_page_url(soup, html or "")
    found = _from_cards(soup, page_url)
    if not any(found) and "<template" in html:
        # 有的店把商品列表写在 <template> 里，由脚本搬到页面上（JUMP SHOP、BASE 的 Euforia 版面）
        found = _from_cards(BeautifulSoup(_TEMPLATE_RE.sub(r"\1div", html), "html.parser"), page_url)
    return found
