from __future__ import annotations

"""Styles picked on the product page itself, without an address of their own.

Every style is a row, named as on the shop's order pages. Samples are cut down from the real pages.
"""

import json
import unittest
from datetime import date
from typing import Any
from unittest.mock import patch

import httpx
from fake_web import paste, scrape

from app.scrapers import page, release_text


def ld(data: Any) -> str:
    return f'<script type="application/ld+json">{json.dumps(data)}</script>'


def nuxt(value: Any) -> str:
    """Nuxt 3 puts the page data into one flat array. Objects and lists hold positions in it."""
    data: list[Any] = []

    def put(value: Any) -> int:
        at = len(data)
        data.append(value)
        if isinstance(value, dict):
            data[at] = {key: put(part) for key, part in value.items()}
        elif isinstance(value, list):
            data[at] = [put(part) for part in value]
        return at

    put(value)
    return f'<script type="application/json" id="__NUXT_DATA__">{json.dumps(data)}</script>'


class StyleTests(unittest.TestCase):
    def setUp(self) -> None:
        for target in (release_text, page):
            patcher = patch.object(target, "today_jst", lambda: date(2026, 12, 23))
            patcher.start()
            self.addCleanup(patcher.stop)

    def rows(self, url: str, body: str) -> list[dict[str, Any]]:
        products = scrape(url, {url: body})["products"]
        self.assertEqual({row["needs_choice"] for row in products}, {True})
        return products

    def test_base_characters(self) -> None:
        def menu(*names: str) -> str:
            options = "".join(f'<option value="35995215{n}">{name}</option>' for n, name in enumerate(names))
            return f'<select name="select" id="valiationSelect">{options}</select>'

        def html(*names: str) -> str:
            return f"""<meta property="og:type" content="product"><meta property="og:title" content="アクリルスタンド | きゃらピク。">
                <h1 class="itemTitle">アクリルスタンド</h1><span class="price__value">¥1,800</span>
                {menu(*names)}{menu(*names)}<p>2027年1月中旬より順次発送します。</p>"""

        url = "https://shop.chara-pic.com/items/156112053"
        got = self.rows(url, html("ルーデウス", "ロキシー"))
        self.assertEqual(
            [(row["name"], row["unit_cost"], row["expected_ship_at"]) for row in got],
            [("アクリルスタンド (ルーデウス)", 1800.0, "2027-01"), ("アクリルスタンド (ロキシー)", 1800.0, "2027-01")],
        )
        [only] = scrape(url, {url: html("ルーデウス")})["products"]
        self.assertEqual(only["name"], "アクリルスタンド")
        self.assertFalse(only.get("needs_choice"))

    def test_yahoo_options(self) -> None:
        def sku(name: str, price: int | None) -> dict[str, Any]:
            return {"optionList": [{"name": "ヘアクリップ", "choiceName": name}], "price": price}

        data = {"props": {"pageProps": {"item": {"individualItemList": [sku("(1)MAI", None), sku("(3)KOKO", 1210)]}}}}
        got = self.rows(
            "https://store.shopping.yahoo.co.jp/sweets-paradise/izna2nd007.html",
            f"""{ld({"@type": "Product", "name": "izna ヘアクリップ", "offers": {"price": 1100}})}
            <script id="__NEXT_DATA__" type="application/json">{json.dumps(data)}</script>""",
        )
        self.assertEqual(
            [(row["name"], row["unit_cost"]) for row in got],
            [("izna ヘアクリップ ((1)MAI)", 1100.0), ("izna ヘアクリップ ((3)KOKO)", 1210.0)],
        )

    def test_changed_page_data_still_gives_the_product(self) -> None:
        url = "https://store.shopping.yahoo.co.jp/sweets-paradise/izna2nd007.html"
        html = f"""{ld({"@type": "Product", "name": "izna ヘアクリップ", "offers": {"price": 1100}})}
            <script id="__NEXT_DATA__" type="application/json">{{"individualItemList": []}}</script>"""
        with self.assertLogs("app.scrapers.styles", "WARNING"):
            [got] = scrape(url, {url: html})["products"]
        self.assertEqual((got["name"], got["unit_cost"]), ("izna ヘアクリップ", 1100.0))

    def test_makeshop_menus(self) -> None:
        def menu(*names: str) -> str:
            options = "".join(f'<option value="{n}">{name}</option>' for n, name in enumerate(names, 1))
            return f"""<select class="makeshop-option-select">
                <option value="0" class="makeshop-option-select-title">--選択してください</option>{options}</select>"""

        def html(*menus: str) -> str:
            return f"""<section class="content-wrap item-name-box"><p class="item-name">ロングスリーブTシャツ A</p>
                <p class="item-price"><span data-id="makeshop-item-price:1">6,600</span>円</p></section>{"".join(menus)}"""

        url = "https://miraithings.com/view/item/000000000880"
        got = self.rows(url, html(menu("Mサイズ", "Lサイズ")))
        self.assertEqual(
            [row["name"] for row in got],
            ["ロングスリーブTシャツ A (Mサイズ)", "ロングスリーブTシャツ A (Lサイズ)"],
        )
        got = self.rows(url, html(menu("白", "黒"), menu("M", "L")))
        self.assertEqual([row["name"][-7:] for row in got], ["(白 / M)", "(白 / L)", "(黒 / M)", "(黒 / L)"])

    def test_amnibus_sizes_while_on_sale(self) -> None:
        def size(name: str) -> str:
            return f"""<input type="radio" name="productClassId" data-price="7980" data-price-inc-tax="8778"
                data-class-name="サイズ" data-class-category-name="{name}">"""

        price = """<p class="productDetail__price--incTax"><span>価格：</span>
            <span class="productDetail__price--incTaxAmount">¥ 8,778</span>（税込）</p>"""
        title = '<h1 class="productDetail__title--product">ジップパーカー/メンズ</h1>'
        url = "https://amnibus.com/products/detail/121241"
        got = self.rows(url, f"{title}{price}{size('XS')}{size('XL')}<p>発送予定：2027年4月中旬より順次発送</p>")
        self.assertEqual(
            [(row["name"], row["unit_cost"], row["release_date"]) for row in got],
            [
                ("ジップパーカー/メンズ (XS)", 8778.0, "2027-04-中旬"),
                ("ジップパーカー/メンズ (XL)", 8778.0, "2027-04-中旬"),
            ],
        )
        [ended] = scrape(url, {url: title + price})["products"]
        self.assertEqual((ended["name"], ended["needs_choice"]), ("ジップパーカー/メンズ", False))

    def test_felissimo_sizes_have_their_own_price(self) -> None:
        def size(kind: str, name: str) -> str:
            return f"""<input type="radio" name="product-size-choise-size{kind}" value="342578_{name}" data-sizetext="{name}">"""

        html = f"""<meta property="og:type" content="product">
            {ld([{"@type": "Product", "name": "ニットカーディガン", "sku": f"342578_{name}", "offers": {"price": price}}
                 for name, price in (("3L", 6600), ("M", 6159))])}
            {size("", "M")}{size("", "3L")}{size("full", "M")}{size("full", "3L")}"""
        page_url = "https://www.felissimo.co.jp/nekobu/342578.html"
        # 猫部网站上的链接没有中间那一段，打开后会转过去
        short = "https://www.felissimo.co.jp/342578.html"
        moved = httpx.Response(302, headers={"Location": page_url})
        got = scrape(short, {short: moved, page_url: html})["products"]
        self.assertEqual(
            [(row["name"], row["unit_cost"], row["source_url"]) for row in got],
            [("ニットカーディガン (M)", 6159.0, page_url), ("ニットカーディガン (3L)", 6600.0, page_url)],
        )

    def test_andmall_colours_and_sizes(self) -> None:
        image = "https://mitsui-shopping-park.com/ec/ecstatic/product/color/1650000143271_"

        def html(*skus: tuple[str, str, str]) -> str:
            colors = list(dict.fromkeys(color for color, _, _ in skus))
            return f"""{ld({"@type": "Product", "name": "SUBU PERMANENT", "offers": {"price": 5280}})}
                {nuxt([{
                    "product": {"productName": "SUBU PERMANENT"},
                    "productSkus": [
                        {"mallColorDetailId": color, "mallColorDetailName": color, "mallSizeName": size,
                         "shopSizeName": own_size, "applySellingPrice": {"sellingPriceTaxIncluded": 5280}}
                        for color, size, own_size in skus
                    ],
                    "productImages": [{"imageUrl": "https://mitsui-shopping-park.com/detail.jpg"}]
                    + [{"mallColorDetailId": color, "imageUrl": f"{image}{color}.jpg"} for color in colors],
                }])}"""

        def styles(*skus: tuple[str, str, str]) -> list[str]:
            url = "https://mitsui-shopping-park.com/ec/p/1650000143271"
            rows = scrape(url, {url: html(*skus)})["products"]
            for row, (color, _, _) in zip(rows, skus):
                if len(rows) > 1:
                    self.assertEqual(row["image_url"], f"{image}{color}.jpg")
            return [row["name"].removeprefix("SUBU PERMANENT") for row in rows]

        self.assertEqual(
            styles(("ブラック", "S", "38"), ("ブラック", "M", "40"), ("カーキ", "M", "40")),
            [" (ブラック / S)", " (ブラック / M)", " (カーキ / M)"],
        )
        # 没有颜色或尺码的商品，网站也会填一个
        self.assertEqual(styles(("その他499", "S", "S"), ("その他499", "M", "M")), [" (S)", " (M)"])
        self.assertEqual(styles(("ピンク", "フリー", "F"), ("ブルー", "フリー", "F")), [" (ピンク)", " (ブルー)"])
        self.assertEqual(styles(("その他499", "ONE SIZE", "FREE")), [""])
        # &mall 统一的尺码都写 ONE SIZE，只有店里自己的尺码分得开
        self.assertEqual(
            styles(("ブラック", "ONE SIZE", "2"), ("ブラック", "ONE SIZE", "3")),
            [" (ブラック / 2)", " (ブラック / 3)"],
        )

    def test_premium_bandai_combinations(self) -> None:
        got = paste(
            """<meta property="og:url" content="https://p-bandai.jp/item/item-1000264001/">
            <meta property="og:type" content="product"><h1>SEGA歴代ハード　デザインＴシャツ【２月発送】</h1><p>3,850円（税込）</p>
            <select name="color" id="color"><option value="99">カラー</option><option value="00">白 </option>
            <option value="01">黒 </option></select>
            <select name="size" id="size"><option value="99">サイズ</option><option value="00">M</option>
            <option value="01">L</option></select>
            <script>orderno_list = { "0000000000":"2858866001002" ,"0000000000_img1":"https://img.example/white.jpg"
            ,"0000000000_alt1":"" ,"0001000000":"2858866002002" ,"0100000000":"2858866005002" ,"0100000000_img1":""
            ,"0101000000":"noselect" ,"9999000000":"noselect" }</script>"""
        )["products"]
        self.assertEqual(
            [row["name"].split("】")[1] for row in got], [" (白 / M)", " (白 / L)", " (黒 / M)"]
        )
        self.assertEqual({(row["unit_cost"], row["expected_ship_at"]) for row in got}, {(3850.0, "2027-02")})
        self.assertEqual(got[0]["image_url"], "https://img.example/white.jpg")

    def test_jump_sizes_have_their_own_jan_and_link(self) -> None:
        shop = "https://jumpcs.shueisha.co.jp"

        def html(name: str, *extra: str) -> str:
            sizes = (("4530430556977", "Mサイズ"), ("4530430556991", "XLサイズ"))
            options = "".join(
                f'<option value="{code}"{" selected" if n == 0 else ""}>{size}/－/在庫:あり</option>'
                for n, (code, size) in enumerate(sizes)
            )
            # canonical 总是写第一个尺码
            return f"""<link rel="canonical" href="{shop}/shop/g/g4530430556960/">{"".join(extra)}
                {ld({"@type": "Product", "name": name, "offers": {"price": 38500}})}
                <select name="goods"><option value="">↓サイズ/カラー/在庫</option>{options}</select>"""

        name = "『ＢＬＥＡＣＨ』アロハシャツ　Ｍサイズ　ＢＦ３－ＴＪＳ"
        url = f"{shop}/shop/g/g4530430556977/"
        expected = [
            (name, "4530430556977", url),
            (name.replace("Ｍサイズ", "ＸＬサイズ"), "4530430556991", f"{shop}/shop/g/g4530430556991/"),
        ]
        for got in (self.rows(url, html(name)), paste(html(name))["products"]):
            self.assertEqual([(row["name"], row["barcode"], row["source_url"]) for row in got], expected)
            self.assertEqual(got[1]["image_url"], f"{shop}/img/goods/L/4530430556991.jpg")
        # 品名里没写尺码时，换不出别的尺码的品名
        [only] = scrape(url, {url: html("『ＢＬＥＡＣＨ』アロハシャツ")})["products"]
        self.assertEqual((only["barcode"], only["source_url"]), ("4530430556977", url))

    def test_asobistore_menu_has_the_jan(self) -> None:
        url = "https://shop.asobistore.jp/products/detail/236556-2_cg-c172-00-00"
        [got] = scrape(
            url,
            {
                url: """<meta property="og:title" content="アクリルスタンド 森久保乃々"><p id="selling_price">1,500円</p>
                <select name="ec_number"><option value="a" data-jan_code="4580891498194">佐久間まゆ</option>
                <option value="b" selected="selected" data-jan_code="4580891498200">森久保乃々</option></select>"""
            },
        )["products"]
        self.assertEqual(got["barcode"], "4580891498200")


class OrderLineTests(unittest.TestCase):
    """订单页的行（以 BASE 的为例）。"""

    def order(self, name: str, *styles: str) -> list[dict[str, Any]]:
        rows = "".join(
            f"""<tr><td class="itemList__item">
            <a class="itemList__title" href="https://shop.example.jp/items/156112053">
            <span class="itemList__titleClamp">{name}</span></a>
            <p class="itemList__additionalInfo">{style}</p></td><td>¥4,400</td><td>1点</td></tr>"""
            for style in styles
        )
        return paste(f'<table class="itemList"><tbody>{rows}</tbody></table>')["products"]

    def test_letters_inside_a_word_are_not_the_size(self) -> None:
        # 同一商品的几个款式，品名必须不同，导入时才不会只剩一行
        self.assertEqual(
            [row["name"] for row in self.order("LOGO T-SHIRT", "S", "M", "T-SHIRT")],
            ["LOGO T-SHIRT (S)", "LOGO T-SHIRT (M)", "LOGO T-SHIRT"],
        )

    def test_shipping_month_in_the_name(self) -> None:
        [got] = self.order("【2027年2月下旬発送】缶バッジ", "")
        self.assertEqual((got["expected_ship_at"], got["expected_ship_period"]), ("2027-02", "late"))
        [got] = self.order("【受注期間 2027年2月まで】缶バッジ", "")
        self.assertIsNone(got["expected_ship_at"])


if __name__ == "__main__":
    unittest.main()
