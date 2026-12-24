"""WEGO ONLINE STORE 注文詳細 (Shopify theme, Japanese text).

The order page shows one block per line: brand, 商品名 / サイズ, unit price, 数量.
Totals sit in 商品金額合計（税込）, 送料（税込）, 注文金額合計（税込）.
If the order was refunded, 注文金額合計 shows ¥0 and 「＜返金済み」 appears; we keep the
line data and say so in the message, so nobody imports a refunded order by mistake.
Unit price is taken as shown (税込). No JAN on the page.
"""

from __future__ import annotations

import re
from typing import Any, Optional

from bs4 import BeautifulSoup  # type: ignore[import-untyped]

SHOP = "wego.jp"
BASE = "https://wego.jp"

_ITEM_RE = re.compile(
    r"WEGO\s*\n\s*(?P<name>[^\n]+?)\s*\n\s*¥\s*(?P<price>[\d,]+)\s*\n\s*数量\s*[:：]\s*(?P<qty>\d+)",
)
_YEN_LINE_RE = re.compile(r"[¥￥]\s*([\d,]+)")
_ORDER_REF_RE = re.compile(r"注文\s*#\s*(\d+)")
_SIZE_SUFFIX_RE = re.compile(r"\s*/\s*(?:F|S|M|L|XL|フリー)\s*$")


def is_wego_order_html(html: str) -> bool:
    text = html or ""
    return "WEGO ONLINE STORE" in text and "数量 :" in text and "注文日" in text


def _money_after(text: str, label: str) -> Optional[float]:
    idx = text.find(label)
    if idx < 0:
        return None
    m = _YEN_LINE_RE.search(text[idx + len(label): idx + len(label) + 80])
    if not m:
        return None
    return float(m.group(1).replace(",", ""))


_IMG_RE = re.compile(r'<img[^>]*?src="((?:https?:)?//[^"]*/cdn/shop/files/[^"]+)"', re.I)
_HREF_RE = re.compile(r'href="(/products/[^"?#]+)')


def _order_pictures(html: str) -> list[tuple[str, str]]:
    """(商品リンク, 画像) for each image in the order section, in page order."""
    start = html.find("注文日")
    if start < 0:
        return []
    body = html[start:]
    pairs: list[tuple[str, str]] = []
    for m in _IMG_RE.finditer(body):
        before = body[max(0, m.start() - 400): m.start()]
        href_matches = _HREF_RE.findall(before)
        href = BASE + href_matches[-1] if href_matches else ""
        src = m.group(1)
        if src.startswith("//"):
            src = "https:" + src
        pairs.append((href, src))
    # 同じ商品の画像が重复するので、表示順の画像数と行数が合う時だけ使う
    return pairs


def parse_wego_order_html(html: str) -> dict[str, Any]:
    soup = BeautifulSoup(html or "", "html.parser")
    for tag in soup(["script", "style", "noscript"]):
        tag.decompose()
    text = soup.get_text("\n", strip=True)
    flat = re.sub(r"\n\s*", "\n", text)
    products: list[dict[str, Any]] = []
    for m in _ITEM_RE.finditer(flat):
        name = _SIZE_SUFFIX_RE.sub("", m.group("name")).strip()
        if not name:
            continue
        products.append({
            "name": name,
            "shop": SHOP,
            "unit_cost": float(m.group("price").replace(",", "")),
            "image_url": "",
            "source_url": "",
            "ip": "",
            "barcode": "",
            "expected_ship_at": None,
            "expected_ship_period": None,
            "release_date": None,
            "qty": int(m.group("qty")),
            "product_id": "",
        })
    # 注文詳細の商品画像と商品リンク（注文日以降の <img> / <a href="/products/…">、行の順に対応）
    pics = _order_pictures(html or "")
    for product, (href, src) in zip(products, pics):
        if src:
            product["image_url"] = src
        if href:
            product["source_url"] = href
    refund_idx = flat.find("返金済み")
    refunded = refund_idx >= 0
    ref_m = _ORDER_REF_RE.search(soup.title.get_text(" ", strip=True) if soup.title else "") or _ORDER_REF_RE.search(flat)
    return {
        "products": products,
        "order_ref": ref_m.group(1) if ref_m else "",
        "shipping_fee": _money_after(flat, "送料（税込）"),
        "order_total": _money_after(flat, "注文金額合計（税込）"),
        "items_total": _money_after(flat, "商品金額合計（税込）"),
        "refunded": refunded,
        "refunded_total": _money_after(flat, "返金済み") if refunded else None,
    }
