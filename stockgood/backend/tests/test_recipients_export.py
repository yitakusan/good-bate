from __future__ import annotations

import io
import unittest

import openpyxl

from app.services import outbound_batches as outbound_svc
from app.services import recipients as recipients_svc
from factories import make_priced_in_stock_order
from harness import IsolatedDbTestCase


def _sheet() -> bytes:
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.append(["订单号*", "重量*", "收件人名称*", "收件人电话*", "收件人国家*", "收件邮编*", "收件省*", "收件市*", "收件县区*", "收件详细地址*"])
    ws.append(["01", 3, "张三", "13900000000", "中国", None, "北京市", "北京市", "丰台区", "某路 1 号"])
    ws.append([None, None, None, None, None, None, None, None, None, None])
    ws.append(["02", 3, "李四", "13900000001", "中国", None, "上海市", "上海市", "徐汇区", "某路 2 号"])
    ws.append(["03", 3, "张三", "13900000000", "中国", None, "北京市", "北京市", "丰台区", "某路 1 号"])
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


class RecipientsExportTests(IsolatedDbTestCase):
    def test_import_keeps_order_and_dedupes(self) -> None:
        people = recipients_svc.import_sheet(_sheet(), "t.xlsx")
        self.assertEqual([p["name"] for p in people], ["张三", "李四"])
        again = recipients_svc.import_sheet(_sheet(), "t.xlsx")
        self.assertEqual([p["id"] for p in again], [p["id"] for p in people])
        self.assertEqual(len(recipients_svc.list_recipients()), 2)

    def test_export_fills_recipient_columns(self) -> None:
        order = make_priced_in_stock_order()
        a = order["lines"][0]["id"]
        person = recipients_svc.create({"name": "王五", "phone": "139", "province": "北京市", "city": "北京市", "district": "朝阳区", "address": "某路 3 号"})
        content = outbound_svc.export_grocery_xlsx(
            boxes=[{"box_no": 4, "carrier": "other", "tracking_no": "", "items": [{"item_id": a, "qty": 2}]}],
            shipping_route="顺丰光速线",
            recipient_ids={4: person["id"]},
            ship_method="1",
            value_added="包月",
        )
        ws = openpyxl.load_workbook(io.BytesIO(content))["批量模板"]
        row = [c.value for c in ws[2]]
        self.assertEqual(row[0], "04")
        self.assertEqual(row[12:20], ["王五", "139", "中国", None, "北京市", "北京市", "朝阳区", "某路 3 号"])
        self.assertEqual((row[20], row[21], row[23]), ("顺丰光速线", 1, "包月"))


if __name__ == "__main__":
    unittest.main()
