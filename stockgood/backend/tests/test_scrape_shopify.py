from __future__ import annotations

"""Shopify shops: one row per style, and collections with JAN codes."""

import unittest

from unittest.mock import patch

from fake_web import fake_web, paste, scrape

from app.scrapers import preview

SHOP = "https://hatsuboshi.store.mynavi.jp"


def variant(number: int, options: list[str], price: str, barcode: str = "", **more: object) -> dict:
    names = dict(zip(("option1", "option2", "option3"), options))
    return {"id": number, "price": price, "barcode": barcode, **names, **more}


def product(handle: str, title: str, *variants: dict, **more: object) -> dict:
    return {
        "handle": handle,
        "title": title,
        "images": [{"id": 1, "src": f"https://cdn.shopify.com/{handle}.jpg"}],
        "variants": list(variants),
        **more,
    }


class ShopifyCase(unittest.TestCase):
    def setUp(self) -> None:
        self.item = product(
            "tee",
            "ロンT",
            variant(11, ["M", "白"], "5500", "4570140164796", image_id=2),
            variant(12, ["L", "白"], "6050", "4570140164802"),
            body_html="<p>お届け予定：5月下旬</p>",
            published_at="2026-02-01T00:00:00+09:00",
        )
        self.item["images"].append({"id": 2, "src": "https://cdn.shopify.com/tee-m.jpg"})
        self.pages = {f"{SHOP}/products/tee.json": {"product": self.item}}

    def collection(self, count: int, *, styles: int = 1, with_jan: bool = True) -> dict:
        pages: dict = {}
        listed = []
        for n in range(count):
            rows = [variant(n * 100 + s, [f"柄{s}"], "550") for s in range(styles)]
            listed.append(product(f"p{n}", f"缶バッジ{n}", *rows))
            detailed = [{**row, "barcode": "4570140164796"} if with_jan else row for row in rows]
            pages[f"{SHOP}/products/p{n}.json"] = {"product": product(f"p{n}", f"缶バッジ{n}", *detailed)}
        pages[f"{SHOP}/collections/new/products.json?limit=250"] = {"products": listed}
        return pages


class ShopifyTests(ShopifyCase):
    def test_each_style_keeps_its_own_price_jan_picture_and_link(self) -> None:
        result = scrape(f"{SHOP}/products/tee", self.pages)
        self.assertEqual(
            [(p["name"], p["unit_cost"], p["barcode"], p["source_url"]) for p in result["products"]],
            [
                ("ロンT - M", 5500.0, "4570140164796", f"{SHOP}/products/tee?variant=11"),
                ("ロンT - L", 6050.0, "4570140164802", f"{SHOP}/products/tee?variant=12"),
            ],
        )
        self.assertEqual(
            [p["image_url"] for p in result["products"]],
            ["https://cdn.shopify.com/tee-m.jpg", "https://cdn.shopify.com/tee.jpg"],
        )
        self.assertTrue(all(p["needs_choice"] for p in result["products"]))
        self.assertIn("2 个款式", result["message"])

    def test_link_to_one_style_gives_only_that_style(self) -> None:
        rows = scrape(f"{SHOP}/collections/new/products/tee?variant=12", self.pages)["products"]
        self.assertEqual([(p["name"], p["needs_choice"]) for p in rows], [("ロンT - L", False)])

    def test_year_of_the_ship_month_follows_the_listing_date(self) -> None:
        # 5 月已经过去：发售日照记，但不再当成待发货
        rows = scrape(f"{SHOP}/products/tee?variant=11", self.pages)["products"]
        self.assertEqual(rows[0]["release_date"], "2026-05-下旬")
        self.assertIsNone(rows[0]["expected_ship_at"])

    def test_bushiroad_price_gets_tax_and_ship_date_comes_from_the_page(self) -> None:
        url = "https://bushiroad-store.com/products/2000319635205"
        rows = scrape(
            url,
            {
                f"{url}.json": {"product": product("2000319635205", "缶バッジ", variant(1, ["F"], "1000"))},
                url: "<p>発売予定：2099年3月下旬</p>",
            },
        )["products"]
        self.assertEqual((rows[0]["name"], rows[0]["unit_cost"]), ("缶バッジ", 1100.0))
        self.assertEqual((rows[0]["expected_ship_at"], rows[0]["expected_ship_period"]), ("2099-03", "late"))

    def test_cocollabo_ship_date_is_in_the_page_data(self) -> None:
        url = "https://www.cocollabo.net/products/4570140164796"
        # 页面上写「2027年3月中旬〜下旬頃に発送予定」。时间是 UTC
        for start in ("2027-03-11T03:00:00Z", "2027-03-10T15:00:00Z"):
            page = f"""<p>予約締切：1月26日(火)23:59まで</p>
                <div data-product-reservation='{{"orderEnd":"2027-01-26T14:59:00Z","shippingStart":"{start}"}}'></div>"""
            item = product("4570140164796", "アクリルスタンド", variant(1, ["F"], "1980"))
            [got] = scrape(url, {f"{url}.json": {"product": item}, url: page})["products"]
            self.assertEqual((got["release_date"], got["expected_ship_period"]), ("2027-03-中旬", "mid"))

    def test_collection_rows_get_jan_from_each_product(self) -> None:
        result = scrape(f"{SHOP}/collections/new", self.collection(5))
        self.assertEqual([p["barcode"] for p in result["products"]], ["4570140164796"] * 5)
        self.assertTrue(all(p["needs_choice"] for p in result["products"]))
        self.assertIn("读到 5 个商品", result["message"])

    def test_collection_stops_asking_when_products_have_no_jan_either(self) -> None:
        with fake_web(self.collection(10, with_jan=False)) as asked:
            preview.asyncio.run(preview.scrape_url(f"{SHOP}/collections/new"))
        self.assertEqual(sum("/products/p" in address for address in asked), preview.SHOPIFY_DETAIL_PROBE)

    def test_long_collection_says_how_many_have_no_jan_lookup(self) -> None:
        with patch.object(preview, "SHOPIFY_DETAIL_LIMIT", 4):
            result = scrape(f"{SHOP}/collections/new", self.collection(6))
        self.assertEqual([bool(p["barcode"]) for p in result["products"]], [True] * 4 + [False] * 2)
        self.assertIn("有 2 个没有查 JAN", result["message"])

    def test_product_that_is_gone_does_not_turn_into_its_collection(self) -> None:
        with self.assertRaisesRegex(ValueError, "不存在了（404）"):
            scrape(f"{SHOP}/collections/new/products/gone", self.collection(3))

    def test_very_long_collection_lists_each_product_once(self) -> None:
        result = scrape(f"{SHOP}/collections/new", self.collection(101, styles=3, with_jan=False))
        self.assertEqual(len(result["products"]), 101)
        self.assertIn("每个商品只列一行", result["message"])

    def test_search_page_is_read_from_the_page(self) -> None:
        def card(handle: str, name: str, price: str) -> str:
            link = f"/collections/new/products/{handle}?_pos=1&_sid=a1b2&_ss=r"
            return f"""<li><a href="{link}"><img data-src="//cdn.shopify.com/{handle}_{{width}}x.jpg"></a>
                <h3 class="card__title"><a href="{link}">{name}</a></h3>{price}</li>"""

        url = f"{SHOP}/search?q=tee"
        cards = card("p1", "缶バッジ エリカ", "<s>¥550</s><span>¥440</span>") + card("p2", "アクリルスタンド", "¥1,650")
        html = f'<head><link href="https://cdn.shopify.com/a.css"></head><ul class="grid">{cards}</ul>'
        rows = scrape(url, {url: html})["products"]
        self.assertEqual(
            [(p["name"], p["unit_cost"], p["source_url"]) for p in rows],
            [
                ("缶バッジ エリカ", 440.0, f"{SHOP}/products/p1"),
                ("アクリルスタンド", 1650.0, f"{SHOP}/products/p2"),
            ],
        )
        self.assertEqual(rows[0]["image_url"], "https://cdn.shopify.com/p1_600x.jpg")


class PastedShopifyPageTests(ShopifyCase):
    """粘贴的源代码里没有款式条码，用页面写的网址去商品接口取。"""

    def source(self, path: str, body: str = "") -> str:
        return f"""<html><head><link rel="canonical" href="{SHOP}{path}">
            <script src="https://cdn.shopify.com/a.js"></script></head><body>{body}</body></html>"""

    def test_product_page(self) -> None:
        rows = paste(self.source("/products/tee"), self.pages)["products"]
        self.assertEqual([p["barcode"] for p in rows], ["4570140164796", "4570140164802"])

    def test_collection_page(self) -> None:
        rows = paste(self.source("/collections/new"), self.collection(3))["products"]
        self.assertEqual([p["barcode"] for p in rows], ["4570140164796"] * 3)

    def test_address_in_the_source_must_be_a_shop_not_this_computer(self) -> None:
        html = self.source("/products/tee", "<h1>ロンT</h1><p>5,500円(税込)</p>").replace(SHOP, "http://127.0.0.1:8000")
        with fake_web({}) as asked:
            result = preview.asyncio.run(preview.scrape_html_document(html))
        self.assertEqual(([p["name"] for p in result["products"]], asked), (["ロンT"], []))

    def test_page_is_read_when_the_shop_cannot_be_reached(self) -> None:
        html = """<html><head><link rel="canonical" href="https://bushiroad-store.com/products/2000319635205">
            <script src="https://cdn.shopify.com/a.js"></script><script type="application/ld+json">
            {"@type": "Product", "name": "缶バッジ", "offers": {"price": "900"}}</script></head></html>"""
        rows = paste(html)["products"]
        self.assertEqual([(p["name"], p["unit_cost"]) for p in rows], [("缶バッジ", 990.0)])


if __name__ == "__main__":
    unittest.main()
