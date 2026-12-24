"""EDITH ONLINE（イーディスオンライン）注文履歴 一覧ページ.

Each product block: 商品名, 商品金額：¥金額, 数量：N. The 特典（おまけ・抽選特典）block is skipped
because it is not bought. Images (groobee CDN) appear in the same order as the products.
Shipping is not listed on this page; the order is 小計 = ご請求額, so shipping is 0 when they match.
No JAN and no product links on this page.
"""

from __future__ import annotations

import re
from typing import Any

from bs4 import BeautifulSoup  # type: ignore[import-untyped]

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
