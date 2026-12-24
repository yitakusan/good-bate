"""Shopify 主题版「ご注文内容」页（/account/orders/<token>，例：ブシロード オンラインストア）。

结构：tr.line-item → a.line-item__title（品名+商品链接）、td.line-item__quantity、td.line-item__line-price；
底部 .order-foot__item：小計 / 送料 / 消費税 / 合計。
有的店行金额是税抜（另列消費税），单价按 行金额 ÷ 数量 × (小計+消費税)/小計 折成税込。
"""

from __future__ import annotations

import re
from typing import Any, Optional

from bs4 import BeautifulSoup


def is_shopify_theme_order_html(html: str) -> bool:
    text = html or ""
    return "line-item__title" in text and "order-foot__item" in text and "line-item__line-price" in text


def _yen(text: str) -> Optional[float]:
    match = re.search(r"([\d,]+)\s*円|[¥￥]\s*([\d,]+)", text or "")
    if not match:
        return None
    return float((match.group(1) or match.group(2)).replace(",", ""))


def _host(html: str) -> str:
    match = re.search(r'<link rel="canonical" href="(https?://[^/"]+)', html) or re.search(
        r'og:url" content="(https?://[^/"]+)', html
    )
    return match.group(1) if match else ""


def parse_shopify_theme_order_html(html: str) -> dict[str, Any]:
    soup = BeautifulSoup(html or "", "html.parser")
    base = _host(html)
    shop = re.sub(r"^https?://", "", base)

    foot: dict[str, Optional[float]] = {}
    for item in soup.select(".order-foot__item"):
        label = item.select_one(".order-foot__item-category")
        value = item.select_one(".order-foot__item-value")
        if label and value:
            foot[label.get_text(strip=True)] = _yen(value.get_text(" ", strip=True))
    subtotal = foot.get("小計")
    tax = foot.get("消費税")
    factor = (subtotal + tax) / subtotal if subtotal and tax else 1.0

    products: list[dict[str, Any]] = []
    for row in soup.select("tr.line-item"):
        title = row.select_one(".line-item__title")
        if not title:
            continue
        name = re.sub(r"\s+", " ", title.get_text(" ", strip=True).replace("　", " "))
        qty_cell = row.select_one(".line-item__quantity")
        qty = int(re.sub(r"[^\d]", "", qty_cell.get_text() if qty_cell else "") or 1)
        line_cell = row.select_one(".line-item__line-price")
        line_total = _yen(line_cell.get_text(" ", strip=True)) if line_cell else None
        unit = round(line_total / qty * factor) if line_total is not None else None
        img = row.find("img")
        image = str(img.get("src") or "") if img else ""
        if image.startswith("//"):
            image = "https:" + image
        href = str(title.get("href") or "")
        products.append(
            {
                "name": name,
                "shop": shop,
                "unit_cost": float(unit) if unit is not None else None,
                "image_url": image,
                "source_url": (base + href) if href.startswith("/") else href,
                "ip": "",
                "barcode": "",
                "qty": qty,
                "expected_ship_at": None,
                "expected_ship_period": None,
            }
        )

    title = soup.select_one(".card__title")
    ref_match = re.search(r"#\s*([\w-]+)", title.get_text(" ", strip=True)) if title else None
    tracking = ""
    alert = soup.select_one(".tracking-number a")
    if alert:
        tracking = alert.get_text(strip=True)
    return {
        "products": products,
        "order_ref": ref_match.group(1) if ref_match else "",
        "shipping_fee": foot.get("送料"),
        "order_total": foot.get("合計"),
        "tracking_no": tracking,
        "tax_factor": factor,
    }
