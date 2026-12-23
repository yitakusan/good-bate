from __future__ import annotations

import json
from datetime import datetime, timezone
from typing import Any, Optional

from fastapi import HTTPException

from app.auth_context import get_actor_user_id
from app.database import get_conn
from app.services.order_status import outbound_quantities, sync_order_status, sync_orders_for_items, sync_outbound_item_status

# ============================================================
# FEATURE: ACTION_LOG
#
# [用途] 写操作记录与撤回
# [接口] /api/action-logs*
# [数据库] action_logs
# [代码索引] docs/CODE_INDEX.md#feature-action_log
# ============================================================


def _now() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


def record(
    conn,
    action_type: str,
    summary: str,
    payload: dict[str, Any],
    actor_user_id: Optional[int] = None,
) -> dict[str, Any]:
    actor = actor_user_id if actor_user_id is not None else get_actor_user_id()
    cur = conn.execute(
        """
        INSERT INTO action_logs (action_type, summary, payload_json, created_at, actor_user_id)
        VALUES (?, ?, ?, ?, ?)
        """,
        (action_type, summary, json.dumps(payload, ensure_ascii=False), _now(), actor),
    )
    row = conn.execute(
        "SELECT * FROM action_logs WHERE id = ?", (cur.lastrowid,)
    ).fetchone()
    return _row_out(row)


def list_logs(limit: int = 50) -> list[dict[str, Any]]:
    limit = max(1, min(limit, 200))
    with get_conn() as conn:
        rows = conn.execute(
            """
            SELECT * FROM action_logs
            ORDER BY id DESC
            LIMIT ?
            """,
            (limit,),
        ).fetchall()
        return [_row_out(r) for r in rows]


def get_latest_undoable() -> Optional[dict[str, Any]]:
    with get_conn() as conn:
        row = conn.execute(
            """
            SELECT * FROM action_logs
            WHERE undone_at IS NULL
            ORDER BY id DESC
            LIMIT 1
            """
        ).fetchone()
        return _row_out(row) if row else None


def _undo_split_item(conn, payload: dict[str, Any]) -> None:
    """把到货扫码台拆出的剩余行并回原行（两行都还没进运单时才可以）。"""
    item_id = int(payload["item_id"])
    rest_id = int(payload["rest_item_id"])
    rows = {
        int(r["id"]): r
        for r in conn.execute(
            "SELECT id, status, qty, order_id FROM items WHERE id IN (?, ?)", (item_id, rest_id)
        ).fetchall()
    }
    if item_id not in rows or rest_id not in rows:
        raise HTTPException(status_code=400, detail="拆分的明细已不存在，无法撤回")
    if any(r["status"] != "ordered" for r in rows.values()) or conn.execute(
        "SELECT 1 FROM shipment_items WHERE item_id IN (?, ?)", (item_id, rest_id)
    ).fetchone():
        raise HTTPException(status_code=400, detail="拆分后的明细已进库或出库，请先撤回那些操作")
    conn.execute(
        "UPDATE items SET qty = ? WHERE id = ?",
        (int(rows[item_id]["qty"]) + int(rows[rest_id]["qty"]), item_id),
    )
    conn.execute("DELETE FROM items WHERE id = ?", (rest_id,))
    from app.services.order_status import sync_order_status

    if rows[item_id]["order_id"] is not None:
        sync_order_status(conn, int(rows[item_id]["order_id"]))


def undo(log_id: int) -> dict[str, Any]:
    with get_conn() as conn:
        conn.execute("BEGIN IMMEDIATE")
        row = conn.execute(
            "SELECT * FROM action_logs WHERE id = ?", (log_id,)
        ).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="action log not found")
        if row["undone_at"]:
            raise HTTPException(status_code=400, detail="already undone")

        latest = conn.execute(
            """
            SELECT id FROM action_logs
            WHERE undone_at IS NULL
            ORDER BY id DESC
            LIMIT 1
            """
        ).fetchone()
        if not latest or latest["id"] != log_id:
            raise HTTPException(
                status_code=400,
                detail="only the latest undoable action can be undone",
            )

        payload = json.loads(row["payload_json"])
        action_type = row["action_type"]
        if action_type == "create_shipment":
            _undo_create_shipment(conn, payload)
        elif action_type == "confirm_shipment":
            _undo_confirm_shipment(conn, payload)
        elif action_type == "confirm_outbound_batch":
            for shipment_id in payload["shipment_ids"]:
                _undo_outbound_confirmation(conn, shipment_id)
        elif action_type == "create_outbound_batch":
            _undo_create_outbound_batch(conn, payload)
        elif action_type == "cancel_item":
            _undo_cancel_item(conn, payload)
        elif action_type == "cancel_order":
            _undo_cancel_order(conn, payload)
        elif action_type in ("create_item", "create_items_batch"):
            _undo_create_items(conn, payload)
        elif action_type == "create_order":
            _undo_create_order(conn, payload)
        elif action_type == "create_order_batch":
            _undo_create_order_batch(conn, payload)
        elif action_type == "add_lines":
            _undo_add_lines(conn, payload)
        elif action_type == "split_item":
            _undo_split_item(conn, payload)
        else:
            raise HTTPException(
                status_code=400, detail=f"unsupported action type: {action_type}"
            )

        conn.execute(
            "UPDATE action_logs SET undone_at = ? WHERE id = ?",
            (_now(), log_id),
        )
        updated = conn.execute(
            "SELECT * FROM action_logs WHERE id = ?", (log_id,)
        ).fetchone()
        return _row_out(updated)


_STOCK_STATUS = {
    "ordered": "已下单",
    "inbound_shipped": "入库在途",
    "in_stock": "仓内库存",
    "outbound_shipped": "出库在途",
    "delivered": "已签收",
}


def _stock_flow(action_type: str, payload_json: str) -> tuple[str | None, str | None]:
    try:
        payload = json.loads(payload_json)
    except (TypeError, ValueError):
        return None, None
    if not isinstance(payload, dict):
        return None, None
    direction = payload.get("direction")
    if action_type == "create_shipment" and direction == "inbound":
        return "已下单", "入库在途"
    if action_type == "confirm_shipment":
        if direction == "inbound":
            return "入库在途", "仓内库存"
        if direction == "outbound":
            return "出库在途", "已签收"
    batch_id = payload.get("batch_id")
    if action_type == "create_outbound_batch":
        return "仓内库存", f"出库批次 #{batch_id}" if batch_id else "出库在途"
    if action_type == "confirm_outbound_batch":
        return f"出库批次 #{batch_id}" if batch_id else "出库在途", "已签收"
    if action_type in ("cancel_order", "cancel_item"):
        previous = payload.get("prev_status")
        if isinstance(previous, str) and previous in _STOCK_STATUS:
            return _STOCK_STATUS[previous], "已取消"
    return None, None


def _row_out(row) -> dict[str, Any]:
    keys = row.keys()
    flow_from, flow_to = _stock_flow(row["action_type"], row["payload_json"])
    return {
        "id": row["id"],
        "action_type": row["action_type"],
        "summary": row["summary"],
        "created_at": row["created_at"],
        "undone_at": row["undone_at"],
        "undoable": row["undone_at"] is None,
        "actor_user_id": row["actor_user_id"] if "actor_user_id" in keys else None,
        "flow_from": flow_from,
        "flow_to": flow_to,
    }


def _undo_create_shipment(conn, payload: dict[str, Any]) -> None:
    shipment_id = payload["shipment_id"]
    ship = conn.execute(
        "SELECT * FROM shipments WHERE id = ?", (shipment_id,)
    ).fetchone()
    if not ship:
        raise HTTPException(status_code=400, detail="shipment already removed")
    if ship["status"] != "shipped":
        raise HTTPException(
            status_code=400,
            detail="shipment already confirmed; undo confirm first if needed",
        )

    item_ids = [item["id"] for item in payload["item_restores"]]
    for item in payload["item_restores"]:
        current = conn.execute(
            "SELECT status FROM items WHERE id = ?", (item["id"],)
        ).fetchone()
        if not current:
            raise HTTPException(status_code=400, detail=f"item {item['id']} missing")
        expected = (
            "inbound_shipped"
            if payload.get("direction") == "inbound"
            else "outbound_shipped"
        )
        if current["status"] != expected:
            raise HTTPException(
                status_code=400,
                detail=f"item {item['id']} status changed; cannot undo",
            )
        conn.execute(
            "UPDATE items SET status = ? WHERE id = ?",
            (item["status"], item["id"]),
        )

    conn.execute("DELETE FROM shipments WHERE id = ?", (shipment_id,))
    sync_orders_for_items(conn, item_ids)


def _undo_outbound_confirmation(conn, shipment_id: int) -> None:
    updated = conn.execute(
        """
        UPDATE shipments SET status = 'shipped', delivered_at = NULL
        WHERE id = ? AND direction = 'outbound' AND status = 'delivered'
        """,
        (shipment_id,),
    )
    if updated.rowcount != 1:
        raise HTTPException(status_code=400, detail="shipment is not confirmed")
    ids = [row["item_id"] for row in conn.execute(
        "SELECT item_id FROM shipment_items WHERE shipment_id = ?", (shipment_id,)
    )]
    for iid in ids:
        sync_outbound_item_status(conn, iid)
    sync_orders_for_items(conn, ids)


def _undo_confirm_shipment(conn, payload: dict[str, Any]) -> None:
    if payload.get("quantity_allocations"):
        _undo_outbound_confirmation(conn, payload["shipment_id"])
        return
    shipment_id = payload["shipment_id"]
    ship = conn.execute(
        "SELECT * FROM shipments WHERE id = ?", (shipment_id,)
    ).fetchone()
    if not ship:
        raise HTTPException(status_code=400, detail="shipment missing")
    if ship["status"] != "delivered":
        raise HTTPException(status_code=400, detail="shipment is not confirmed")

    confirmed_status = (
        "in_stock" if payload.get("direction") == "inbound" else "delivered"
    )
    item_ids = [item["id"] for item in payload["item_restores"]]
    for item in payload["item_restores"]:
        current = conn.execute(
            "SELECT status FROM items WHERE id = ?", (item["id"],)
        ).fetchone()
        if not current:
            raise HTTPException(status_code=400, detail=f"item {item['id']} missing")
        if current["status"] not in (confirmed_status, "cancelled"):
            raise HTTPException(
                status_code=400,
                detail=f"item {item['id']} status changed; cannot undo",
            )
        if current["status"] == "cancelled":
            continue
        if payload.get("direction") == "inbound" and outbound_quantities(conn, item["id"])["packed"]:
            raise HTTPException(status_code=409, detail="已有部分货物出库，不能撤回到仓")
        conn.execute(
            "UPDATE items SET status = ?, arrived_at = ? WHERE id = ?",
            (item["status"], item.get("arrived_at"), item["id"]),
        )

    conn.execute(
        """
        UPDATE shipments
        SET status = 'shipped', delivered_at = NULL
        WHERE id = ?
        """,
        (shipment_id,),
    )
    sync_orders_for_items(conn, item_ids)


def _undo_create_outbound_batch(conn, payload: dict[str, Any]) -> None:
    batch_id = payload["batch_id"]
    batch = conn.execute(
        "SELECT id FROM outbound_batches WHERE id = ?", (batch_id,)
    ).fetchone()
    if not batch:
        raise HTTPException(status_code=400, detail="batch already removed")

    ships = conn.execute(
        "SELECT id, status FROM shipments WHERE batch_id = ?",
        (batch_id,),
    ).fetchall()
    if any(s["status"] != "shipped" for s in ships):
        raise HTTPException(
            status_code=400,
            detail="batch already confirmed; cannot undo",
        )

    if payload.get("quantity_allocations"):
        ids = [row["item_id"] for row in conn.execute(
            """
            SELECT DISTINCT si.item_id FROM shipment_items si
            JOIN shipments s ON s.id = si.shipment_id WHERE s.batch_id = ?
            """,
            (batch_id,),
        )]
        conn.execute("DELETE FROM outbound_batches WHERE id = ?", (batch_id,))
        for iid in ids:
            sync_outbound_item_status(conn, iid)
        sync_orders_for_items(conn, ids)
        return

    for item in payload["item_restores"]:
        current = conn.execute(
            "SELECT status FROM items WHERE id = ?", (item["id"],)
        ).fetchone()
        if not current:
            raise HTTPException(status_code=400, detail=f"item {item['id']} missing")
        if current["status"] != "outbound_shipped":
            raise HTTPException(
                status_code=400,
                detail=f"item {item['id']} status changed; cannot undo",
            )
        conn.execute(
            "UPDATE items SET status = ? WHERE id = ?",
            (item["status"], item["id"]),
        )

    conn.execute("DELETE FROM outbound_batches WHERE id = ?", (batch_id,))
    for oid, prev in (payload.get("order_restores") or {}).items():
        conn.execute(
            "UPDATE orders SET status = ? WHERE id = ?",
            (prev, int(oid)),
        )
    # Prefer re-sync from lines in case restores incomplete
    sync_orders_for_items(conn, [i["id"] for i in payload["item_restores"]])


def _undo_cancel_item(conn, payload: dict[str, Any]) -> None:
    item_id = payload["item_id"]
    current = conn.execute(
        "SELECT status FROM items WHERE id = ?", (item_id,)
    ).fetchone()
    if not current:
        raise HTTPException(status_code=400, detail="item missing")
    if current["status"] != "cancelled":
        raise HTTPException(status_code=400, detail="item is not cancelled")
    conn.execute(
        "UPDATE items SET status = ? WHERE id = ?",
        (payload["prev_status"], item_id),
    )
    if payload.get("order_id") is not None:
        sync_order_status(conn, int(payload["order_id"]))


def _undo_cancel_order(conn, payload: dict[str, Any]) -> None:
    order_id = payload["order_id"]
    for item in payload.get("item_restores") or []:
        conn.execute(
            "UPDATE items SET status = ? WHERE id = ?",
            (item["status"], item["id"]),
        )
    conn.execute(
        "UPDATE orders SET status = ? WHERE id = ?",
        (payload["prev_status"], order_id),
    )


def _undo_create_items(conn, payload: dict[str, Any]) -> None:
    item_ids = payload["item_ids"]
    if not item_ids:
        return
    placeholders = ",".join("?" * len(item_ids))
    rows = conn.execute(
        f"SELECT id, status, order_id FROM items WHERE id IN ({placeholders})",
        item_ids,
    ).fetchall()
    found = {r["id"]: r for r in rows}
    for iid in item_ids:
        if iid not in found:
            raise HTTPException(status_code=400, detail=f"item {iid} already deleted")
        if found[iid]["status"] != "ordered":
            raise HTTPException(
                status_code=400,
                detail=f"item {iid} already progressed; cannot undo create",
            )
    linked = conn.execute(
        f"SELECT item_id FROM shipment_items WHERE item_id IN ({placeholders})",
        item_ids,
    ).fetchall()
    if linked:
        raise HTTPException(
            status_code=400,
            detail="items already linked to shipments; cannot undo create",
        )
    order_ids = {r["order_id"] for r in rows if r["order_id"] is not None}
    conn.execute(
        f"DELETE FROM items WHERE id IN ({placeholders})",
        item_ids,
    )
    for oid in order_ids:
        remaining = conn.execute(
            "SELECT COUNT(*) FROM items WHERE order_id = ?", (oid,)
        ).fetchone()[0]
        if remaining == 0:
            conn.execute("DELETE FROM orders WHERE id = ?", (oid,))


def _undo_create_order(conn, payload: dict[str, Any]) -> None:
    order_id = payload["order_id"]
    order = conn.execute(
        "SELECT id, status FROM orders WHERE id = ?", (order_id,)
    ).fetchone()
    if not order:
        raise HTTPException(status_code=400, detail="order already deleted")
    if order["status"] != "ordered":
        raise HTTPException(
            status_code=400, detail="order already progressed; cannot undo"
        )
    linked = conn.execute(
        """
        SELECT si.item_id FROM shipment_items si
        JOIN items i ON i.id = si.item_id
        WHERE i.order_id = ?
        """,
        (order_id,),
    ).fetchall()
    if linked:
        raise HTTPException(
            status_code=400, detail="order lines already in shipments; cannot undo"
        )
    conn.execute("DELETE FROM orders WHERE id = ?", (order_id,))


def _undo_create_order_batch(conn, payload: dict[str, Any]) -> None:
    for order_id in payload.get("order_ids") or []:
        _undo_create_order(conn, {"order_id": order_id})


def _undo_add_lines(conn, payload: dict[str, Any]) -> None:
    item_ids = payload.get("item_ids") or []
    if not item_ids:
        return
    placeholders = ",".join("?" * len(item_ids))
    rows = conn.execute(
        f"SELECT id, status FROM items WHERE id IN ({placeholders})",
        item_ids,
    ).fetchall()
    found = {r["id"]: r["status"] for r in rows}
    for iid in item_ids:
        if iid not in found:
            raise HTTPException(status_code=400, detail=f"item {iid} missing")
        if found[iid] != "ordered":
            raise HTTPException(
                status_code=400, detail=f"item {iid} already progressed"
            )
    linked = conn.execute(
        f"SELECT item_id FROM shipment_items WHERE item_id IN ({placeholders})",
        item_ids,
    ).fetchall()
    if linked:
        raise HTTPException(status_code=400, detail="lines already in shipments")
    conn.execute(f"DELETE FROM items WHERE id IN ({placeholders})", item_ids)
    if payload.get("order_id") is not None:
        sync_order_status(conn, int(payload["order_id"]))
