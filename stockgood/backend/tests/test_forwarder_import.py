from __future__ import annotations

import unittest

from fastapi import HTTPException

from app.database import get_conn
from app.services import forwarder_import as fwd
from app.services import outbound_draft as draft_svc
from factories import make_priced_in_stock_order
from harness import IsolatedDbTestCase

SHEET = (
    "线路,主单号,系统单号,快递单号,备注,商品名称,条形码,数量,单价,客户,电话号码,地址\n"
    "STJZ,M-1,SYS-1,EXP-1,,Item A,111,2,1000,张三,13900000000,某地址\n"
    "STJZ,M-1,SYS-2,,,Item B,222,1,2000,李四,13900000001,某地址\n"
    "线路,主单号,系统单号,快递单号,备注,商品名称,条形码,数量,单价,客户,电话号码,地址\n"
    "STJZ,M-1,SYS-3,EXP-3,,Other,999,5,100,王五,13900000002,某地址\n"
).encode("utf-8")


class ForwarderImportTests(IsolatedDbTestCase):
    def _draft(self):
        order = make_priced_in_stock_order()
        a, b = (line["id"] for line in order["lines"])
        draft_svc.save_draft(
            {
                "draftBoxes": [
                    {"uid": "u1", "box_no": 7, "item_ids": [a], "quantities": {str(a): 2}, "gross_weight": "1.5"},
                    {"uid": "u2", "box_no": 8, "item_ids": [b], "quantities": {str(b): 1}},
                ],
                "activeParcelUid": "u1",
            },
            base_rev=None,
        )
        return order

    def test_parse_skips_repeated_header_and_ignores_customer_columns(self) -> None:
        parcels = fwd.parse_sheet(SHEET, "x.csv")
        self.assertEqual([p["sys"] for p in parcels], ["SYS-1", "SYS-2", "SYS-3"])
        self.assertNotIn("张三", repr(parcels))

    def test_preview_and_apply_ship_matched_boxes(self) -> None:
        order = self._draft()
        plan = fwd.preview(SHEET, "x.csv")
        self.assertEqual([p["box_no"] for p in plan["parcels"]], [7, 8, None])
        result = fwd.apply(SHEET, "x.csv", plan["draft_rev"])
        self.assertEqual(result["shipped_boxes"], [7, 8])
        self.assertEqual(result["unmatched_parcels"], ["SYS-3"])
        self.assertEqual(draft_svc.get_draft()["data"]["draftBoxes"], [])
        with get_conn() as conn:
            statuses = {r["status"] for r in conn.execute(
                "SELECT status FROM items WHERE order_id = ?", (order["id"],)
            )}
            tracking = [r["tracking_no"] for r in conn.execute(
                "SELECT tracking_no FROM shipments WHERE direction = 'outbound' ORDER BY box_no"
            )]
        self.assertEqual(statuses, {"outbound_shipped"})
        self.assertEqual(tracking, ["EXP-1", "SYS-2"])

    def test_apply_rejects_stale_draft(self) -> None:
        self._draft()
        with self.assertRaises(HTTPException) as ctx:
            fwd.apply(SHEET, "x.csv", draft_rev=0)
        self.assertEqual(ctx.exception.status_code, 409)


if __name__ == "__main__":
    unittest.main()
