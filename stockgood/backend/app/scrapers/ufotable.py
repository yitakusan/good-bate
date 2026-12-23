"""webshop.ufotable.co.jp（ufotable WEBSHOP）商品页。

网页是靠脚本加载的空壳，商品内容取自网站自己的公开接口 `/UFWE/product/{商品编号}`：

- 价格是税込；编号大多就是 JAN；
- 发货时间写在说明里（出荷開始予定日）。`releaseDate` 是开始销售的日子，不能当发货时间；
- Blu-ray / DVD 这类有几个版本的商品，每个版本各有编号和价格。列表里点进去用的是第一个版本
  的编号，所以链接是第一个编号时列出全部版本，是别的编号时只取那一个；
- 已下架的商品接口返回 404。
"""

from __future__ import annotations

import json
from datetime import date
from typing import Any

import httpx

from app.scrapers.jan import canonicalize_jan
from app.scrapers.page_status import no_answer_message, refusal_message
from app.scrapers.preview import HEADERS, _extract_release_from_text, _product_dict, _to_price
from app.scrapers.product_links import product_id_in_link, shop_host

SHOP = "webshop.ufotable.co.jp"
BASE = "https://webshop.ufotable.co.jp"
API_PRODUCT = "https://client-api.modd.com/UFWE/product"


def is_ufotable_product_url(url: str) -> bool:
    return shop_host(url) == SHOP and bool(product_id_in_link(url))


def _listed_on(item: dict[str, Any]) -> date | None:
    try:
        return date.fromisoformat(str(item.get("validAfter") or "")[:10])
    except ValueError:
        return None


def products_from_api(item: dict[str, Any], code: str = "") -> list[dict[str, Any]]:
    variations = [v for v in item.get("variations") or [] if v.get("productCode")]
    if not variations:
        return []
    chosen = [v for v in variations[1:] if v["productCode"] == code]
    works = [
        str(category.get("displayName") or "")
        for category in item.get("categories") or []
        if category.get("groupName") == "works"
    ]
    images = item.get("images") or []
    release = _extract_release_from_text(
        "\n".join(str(text) for text in item.get("descriptions") or []), today=_listed_on(item)
    )
    title = str(item.get("title") or "")
    rows = []
    for variation in chosen or variations:
        product_code = str(variation["productCode"])
        row = _product_dict(
            name=str(variation.get("title") or title) if len(variations) > 1 else title,
            source_url=f"{BASE}/product/detail/{product_code}",
            shop=SHOP,
            unit_cost=_to_price(variation.get("price")),
            image_url=str(images[0].get("url") or "") if images else "",
            barcode=canonicalize_jan(product_code, require_jp_prefix=True) or "",
            search_text=" ".join(works),
            release_date=release,
        )
        row["needs_choice"] = len(variations) > 1 and not chosen
        rows.append(row)
    return rows


async def scrape_ufotable_product(client: httpx.AsyncClient, url: str) -> list[dict[str, Any]]:
    code = product_id_in_link(url)
    headers = {**HEADERS, "Origin": BASE, "Referer": f"{BASE}/"}
    try:
        resp = await client.get(f"{API_PRODUCT}/{code}", headers=headers, timeout=25.0)
        refused = refusal_message(url, status=resp.status_code, final_url=url, html="")
        item = {} if refused else resp.json()
    except (httpx.HTTPError, json.JSONDecodeError) as exc:
        raise ValueError(no_answer_message(url)) from exc
    if refused:
        raise ValueError(refused)
    return products_from_api(item, code) if isinstance(item, dict) else []
