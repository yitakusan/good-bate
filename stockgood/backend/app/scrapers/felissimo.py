"""felissimo.co.jp 会员「お申し込み内容の詳細」页（定期便订单详情）解析。

每个商品在 .allm_history-item-group 里：
  .allm_history-item-summary__name           品名（全角，NFKC 转半角）
  dt「お申し込み番号：」+ dd                   6 位申込番号（写进 source_url 的搜索链接）
  dt「数量：」+ dd                            数量
  .allm_history-item-summary__price-number   単価（税込）
「お申し込み特典」（无单价的赠品、积分）不在商品组里，跳过。
页面没有 JAN 和商品图，条码留空，入库时扫码补。
"""

from __future__ import annotations

import re
import unicodedata
from typing import Any, Optional

from bs4 import BeautifulSoup

SHOP = "felissimo.co.jp"


def is_felissimo_order_detail_html(html: str) -> bool:
    text = html or ""
    return "allm_history-item-group" in text and (
        "felissimo" in text[:20000].lower() or "フェリシモ" in text[:20000]
    )


def _norm(text: str) -> str:
    return re.sub(r"\s+", " ", unicodedata.normalize("NFKC", text or "")).strip()


def _yen(text: str) -> Optional[float]:
    digits = re.sub(r"[^\d]", "", unicodedata.normalize("NFKC", text or ""))
    return float(digits) if digits else None


def _dd_after(scope, label: str) -> str:
    for dt in scope.find_all("dt"):
        if label in dt.get_text(strip=True):
            dd = dt.find_next_sibling("dd")
            if dd:
                return dd.get_text(" ", strip=True)
    return ""


def _labelled_value(text: str, label: str) -> str:
    match = re.search(re.escape(label) + r"\s*[:：]?\s*([^\n]+)", text)
    return match.group(1).strip() if match else ""


def parse_felissimo_order_detail_html(html: str) -> dict[str, Any]:
    soup = BeautifulSoup(html or "", "html.parser")
    products: list[dict[str, Any]] = []
    for group in soup.select(".allm_history-item-group"):
        name_node = group.select_one(".allm_history-item-summary__name")
        name = _norm(name_node.get_text(" ", strip=True)) if name_node else ""
        if not name:
            continue
        qty_text = _dd_after(group, "数量")
        qty = int(re.sub(r"[^\d]", "", unicodedata.normalize("NFKC", qty_text)) or 0) or None
        price_node = group.select_one(".allm_history-item-summary__price-number")
        unit_cost = _yen(price_node.get_text(" ", strip=True)) if price_node else None
        apply_no = re.sub(r"[^\d]", "", _dd_after(group, "お申し込み番号"))
        products.append(
            {
                "name": name,
                "shop": SHOP,
                "unit_cost": unit_cost,
                "image_url": "",
                "source_url": (
                    f"https://www.felissimo.co.jp/gs/search/?keyword={apply_no}" if apply_no else ""
                ),
                "ip": "",
                "barcode": "",
                "qty": qty,
                "expected_ship_at": None,
                "expected_ship_period": None,
            }
        )

    page_text = soup.get_text("\n", strip=True)
    order_ref = re.sub(r"[^\d]", "", _labelled_value(page_text, "ご注文番号"))
    slip = re.sub(r"[^\d]", "", _labelled_value(page_text, "お届け番号（伝票番号）"))
    fee = _yen(_labelled_value(page_text, "送料"))
    total_match = re.search(r"総合計[^\n]*\n(?:[^\n]*点\n)?\s*(¥[\d,]+)", page_text)
    total = _yen(total_match.group(1)) if total_match else None
    return {
        "products": products,
        "order_ref": order_ref,
        "slip_no": slip,
        "shipping_fee": fee,
        "order_total": total,
    }
