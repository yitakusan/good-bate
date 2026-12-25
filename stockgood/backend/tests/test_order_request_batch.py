from __future__ import annotations

import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient

from app import rate_limit as rate_limit_module
from app.auth import create_user
from app.main import app
from harness import IsolatedDbTestCase


def _item(n: int, **extra) -> dict:
    return {
        "name": f"商品 {n}",
        "shop": "测试店",
        "unit_cost": 1000 + n,
        "source_url": f"https://example.com/{n}",
        "qty": 1,
        **extra,
    }


class OrderRequestBatchTests(IsolatedDbTestCase):
    def setUp(self) -> None:
        super().setUp()
        rate_limit_module._hits.clear()
        self.addCleanup(rate_limit_module._hits.clear)
        create_user(
            email="cust@example.com",
            password="password1",
            role="customer",
            display_name="Cust",
        )
        self._cm = TestClient(app)
        self.client = self._cm.__enter__()
        self.addCleanup(self._cm.__exit__, None, None, None)

    def _login(self) -> None:
        res = self.client.post(
            "/api/auth/login",
            json={"email": "cust@example.com", "password": "password1"},
        )
        self.assertEqual(res.status_code, 200, res.text)

    def _submit(self, items: list[dict]):
        return self.client.post("/api/public/order-requests/batch", json={"items": items})

    def _mine(self) -> list[dict]:
        res = self.client.get("/api/me/order-requests")
        self.assertEqual(res.status_code, 200, res.text)
        return res.json()

    def test_more_than_ten_products_in_one_submit(self) -> None:
        self._login()
        res = self._submit([_item(n) for n in range(1, 26)])
        self.assertEqual(res.status_code, 200, res.text)
        created = res.json()
        self.assertEqual([row["name"] for row in created], [f"商品 {n}" for n in range(1, 26)])
        self.assertEqual(len({row["request_code"] for row in created}), 25)
        self.assertEqual(len({row["account_order_no"] for row in created}), 25)
        self.assertEqual({row["status"] for row in created}, {"submitted"})
        self.assertEqual(len(self._mine()), 25)

    def test_goes_straight_to_staff_with_the_customer_name(self) -> None:
        self._login()
        res = self._submit([_item(1, qty=3), _item(2, unit_cost=None)])
        self.assertEqual(res.status_code, 200, res.text)
        rows = self.client.get("/api/order-requests?status=submitted").json()
        self.assertEqual(
            [(row["name"], row["qty"], row["unit_cost"], row["customer_name"]) for row in rows],
            [("商品 2", 1, None, "Cust"), ("商品 1", 3, 1001, "Cust")],
        )
        res = self.client.post(
            f"/api/order-requests/{rows[0]['id']}/confirm-ordered",
            json={"shop_order_ref": "A-1", "create_stock_order": True},
        )
        self.assertEqual(res.status_code, 200, res.text)
        self.assertEqual(res.json()["status"], "ordered")

    def test_customers_only_see_their_own_orders(self) -> None:
        self._login()
        code = self._submit([_item(1)]).json()[0]["request_code"]
        create_user(email="other@example.com", password="password1", role="customer")
        self.client.post(
            "/api/auth/login", json={"email": "other@example.com", "password": "password1"}
        )
        self.assertEqual(self._mine(), [])
        self.client.cookies.clear()
        self.assertEqual(self.client.get("/api/me/order-requests").status_code, 401)
        for path in ("", f"/{code}"):
            res = self.client.get(f"/api/public/order-requests{path}")
            self.assertIn(res.status_code, (404, 405), path)

    def test_one_bad_product_creates_nothing(self) -> None:
        self._login()
        res = self._submit([_item(1), _item(2, unit_cost=-1), _item(3)])
        self.assertEqual(res.status_code, 400, res.text)
        self.assertEqual(self._mine(), [])

    def test_notifies_once_per_product(self) -> None:
        self._login()
        with patch("app.main.notify_order_request_status") as notify:
            res = self._submit([_item(1), _item(2)])
        self.assertEqual(res.status_code, 200, res.text)
        self.assertEqual(
            [(call.args[0]["name"], call.args[1]) for call in notify.call_args_list],
            [("商品 1", "submitted"), ("商品 2", "submitted")],
        )

    def test_requires_login_and_a_reasonable_size(self) -> None:
        self.assertEqual(self._submit([_item(1)]).status_code, 401)
        self._login()
        self.assertEqual(self._submit([]).status_code, 422)
        self.assertEqual(self._submit([_item(n) for n in range(201)]).status_code, 422)

    def test_submits_are_still_rate_limited(self) -> None:
        self._login()
        codes = [self._submit([_item(n)]).status_code for n in range(11)]
        self.assertEqual(codes, [200] * 10 + [429])

    def test_scraping_too_fast_says_how_long_to_wait(self) -> None:
        def scrape():
            return self.client.post("/api/public/scrape", json={"url": "不是链接"})

        self.assertEqual({scrape().status_code for _ in range(30)}, {422})
        refused = scrape()
        self.assertEqual(refused.status_code, 429)
        self.assertIn(int(refused.headers["retry-after"]), range(1, 62))


if __name__ == "__main__":
    unittest.main()
