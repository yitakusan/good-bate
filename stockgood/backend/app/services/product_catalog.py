"""商品库：按商品链接记住名字、JAN、图片等；下次抓取同一链接时自动补空字段。

规则：
- 只补「空」字段，不覆盖抓取到的内容；价格不自动补（价格会变）。
- 同一链接下按商品名区分（WEGO 等同链接多款不同 JAN）；只有链接下库里仅一条时才按链接补。
- 抓取结果里的数据会被记下来（有值的字段才覆盖旧值，空值保留旧值）。
"""

from __future__ import annotations

import logging
import sqlite3
from datetime import datetime, timezone
from typing import Any
from urllib.parse import urlsplit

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


def enrich_products(conn: sqlite3.Connection, products: list[dict[str, Any]]) -> int:
    """用商品库补空字段，返回补了几个商品。"""
    filled = 0
    for product in products:
        key = url_key(product.get("source_url"))
        nk = name_key(product.get("name"))
        if key:
            rows = conn.execute(
                "SELECT * FROM product_catalog WHERE url_key = ?", (key,)
            ).fetchall()
            if not rows:
                continue
            row = next((r for r in rows if r["name_key"] == nk), None)
            if row is None:
                if len(rows) != 1:
                    continue
                row = rows[0]
        else:
            # 页面没有商品链接（如 EDITH 订单页）：按完整商品名找，只有唯一一个链接时才用。
            if not nk:
                continue
            rows = conn.execute(
                "SELECT * FROM product_catalog WHERE name_key = ?", (nk,)
            ).fetchall()
            if len({r["url_key"] for r in rows}) != 1:
                continue
            row = rows[0]
            if not row["source_url"]:
                continue
            product["source_url"] = row["source_url"]
        changed = False
        for field in _FILLABLE:
            if str(product.get(field) or "").strip() or not row[field]:
                continue
            product[field] = row[field]
            changed = True
        if changed:
            filled += 1
    for product in products:
        if not str(product.get("barcode") or "").strip():
            jan = jan_from_url(product.get("source_url"))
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
