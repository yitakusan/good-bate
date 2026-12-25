"""商品链接的写法：判断一个网址是不是商品页、取出商品编号、去掉多余的尾巴。

抓取时用来分清商品页、列表页和首页；同一商品从不同入口点进去，链接也统一成一种，
这样和订单里已有的链接才对得上。

新增一家店：如果它用的建站系统已在 `_PRODUCT_LINKS` 后半部分，把域名加进 `_KNOWN_SHOPS`；
否则在 `_PRODUCT_LINKS` 加一行域名和写法。
Shopify 的 /products/{handle} 没有编号，另由 `shopify_handle` 认。
"""

from __future__ import annotations

import re
from urllib.parse import parse_qsl, unquote, urlencode, urlparse

# (域名, 商品链接)。域名为空表示该写法是某个建站系统通用的，任何店都适用
_PRODUCT_LINKS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("aniplex.co.jp", re.compile(r"^/item(\w+)\.html")),
    (
        "shopping.yahoo.co.jp",
        re.compile(r"^/[\w-]+/(?!(?:info|guide|search|privacypolicy|index)\.html)([\w-]+)\.html"),
    ),
    # 猫部网站（www.nekobu.com）里的链接是 /342578.html，打开后转到 /nekobu/342578.html
    ("felissimo.co.jp", re.compile(r"^(?:/[\w-]+)?/(\d{6})\.html")),
    ("sofmap.com", re.compile(r"product_detail(?:_sp)?\.aspx\?(?:.*&)?sku=(\d+)", re.I)),
    # 找不到商品时转到 /Form/Error.aspx?404;…/ProductDetail.aspx?pid=…，那不是商品页
    ("cystore.com", re.compile(r"^[^?]*ProductDetail\.aspx\?(?:.*&)?pid=([\w-]+)", re.I)),
    ("amiami.jp", re.compile(r"/detail/detail\?(?:.*&)?[sg]code=([\w-]+)")),
    ("1999.co.jp", re.compile(r"^/(?:eng/)?(\d{8})$")),
    ("hmv.co.jp", re.compile(r"^/product/detail/(\d+)|/item_[^/]*_(\d+)$")),
    # did 是颜色和尺码。列表页上同一商品的几个颜色各是一件
    ("zozo.jp", re.compile(r"/goods(?:-sale)?/(\d+(?:/\?did=\d+)?)")),
    ("p-bandai.jp", re.compile(r"^/item/item-(\d+)")),
    ("biccamera.com", re.compile(r"^/bc/item/(\d+)")),
    ("mitsui-shopping-park.com", re.compile(r"^/ec/p(?:roduct)?/(\w+)")),
    ("canime.jp", re.compile(r"^/product/(\w+)")),
    ("hobbystock.jp", re.compile(r"^/item/view/([\w-]+)")),
    ("edith-online.com", re.compile(r"^/products/([\w-]+)/?$")),
    ("ufotable.co.jp", re.compile(r"^/product/detail/([\w-]+)")),
    ("7net.omni7.jp", re.compile(r"^/detail/(\d{10})\.html")),
    # 商品页里成套、关联的作品写成 /products/detail.php?product_id=，由下面的 EC-CUBE 写法认
    ("melonbooks.co.jp", re.compile(r"^/detail/detail\.php\?(?:.*&)?product_id=(\d+)")),
    # 分类页也以 .html 结尾（/category/D_WIG.html），商品编号都是条码
    ("dollfie.ec.volks.co.jp", re.compile(r"^/(?:item|category/\w+)/(\d{8,})\.html")),
    ("victor-store.jp", re.compile(r"^/item/(\d+)(?:[/?]|$)")),
    # 同一个网站里有很多家店，网址第一段是店：/hkt48/v2/product/detail/HKT1193-001。也有用自己域名的
    ("official-goods-store.jp", re.compile(r"/product/detail/([\w-]+)")),
    ("zutomayomart.net", re.compile(r"/product/detail/([\w-]+)")),
    ("team-ec.jp", re.compile(r"^/product/(\d+)(?:[/?]|$)")),
    ("dolk.jp", re.compile(r"^/portal/itemDetail/?\?(?:.*&)?ItmID=(\d+)", re.I)),
    ("", re.compile(r"/shop/g/g([^/?#]+)")),  # ecbeing
    ("", re.compile(r"/(?:view/item|shopdetail)/(\d{6,})", re.I)),  # MakeShop
    ("", re.compile(r"/products/detail(?:/|\.php\?product_id=)(\w[\w-]*)")),  # EC-CUBE
    ("", re.compile(r"/pd/(\d+)")),  # animate、gamers
    ("", re.compile(r"/items/([0-9a-f]{6,})")),  # BASE、STORES
)
# 商品链接用上面的通用写法、已经核对过真实页面的店
_KNOWN_SHOPS = (
    "animate-onlineshop.jp",
    "gamers.co.jp",
    # ecbeing
    "store.kadokawa.co.jp",
    "jumpcs.shueisha.co.jp",
    "movic.jp",
    "karaokemanekineko-onlineshop.com",
    "tohoentertainmentonline.com",
    "online.parco.jp",
    "store.toei-anim.co.jp",
    "lifetunes-mall.jp",
    # MakeShop
    "store-gk.com",
    "the-chara.com",
    "shop.twincre.com",
    "pricafe.shop",
    "miraithings.com",
    "ichijin-shop.jp",
    "kyoanishop.com",
    # EC-CUBE
    "vvstore.jp",
    "eeo.today",
    "goods.hakusensha-shop.jp",
    "medicos-e-shop.net",
    "amnibus.com",
    "asobistore.jp",
    "yostar.co.jp",
    "starfolio.co.jp",
    # 这两家加进来时网站在维护，只核对过链接的写法，还没见过真实的商品页
    "hakuichi.jp",
    "shop.koeitecmo.com",
    # BASE
    "market.algernonproduct.co.jp",
    # STORES 的店都是 {店名}.stores.jp
    "stores.jp",
)
_SHOPIFY_RE = re.compile(r"/products/(?!(?:detail|list|title)/?$)([^/.]+)/?$")
_SHOPIFY_COLLECTION_RE = re.compile(r"/collections/[^/]+(?=/products/)")
# Shopify 给搜索结果和推荐位的链接加的来源记号，每次打开都不一样
_SHOPIFY_TRACKING_RE = re.compile(r"_(?:pos|sid|ss|psq|v|fid|fids)|pr_\w+")
_ID_PARAMS = ("sku", "pid", "scode", "gcode", "product_id", "itmid")
_MAKESHOP_RE = re.compile(r"/(view/item|shopdetail)/(\d{6,})", re.I)
# 这几家的注文履歴里是 /shopdetail/{id}/，商品页也统一成这种，同一商品才对得上
_SHOPDETAIL_HOSTS = ("store-gk.com", "the-chara.com", "shop.twincre.com")


def shop_host(url: str) -> str:
    host = urlparse(url or "").netloc.lower()
    return host[4:] if host.startswith("www.") else host


def product_id_in_link(url: str) -> str:
    """商品链接里的商品编号；不是商品链接时返回空字符串。"""
    parts = urlparse(url or "")
    host = shop_host(url)
    target = parts.path + (f"?{parts.query}" if parts.query else "")
    for domain, pattern in _PRODUCT_LINKS:
        if domain and host != domain and not host.endswith("." + domain):
            continue
        match = pattern.search(target)
        if match:
            return next((group for group in match.groups() if group), "")
    return ""


def is_known_shop(url: str) -> bool:
    """这家店的商品链接是什么样已经知道，所以认得出哪些页面不是商品页。都不是 Shopify。"""
    host = shop_host(url)
    domains = [domain for domain, _ in _PRODUCT_LINKS if domain] + list(_KNOWN_SHOPS)
    return any(host == domain or host.endswith("." + domain) for domain in domains)


def shopify_handle(url: str) -> str:
    """Shopify 商品链接里的商品名段；不是时返回空字符串。"""
    match = None if is_known_shop(url) else _SHOPIFY_RE.search(urlparse(url or "").path)
    return unquote(match.group(1)) if match else ""


def is_product_link(url: str) -> bool:
    return bool(product_id_in_link(url) or shopify_handle(url))


def clean_product_url(url: str) -> str:
    """去掉来源、分类、翻页这些尾巴。认不出的链接原样返回。

    /shopdetail/000000006105/ct269/page1/recommend/ → /shopdetail/000000006105/
    """
    product_id = product_id_in_link(url)
    host = shop_host(url)
    parts = urlparse(url)
    base = f"{parts.scheme}://{parts.netloc}"
    if shopify_handle(url):
        query = [(k, v) for k, v in parse_qsl(parts.query) if not _SHOPIFY_TRACKING_RE.fullmatch(k)]
        path = _SHOPIFY_COLLECTION_RE.sub("", parts.path)
        return f"{base}{path}" + (f"?{urlencode(query)}" if query else "")
    if not product_id:
        return url
    if host == "hmv.co.jp":
        return f"{base}/product/detail/{product_id}"
    if host == "melonbooks.co.jp":
        return f"{base}/detail/detail.php?product_id={product_id}"
    if host == "dollfie.ec.volks.co.jp":
        # 同一商品放在几个分类里，网页自己写的商品链接是不带分类的这种
        return f"{base}/item/{product_id}.html"
    makeshop = _MAKESHOP_RE.search(parts.path)
    if makeshop:
        kind = "shopdetail" if host in _SHOPDETAIL_HOSTS else makeshop.group(1).lower()
        return f"{base}/{kind}/{product_id}{'/' if kind == 'shopdetail' else ''}"
    kept = [
        (k, v)
        for k, v in parse_qsl(parts.query)
        if (k == "did" and host == "zozo.jp") or (k.lower() in _ID_PARAMS and v == product_id)
    ]
    path = parts.path
    if path.startswith("/pn/"):
        # animate、gamers 的订单页和列表页把空格写成 +，商品页写成 %20
        path = path.replace("%20", "+")
    elif host == "zozo.jp":
        # 打折时商品页会转到 /goods-sale/，订单里是 /goods/
        path = path.replace("/goods-sale/", "/goods/")
    return f"{base}{path}" + (f"?{urlencode(kept)}" if kept else "")


def link_used_in_orders(url: str, own_url: str) -> str:
    """网址没给时用网页自己写的 own_url。

    animate、gamers 的短链接 /pd/3393435/ 也能打开，但订单里是带品名的 /pn/…/pd/3393435/，
    商品库按链接对条码，所以也换成网页自己写的。
    """
    product_id = product_id_in_link(url)
    if product_id and "/pn/" not in url and "/pn/" in own_url:
        return own_url if product_id_in_link(own_url) == product_id else url
    return url or own_url
