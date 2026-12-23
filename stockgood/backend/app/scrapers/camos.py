"""camos store（camos-store.com, Shopify）注文詳細 ページ.

Each line: 商品名, （セール価格）, ¥単価, 数量: N, 行合計. Totals: 小計, 送料 (配送料), 合計 (JPY).
Prices are tax-inclusive (税込み価格 is shown as tax info only). No JAN on the page.
Image and product link come from the nearest product block above each line.
"""

from __future__ import annotations

import html as html_lib
import re
from typing import Any, Optional

from bs4 import BeautifulSoup  # type: ignore[import-untyped]

SHOP = "camos-store.com"
BASE = "https://camos-store.com"

_LINE_RE = re.compile(
    r"\n(?P<name>[^\n]+)\n(?:セール価格\n)?¥\s*(?P<unit>[\d,]+)\n数量:\s*(?P<qty>\d+)",
)
_ORDER_RE = re.compile(r"注文 #\s*(\w+)")
_IMG_RE = re.compile(r'(?:src|data-src)="((?:https?:)?//camos-store\.com/cdn/shop/files/[^"]+)"')
_HREF_RE = re.compile(r'href="(/products/[^"?#]+)')


def is_camos_order_html(html: str) -> bool:
    text = html or ""
    return "camos" in text.lower() and "数量: " in text and "注文 #" in text and "小計" in text


def _yen_after(flat: str, label: str) -> Optional[float]:
    m = re.search(re.escape(label) + r"\n(?:[^\n]*\n)?¥\s*([\d,]+)", flat)
    return float(m.group(1).replace(",", "")) if m else None


def parse_camos_order_html(html: str) -> dict[str, Any]:
    soup = BeautifulSoup(html or "", "html.parser")
    for tag in soup(["script", "style", "noscript"]):
        tag.decompose()
    flat = "\n" + soup.get_text("\n", strip=True)
    raw = html or ""
    order_m = _ORDER_RE.search(flat)
    products: list[dict[str, Any]] = []
    for m in _LINE_RE.finditer(flat):
        name = m.group("name").strip()
        if name in ("数量", "合計", "商品"):
            continue
        pos = raw.find(name[:15])
        before = raw[max(0, pos - 3000): pos] if pos >= 0 else ""
        imgs = [x for x in _IMG_RE.findall(before) if "camos_BK" not in x and "logo" not in x.lower()]
        hrefs = [html_lib.unescape(x) for x in _HREF_RE.findall(before)]
        image = html_lib.unescape(imgs[-1]) if imgs else ""
        if image.startswith("//"):
            image = "https:" + image
        products.append({
            "name": name,
            "shop": SHOP,
            "unit_cost": float(m.group("unit").replace(",", "")),
            "image_url": image,
            "source_url": (BASE + hrefs[-1]) if hrefs else "",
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
        "order_ref": order_m.group(1) if order_m else "",
        "shipping_fee": _yen_after(flat, "送料 (配送料)"),
        "order_total": _yen_after(flat, "合計\n"),
        "items_total": _yen_after(flat, "小計"),
    }
