from __future__ import annotations

import unittest

from app.scrapers.shopify_theme_order import is_shopify_theme_order_html, parse_shopify_theme_order_html

HTML = """<html><head><link rel="canonical" href="https://bushiroad-store.com/account/orders/x"></head><body>
<div class="card__title">注文ID:<br>#710168</div>
<div class="tracking-number"><a href="#">492938124011</a></div>
<table><tbody>
<tr class="line-item"><td><img src="//bushiroad-store.com/a.jpg"><a href="/products/1" class="line-item__title">バッジ A</a></td>
<td class="line-item__quantity">2</td><td class="line-item__line-price">1,800円</td></tr>
</tbody></table>
<div class="order-foot__item"><span class="order-foot__item-category">小計</span><span class="order-foot__item-value">1,800円</span></div>
<div class="order-foot__item"><span class="order-foot__item-category">送料</span><span class="order-foot__item-value">0円</span></div>
<div class="order-foot__item"><span class="order-foot__item-category">消費税 </span><span class="order-foot__item-value">180円</span></div>
<div class="order-foot__item"><span class="order-foot__item-category">合計</span><span class="order-foot__item-value">1,980円</span></div>
</body></html>"""


class ShopifyThemeOrderTests(unittest.TestCase):
    def test_tax_exclusive_lines_become_tax_inclusive_unit_price(self) -> None:
        self.assertTrue(is_shopify_theme_order_html(HTML))
        parsed = parse_shopify_theme_order_html(HTML)
        self.assertEqual(parsed["order_ref"], "710168")
        self.assertEqual(parsed["tracking_no"], "492938124011")
        product = parsed["products"][0]
        self.assertEqual((product["qty"], product["unit_cost"]), (2, 990.0))
        self.assertEqual(product["source_url"], "https://bushiroad-store.com/products/1")
        self.assertEqual(parsed["order_total"], 1980.0)


if __name__ == "__main__":
    unittest.main()
