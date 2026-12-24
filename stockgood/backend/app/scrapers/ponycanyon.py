"""PONYCANYON STORE（注文情報詳細）.

Each line: 商品番号 (P…), 品番 (BRZG.…), 商品名, 単価（円）, 数量, 在庫 mark.
Totals: 商品合計, 送料, 値引額, 注文合計 (税込). 内 10%消費税 is info only.
The page has no product image or product link, and no JAN; 品番 is not a JAN.
"""

from __future__ import annotations

import re
from typing import Any

from bs4 import BeautifulSoup  # type: ignore[import-untyped]

SHOP = "ponycanyon.co.jp"

_CODE_RE = re.compile(r"^P\d{5,}$")
_SKU_RE = re.compile(r"^BRZG\.(\d{5})$")
# 品番 → きゃにめ（canime.jp）商品ページと商品画像（人工对照过的 5 件）
CANIME_BY_SKU = {
    "BRZG.02701": (
        "https://canime.jp/product/BRZG000002701/",
        "https://canime.jp/upload/product/9.%E3%82%AF%E3%83%AA%E3%82%A2%E3%83%95%E3%82%A1%E3%82%A4%E3%83%AB%E3%82%BB%E3%83%83%E3%83%88.jpeg",
    ),
    "BRZG.02688": (
        "https://canime.jp/product/BRZG000002688/",
        "https://canime.jp/upload/product/1.%E3%83%AC%E3%82%A4%E3%83%A4%E3%83%BC%E3%83%89%E3%82%B0%E3%83%A9%E3%83%95.jpeg",
    ),
    "BRZG.02693": (
        "https://canime.jp/product/BRZG000002693/",
        "https://canime.jp/upload/product/8.%E3%82%A2%E3%82%AF%E3%82%B9%E3%82%BFB.jpeg",
    ),
    "BRZG.02704": (
        "https://canime.jp/product/BRZG000002704/",
        "https://canime.jp/upload/product/7.%E3%82%A2%E3%82%AF%E3%82%B9%E3%82%BFA.jpeg",
    ),
    "BRZG.02703": (
        "https://canime.jp/product/BRZG000002703/",
        "https://canime.jp/upload/product/11.%E3%82%B3%E3%83%B3%E3%83%97%E3%82%BB%E3%83%83%E3%83%88.jpeg",
    ),
}
_YEN_RE = re.compile(r"^([\d,]+)円$")


def is_ponycanyon_order_html(html: str) -> bool:
    text = html or ""
    return "PONYCANYON" in text.upper() and "ご注文商品" in text and "注文合計" in text


def _yen_after(lines: list[str], label: str) -> float | None:
    for i, ln in enumerate(lines):
        if ln == label:
            for nxt in lines[i + 1: i + 4]:
                m = _YEN_RE.match(nxt)
                if m:
                    return float(m.group(1).replace(",", ""))
    return None


def parse_ponycanyon_order_html(html: str) -> dict[str, Any]:
    soup = BeautifulSoup(html or "", "html.parser")
    for tag in soup(["script", "style", "noscript"]):
        tag.decompose()
    lines = [ln.strip() for ln in soup.get_text("\n", strip=True).split("\n") if ln.strip()]
    order_ref = ""
    for i, ln in enumerate(lines):
        if ln == "ご注文番号" and i + 1 < len(lines):
            order_ref = lines[i + 1] if re.fullmatch(r"\d{6,}", lines[i + 1]) else ""
            break
    products: list[dict[str, Any]] = []
    for i, ln in enumerate(lines):
        if not _CODE_RE.match(ln) or i + 4 >= len(lines):
            continue
        price_m = _YEN_RE.match(lines[i + 3])
        if not price_m or not lines[i + 4].isdigit():
            continue
        sku = lines[i + 1].strip()
        canime = CANIME_BY_SKU.get(sku, ("", ""))
        products.append({
            "name": lines[i + 2],
            "shop": SHOP,
            "unit_cost": float(price_m.group(1).replace(",", "")),
            "image_url": canime[1],
            "source_url": canime[0],
            "ip": "",
            "barcode": "",
            "expected_ship_at": None,
            "expected_ship_period": None,
            "release_date": None,
            "qty": int(lines[i + 4]),
            "product_id": ln,
        })
    return {
        "products": products,
        "order_ref": order_ref,
        "shipping_fee": _yen_after(lines, "送料"),
        "order_total": _yen_after(lines, "注文合計"),
        "items_total": _yen_after(lines, "商品合計"),
    }
