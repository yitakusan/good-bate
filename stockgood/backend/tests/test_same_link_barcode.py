from __future__ import annotations

from app.models import LineCreate, OrderCreate
from app.services import orders as orders_svc
from harness import IsolatedDbTestCase

LINK = "https://wego.jp/products/mc26ss07-g0007"


class SameLinkBarcodeTests(IsolatedDbTestCase):
    def test_same_link_fills_blank_barcode(self) -> None:
        first = orders_svc.create_order(
            OrderCreate(
                order_ref="W-1",
                shop="wego.jp",
                lines=[LineCreate(name="キーホルダー 柄1", qty=3, unit_cost=880, barcode="4550000000011", source_url=LINK)],
            )
        )
        second = orders_svc.create_order(
            OrderCreate(
                order_ref="W-2",
                shop="wego.jp",
                lines=[LineCreate(name="キーホルダー 柄2", qty=5, unit_cost=880, barcode="", source_url=LINK)],
            )
        )
        self.assertEqual(first["lines"][0]["barcode"], "4550000000011")
        self.assertEqual(second["lines"][0]["barcode"], "4550000000011")

    def test_different_link_keeps_blank(self) -> None:
        orders_svc.create_order(
            OrderCreate(
                order_ref="W-3",
                shop="wego.jp",
                lines=[LineCreate(name="別商品", qty=1, unit_cost=100, barcode="4550000000028", source_url=LINK + "-x")],
            )
        )
        other = orders_svc.create_order(
            OrderCreate(
                order_ref="W-4",
                shop="wego.jp",
                lines=[LineCreate(name="別商品2", qty=1, unit_cost=100, barcode="", source_url=LINK)],
            )
        )
        self.assertEqual(other["lines"][0]["barcode"], "")


if __name__ == "__main__":
    import unittest

    unittest.main()
