"""ホビーストック（hobbystock.jp）注文内容ページ.

One block per line: 「数量　N」, 商品名, 発売月, 入荷状況, 価格（税込）(unit), 小計（税込）.
Order id is 注文ID(配送グループID); totals are 商品合計金額（税込）, 配送料（税込）, ご請求金額（税込）.
Image and product link are per line: /img/item/<id>/pc_thumbnail.jpg and /item/view/<code>.
The page has no JAN. Unit price is 価格（税込）, not the subtotal.
"""

from __future__ import annotations

import re
from typing import Any, Optional

from bs4 import BeautifulSoup  # type: ignore[import-untyped]

SHOP = "hobbystock.jp"
BASE = "https://www.hobbystock.jp"

_LINE_RE = re.compile(
    r"数量[\s　]*(?P<qty>\d+)\s*\n(?P<name>[^\n]+)\n.*?価格（税込）\n\s*(?P<price>[\d,]+)円",
    re.S,
)
_ORDER_ID_RE = re.compile(r"注文ID[^\n]*\n\s*(\d+)")
_YEN_AFTER = {
    "商品合計金額（税込）": re.compile(r"商品合計金額（税込）\n\s*([\d,]+)円"),
    "配送料（税込）": re.compile(r"配送料（税込）\n\s*([\d,]+)円"),
    "ご請求金額（税込）": re.compile(r"ご請求金額（税込）\n\s*([\d,]+)円"),
}
_THUMB_RE = re.compile(r"(https://s3-ap-northeast-1\.amazonaws\.com/hobbystock/img/item/\d+/pc_thumbnail\.jpg)")
_ITEM_HREF_RE = re.compile(r"https://www\.hobbystock\.jp/item/view/[A-Za-z0-9-]+")


def is_hobbystock_order_html(html: str) -> bool:
    text = html or ""
    return ("hobbystock" in text.lower() or "ホビーストック" in text) and "注文商品一覧" in text and "注文ID" in text


def _money(flat: str, label: str) -> Optional[float]:
    m = _YEN_AFTER[label].search(flat)
    return float(m.group(1).replace(",", "")) if m else None


def parse_hobbystock_order_html(html: str) -> dict[str, Any]:
    soup = BeautifulSoup(html or "", "html.parser")
    for tag in soup(["script", "style", "noscript"]):
        tag.decompose()
    flat = soup.get_text("\n", strip=True)
    flat = re.sub(r"[ \t]+", " ", flat)
    order_m = _ORDER_ID_RE.search(flat)
    order_ref = order_m.group(1) if order_m else ""
    # 商品画像・商品リンクは注文商品一覧の中に行の順で並ぶ（行数が合う時だけ対応させる）
    section = (html or "")[(html or "").find("注文商品一覧"):]
    thumbs = list(dict.fromkeys(_THUMB_RE.findall(section)))
    links = list(dict.fromkeys(_ITEM_HREF_RE.findall(section)))
    matches = list(_LINE_RE.finditer(flat))
    products: list[dict[str, Any]] = []
    for index, m in enumerate(matches):
        name = m.group("name").strip()
        image = thumbs[index] if len(thumbs) == len(matches) else ""
        href = links[index] if len(links) == len(matches) else ""
        products.append({
            "name": name,
            "shop": SHOP,
            "unit_cost": float(m.group("price").replace(",", "")),
            "image_url": image,
            "source_url": href,
            "ip": "",
            "barcode": "",
            "expected_ship_at": None,
            "expected_ship_period": None,
            "release_date": None,
            "qty": int(m.group("qty")),
            "product_id": "",
        })
    return {
        "products": products,
        "order_ref": order_ref,
        "shipping_fee": _money(flat, "配送料（税込）"),
        "order_total": _money(flat, "ご請求金額（税込）"),
        "items_total": _money(flat, "商品合計金額（税込）"),
        "status": "出荷済み" if "出荷済み" in flat else "",
    }
