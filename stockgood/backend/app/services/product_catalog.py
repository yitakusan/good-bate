"""商品库：按商品链接记住名字、JAN、图片等；下次抓取同一链接时自动补空字段。

规则：
- 只补「空」字段，不覆盖抓取到的内容；价格不自动补（价格会变）。
- 同一链接下按商品名区分（WEGO 等同链接多款不同 JAN）；只有链接下库里仅一条时才按链接补。
- Shopify 商品页每个款式各记一条，链接带 ?variant=。订单页只有不带款式的链接，按款式名对上再补；
  对不上就留空，不拿别的款式的条码来补。
- 抓取结果里的数据会被记下来（有值的字段才覆盖旧值，空值保留旧值）。
"""

from __future__ import annotations

import logging
import re
import sqlite3
from datetime import datetime, timezone
from itertools import combinations
from typing import Any
from urllib.parse import unquote, urlsplit

from app.database import get_conn
from app.scrapers.jan import canonicalize_jan

logger = logging.getLogger(__name__)

CATALOG_DDL = """
CREATE TABLE IF NOT EXISTS product_catalog (
    url_key TEXT NOT NULL,
    name_key TEXT NOT NULL,
    source_url TEXT NOT NULL DEFAULT '',
    shop TEXT NOT NULL DEFAULT '',
    name TEXT NOT NULL DEFAULT '',
    barcode TEXT NOT NULL DEFAULT '',
    image_url TEXT NOT NULL DEFAULT '',
    release_date TEXT NOT NULL DEFAULT '',
    ip TEXT NOT NULL DEFAULT '',
    updated_at TEXT NOT NULL,
    PRIMARY KEY (url_key, name_key)
);
"""

_FILLABLE = ("name", "barcode", "image_url", "release_date", "ip")


def url_key(url: Any) -> str:
    raw = str(url or "").strip()
    if not raw:
        return ""
    parts = urlsplit(raw)
    if parts.scheme not in ("http", "https") or not parts.netloc:
        return ""
    path = parts.path.rstrip("/") or "/"
    if "/products/" in path:
        # Shopify 的订单页写 /products/%E3%83%88…，商品接口给的是日文原字，要当成同一个链接。
        # 其他店照原样：animate、gamers 的 %E3… 链接以前就是这样记的，改了会找不到已记下的条码
        path = unquote(path)
    query = f"?{parts.query}" if parts.query else ""
    return f"{parts.netloc.lower()}{path}{query}"


def jan_from_url(url: Any) -> str:
    """链接最后一段是 13 位数字（且通过 JAN 校验位）时，就是条码（如 EDITH /products/4571694205973）。"""
    raw = str(url or "").strip()
    if not raw:
        return ""
    last = urlsplit(raw).path.rstrip("/").rsplit("/", 1)[-1]
    if len(last) != 13 or not last.isdigit():
        return ""
    return canonicalize_jan(last) or ""


def name_key(name: Any) -> str:
    return "".join(str(name or "").split()).lower()


_VARIANT_QUERY = "?variant="
# 款式写在品名后面：订单页「品名 (白 / M)」，商品页「品名 - 白 / M」
_STYLE_START_RE = re.compile(r" (?:\(|- )")


def _is_one_style(url: Any, name: Any) -> bool:
    """这一行是同一链接下的某一款。链接本身的条码、别的款式的条码都不一定是它的。"""
    return _VARIANT_QUERY in str(url or "") or bool(
        re.search(r"\S \(.+\)$", str(name or "").strip())
    )


def _style_name_keys(name: Any) -> list[str]:
    """订单页的品名 → 商品页上同一款可能的写法。所有款式都相同的选项（如尺寸只有 F），商品页不写。"""
    text = str(name or "").strip()
    keys: list[str] = []
    for start in _STYLE_START_RE.finditer(text):
        style = text[start.end() :]
        if start[0].endswith("("):
            if not style.endswith(")"):
                continue
            style = style[:-1]
        options = style.split(" / ")
        for count in range(len(options), 0, -1):
            keys += [
                name_key(f"{text[: start.start()]} - {' / '.join(chosen)}")
                for chosen in combinations(options, count)
            ]
    return keys


def _rows_for_link(conn: sqlite3.Connection, key: str, name: Any) -> list[sqlite3.Row]:
    """商品库里属于这一款的记录，最贴切的在前。"""
    same_link = conn.execute(
        "SELECT * FROM product_catalog WHERE url_key = ?", (key,)
    ).fetchall()
    found = [row for row in same_link if row["name_key"] == name_key(name)]
    if _VARIANT_QUERY not in key:
        variants = conn.execute(
            "SELECT * FROM product_catalog WHERE url_key > ? AND url_key < ?",
            (key + _VARIANT_QUERY, key + _VARIANT_QUERY + "~"),
        ).fetchall()
        by_name = {row["name_key"]: row for row in variants}
        style = next((k for k in _style_name_keys(name) if k in by_name), None)
        if style:
            found.append(by_name[style])
    if found or len(same_link) != 1:
        return found
    only = same_link[0]
    different_style = _is_one_style(key, name) and _is_one_style(key, only["name"])
    return [] if different_style else [only]


def _rows_for_name(conn: sqlite3.Connection, name: Any) -> list[sqlite3.Row]:
    """页面没有商品链接（如 EDITH 订单页）：按完整商品名找，只有唯一一个链接时才用。"""
    for key in (name_key(name), *_style_name_keys(name)):
        rows = conn.execute(
            "SELECT * FROM product_catalog WHERE name_key = ?", (key,)
        ).fetchall()
        if key and rows:
            only_one = len({row["url_key"] for row in rows}) == 1 and rows[0]["source_url"]
            return rows[:1] if only_one else []
    return []


def enrich_products(conn: sqlite3.Connection, products: list[dict[str, Any]]) -> int:
    """用商品库补空字段，返回补了几个商品。"""
    filled = 0
    for product in products:
        key = url_key(product.get("source_url"))
        name = product.get("name")
        rows = _rows_for_link(conn, key, name) if key else _rows_for_name(conn, name)
        if rows and not key:
            product["source_url"] = rows[0]["source_url"]
        changed = False
        for field in _FILLABLE:
            value = next((row[field] for row in rows if row[field]), "")
            if value and not str(product.get(field) or "").strip():
                product[field] = value
                changed = True
        if changed:
            filled += 1
    for product in products:
        url = product.get("source_url")
        if str(product.get("barcode") or "").strip() or _is_one_style(url, product.get("name")):
            continue
        jan = jan_from_url(url)
        if jan:
            product["barcode"] = jan
            filled += 1
    return filled


def remember_products(conn: sqlite3.Connection, products: list[dict[str, Any]]) -> int:
    """把有链接和名字的商品记进商品库，返回记了几条。"""
    now = datetime.now(timezone.utc).isoformat(timespec="seconds")
    saved = 0
    for product in products:
        key = url_key(product.get("source_url"))
        name = str(product.get("name") or "").strip()
        if not key or not name:
            continue
        nk = name_key(name)
        old = conn.execute(
            "SELECT * FROM product_catalog WHERE url_key = ? AND name_key = ?", (key, nk)
        ).fetchone()
        values: dict[str, str] = {}
        for field in _FILLABLE:
            new = str(product.get(field) or "").strip()
            values[field] = new or (str(old[field]) if old else "")
        values["name"] = name if str(product.get("name") or "").strip() else values["name"]
        shop = str(product.get("shop") or "").strip() or (str(old["shop"]) if old else "")
        conn.execute(
            """
            INSERT INTO product_catalog
                (url_key, name_key, source_url, shop, name, barcode, image_url, release_date, ip, updated_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(url_key, name_key) DO UPDATE SET
                source_url = excluded.source_url,
                shop = excluded.shop,
                name = excluded.name,
                barcode = excluded.barcode,
                image_url = excluded.image_url,
                release_date = excluded.release_date,
                ip = excluded.ip,
                updated_at = excluded.updated_at
            """,
            (
                key, nk, str(product.get("source_url") or "").strip(), shop,
                values["name"], values["barcode"], values["image_url"],
                values["release_date"], values["ip"], now,
            ),
        )
        saved += 1
    return saved


def apply_catalog(result: dict[str, Any]) -> dict[str, Any]:
    """抓取接口的统一出口：先用商品库补空字段，再把结果记进商品库。出错只记日志，不影响抓取。"""
    products = result.get("products") if isinstance(result, dict) else None
    if not isinstance(products, list) or not products:
        return result
    try:
        with get_conn() as conn:
            enrich_products(conn, products)
            remember_products(conn, products)
    except Exception:  # noqa: BLE001 - 商品库不能拖垮抓取
        logger.exception("product catalog update failed")
    return result
