from __future__ import annotations

import unittest

from app.scrapers.product_links import (
    clean_product_url,
    is_known_shop,
    is_product_link,
    product_id_in_link,
)


class ProductLinkTests(unittest.TestCase):
    def test_product_ids(self) -> None:
        cases = {
            "https://www.store-gk.com/shopdetail/000000006105/ct269/page1/recommend/": "000000006105",
            "https://www.pricafe.shop/view/item/000000020353?category_page_id=ct1665": "000000020353",
            "https://www.movic.jp/shop/g/g05099-00350-00539/": "05099-00350-00539",
            "https://amnibus.com/products/detail/138665": "138665",
            "https://www.gamers.co.jp/pn/name/pd/10931853/": "10931853",
            "https://a.sofmap.com/product_detail.aspx?sku=413080230&gid=": "413080230",
            "https://online.aniplex.co.jp/itemgQlbAkbU.html": "gQlbAkbU",
            "https://store.shopping.yahoo.co.jp/sweets-paradise/spg0003.html": "spg0003",
            "https://mitsui-shopping-park.com/ec/p/4030000006717": "4030000006717",
            "https://zozo.jp/shop/zozospot/goods/101706018/?did=163766658": "101706018/?did=163766658",
        }
        for url, expected in cases.items():
            with self.subTest(url):
                self.assertEqual(product_id_in_link(url), expected)

    def test_pages_that_are_not_products(self) -> None:
        for url in (
            "https://www.store-gk.com/shopbrand/ct269/",
            "https://www.the-chara.com/view/category/ct7",
            "https://amnibus.com/products/list?categoryId=1",
            "https://www.gamers.co.jp/products/index.php?category_id=5",
            "https://store.shopping.yahoo.co.jp/sweets-paradise/search.html",
            "https://www.felissimo.co.jp/nekobu",
            "https://edith-online.com/products",
            "https://wego.jp/collections/all",
            "https://zozo.jp/shop/zozospot/",
            "https://www.1999.co.jp/list/4422/7/1",
            "https://shibuyatsutaya.stores.jp/categories/6a227b5d191eb713f1a463da",
            "https://cystore.com/Form/Error.aspx?404;http://cystore.com:80/Form/Product/ProductDetail.aspx?pid=1",
        ):
            with self.subTest(url):
                self.assertFalse(is_product_link(url))

    def test_shopify_handles_count_only_for_shops_not_known_to_use_something_else(self) -> None:
        self.assertTrue(is_product_link("https://wego.jp/products/mc26ss07-g0006"))
        self.assertTrue(is_product_link("https://wego.jp/collections/new/products/a"))
        self.assertFalse(is_known_shop("https://wego.jp/products/a"))
        self.assertFalse(is_product_link("https://amnibus.com/products/title"))

    def test_same_product_gets_one_link(self) -> None:
        cases = {
            "https://www.the-chara.com/view/item/000000098096": "https://www.the-chara.com/shopdetail/000000098096/",
            "https://www.pricafe.shop/view/item/000000020353?category_page_id=ct1665": "https://www.pricafe.shop/view/item/000000020353",
            "https://www.hmv.co.jp/artist_x/item_y_16438445": "https://www.hmv.co.jp/product/detail/16438445",
            "https://a.sofmap.com/product_detail.aspx?sku=413080230&gid=1": "https://a.sofmap.com/product_detail.aspx?sku=413080230",
            "https://zozo.jp/shop/zozospot/goods/107113570/?did=171303491&rid=1006": "https://zozo.jp/shop/zozospot/goods/107113570/?did=171303491",
            "https://zozo.jp/shop/zozospot/goods-sale/96425001/?did=155672586": "https://zozo.jp/shop/zozospot/goods/96425001/?did=155672586",
            "https://www.gamers.co.jp/pn/BanG%20Dream%21%20A/pd/10919972/": "https://www.gamers.co.jp/pn/BanG+Dream%21+A/pd/10919972/",
        }
        for url, expected in cases.items():
            with self.subTest(url):
                self.assertEqual(clean_product_url(url), expected)

    def test_links_that_carry_a_choice_or_are_unknown_stay_as_they_are(self) -> None:
        for url in (
            "https://zozo.jp/shop/zozospot/goods/107113570/?did=171303491",
            "https://wego.jp/products/a?variant=1",
        ):
            with self.subTest(url):
                self.assertEqual(clean_product_url(url), url)


if __name__ == "__main__":
    unittest.main()
