from __future__ import annotations

import unittest

from fastapi import HTTPException

from app.database import get_conn
from app.models import LineCreate, OrderCreate
from app.services import action_log as action_log_svc
from app.services import items as items_svc
from app.services import orders as orders_svc
from app.services import shipments as shipments_svc
from harness import IsolatedDbTestCase


class ArrivalSplitTests(IsolatedDbTestCase):
    def _order(self):
        return orders_svc.create_order(
            OrderCreate(
                order_ref="FEL-1",
                shop="felissimo.co.jp",
                lines=[LineCreate(name="猫化マスコットP3", qty=63, unit_cost=3299, barcode="")],
            )
        )

    def test_split_receives_part_and_keeps_rest_ordered(self) -> None:
        order = self._order()
        line_id = order["lines"][0]["id"]
        result = items_svc.split_item(line_id, 60)
        self.assertEqual(result["kept"]["qty"], 60)
        self.assertEqual(result["rest"]["qty"], 3)
        self.assertEqual(result["rest"]["status"], "ordered")
        self.assertEqual(result["rest"]["unit_cost"], 3299)
        shipment = shipments_svc.create_inbound_for_order(order["id"], "", "other", [line_id])
        shipments_svc.confirm_shipment(shipment["id"])
        with get_conn() as conn:
            rows = conn.execute(
                "SELECT qty, status FROM items WHERE order_id = ? ORDER BY id", (order["id"],)
            ).fetchall()
        self.assertEqual([(r["qty"], r["status"]) for r in rows], [(60, "in_stock"), (3, "ordered")])

    def test_split_rejects_bad_qty_and_undo_merges_back(self) -> None:
        order = self._order()
        line_id = order["lines"][0]["id"]
        for bad in (0, 63, 70):
            with self.assertRaises(HTTPException):
                items_svc.split_item(line_id, bad)
        items_svc.split_item(line_id, 10)
        latest = action_log_svc.get_latest_undoable()
        self.assertEqual(latest["action_type"], "split_item")
        action_log_svc.undo(latest["id"])
        with get_conn() as conn:
            rows = conn.execute("SELECT qty FROM items WHERE order_id = ?", (order["id"],)).fetchall()
        self.assertEqual([r["qty"] for r in rows], [63])


if __name__ == "__main__":
    unittest.main()
