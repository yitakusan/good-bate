from __future__ import annotations

import hashlib
import unittest
from datetime import date
from io import BytesIO
from pathlib import Path

from fastapi.testclient import TestClient
from openpyxl import load_workbook

from app.database import DATA_DIR, get_conn
from app.main import app
from app.services import outbound_batches as outbound_svc
from app.services.grocery_template import TEMPLATE_PATH as GROCERY_TEMPLATE
from app.services.inv_template import (
    CONSIGNEE_EN,
    INV_SHEET,
    PACK_SHEET,
    TEMPLATE_PATH,
    format_inv_no,
)
from factories import BOX_PACKING, make_packed_outbound_batch, make_priced_in_stock_order
from harness import IsolatedDbTestCase

FEE_TEMPLATE = DATA_DIR / "templates" / "fee_detail.xlsx"
FEE_SHEET = "发货费用明细"
FEE_ORDERS_SHEET = "对应订单"


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


class GroceryExportTests(IsolatedDbTestCase):
    def test_draft_uses_template_and_per_box_quantities(self) -> None:
        order = make_priced_in_stock_order()
        first, second = [line["id"] for line in order["lines"]]
        with get_conn() as conn:
            conn.execute(
                "UPDATE items SET name = ?, barcode = ?, product_kind = ?, ip = ? WHERE id = ?",
                ("=商品A", "000111", "立牌", "测试IP", first),
            )
        checksum = _sha256(GROCERY_TEMPLATE)
        template = load_workbook(GROCERY_TEMPLATE).active

        response = TestClient(app).post("/api/outbound-batches/preview-grocery.xlsx", json={
            "boxes": [
                {"box_no": 13, "items": [{"item_id": first, "qty": 1}], **BOX_PACKING},
                {"box_no": 7, "items": [{"item_id": first, "qty": 1}, {"item_id": second, "qty": 1}]},
            ],
        })
        self.assertEqual(response.status_code, 200, response.text[:200] if not response.is_success else "")
        self.assertIn("filename*=UTF-8''", response.headers["Content-Disposition"])

        sheet = load_workbook(BytesIO(response.content)).active
        rows = list(sheet.values)
        self.assertEqual(sheet.title, "批量模板")
        self.assertEqual(rows[0], tuple(cell.value for cell in template[1]))
        self.assertEqual([row[:5] for row in rows[1:]], [
            ("07", 1, None, None, None),
            (None, None, None, None, None),
            ("13", 1.2, 10, 8, 6),
        ])
        self.assertEqual(rows[1][5:12], ("000111", "=商品A", "亚克力立牌", "测试IP", "件", 1, 1000))
        self.assertEqual(rows[3][5:12], rows[1][5:12])
        self.assertEqual(rows[2][10:12], (1, 2000))
        self.assertEqual(sheet["G2"].data_type, "s")
        self.assertEqual(sheet["A2"].number_format, template["A2"].number_format)
        for row in rows[1:]:
            self.assertEqual(row[12:], (None,) * 13)
        self.assertEqual(_sha256(GROCERY_TEMPLATE), checksum)
        self.assertEqual(outbound_svc.list_batches(), [])

    def test_saved_batch_exports_only_selected_box_with_route(self) -> None:
        order = make_priced_in_stock_order()
        item = order["lines"][0]["id"]
        batch = outbound_svc.create_batch(boxes=[
            {"box_no": 12, "tracking_no": "TEST-OUT-12", "items": [{"item_id": item, "qty": 1}]},
            {"box_no": 16, "tracking_no": "TEST-OUT-16", "items": [{"item_id": item, "qty": 1}]},
        ])
        client = TestClient(app)
        path = f"/api/outbound-batches/{batch['id']}/grocery.xlsx"
        response = client.get(path, params={"box_no": 16, "shipping_route": " 顺丰光速线 "})
        self.assertEqual(response.status_code, 200, response.text[:200] if not response.is_success else "")
        sheet = load_workbook(BytesIO(response.content)).active
        self.assertEqual(sheet.max_row, 2)
        self.assertEqual(sheet["A2"].value, "16")
        self.assertEqual(sheet["K2"].value, 1)
        self.assertEqual(sheet["L2"].value, 1000)
        self.assertEqual(sheet["U2"].value, "顺丰光速线")
        self.assertEqual(client.get(path, params={"box_no": 999}).status_code, 404)


class ExportTemplateContractTests(IsolatedDbTestCase):
    def test_inv_fills_packing_f5_not_f6_and_does_not_rewrite_template(self) -> None:
        before = _sha256(TEMPLATE_PATH)
        template = load_workbook(TEMPLATE_PATH)
        self.assertIn(INV_SHEET, template.sheetnames)
        self.assertIn(PACK_SHEET, template.sheetnames)
        sample_f5 = template[PACK_SHEET]["F5"].value
        sample_f6 = template[PACK_SHEET]["F6"].value

        order = make_priced_in_stock_order(order_ref="INV-001")
        batch = make_packed_outbound_batch(order, tracking_no="INV-TRK-001")
        content, filename = outbound_svc.export_inv_xlsx(batch["id"])
        self.assertEqual(content[:2], b"PK")
        total_qty = sum(int(line["qty"]) for line in order["lines"])
        expected_no = format_inv_no(date(2026, 8, 14), batch["id"], total_qty)
        self.assertTrue(filename.startswith("INV_20260814_FIT"))
        self.assertTrue(filename.endswith(".xlsx"))

        wb = load_workbook(BytesIO(content))
        self.assertEqual(wb.sheetnames[0], INV_SHEET)
        self.assertEqual(wb.sheetnames[1], PACK_SHEET)
        self.assertEqual(PACK_SHEET, "PACKING LIST ")
        self.assertTrue(PACK_SHEET.endswith(" "))

        inv = wb[INV_SHEET]
        pack = wb[PACK_SHEET]
        self.assertEqual(inv["F3"].value, expected_no)
        self.assertEqual(inv["F4"].value, expected_no)
        self.assertEqual(pack["F5"].value, expected_no)
        self.assertNotEqual(pack["F5"].value, sample_f5)
        self.assertEqual(pack["F6"].value, sample_f6)
        self.assertNotEqual(pack["F6"].value, expected_no)
        self.assertEqual(inv["A3"].value, CONSIGNEE_EN)
        self.assertEqual(pack["A8"].value, CONSIGNEE_EN)
        self.assertEqual(inv.cell(8, 1).value, "111")
        self.assertEqual(pack.cell(22, 6).value, "10*8*6")

        self.assertEqual(_sha256(TEMPLATE_PATH), before)

    def test_inv_preview_uses_batch_zero_in_invoice_number(self) -> None:
        order = make_priced_in_stock_order(order_ref="INV-PREVIEW")
        item_ids = [line["id"] for line in order["lines"]]
        content, filename = outbound_svc.export_inv_preview_xlsx(
            {
                "boxes": [
                    {
                        "box_no": 1,
                        "item_ids": item_ids,
                        "net_weight": 1.0,
                        "gross_weight": 1.2,
                        "length_cm": 10.0,
                        "width_cm": 8.0,
                        "height_cm": 6.0,
                    }
                ],
                "invoice_ship_date": "2026-08-14",
            }
        )
        total_qty = sum(int(line["qty"]) for line in order["lines"])
        expected_no = format_inv_no(date(2026, 8, 14), 0, total_qty)
        wb = load_workbook(BytesIO(content))
        self.assertEqual(wb[PACK_SHEET]["F5"].value, expected_no)
        self.assertIsNone(wb[PACK_SHEET]["F6"].value)
        self.assertIn("FIT0_", filename)

    def test_fee_detail_keeps_dual_sheets_headers_and_order_rows(self) -> None:
        before = _sha256(FEE_TEMPLATE)
        template = load_workbook(FEE_TEMPLATE)
        self.assertIn(FEE_SHEET, template.sheetnames)
        self.assertIn(FEE_ORDERS_SHEET, template.sheetnames)
        headers = [template[FEE_SHEET].cell(1, c).value for c in range(1, 13)]

        order = make_priced_in_stock_order(order_ref="FEE-001")
        batch = make_packed_outbound_batch(order, tracking_no="FEE-TRK-001")
        raw = outbound_svc.export_fee_detail_xlsx(batch["id"])
        self.assertEqual(raw[:2], b"PK")

        wb = load_workbook(BytesIO(raw))
        self.assertIn(FEE_SHEET, wb.sheetnames)
        self.assertIn(FEE_ORDERS_SHEET, wb.sheetnames)
        ws = wb[FEE_SHEET]
        exported_headers = [ws.cell(1, c).value for c in range(1, 13)]
        self.assertEqual(exported_headers, headers)
        self.assertEqual(headers[1], "箱号")
        self.assertEqual(headers[2], "订单号")
        self.assertEqual(headers[3], "品名")
        self.assertEqual(ws.cell(2, 1).value, f"OB-{batch['id']}")
        self.assertEqual(ws.cell(2, 2).value, 1)
        self.assertEqual(ws.cell(2, 3).value, "FEE-001")

        orders_ws = wb[FEE_ORDERS_SHEET]
        self.assertEqual(orders_ws.cell(2, 1).value, 1)
        self.assertEqual(orders_ws.cell(2, 3).value, "FEE-001")
        self.assertEqual(int(orders_ws.cell(2, 4).value), 3)

        self.assertEqual(_sha256(FEE_TEMPLATE), before)

    def test_sf_fills_first_row_consignee_and_does_not_rewrite_template(self) -> None:
        from app.services.sf_template import (
            CONSIGNEE,
            ORIGIN,
            SPEC,
            TEMPLATE_PATH as SF_TEMPLATE,
        )

        before = _sha256(SF_TEMPLATE)
        order = make_priced_in_stock_order(order_ref="SF-001")
        with get_conn() as conn:
            conn.execute(
                "UPDATE items SET ip = ? WHERE order_id = ? AND barcode = ?",
                ("TestIP", order["id"], "111"),
            )
            conn.execute(
                "UPDATE items SET ip = ? WHERE order_id = ? AND barcode = ?",
                ("TestIP", order["id"], "222"),
            )
        batch = make_packed_outbound_batch(order, tracking_no="SF-TRK-001")
        content, filename = outbound_svc.export_sf_xlsx(batch["id"])
        self.assertEqual(content[:2], b"PK")
        self.assertTrue(filename.startswith("SF_20260814_FIT"))
        self.assertTrue(filename.endswith(".xlsx"))

        wb = load_workbook(BytesIO(content))
        ws = wb.active
        self.assertEqual(
            [ws.cell(1, c).value for c in range(1, 17)],
            [
                "运单号*",
                "商品条形码",
                "商品中文名称*",
                "品牌*",
                "産地*",
                "规格*",
                "数量*",
                "单价*",
                "收件人名称*",
                "收件人电话*",
                "收件人国家*",
                "收件邮编*",
                "收件省*",
                "收件市*",
                "收件县区*",
                "收件详细地址*",
            ],
        )
        self.assertEqual(ws.cell(2, 1).value, f"FIT{batch['id']}-01")
        self.assertEqual(ws.cell(2, 2).value, "111")
        self.assertEqual(ws.cell(2, 3).value, "Item A")
        self.assertEqual(ws.cell(2, 4).value, "TestIP")
        self.assertEqual(ws.cell(2, 5).value, ORIGIN)
        self.assertEqual(ws.cell(2, 6).value, SPEC)
        self.assertEqual(ws.cell(2, 7).value, 2)
        self.assertEqual(ws.cell(2, 8).value, "1000.00")
        self.assertEqual(ws.cell(2, 9).value, CONSIGNEE["name"])
        self.assertEqual(ws.cell(2, 10).value, CONSIGNEE["phone"])
        self.assertEqual(ws.cell(2, 14).value, CONSIGNEE["city"])
        self.assertEqual(ws.cell(2, 16).value, CONSIGNEE["address"])
        self.assertIsNone(ws.cell(3, 1).value)
        self.assertEqual(ws.cell(3, 2).value, "222")
        self.assertIsNone(ws.cell(3, 9).value)
        self.assertEqual(_sha256(SF_TEMPLATE), before)

    def test_sf_preview_uses_batch_zero_in_filename(self) -> None:
        order = make_priced_in_stock_order(order_ref="SF-PREVIEW")
        item_ids = [line["id"] for line in order["lines"]]
        content, filename = outbound_svc.export_sf_preview_xlsx(
            {
                "boxes": [
                    {
                        "box_no": 1,
                        "carrier": "other",
                        "tracking_no": "-",
                        "item_ids": item_ids,
                    }
                ],
                "invoice_ship_date": "2026-08-14",
            }
        )
        self.assertEqual(content[:2], b"PK")
        self.assertIn("FIT0_", filename)
        wb = load_workbook(BytesIO(content))
        self.assertEqual(wb.active.cell(2, 1).value, "DRAFT-01")


if __name__ == "__main__":
    unittest.main()
