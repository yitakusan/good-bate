"""HMV&BOOKS online ご注文内容詳細（マイページ / ご注文のまとめ）.

Each line: カテゴリ（グッズ）, 商品名, シリーズ, ポイント, ￥単価, / 数量, 状態.
The page does not show shipping or the order total, so those stay empty.
Image (img.hmv.co.jp jacket) and product link (/item_..._<id>) are paired by line order,
and only when the counts match. No JAN on the page.
"""

from __future__ import annotations

import re
from typing import Any

from bs4 import BeautifulSoup  # type: ignore[import-untyped]

SHOP = "hmv.co.jp"
BASE = "https://www.hmv.co.jp"

_IMG_RE = re.compile(r"https://img\.hmv\.co\.jp/image/jacket/[^\"'\s<>]+\.jpg")
_ITEM_HREF_RE = re.compile(r'href="(/artist_[^"]+/item_[^"]+)"')
_PRICE_RE = re.compile(r"^￥\s*([\d,]+)$")
_QTY_RE = re.compile(r"^/\s*(\d+)$")


def is_hmv_order_summary_html(html: str) -> bool:
    text = html or ""
    return ("HMV&BOOKS" in text or "hmv.co.jp" in text.lower()) and "ご注文商品一覧" in text and "ご注文番号" in text


def parse_hmv_order_summary_html(html: str) -> dict[str, Any]:
    soup = BeautifulSoup(html or "", "html.parser")
    for tag in soup(["script", "style", "noscript"]):
        tag.decompose()
    lines = [ln.strip() for ln in soup.get_text("\n", strip=True).split("\n")]
    order_ref = ""
    for i, ln in enumerate(lines):
        if ln == "ご注文番号" and i + 1 < len(lines):
            m = re.search(r"\d{6,}", " ".join(lines[i:i + 8]))
            if m:
                order_ref = m.group(0)
            break
    products: list[dict[str, Any]] = []
    for i, ln in enumerate(lines):
        pm = _PRICE_RE.match(ln)
        if not pm or i + 1 >= len(lines):
            continue
        qm = _QTY_RE.match(lines[i + 1])
        if not qm or i < 3:
            continue
        name = lines[i - 3]
        if not name or name == "グッズ":
            continue
        products.append({
            "name": name,
            "shop": SHOP,
            "unit_cost": float(pm.group(1).replace(",", "")),
            "image_url": "",
            "source_url": "",
            "ip": "",
            "barcode": "",
            "expected_ship_at": None,
            "expected_ship_period": None,
            "release_date": None,
            "qty": int(qm.group(1)),
            "product_id": "",
        })
    # 画像と商品リンクは注文商品一覧の中に行の順で並ぶ（数が合う時だけ対応させる）
    raw = html or ""
    start = raw.find("ご注文商品一覧")
    end = raw.find("こちらのご注文は", start) if start >= 0 else -1
    section = raw[start:end] if start >= 0 and end > start else raw[start:] if start >= 0 else ""
    images = list(dict.fromkeys(_IMG_RE.findall(section)))
    hrefs = list(dict.fromkeys(_ITEM_HREF_RE.findall(section)))
    for index, product in enumerate(products):
        if len(images) == len(products):
            product["image_url"] = images[index]
        if len(hrefs) == len(products):
            product["source_url"] = BASE + hrefs[index]
    return {
        "products": products,
        "order_ref": order_ref,
        "shipping_fee": None,
        "order_total": None,
        "items_total": None,
    }
