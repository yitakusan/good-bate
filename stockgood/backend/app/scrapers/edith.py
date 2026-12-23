"""EDITH ONLINE（イーディスオンライン）注文履歴 一覧ページ + 商品ページ.

注文履歴: each product block: 商品名, 商品金額：¥金額, 数量：N. The 特典（おまけ・抽選特典）block is skipped
because it is not bought. Images (groobee CDN) appear in the same order as the products.
Shipping is not listed on this page; the order is 小計 = ご請求額, so shipping is 0 when they match.
No JAN and no product links on this page.

商品ページ: the page is drawn by script, but its data is in the source as window.__NUXT__.
Repeated values are replaced by function parameters there, so `name:l` has to be looked up.
The JAN is the last part of the product link.
"""

from __future__ import annotations

import json
import re
from typing import Any

from bs4 import BeautifulSoup  # type: ignore[import-untyped]

from app.scrapers.jan import canonicalize_jan
from app.scrapers.preview import (
    _extract_release_from_text,
    _meta,
    _product_dict,
    _to_price,
)
from app.scrapers.product_links import product_id_in_link, shop_host

SHOP = "edith-online.jp"
BASE = "https://edith-online.jp"

_ORDER_RE = re.compile(r"ご注文No\.\s*([A-Za-z0-9\-]+)")
_IMG_RE = re.compile(r'<img src="(https://images\.groobee\.com/images/edith-online/[^"]+)"')


def is_edith_order_html(html: str) -> bool:
    text = html or ""
    return "EDITH ONLINE" in text and "注文された商品" in text and "ご注文No." in text


def _yen(text: str) -> float | None:
    m = re.search(r"¥\s*([\d,]+)", text)
    return float(m.group(1).replace(",", "")) if m else None


def parse_edith_order_html(html: str) -> dict[str, Any]:
    soup = BeautifulSoup(html or "", "html.parser")
    for tag in soup(["script", "style", "noscript"]):
        tag.decompose()
    lines = [ln.strip() for ln in soup.get_text("\n", strip=True).split("\n") if ln.strip()]
    flat = "\n".join(lines)
    order_m = _ORDER_RE.search(flat)
    start = lines.index("注文された商品") if "注文された商品" in lines else 0
    end = next((i for i in range(start, len(lines)) if lines[i].startswith("特典")), len(lines))
    items: list[dict[str, Any]] = []
    i = start
    while i < end:
        if lines[i] == "商品金額：" and i >= 1 and i + 3 < len(lines) and lines[i + 2] == "数量：":
            amount = _yen(lines[i + 1])
            qty_m = re.fullmatch(r"\d+", lines[i + 3])
            name = lines[i - 1]
            if amount is not None and qty_m:
                items.append({"name": name, "amount": amount, "qty": int(qty_m.group(0))})
            i += 4
            continue
        i += 1
    raw = html or ""
    sec_start = raw.find("注文された商品")
    sec_end = raw.find("特典 【", sec_start) if sec_start >= 0 else -1
    section = raw[sec_start:sec_end] if sec_start >= 0 and sec_end > sec_start else ""
    images = list(dict.fromkeys(_IMG_RE.findall(section)))
    products: list[dict[str, Any]] = []
    for index, item in enumerate(items):
        qty = max(item["qty"], 1)
        products.append({
            "name": item["name"],
            "shop": SHOP,
            "unit_cost": item["amount"] / qty,
            "image_url": images[index] if len(images) == len(items) else "",
            "source_url": "",
            "ip": "",
            "barcode": "",
            "expected_ship_at": None,
            "expected_ship_period": None,
            "release_date": None,
            "qty": qty,
            "product_id": "",
        })
    items_total = sum(item["amount"] for item in items)
    return {
        "products": products,
        "order_ref": order_m.group(1) if order_m else "",
        "shipping_fee": 0.0 if items_total else None,
        "order_total": _yen(lines[lines.index("ご請求額") + 1]) if "ご請求額" in lines else None,
        "items_total": items_total or None,
    }


_STATE_RE = re.compile(
    r"window\.__NUXT__=\(function\((?P<names>[\w$,]*)\)\{return (?P<body>.*)\}"
    r"\((?P<values>.*?)\)\);?\s*</script>",
    re.S,
)
_STRING = r'"(?:[^"\\]|\\.)*"'
_VALUE_RE = re.compile(rf"{_STRING}|[^,]+")
_TITLE_TAIL_RE = re.compile(r"\s*【EDITH ONLINE[^】]*】\s*$")


def is_edith_product_url(url: str) -> bool:
    return shop_host(url) == "edith-online.com" and bool(product_id_in_link(url))


def _product_state(html: str) -> dict[str, str]:
    """window.__NUXT__ 里这件商品的几项：品名、税込价、说明、发货时间、作品。"""
    state = _STATE_RE.search(html)
    if not state:
        return {}
    values = dict(zip(state["names"].split(","), _VALUE_RE.findall(state["values"])))

    def read(field: str) -> str:
        found = re.search(rf"\b{field}({_STRING}|[\w.$]+)", state["body"], re.S)
        if not found:
            return ""
        raw = values.get(found[1], found[1])
        return str(json.loads(raw)) if raw.startswith('"') else raw

    return {
        "price": read(r"data:\{base:\{id:[\w$]+,price:"),
        "name": read(r"data:\{base:\{.*?\bname:"),
        "description": read(r"data:\{base:\{.*?\bdescription:"),
        "ship": read(r"expectedShippingDay:\{name:"),
        "work": read(r"primaryCategory:\[\{.*?\bname:"),
    }


def parse_edith_product_html(html: str, page_url: str = "") -> dict[str, Any] | None:
    soup = BeautifulSoup(html or "", "html.parser")
    state = _product_state(html or "")
    name = state.get("name") or _TITLE_TAIL_RE.sub("", _meta(soup, "og:title"))
    if not name:
        return None
    return _product_dict(
        name=name,
        source_url=page_url,
        shop=SHOP,
        unit_cost=_to_price(state.get("price")),
        image_url=_meta(soup, "og:image"),
        barcode=canonicalize_jan(product_id_in_link(page_url), require_jp_prefix=True) or "",
        search_text=state.get("work", ""),
        release_date=_extract_release_from_text(f"発送予定日: {state.get('ship', '')}")
        or _extract_release_from_text(state.get("description", "")),
    )
