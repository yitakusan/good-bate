from __future__ import annotations

"""Product pages of shops whose markup misled the general reader. Samples are cut down from real pages."""

import unittest
from datetime import date
from unittest.mock import patch

import httpx
from fake_web import paste, scrape

from app.scrapers import page, release_text

CDN = "https://makeshop-multi-images.akamaized.net"


class ProductPageTests(unittest.TestCase):
    def setUp(self) -> None:
        for target in (release_text, page):
            patcher = patch.object(target, "today_jst", lambda: date(2026, 12, 23))
            patcher.start()
            self.addCleanup(patcher.stop)

    def one(self, url: str, body: str | httpx.Response) -> dict:
        products = scrape(url, {url: body})["products"]
        self.assertEqual(len(products), 1)
        return products[0]

    def test_gk_store_reads_its_own_price_and_picture(self) -> None:
        got = self.one(
            "https://www.store-gk.com/shopdetail/000000006156/",
            f"""<title>「1月下旬頃以降発送」びっくらたまご</title><h1>GK Store</h1>
            <a>アークナイツ</a>
            <img src="{CDN}/gokurakuyu/itemimages/0000000049991_a.jpg">
            <div id="itemInfo"><h2>「1月下旬頃以降発送」びっくらたまご</h2>
            <p>【5次販売期間：2026年12月9日(水)12:00〜2027年1月11日(月・祝)23:59】</p>
            <table><tr id="M_usualValue"><td>価格 : 330円（税抜300円）</td></tr></table></div>
            <img src="{CDN}/gokurakuyu/itemimages/0000000061562_b.jpg">
            <p class="price">3,300円（税抜3,000円）</p>""",
        )
        self.assertEqual(got["name"], "「1月下旬頃以降発送」びっくらたまご")
        self.assertEqual(got["unit_cost"], 330.0)
        self.assertEqual(got["image_url"], f"{CDN}/gokurakuyu/itemimages/0000000061562_b.jpg")
        self.assertEqual(got["ip"], "")
        self.assertEqual((got["expected_ship_at"], got["expected_ship_period"]), ("2027-01", "late"))

    def test_the_chara_takes_jan_from_the_product_code(self) -> None:
        got = self.one(
            "https://www.the-chara.com/view/item/000000098096",
            """<script type="application/ld+json">
            {"@type": "Product", "name": "缶バッジ【2027年3月中旬～4月上旬以降順次発送】", "offers": {"price": "2090"}}
            </script><p class="p-detail__code">商品コード : 0_4580871055393</p>""",
        )
        self.assertEqual(got["barcode"], "4580871055393")
        self.assertEqual(got["unit_cost"], 2090.0)
        self.assertEqual(got["expected_ship_at"], "2027-03")
        # 注文履歴里的链接是这种写法，两边才对得上
        self.assertEqual(got["source_url"], "https://www.the-chara.com/shopdetail/000000098096/")

    def test_pricafe_ignores_the_works_menu(self) -> None:
        got = self.one(
            "https://www.pricafe.shop/view/item/000000020353?category_page_id=ct1665",
            """<nav><a>ガールズバンドクライ</a></nav>
            <h2 class="item-name">ブロマイドセット グッズ 【 01/26 発送予定】</h2>
            <p class="item-price">￥<span data-id="makeshop-item-price:1">550</span>（税込）</p>
            <p>JANコード：4570220167785</p>""",
        )
        self.assertEqual(got["ip"], "")
        self.assertEqual(got["barcode"], "4570220167785")
        self.assertEqual(got["release_date"], "2027-01-26")
        self.assertEqual(got["source_url"], "https://www.pricafe.shop/view/item/000000020353")

    def test_medicos(self) -> None:
        got = self.one(
            "https://medicos-e-shop.net/products/detail/47170",
            """<title>【予約フィギュア】緒山みはり / MEDICOS ONLINE SHOP</title>
            <h2 class="ec-headingTitle">【予約フィギュア】緒山みはり</h2>
            <img class="product-main-image" src="/media/cache/resize/a.jpg" data-large="/html/upload/save_image/a.jpg">
            <span class="ec-price__price"><span class="yen">￥</span>0</span>
            <span class="ec-price__price"><span class="yen">￥</span>26,950</span>
            <dl><dt>お届け予定</dt><dd>2027年8月発売予定</dd></dl>""",
        )
        self.assertEqual(got["name"], "【予約フィギュア】緒山みはり")
        self.assertEqual(got["unit_cost"], 26950.0)
        self.assertEqual(got["image_url"], "https://medicos-e-shop.net/html/upload/save_image/a.jpg")
        self.assertEqual(got["expected_ship_at"], "2027-08")

    def test_amnibus_lists_single_and_box_with_tax(self) -> None:
        def price(kind: str, without_tax: str, with_tax: str) -> str:
            return f"""<div class="productDetail__price--container">
            <p class="productDetail__price--exTax"><span>{kind}：</span><span>¥ {without_tax}</span>（税抜）</p>
            <p class="productDetail__price--incTax"><span>{kind}：</span>
            <span class="productDetail__price--incTaxAmount">¥ {with_tax}</span>（税込）</p></div>"""

        def html(*prices: str) -> str:
            return f"""<meta property="og:title" content="チェキプリント ver.B">
            <h1 class="productDetail__title--product">チェキプリント ver.B</h1>
            <a class="productDetail__title--artwork">にじさんじ</a>{''.join(prices)}
            <p>11,000円(税込)以上のご注文で送料無料</p>"""

        url = "https://amnibus.com/products/detail/138665"
        result = scrape(url, {url: html(price("単品", "700", "770"), price("BOX", "9,800", "10,780"))})
        self.assertEqual(
            [(p["name"], p["unit_cost"], p["needs_choice"]) for p in result["products"]],
            [("チェキプリント ver.B (単品)", 770.0, True), ("チェキプリント ver.B (BOX)", 10780.0, True)],
        )
        self.assertIn("2 个款式", result["message"])
        single = self.one(url, html(price("価格", "13,980", "15,378")))
        self.assertEqual((single["name"], single["unit_cost"]), ("チェキプリント ver.B", 15378.0))
        self.assertEqual(single["ip"], "にじさんじ")

    def test_amnibus_ship_date_comes_from_the_address_the_page_asks(self) -> None:
        url = "https://amnibus.com/products/detail/138665"
        stock = "https://amnibus.com/api/products/stock/138665"
        html = f"""<link rel="canonical" href="{url}"><h1 class="productDetail__title--product">缶バッジ</h1>
            <p class="productDetail__price--incTax"><span>価格：</span>
            <span class="productDetail__price--incTaxAmount">¥ 880</span></p>"""
        for schedule, release, ship in (
            ("2027年4月中旬より順次発送", "2027-04-中旬", ("2027-04", "mid")),
            ("2026年6月中旬より順次発送", "2026-06-中旬", (None, None)),
            ("ご入金確認後3〜7営業日以内に発送予定", None, (None, None)),
            (None, None, (None, None)),
        ):
            answer = {stock: {"stock": {"id": 138665, "deliverySchedule": schedule}}}
            for result in (scrape(url, {url: html, **answer}), paste(html, answer)):
                [got] = result["products"]
                self.assertEqual(got["release_date"], release)
                self.assertEqual((got["expected_ship_at"], got["expected_ship_period"]), ship)
                self.assertEqual("发货时间" in result["message"], release is None)
        [got] = scrape(url, {url: html})["products"]
        self.assertEqual((got["name"], got["unit_cost"]), ("缶バッジ", 880.0))

    def test_edith_reads_the_page_data(self) -> None:
        got = self.one(
            "https://edith-online.com/products/4570236029695",
            """<meta property="og:title" content="等身アクリルスタンド【EDITH ONLINE（イーディスオンライン）】">
            <meta property="og:image" content="https://images.example/a.jpg">
            <script>window.__NUXT__=(function(a,b,c){return {data:{base:{id:c,price:1980,name:b,description:a}},
            shipping:{expectedShippingDay:{name:"2027年3月中旬以降"}}}}("","等身アクリルスタンド　猫柳キリオ",13597));
            </script>""",
        )
        self.assertEqual(got["name"], "等身アクリルスタンド　猫柳キリオ")
        self.assertEqual(got["unit_cost"], 1980.0)
        self.assertEqual(got["barcode"], "4570236029695")
        self.assertEqual(got["release_date"], "2027-03-中旬")
        self.assertEqual(got["shop"], "edith-online.jp")

    def test_aniplex_editions_have_their_own_price(self) -> None:
        url = "https://online.aniplex.co.jp/itemgQlbAkbU.html"
        prices = "https://online.aniplex.co.jp/on/demandware.store/Product-Variation?v="
        editions = "".join(
            f'<li class="variation__list-item" data-attr-value="らんま1/2 {kind} BOX" data-attr-url="{prices}{n}"></li>'
            for n, kind in ((1, "Blu-ray"), (2, "DVD"))
        )
        html = f"""<meta property="og:type" content="product"><meta property="og:title" content="らんま1/2 BOX">
            <p>¥ 27,500 - ¥ 30,800</p><p>2027年10月6日(水) 発売</p><ul>{editions}</ul>"""
        result = scrape(
            url,
            {
                url: html,
                f"{prices}1": {"product": {"price": {"sales": {"value": 30800}}}},
                f"{prices}2": {"product": {"price": {"sales": {"value": 27500}}}},
            },
        )
        self.assertEqual(
            [(p["name"], p["unit_cost"], p["release_date"]) for p in result["products"]],
            [("らんま1/2 Blu-ray BOX", 30800.0, "2027-10-06"), ("らんま1/2 DVD BOX", 27500.0, "2027-10-06")],
        )
        self.assertNotIn("价格", result["message"])
        # 款式的价格取不到时，那一款留空，并在提示里说明
        without = scrape(url, {url: html})
        self.assertEqual([p["unit_cost"] for p in without["products"]], [None, None])
        self.assertIn("没读到：价格", without["message"])
        # 粘贴源代码时也一样去取各款的价格
        pasted = paste(f'<html><link rel="canonical" href="{url}">{html}</html>', {f"{prices}1": 404})
        self.assertEqual([p["unit_cost"] for p in pasted["products"]], [None, None])
        self.assertFalse(any("edition_url" in p for p in pasted["products"]))

    def test_aniplex_figure_code_is_its_jan(self) -> None:
        url = "https://online.aniplex.co.jp/itemOPiPWrkH.html"
        edition = "https://online.aniplex.co.jp/on/demandware.store/Product-Variation?v=1"
        html = f"""<meta property="og:type" content="product">
            <meta property="og:title" content="ヴェルジュ 1/7スケールフィギュア"><p>¥ 31,900</p>
            <ul><li class="variation__list-item" data-attr-value="ヴェルジュ" data-attr-url="{edition}"></li></ul>"""
        for code, jan in (
            ("4571452943888", "4571452943888"),
            ("SET-4571452944090", "4571452944090"),
            ("MD22-1308001", ""),
        ):
            answer = {"product": {"id": code, "price": {"sales": {"value": 31900}}}}
            [got] = scrape(url, {url: html, edition: answer})["products"]
            self.assertEqual((got["name"], got["barcode"]), ("ヴェルジュ 1/7スケールフィギュア", jan))
            self.assertEqual(got["unit_cost"], 31900.0)
        [got] = scrape(url, {url: html})["products"]
        self.assertEqual((got["unit_cost"], got["barcode"]), (31900.0, ""))

    def test_general_reader_prefers_the_selling_price_with_tax(self) -> None:
        for prices, expected in (
            ("<p>標準価格 1,980円(税込)</p><p>販売価格 1,683円(税込)</p>", 1683.0),
            ("<p>10,000円 (税込11,000円)</p><p>5,000円(税込)以上で送料無料</p>", 11000.0),
            ("<p>定価 1,540円(税込)</p>", 1540.0),
        ):
            with self.subTest(prices):
                got = self.one(
                    "https://www.hobbystock.jp/item/view/hso-ccg-00016350",
                    f'<meta name="keywords" content="缶バッジ,4580822013021"><h1>缶バッジ</h1>{prices}',
                )
                self.assertEqual(got["unit_cost"], expected)
                self.assertEqual(got["barcode"], "4580822013021")

    def test_ecbeing_picture_address_starts_at_the_site_root(self) -> None:
        got = self.one(
            "https://karaokemanekineko-onlineshop.com/shop/g/gnintama01/",
            '<h1>忍たま乱太郎 缶バッジ</h1><img src="/img/goods/L/nintama01.jpg"><p class="price">440円(税込)</p>',
        )
        self.assertEqual(
            got["image_url"], "https://karaokemanekineko-onlineshop.com/img/goods/L/nintama01.jpg"
        )

    def test_shift_jis_page_with_extended_characters(self) -> None:
        body = '<title>髙橋①缶バッジⅡ</title><h1>髙橋①缶バッジⅡ</h1><p>550円(税込)</p>'
        got = self.one(
            "https://shop.example.jp/items/123456",
            httpx.Response(
                200,
                headers={"content-type": "text/html; charset=Shift_JIS"},
                content=body.encode("cp932"),
            ),
        )
        self.assertEqual(got["name"], "髙橋①缶バッジⅡ")

    def test_release_date_stated_by_the_shop_beats_dates_of_other_versions(self) -> None:
        got = self.one(
            "https://www.hmv.co.jp/product/detail/17325469",
            """<script type="application/ld+json">{"@type": "Product", "name": "HANA (アナログレコード)",
            "releaseDate": "2027-01-28", "offers": {"price": "5999"}}</script>
            <h2>その他のバージョン</h2><p>CD HANA ￥3,405 2026年02月25日発売</p>""",
        )
        self.assertEqual((got["release_date"], got["expected_ship_at"]), ("2027-01-28", "2027-01"))

    def test_release_date_on_the_page_beats_the_day_the_shop_starts_shipping(self) -> None:
        got = self.one(
            "https://store.kadokawa.co.jp/shop/g/g322609002322/?publication_id=rn00306",
            """<script type="application/ld+json">{"@type": "Product", "name": "藍渓鎮 (6)",
            "releaseDate": "2027/02/25 10:00:00", "offers": {"price": "1595"}}</script>
            <dl><dt>発売日</dt><dd>2027年02月27日</dd></dl>""",
        )
        self.assertEqual(got["release_date"], "2027-02-27")
        # 来源记号不留，同一商品才是同一个链接
        self.assertEqual(got["source_url"], "https://store.kadokawa.co.jp/shop/g/g322609002322/")

    def test_released_products_do_not_wait_for_shipping(self) -> None:
        got = self.one(
            "https://www.gamers.co.jp/pd/10919972/",
            "<h1>アクリルスタンド</h1><p>1,650円(税込)</p><p>2026年10月 下旬 発売</p>",
        )
        self.assertEqual(got["release_date"], "2026-10-下旬")
        self.assertIsNone(got["expected_ship_at"])


class ProductApiTests(unittest.TestCase):
    """网页本身是空壳，商品来自网站自己的接口。"""

    def test_starfolio_uses_the_domain_in_the_link_and_the_name_in_old_orders(self) -> None:
        url = "https://shop.starfolio.co.jp/products/detail/5923"
        api = "https://shop.starfolio.co.jp/ecshop-api/api/v1/product/detail"
        data = {"id": 5923, "name": "アクリルスタンド エリカ", "sku": [{"price": "1760"}]}
        rows = scrape(url, {api: {"code": 200, "data": data}})["products"]
        self.assertEqual((rows[0]["name"], rows[0]["unit_cost"]), ("アクリルスタンド エリカ", 1760.0))
        self.assertEqual(rows[0]["shop"], "shop.yostar.co.jp")
        self.assertEqual(rows[0]["source_url"], "https://shop.yostar.co.jp/products/detail/5923")
        with self.assertRaisesRegex(ValueError, "不存在"):
            scrape(url, {api: {"code": 3022003}})

    def test_ufotable_versions(self) -> None:
        api = "https://client-api.modd.com/UFWE/product/"
        shop = "https://webshop.ufotable.co.jp/product/detail/"
        item = {
            "title": "衛宮さんちの今日のごはん Blu-ray",
            "descriptions": ["<p>出荷開始予定日：2099年1月下旬</p>"],
            "images": [{"url": "https://img.example/a.jpg"}],
            "categories": [{"groupName": "works", "displayName": "Fate/stay night"}],
            "variations": [
                {"productCode": "4582711977919", "title": "完全生産限定版", "price": 13200},
                {"productCode": "21-21848", "title": "通常版", "price": 12100},
            ],
        }
        rows = scrape(f"{shop}4582711977919", {f"{api}4582711977919": item})["products"]
        self.assertEqual(
            [(p["name"], p["unit_cost"], p["barcode"], p["needs_choice"]) for p in rows],
            [("完全生産限定版", 13200.0, "4582711977919", True), ("通常版", 12100.0, "", True)],
        )
        self.assertEqual({p["expected_ship_at"] for p in rows}, {"2099-01"})
        second = scrape(f"{shop}21-21848", {f"{api}21-21848": item})["products"]
        self.assertEqual([(p["name"], p["needs_choice"]) for p in second], [("通常版", False)])
        with self.assertRaisesRegex(ValueError, "不存在了（404）"):
            scrape(f"{shop}142942431", {})


if __name__ == "__main__":
    unittest.main()
