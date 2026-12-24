"""プレミアムバンダイ（p-bandai.jp）注文履歴詳細页（/myorder_detail/）。

商品在 table.myp-tableflat：a.order-link（img alt / p = 品名，href /item/item-<id>/）、数量、小計（税込）。
注文番号在 table.table-fixed 第一格；底部「送料」「ご注文合計金額」。
页面被浏览器翻译过时（含 _msthash / _istranslated），金额会变成「44万日元」，这里也能读；品名是机翻，提示用户。
"""

from __future__ import annotations

import re
from typing import Any, Optional

from bs4 import BeautifulSoup


def is_pbandai_order_html(html: str) -> bool:
    text = html or ""
    return "myp-tableflat" in text and "order-link" in text and ("p-bandai" in text or "bandai-a.akamaihd.net" in text)


def _yen(text: str) -> Optional[float]:
    text = (text or "").replace(",", "").replace("，", "")
    man = re.search(r"([\d.]+)\s*万", text)
    if man:
        return round(float(man.group(1)) * 10000)
    match = re.search(r"(\d+)\s*(?:円|日元)", text)
    return float(match.group(1)) if match else None


def _after_label(lines: list[str], labels: tuple[str, ...]) -> Optional[float]:
    for idx, line in enumerate(lines):
        if line.strip() in labels and idx + 1 < len(lines):
            return _yen(lines[idx + 1])
    return None


def parse_pbandai_order_html(html: str) -> dict[str, Any]:
    soup = BeautifulSoup(html or "", "html.parser")
    products: list[dict[str, Any]] = []
    for row in soup.select("table.myp-tableflat tr"):
        link = row.select_one("a.order-link")
        cells = row.find_all("td")
        if not link or len(cells) < 4:
            continue
        img = link.find("img")
        name = (link.find("p").get_text(" ", strip=True) if link.find("p") else "") or (
            str(img.get("alt") or "").strip() if img else ""
        )
        qty = int(re.sub(r"[^\d]", "", cells[1].get_text()) or 1)
        subtotal = _yen(cells[-1].get_text(" ", strip=True))
        href = str(link.get("href") or "")
        image = str(img.get("src") or "") if img else ""
        if image.startswith("//"):
            image = "https:" + image
        products.append(
            {
                "name": re.sub(r"\s+", " ", name).strip(),
                "shop": "p-bandai.jp",
                "unit_cost": round(subtotal / qty) * 1.0 if subtotal is not None else None,
                "image_url": image,
                "source_url": "https://p-bandai.jp" + re.sub(r"\?.*$", "", href) if href.startswith("/") else href,
                "ip": "",
                "barcode": "",
                "qty": qty,
                "expected_ship_at": None,
                "expected_ship_period": None,
            }
        )
    ref = ""
    head = soup.select_one("table.table-fixed td")
    if head:
        ref = head.get_text(strip=True)
    for tag in soup(["script", "style"]):
        tag.decompose()
    lines = soup.get_text("\n", strip=True).split("\n")
    return {
        "products": products,
        "order_ref": ref,
        "shipping_fee": _after_label(lines, ("送料", "运费")),
        "order_total": _after_label(lines, ("ご注文合計金額", "总订单金额", "合計金額")),
        "translated": "_istranslated" in (html or "") or "_msthash" in (html or ""),
    }
