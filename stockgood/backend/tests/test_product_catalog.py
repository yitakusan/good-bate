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

    def test_japanese_link_matches_its_encoded_form(self):
        # 商品接口给日文原字，订单页给 %E3%83%88
        self.assertEqual(url_key("https://q.jp/products/%E3%83%88%E3%83%AC"), url_key("https://q.jp/products/トレ"))
        conn = _conn()
        remember_products(conn, [{"name": "トレ", "barcode": "9", "source_url": "https://q.jp/products/トレ"}])
        product = {"name": "トレ", "barcode": "", "source_url": "https://q.jp/products/%E3%83%88%E3%83%AC"}
        enrich_products(conn, [product])
        self.assertEqual(product["barcode"], "9")

    def test_barcodes_remembered_by_older_versions_are_still_found(self):
        # 以前的版本按链接原样记，animate 和 gamers 的链接里都有 %E3…
        link = "https://www.animate-onlineshop.jp/pn/%E3%83%88%E3%83%AC/pd/3419483/"
        self.assertEqual(url_key(link), "www.animate-onlineshop.jp/pn/%E3%83%88%E3%83%AC/pd/3419483")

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

    def _with_long_tee_styles(self):
        conn = _conn()
        link = "https://cocollabo.net/products/4570140164796"
        remember_products(conn, [
            {"name": "大穢 ロンT - M", "barcode": "4570140164796", "source_url": f"{link}?variant=1"},
            {"name": "大穢 ロンT - L", "barcode": "4570140164802", "image_url": "https://i/l.jpg", "source_url": f"{link}?variant=2"},
        ])
        return conn, link

    def test_order_line_takes_jan_of_its_own_style(self):
        conn, link = self._with_long_tee_styles()
        line = {"name": "大穢 ロンT (L)", "source_url": link, "barcode": ""}
        enrich_products(conn, [line])
        self.assertEqual(line["barcode"], "4570140164802")
        self.assertEqual(line["image_url"], "https://i/l.jpg")
        # 自己那一行先记下来、条码还空着时，也要能从商品页的款式补上
        conn2, link = self._with_long_tee_styles()
        remember_products(conn2, [{"name": "大穢 ロンT (L)", "source_url": link}])
        again = {"name": "大穢 ロンT (L)", "source_url": link, "barcode": ""}
        enrich_products(conn2, [again])
        self.assertEqual(again["barcode"], "4570140164802")

    def test_option_shared_by_all_styles_may_be_missing_on_product_page(self):
        conn, link = self._with_long_tee_styles()
        line = {"name": "大穢 ロンT (黒 / L)", "source_url": link, "barcode": ""}
        enrich_products(conn, [line])
        self.assertEqual(line["barcode"], "4570140164802")

    def test_unknown_style_stays_blank(self):
        conn, link = self._with_long_tee_styles()
        line = {"name": "大穢 ロンT (XL)", "source_url": link, "barcode": ""}
        enrich_products(conn, [line])
        self.assertEqual(line["barcode"], "")

    def test_style_without_link_finds_its_product_page(self):
        conn, link = self._with_long_tee_styles()
        line = {"name": "大穢 ロンT (M)", "source_url": "", "barcode": ""}
        enrich_products(conn, [line])
        self.assertEqual(line["source_url"], f"{link}?variant=1")
        self.assertEqual(line["barcode"], "4570140164796")

    def test_other_style_of_same_link_is_not_copied(self):
        conn = _conn()
        remember_products(conn, [{"name": "ロンT (M)", "barcode": "4570140164796", "source_url": "https://c.net/products/t"}])
        line = {"name": "ロンT (L)", "source_url": "https://c.net/products/t", "barcode": ""}
        enrich_products(conn, [line])
        self.assertEqual(line["barcode"], "")


if __name__ == "__main__":
    unittest.main()
