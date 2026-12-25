from __future__ import annotations

# ============================================================
# SHARED MODULE
#
# [用途] 可记录、可跳过的幂等 schema 迁移（非 Alembic）
# [使用功能] 全部写路径（init_db）
# [代码索引] docs/CODE_INDEX.md#shared-modules
# ============================================================
import sqlite3
from datetime import datetime, timezone
from typing import Callable

MigrationFn = Callable[[sqlite3.Connection], None]


def _now() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


def _ensure_migrations_table(conn: sqlite3.Connection) -> None:
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS schema_migrations (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT NOT NULL UNIQUE,
            applied_at TEXT NOT NULL
        )
        """
    )


def _applied_names(conn: sqlite3.Connection) -> set[str]:
    rows = conn.execute("SELECT name FROM schema_migrations").fetchall()
    return {r["name"] for r in rows}


def migrate_ensure_legacy_columns(conn: sqlite3.Connection) -> None:
    from app.database import _ensure_column

    _ensure_column(conn, "action_logs", "actor_user_id", "INTEGER")
    _ensure_column(conn, "order_requests", "user_id", "INTEGER")
    _ensure_column(conn, "order_requests", "account_order_no", "TEXT NOT NULL DEFAULT ''")
    _ensure_column(conn, "order_requests", "deposit_rate", "REAL")
    _ensure_column(conn, "order_requests", "deposit_amount", "REAL")
    _ensure_column(conn, "order_requests", "deposit_paid_at", "TEXT")
    _ensure_column(conn, "order_requests", "payment_ref", "TEXT NOT NULL DEFAULT ''")
    conn.execute(
        """
        UPDATE order_requests
        SET account_order_no = request_code
        WHERE IFNULL(TRIM(account_order_no), '') = ''
          AND request_code GLOB 'SG[0-9]*[0-9]-*'
        """
    )
    conn.execute(
        "CREATE INDEX IF NOT EXISTS idx_order_requests_user ON order_requests(user_id)"
    )
    conn.execute(
        "CREATE INDEX IF NOT EXISTS idx_order_requests_account_no ON order_requests(account_order_no)"
    )
    _ensure_column(conn, "items", "source_url", "TEXT NOT NULL DEFAULT ''")
    _ensure_column(conn, "items", "image_url", "TEXT NOT NULL DEFAULT ''")
    _ensure_column(conn, "items", "ip", "TEXT NOT NULL DEFAULT ''")
    _ensure_column(conn, "items", "product_kind", "TEXT NOT NULL DEFAULT ''")
    _ensure_column(conn, "items", "expected_ship_at", "TEXT")
    _ensure_column(conn, "items", "expected_ship_period", "TEXT")
    _ensure_column(conn, "items", "barcode", "TEXT NOT NULL DEFAULT ''")
    _ensure_column(conn, "items", "order_qty", "INTEGER")
    _ensure_column(conn, "items", "order_image_url", "TEXT NOT NULL DEFAULT ''")
    _ensure_column(conn, "items", "order_id", "INTEGER")
    _ensure_column(conn, "orders", "shipping_fee", "REAL")
    _ensure_column(conn, "orders", "exchange_rate", "REAL")
    _ensure_column(conn, "stock_boxes", "parent_id", "INTEGER")
    _ensure_column(conn, "outbound_batches", "goods_jpy", "REAL")
    _ensure_column(conn, "outbound_batches", "order_shipping_jpy", "REAL")
    _ensure_column(conn, "outbound_batches", "goods_receivable_cny", "REAL")
    _ensure_column(conn, "outbound_batches", "freight_exchange_rate", "REAL")
    _ensure_column(conn, "outbound_batches", "freight_unit_price_jpy", "REAL")
    _ensure_column(conn, "outbound_batches", "chargeable_weight", "REAL")
    _ensure_column(conn, "outbound_batches", "freight_cny", "REAL")
    _ensure_column(conn, "outbound_batches", "amount_receivable_cny", "REAL")
    _ensure_column(
        conn, "outbound_batches", "amount_received_cny", "REAL NOT NULL DEFAULT 0"
    )
    _ensure_column(
        conn, "outbound_batches", "payment_status", "TEXT NOT NULL DEFAULT 'unpaid'"
    )
    _ensure_column(
        conn, "outbound_batches", "payment_note", "TEXT NOT NULL DEFAULT ''"
    )
    _ensure_column(conn, "shipments", "direction", "TEXT NOT NULL DEFAULT 'inbound'")
    _ensure_column(conn, "shipments", "carrier", "TEXT NOT NULL DEFAULT 'other'")
    _ensure_column(conn, "shipments", "order_id", "INTEGER")
    _ensure_column(conn, "shipments", "batch_id", "INTEGER")
    _ensure_column(conn, "shipments", "box_no", "INTEGER")
    _ensure_column(conn, "shipments", "note", "TEXT NOT NULL DEFAULT ''")
    _ensure_column(conn, "shipments", "net_weight", "REAL")
    _ensure_column(conn, "shipments", "gross_weight", "REAL")
    _ensure_column(conn, "shipments", "length_cm", "REAL")
    _ensure_column(conn, "shipments", "width_cm", "REAL")
    _ensure_column(conn, "shipments", "height_cm", "REAL")
    _ensure_column(conn, "outbound_batches", "invoice_ship_date", "TEXT")
    _ensure_column(conn, "shipments", "freight_jpy", "REAL")


def migrate_drop_shipments_tracking_unique(conn: sqlite3.Connection) -> None:
    from app.database import _drop_shipments_tracking_unique

    _drop_shipments_tracking_unique(conn)


def migrate_items_to_orders(conn: sqlite3.Connection) -> None:
    from app.database import _migrate_items_to_orders, _table_exists

    if _table_exists(conn, "items"):
        _migrate_items_to_orders(conn)


def migrate_indexes_and_status_cleanup(conn: sqlite3.Connection) -> None:
    conn.execute("CREATE INDEX IF NOT EXISTS idx_items_order_id ON items(order_id)")
    conn.execute(
        "CREATE INDEX IF NOT EXISTS idx_shipments_batch ON shipments(batch_id)"
    )
    conn.execute(
        "CREATE INDEX IF NOT EXISTS idx_items_expected_ship ON items(expected_ship_at)"
    )
    conn.execute("CREATE INDEX IF NOT EXISTS idx_items_barcode ON items(barcode)")
    conn.execute(
        """
        UPDATE items
        SET expected_ship_period = NULL
        WHERE expected_ship_period IS NOT NULL
          AND expected_ship_period NOT IN ('early', 'mid', 'late')
        """
    )
    conn.execute(
        "UPDATE items SET status = 'inbound_shipped' WHERE status = 'in_transit'"
    )
    conn.execute(
        """
        UPDATE shipments
        SET direction = 'inbound'
        WHERE direction IS NULL OR direction NOT IN ('inbound', 'outbound')
        """
    )
    conn.execute(
        """
        UPDATE shipments
        SET carrier = 'other'
        WHERE carrier IS NULL OR carrier NOT IN ('yamato', 'sagawa', 'other')
        """
    )


def migrate_shipments_freight_jpy(conn: sqlite3.Connection) -> None:
    from app.database import _ensure_column

    _ensure_column(conn, "shipments", "freight_jpy", "REAL")


def _stock_box_unique_is_per_warehouse(conn: sqlite3.Connection) -> bool:
    for idx in conn.execute("PRAGMA index_list(stock_boxes)").fetchall():
        if not idx["unique"]:
            continue
        cols = [
            col["name"]
            for col in conn.execute(f"PRAGMA index_info({idx['name']})").fetchall()
        ]
        if cols == ["warehouse_id", "box_no"]:
            return True
    return False


def _rebuild_stock_boxes_per_warehouse(conn: sqlite3.Connection) -> None:
    if not _table_exists_local(conn, "stock_boxes"):
        return
    if _stock_box_unique_is_per_warehouse(conn):
        return
    conn.commit()
    conn.execute("PRAGMA foreign_keys = OFF")
    conn.execute(
        """
        CREATE TABLE stock_boxes__new (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            box_no INTEGER NOT NULL,
            note TEXT NOT NULL DEFAULT '',
            created_at TEXT NOT NULL,
            parent_id INTEGER,
            warehouse_id INTEGER NOT NULL DEFAULT 1,
            UNIQUE (warehouse_id, box_no)
        )
        """
    )
    conn.execute(
        """
        INSERT INTO stock_boxes__new (id, box_no, note, created_at, parent_id, warehouse_id)
        SELECT id, box_no, note, created_at, parent_id, COALESCE(warehouse_id, 1)
        FROM stock_boxes
        """
    )
    conn.execute("DROP TABLE stock_boxes")
    conn.execute("ALTER TABLE stock_boxes__new RENAME TO stock_boxes")
    conn.execute(
        "CREATE INDEX IF NOT EXISTS idx_stock_boxes_parent ON stock_boxes(parent_id)"
    )
    conn.commit()
    conn.execute("PRAGMA foreign_keys = ON")


def _table_exists_local(conn: sqlite3.Connection, name: str) -> bool:
    row = conn.execute(
        "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = ?",
        (name,),
    ).fetchone()
    return row is not None


def migrate_warehouses(conn: sqlite3.Connection) -> None:
    from app.database import _ensure_column

    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS warehouses (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT NOT NULL UNIQUE,
            created_at TEXT NOT NULL
        )
        """
    )
    exists = conn.execute("SELECT id FROM warehouses WHERE id = 1").fetchone()
    if exists is None:
        conn.execute(
            "INSERT INTO warehouses (id, name, created_at) VALUES (1, ?, ?)",
            ("默认仓库", _now()),
        )
    for table in ("orders", "stock_boxes", "outbound_batches"):
        _ensure_column(conn, table, "warehouse_id", "INTEGER NOT NULL DEFAULT 1")
    conn.execute("UPDATE orders SET warehouse_id = 1 WHERE warehouse_id IS NULL")
    conn.execute(
        "UPDATE stock_boxes SET warehouse_id = 1 WHERE warehouse_id IS NULL"
    )
    conn.execute(
        "UPDATE outbound_batches SET warehouse_id = 1 WHERE warehouse_id IS NULL"
    )
    conn.execute(
        "CREATE INDEX IF NOT EXISTS idx_orders_warehouse ON orders(warehouse_id)"
    )
    conn.execute(
        "CREATE INDEX IF NOT EXISTS idx_outbound_batches_warehouse ON outbound_batches(warehouse_id)"
    )
    _rebuild_stock_boxes_per_warehouse(conn)


def migrate_product_kind_backfill(conn: sqlite3.Connection) -> None:
    from app.product_kind import ProductKindNormalizer
    from app.settings import get_settings

    detector = ProductKindNormalizer(get_settings().product_kind_path)
    empty_rows = conn.execute(
        """
        SELECT id, name FROM items
        WHERE IFNULL(TRIM(product_kind), '') = ''
          AND IFNULL(TRIM(name), '') != ''
        """
    ).fetchall()
    for row in empty_rows:
        kind = detector.detect(row["name"] or "")
        if kind:
            conn.execute(
                "UPDATE items SET product_kind = ? WHERE id = ?",
                (kind, row["id"]),
            )
    mislabeled = conn.execute(
        """
        SELECT id, name FROM items
        WHERE product_kind = '挂件'
          AND IFNULL(TRIM(name), '') != ''
        """
    ).fetchall()
    for row in mislabeled:
        kind = detector.detect(row["name"] or "")
        if kind == "玩偶":
            conn.execute(
                "UPDATE items SET product_kind = ? WHERE id = ?",
                (kind, row["id"]),
            )
    conn.execute(
        "CREATE INDEX IF NOT EXISTS idx_items_product_kind ON items(product_kind)"
    )


def migrate_close_deposit_step(conn: sqlite3.Connection) -> None:
    """0.20.0 起没有定金这一步，停在「待付定金」的旧申请直接交给员工处理。

    定金金额留在原来的列里；deposit_paid_at 为空表示当时没有付。
    """
    conn.execute(
        "UPDATE order_requests SET status = 'submitted' WHERE status = 'pending_payment'"
    )


MIGRATIONS: list[tuple[str, MigrationFn]] = [
    ("0001_ensure_legacy_columns", migrate_ensure_legacy_columns),
    ("0002_drop_shipments_tracking_unique", migrate_drop_shipments_tracking_unique),
    ("0003_migrate_items_to_orders", migrate_items_to_orders),
    ("0004_indexes_and_status_cleanup", migrate_indexes_and_status_cleanup),
    ("0005_product_kind_backfill", migrate_product_kind_backfill),
    ("0006_shipments_freight_jpy", migrate_shipments_freight_jpy),
    ("0007_warehouses", migrate_warehouses),
    ("0008_close_deposit_step", migrate_close_deposit_step),
]

MIGRATION_NAMES: tuple[str, ...] = tuple(name for name, _ in MIGRATIONS)


def apply_schema_migrations(conn: sqlite3.Connection) -> list[str]:
    """Run pending named migrations. Each step is idempotent; skip if recorded."""
    _ensure_migrations_table(conn)
    done = _applied_names(conn)
    applied: list[str] = []
    for name, fn in MIGRATIONS:
        if name in done:
            continue
        fn(conn)
        conn.execute(
            "INSERT INTO schema_migrations (name, applied_at) VALUES (?, ?)",
            (name, _now()),
        )
        applied.append(name)
    return applied
