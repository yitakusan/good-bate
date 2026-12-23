import sqlite3
import unittest

from app.services.product_catalog import (
    CATALOG_DDL,
    enrich_products,
    remember_products,
    url_key,
)


def _conn():
    conn = sqlite3.connect(":memory:")
    conn.row_factory = sqlite3.Row
    conn.executescript(CATALOG_DDL)
    return conn


class ProductCatalogTests(unittest.TestCase):
    def test_url_key_keeps_variant_query_and_drops_trailing_slash(self):
        self.assertEqual(url_key("https://Canime.jp/product/BRZG000002701/"), "canime.jp/product/BRZG000002701")
        self.assertEqual(url_key("https://a.jp/p?variant=1"), "a.jp/p?variant=1")
        self.assertEqual(url_key("javascript:;"), "")

    def test_remember_then_fill_empty_fields_only(self):
        conn = _conn()
        remember_products(conn, [{
            "name": "アクリルスタンドA", "shop": "ponycanyon", "barcode": "4988000000001",
            "image_url": "https://x/img.jpg", "source_url": "https://canime.jp/product/BRZG000002704/",
        }])
        product = {"name": "アクリルスタンドA", "source_url": "https://canime.jp/product/BRZG000002704/", "barcode": "", "image_url": "https://keep/me.jpg"}
        self.assertEqual(enrich_products(conn, [product]), 1)
        self.assertEqual(product["barcode"], "4988000000001")
        self.assertEqual(product["image_url"], "https://keep/me.jpg")

    def test_same_url_different_names_do_not_cross_fill(self):
        conn = _conn()
        remember_products(conn, [
            {"name": "柄1", "barcode": "111", "source_url": "https://w.jp/products/a"},
            {"name": "柄2", "barcode": "222", "source_url": "https://w.jp/products/a"},
        ])
        product = {"name": "柄2", "source_url": "https://w.jp/products/a", "barcode": ""}
        enrich_products(conn, [product])
        self.assertEqual(product["barcode"], "222")
        other = {"name": "柄9", "source_url": "https://w.jp/products/a", "barcode": ""}
        enrich_products(conn, [other])
        self.assertEqual(other["barcode"], "")

    def test_name_filled_from_single_row_for_url(self):
        conn = _conn()
        remember_products(conn, [{"name": "レイヤードグラフ", "barcode": "9", "source_url": "https://c.jp/product/1/"}])
        product = {"name": "", "source_url": "https://c.jp/product/1/"}
        enrich_products(conn, [product])
        self.assertEqual(product["name"], "レイヤードグラフ")
        self.assertEqual(product["barcode"], "9")

    def test_price_is_never_filled(self):
        conn = _conn()
        remember_products(conn, [{"name": "A", "source_url": "https://s.jp/a", "barcode": "1"}])
        product = {"name": "A", "source_url": "https://s.jp/a", "unit_cost": 1000}
        enrich_products(conn, [product])
        self.assertEqual(product["unit_cost"], 1000)

    def test_name_only_match_fills_link_and_image_when_unique(self):
        conn = _conn()
        remember_products(conn, [{"name": "缶バッジ（KAITO）", "barcode": "", "image_url": "https://i/k.jpg", "source_url": "https://e.com/products/1"}])
        product = {"name": "缶バッジ（KAITO）", "source_url": ""}
        enrich_products(conn, [product])
        self.assertEqual(product["source_url"], "https://e.com/products/1")
        self.assertEqual(product["image_url"], "https://i/k.jpg")

    def test_name_only_match_skipped_when_name_has_two_links(self):
        conn = _conn()
        remember_products(conn, [
            {"name": "A", "source_url": "https://e.com/products/1"},
            {"name": "A", "source_url": "https://s.com/products/2"},
        ])
        product = {"name": "A", "source_url": ""}
        enrich_products(conn, [product])
        self.assertEqual(product["source_url"], "")

    def test_jan_taken_from_13_digit_link(self):
        from app.services.product_catalog import jan_from_url
        self.assertEqual(jan_from_url("https://edith-online.com/products/4571694205973"), "4571694205973")
        self.assertEqual(jan_from_url("https://x.jp/products/abc"), "")
        conn = _conn()
        product = {"name": "X", "source_url": "https://edith-online.com/products/4571694205973", "barcode": ""}
        enrich_products(conn, [product])
        self.assertEqual(product["barcode"], "4571694205973")


if __name__ == "__main__":
    unittest.main()
