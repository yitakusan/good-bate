from __future__ import annotations

import re
from datetime import datetime, timezone
from typing import Any, Optional

from fastapi import HTTPException

from app.database import get_conn
from app.models import LineCreate, OrderCreate, OrderUpdate
from app.product_kind import ProductKindNormalizer
from app.services import action_log
from app.services.product_catalog import enrich_products
from app.services.order_status import sync_order_status
from app.settings import get_settings
from app.tracking_links import tracking_url
from app.warehouse_scope import (
    ensure_visible,
    shipment_scope_sql,
    stamp_warehouse_id,
    warehouse_and,
)

# ============================================================
# FEATURE: ORDER
#
# [用途] 库存订单 CRUD、状态统计、店铺列表
# [接口] /api/orders*  GET /api/stats  GET /api/shops
# [数据库] orders, items
# [代码索引] docs/CODE_INDEX.md#feature-order
# ============================================================


def _product_kind_detector() -> ProductKindNormalizer:
    return ProductKindNormalizer(get_settings().product_kind_path)


def _resolve_product_kind(name: str, explicit: str = "") -> str:
    text = (explicit or "").strip()
    if text:
        return text
    return _product_kind_detector().detect(name)

_EXPECTED_SHIP_RE = re.compile(r"^\d{4}-\d{2}(-\d{2})?$")
_VALID_PERIODS = frozenset({"early", "mid", "late"})


def _now() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


def _normalize_expected_ship(value: Optional[str]) -> Optional[str]:
    if value is None:
        return None
    text = value.strip()
    if not text:
        return None
    if not _EXPECTED_SHIP_RE.fullmatch(text):
        raise HTTPException(
            status_code=400,
            detail="expected_ship_at must be YYYY-MM or YYYY-MM-DD",
        )
    return text[:7]


def _normalize_expected_period(
    value: Optional[str], *, has_month: bool
) -> Optional[str]:
    if value is None or (isinstance(value, str) and not value.strip()):
        return None
    text = value.strip() if isinstance(value, str) else value
    if text not in _VALID_PERIODS:
        raise HTTPException(
            status_code=400,
            detail="expected_ship_period must be early, mid, or late",
        )
    if not has_month:
        raise HTTPException(
            status_code=400,
            detail="expected_ship_period requires expected_ship_at",
        )
    return text


def _attach_line_shipments(conn, item: dict[str, Any]) -> dict[str, Any]:
    rows = conn.execute(
        """
        SELECT s.id AS shipment_id, s.direction, s.tracking_no, s.carrier, s.box_no, si.qty
        FROM shipment_items si
        JOIN shipments s ON s.id = si.shipment_id
        WHERE si.item_id = ?
        ORDER BY s.id DESC
        """,
        (item["id"],),
    ).fetchall()
    shipped_qty = sum(row["qty"] for row in rows if row["direction"] == "outbound")
    item["stock_qty"] = max(0, item["qty"] - shipped_qty) if item["status"] == "in_stock" else 0
    for direction in ("inbound", "outbound"):
        item[f"{direction}_shipment_id"] = None
        item[f"{direction}_tracking_no"] = None
        item[f"{direction}_carrier"] = None
        item[f"{direction}_tracking_url"] = None
    item["outbound_box_no"] = None
    for row in rows:
        direction = row["direction"]
        if direction not in ("inbound", "outbound") or item[f"{direction}_shipment_id"] is not None:
            continue
        prefix = f"{direction}_"
        tracking_no = row["tracking_no"] or ""
        if tracking_no.startswith("__none__"):
            tracking_no = ""
        item[f"{prefix}shipment_id"] = row["shipment_id"]
        item[f"{prefix}tracking_no"] = tracking_no or None
        item[f"{prefix}carrier"] = row["carrier"]
        item[f"{prefix}tracking_url"] = tracking_url(row["carrier"], tracking_no)
        if direction == "outbound" and row["box_no"] is not None:
            item["outbound_box_no"] = row["box_no"]
    return item


def _order_out(conn, order_id: int) -> dict[str, Any]:
    order = conn.execute("SELECT * FROM orders WHERE id = ?", (order_id,)).fetchone()
    ensure_visible(order, "order not found")
    lines = conn.execute(
        "SELECT * FROM items WHERE order_id = ? ORDER BY id",
        (order_id,),
    ).fetchall()
    line_dicts = [_attach_line_shipments(conn, dict(r)) for r in lines]
    result = dict(order)
    result["lines"] = line_dicts
    result["line_count"] = len(line_dicts)
    result["total_qty"] = sum(int(x["qty"]) for x in line_dicts)
    priced = [
        float(x["unit_cost"]) * int(x["qty"])
        for x in line_dicts
        if x.get("unit_cost") is not None
    ]
    goods_total = round(sum(priced), 2) if priced else None
    shipping = result.get("shipping_fee")
    if shipping is not None:
        try:
            shipping = float(shipping)
        except (TypeError, ValueError):
            shipping = None
    rate = result.get("exchange_rate")
    if rate is not None:
        try:
            rate = float(rate)
            if rate <= 0:
                rate = None
        except (TypeError, ValueError):
            rate = None
    result["shipping_fee"] = shipping
    result["exchange_rate"] = rate
    result["goods_total"] = goods_total
    if goods_total is not None or shipping is not None:
        result["order_total"] = round((goods_total or 0) + (shipping or 0), 2)
    else:
        result["order_total"] = None
    if rate is not None:
        result["goods_total_cny"] = (
            round(goods_total * rate, 2) if goods_total is not None else None
        )
        result["shipping_fee_cny"] = (
            round((shipping or 0) * rate, 2) if shipping is not None else None
        )
        if result["order_total"] is not None:
            result["order_total_cny"] = round(result["order_total"] * rate, 2)
        else:
            result["order_total_cny"] = None
    else:
        result["goods_total_cny"] = None
        result["shipping_fee_cny"] = None
        result["order_total_cny"] = None
    return result


def list_orders(
    status: Optional[str] = None,
    shop: Optional[str] = None,
    q: Optional[str] = None,
    expected_ship_month: Optional[str] = None,
) -> list[dict[str, Any]]:
    clauses: list[str] = []
    params: list[Any] = []
    if status:
        clauses.append("o.status = ?")
        params.append(status)
    if shop:
        clauses.append("o.shop = ?")
        params.append(shop)
    if q:
        clauses.append(
            "(o.order_ref LIKE ? OR o.shop LIKE ? OR o.note LIKE ?"
            " OR EXISTS (SELECT 1 FROM items i WHERE i.order_id = o.id"
            " AND (i.name LIKE ? OR i.ip LIKE ? OR i.barcode LIKE ?"
            " OR i.source_url LIKE ?)))"
        )
        like = f"%{q}%"
        params.extend([like, like, like, like, like, like, like])
    if expected_ship_month:
        month = _normalize_expected_ship(expected_ship_month)
        if not month:
            raise HTTPException(
                status_code=400,
                detail="expected_ship_month must be YYYY-MM",
            )
        clauses.append(
            "(o.expected_ship_at = ? OR EXISTS ("
            "SELECT 1 FROM items i WHERE i.order_id = o.id AND i.expected_ship_at = ?))"
        )
        params.extend([month, month])
    wh_sql, wh_params = warehouse_and("o.warehouse_id")
    if wh_sql:
        clauses.append(wh_sql.removeprefix(" AND "))
        params.extend(wh_params)

    where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
    with get_conn() as conn:
        rows = conn.execute(
            f"""
            SELECT o.id FROM orders o
            {where}
            ORDER BY
                (o.order_ref = ''),
                o.order_ref ASC,
                o.id DESC
            """,
            params,
        ).fetchall()
        return [_order_out(conn, r["id"]) for r in rows]


def get_order(order_id: int) -> dict[str, Any]:
    with get_conn() as conn:
        return _order_out(conn, order_id)


def create_order(payload: OrderCreate) -> dict[str, Any]:
    expected_ship_at = _normalize_expected_ship(payload.expected_ship_at)
    expected_ship_period = _normalize_expected_period(
        payload.expected_ship_period, has_month=bool(expected_ship_at)
    )
    shipping_fee = 0.0 if payload.shipping_fee is None else float(payload.shipping_fee)
    if shipping_fee < 0:
        shipping_fee = 0.0
    exchange_rate = None
    if payload.exchange_rate is not None:
        exchange_rate = float(payload.exchange_rate)
        if exchange_rate <= 0:
            raise HTTPException(status_code=400, detail="exchange_rate must be > 0")
    order_ref_clean = payload.order_ref.strip()
    shop_clean = payload.shop.strip()
    with get_conn() as conn:
        if order_ref_clean and shop_clean:
            dup = conn.execute(
                """
                SELECT id FROM orders
                WHERE order_ref = ? AND LOWER(TRIM(shop)) = LOWER(?)
                ORDER BY id LIMIT 1
                """,
                (order_ref_clean, shop_clean),
            ).fetchone()
            if dup:
                raise HTTPException(
                    status_code=409,
                    detail=(
                        f"订单已存在：{shop_clean} 订单号 {order_ref_clean}（库存订单 #{dup['id']}），"
                        "没有重复建单。如要补充商品，请打开该订单添加明细。"
                    ),
                )
        cur = conn.execute(
            """
            INSERT INTO orders (
                order_ref, shop, status, ordered_at, order_qty, shipping_fee,
                exchange_rate, order_image_url, note, expected_ship_at,
                expected_ship_period, warehouse_id
            ) VALUES (?, ?, 'ordered', ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                payload.order_ref.strip(),
                payload.shop.strip(),
                _now(),
                payload.order_qty,
                shipping_fee,
                exchange_rate,
                (payload.order_image_url or "").strip(),
                payload.note.strip(),
                expected_ship_at,
                expected_ship_period,
                stamp_warehouse_id(conn),
            ),
        )
        order_id = int(cur.lastrowid)
        for line in payload.lines:
            _insert_line(conn, order_id, payload.order_ref.strip(), line)
        action_log.record(
            conn,
            "create_order",
            f"新建订单 {payload.order_ref or f'#{order_id}'}（{len(payload.lines)} 行）",
            {"order_id": order_id},
        )
        return _order_out(conn, order_id)


def _barcode_from_same_link(conn, source_url: str) -> str:
    """商品链接相同 → 默认条形码相同：取库里同一链接最近一条已填的条形码。"""
    url = (source_url or "").strip()
    if not url:
        return ""
    row = conn.execute(
        """
        SELECT barcode FROM items
        WHERE source_url = ? AND TRIM(COALESCE(barcode, '')) <> ''
        ORDER BY id DESC LIMIT 1
        """,
        (url,),
    ).fetchone()
    return (row["barcode"] if row else "") or ""


def _insert_line(
    conn,
    order_id: int,
    order_ref: str,
    line: LineCreate,
    *,
    shop_fallback: str = "",
) -> int:
    expected_ship_at = _normalize_expected_ship(line.expected_ship_at)
    expected_ship_period = _normalize_expected_period(
        line.expected_ship_period, has_month=bool(expected_ship_at)
    )
    shop = (line.shop or shop_fallback or "").strip()
    name = line.name.strip()
    product_kind = _resolve_product_kind(name, getattr(line, "product_kind", "") or "")
    # 商品库：有链接（或按完整商品名唯一对应的链接）时，补空的条码、链接、图片
    catalog_row = {
        "name": name,
        "source_url": line.source_url.strip(),
        "barcode": line.barcode.strip(),
        "image_url": line.image_url.strip(),
    }
    enrich_products(conn, [catalog_row])
    source_url = catalog_row["source_url"]
    image_url = catalog_row["image_url"]
    barcode = catalog_row["barcode"] or _barcode_from_same_link(conn, source_url)
    cur = conn.execute(
        """
        INSERT INTO items (
            order_id, name, shop, order_ref, qty, unit_cost, status,
            ordered_at, expected_ship_at, expected_ship_period, barcode, note,
            animegood_product_id, ip, product_kind, image_url, source_url
        ) VALUES (?, ?, ?, ?, ?, ?, 'ordered', ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            order_id,
            name,
            shop,
            order_ref,
            line.qty,
            line.unit_cost,
            _now(),
            expected_ship_at,
            expected_ship_period,
            barcode,
            line.note.strip(),
            line.animegood_product_id,
            line.ip.strip(),
            product_kind,
            image_url,
            source_url,
        ),
    )
    return int(cur.lastrowid)


def add_lines(order_id: int, lines: list[LineCreate]) -> dict[str, Any]:
    if not lines:
        raise HTTPException(status_code=400, detail="lines required")
    with get_conn() as conn:
        order = conn.execute(
            "SELECT id, status, order_ref, shop FROM orders WHERE id = ?",
            (order_id,),
        ).fetchone()
        if not order:
            raise HTTPException(status_code=404, detail="order not found")
        if order["status"] == "cancelled":
            raise HTTPException(
                status_code=400, detail="cannot add lines to cancelled order"
            )
        new_ids = [
            _insert_line(
                conn,
                order_id,
                order["order_ref"] or "",
                line,
                shop_fallback=order["shop"] or "",
            )
            for line in lines
        ]
        sync_order_status(conn, order_id)
        action_log.record(
            conn,
            "add_lines",
            f"订单 #{order_id} 追加 {len(lines)} 行",
            {"order_id": order_id, "item_ids": new_ids},
        )
        return _order_out(conn, order_id)


def update_order(order_id: int, payload: OrderUpdate) -> dict[str, Any]:
    data = payload.model_dump(exclude_unset=True)
    if not data:
        return get_order(order_id)

    if "status" in data and data["status"] not in ("cancelled",):
        current = get_order(order_id)
        if data["status"] != current["status"]:
            raise HTTPException(
                status_code=400,
                detail="status changes other than cancelled must go through inbound/outbound",
            )

    if "shipping_fee" in data:
        fee = data["shipping_fee"]
        data["shipping_fee"] = 0.0 if fee is None else max(0.0, float(fee))

    if "exchange_rate" in data:
        rate = data["exchange_rate"]
        if rate is None:
            data["exchange_rate"] = None
        else:
            rate = float(rate)
            if rate <= 0:
                raise HTTPException(status_code=400, detail="exchange_rate must be > 0")
            data["exchange_rate"] = rate

    if "expected_ship_at" in data:
        data["expected_ship_at"] = _normalize_expected_ship(data["expected_ship_at"])
        if data["expected_ship_at"] is None:
            data["expected_ship_period"] = None

    if "expected_ship_period" in data or "expected_ship_at" in data:
        current = get_order(order_id)
        month = (
            data["expected_ship_at"]
            if "expected_ship_at" in data
            else current.get("expected_ship_at")
        )
        period_raw = (
            data["expected_ship_period"]
            if "expected_ship_period" in data
            else current.get("expected_ship_period")
        )
        data["expected_ship_period"] = _normalize_expected_period(
            period_raw, has_month=bool(month)
        )

    with get_conn() as conn:
        conn.execute("BEGIN IMMEDIATE")
        exists = conn.execute(
            "SELECT id, status, order_ref FROM orders WHERE id = ?",
            (order_id,),
        ).fetchone()
        if not exists:
            raise HTTPException(status_code=404, detail="order not found")

        prev_status = exists["status"]
        fields = []
        params: list[Any] = []
        for key, value in data.items():
            if isinstance(value, str) and key != "status":
                value = value.strip()
            fields.append(f"{key} = ?")
            params.append(value)
        params.append(order_id)
        conn.execute(
            f"UPDATE orders SET {', '.join(fields)} WHERE id = ?",
            params,
        )

        if "order_ref" in data:
            conn.execute(
                "UPDATE items SET order_ref = ? WHERE order_id = ?",
                (data["order_ref"], order_id),
            )
        if "shop" in data:
            # only fill blank line shops? keep order shop as header; don't overwrite lines
            pass

        if data.get("status") == "cancelled" and prev_status != "cancelled":
            outbound = conn.execute(
                """
                SELECT 1 FROM items i JOIN shipment_items si ON si.item_id = i.id
                JOIN shipments s ON s.id = si.shipment_id
                WHERE i.order_id = ? AND s.direction = 'outbound' LIMIT 1
                """,
                (order_id,),
            ).fetchone()
            if outbound:
                raise HTTPException(status_code=409, detail="订单已有出库记录，不能整单取消")
            line_rows = conn.execute(
                "SELECT id, status FROM items WHERE order_id = ?",
                (order_id,),
            ).fetchall()
            restores = [{"id": r["id"], "status": r["status"]} for r in line_rows]
            conn.execute(
                "UPDATE items SET status = 'cancelled' WHERE order_id = ? AND status != 'cancelled'",
                (order_id,),
            )
            action_log.record(
                conn,
                "cancel_order",
                f"取消订单 {exists['order_ref'] or f'#{order_id}'}",
                {
                    "order_id": order_id,
                    "prev_status": prev_status,
                    "item_restores": restores,
                },
            )
        return _order_out(conn, order_id)


def get_stats() -> dict[str, int]:
    with get_conn() as conn:
        order_sql, order_params = warehouse_and("warehouse_id")
        ship_sql, ship_params = shipment_scope_sql()
        order_where = f"WHERE 1=1{order_sql}"
        ship_where = f"WHERE 1=1{(' AND ' + ship_sql) if ship_sql else ''}"
        order_counts = {
            r["status"]: r["cnt"]
            for r in conn.execute(
                f"SELECT status, COUNT(*) AS cnt FROM orders {order_where} GROUP BY status",
                order_params,
            ).fetchall()
        }
        ship_counts = {
            r["status"]: r["cnt"]
            for r in conn.execute(
                f"SELECT status, COUNT(*) AS cnt FROM shipments {ship_where} GROUP BY status",
                ship_params,
            ).fetchall()
        }
        inbound_shipments_shipped = conn.execute(
            f"""
            SELECT COUNT(*) FROM shipments
            {ship_where} AND status = 'shipped' AND direction = 'inbound'
            """,
            ship_params,
        ).fetchone()[0]
        outbound_shipments_shipped = conn.execute(
            f"""
            SELECT COUNT(*) FROM shipments
            {ship_where} AND status = 'shipped' AND direction = 'outbound'
            """,
            ship_params,
        ).fetchone()[0]
        orders_total = conn.execute(
            f"SELECT COUNT(*) FROM orders {order_where}",
            order_params,
        ).fetchone()[0]
    return {
        "ordered": order_counts.get("ordered", 0),
        "inbound_shipped": order_counts.get("inbound_shipped", 0),
        "in_stock": order_counts.get("in_stock", 0),
        "outbound_shipped": order_counts.get("outbound_shipped", 0),
        "delivered": order_counts.get("delivered", 0),
        "cancelled": order_counts.get("cancelled", 0),
        "inbound_shipments_shipped": inbound_shipments_shipped,
        "outbound_shipments_shipped": outbound_shipments_shipped,
        "shipments_delivered": ship_counts.get("delivered", 0),
        "orders_total": orders_total,
    }


def list_shops() -> list[str]:
    with get_conn() as conn:
        rows = conn.execute(
            """
            SELECT DISTINCT shop FROM orders
            WHERE shop != ''
            """
            + warehouse_and("warehouse_id")[0]
            + """
            ORDER BY shop COLLATE NOCASE
            """,
            warehouse_and("warehouse_id")[1],
        ).fetchall()
        return [r["shop"] for r in rows]
