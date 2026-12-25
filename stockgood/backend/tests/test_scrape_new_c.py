from __future__ import annotations

"""PochiMart, ふもコレ, JUMP SHOP (Shopify), アルジャーノン (BASE) and ヴィレッジヴァンガード (STORES).

Samples are cut down from the real pages.
"""

import json
import unittest
from datetime import date
from html import escape
from typing import Any
from unittest.mock import patch

from fake_web import paste, scrape

from app.scrapers import page, release_text

SHOPIFY_CSS = '<link href="https://cdn.shopify.com/a.css" rel="stylesheet">'


def ld(data: Any) -> str:
    return f'<script type="application/ld+json">{json.dumps(data, ensure_ascii=False)}</script>'


def item(handle: str, title: str, *variants: dict, **more: Any) -> dict:
    """What /products/{handle}.json answers."""
    image = {"id": 1, "src": f"https://cdn.shopify.com/files/{handle}.jpg"}
    return {"product": {"handle": handle, "title": title, "images": [image], "variants": list(variants), **more}}


def variant(number: int, option: str, price: str, sku: str, barcode: Any = None) -> dict:
    return {"id": number, "title": option, "option1": option, "price": price, "sku": sku, "barcode": barcode}


class NewShopCase(unittest.TestCase):
    def setUp(self) -> None:
        for target in (release_text, page):
            patcher = patch.object(target, "today_jst", lambda: date(2026, 12, 25))
            patcher.start()
            self.addCleanup(patcher.stop)


class PochiMartTests(NewShopCase):
    SHOP = "https://pochimart.com"
    TEE = "【ご予約12/28 9:59まで】劇場版チェンソーマン レゼ篇 × 望月けい ロングTシャツ パワー ＜3月下旬~4月上旬発送予定＞"
    TEE_LINK = f"{SHOP}/products/4533773747347"

    def tee_page(self) -> str:
        def size(number: int, name: str, jan: str) -> dict:
            offer = {"@type": "Offer", "price": "9900", "url": f"{self.TEE_LINK}?variant={number}"}
            image = f"{self.SHOP}/cdn/shop/files/tee.png"
            return {"@type": "Product", "gtin": jan, "image": image, "name": f"{self.TEE} - {name}", "offers": offer}

        group = {
            "@type": "ProductGroup",
            "name": self.TEE,
            "hasVariant": [size(68817801838867, "L", "4533773747347"), size(68817801871635, "XL", "4533773747583")],
        }
        return f"""<html><head>{SHOPIFY_CSS}<link rel="canonical" href="{self.TEE_LINK}">{ld(group)}</head>
            <h1>{self.TEE}</h1><p>¥9,900</p><p>・予約受付期間は2026年12月15日(火)17:00～2026年12月28日(月)9:59です。</p></html>"""

    def test_sizes_keep_the_shop_name_and_their_own_jan(self) -> None:
        answer = item(
            "4533773747347",
            self.TEE,
            variant(68817801838867, "L", "9900", "4533773747347", "4533773747347"),
            variant(68817801871635, "XL", "9900", "4533773747583", "4533773747583"),
            body_html="<p>＜発送は2027年3月下旬～4月上旬より順次開始予定＞</p>",
            published_at="2026-12-14T18:16:38+09:00",
        )
        expected = [
            (f"{self.TEE} - L", 9900.0, "4533773747347", f"{self.TEE_LINK}?variant=68817801838867"),
            (f"{self.TEE} - XL", 9900.0, "4533773747583", f"{self.TEE_LINK}?variant=68817801871635"),
        ]
        live = scrape(self.TEE_LINK, {f"{self.TEE_LINK}.json": answer})
        # 接口取不到时从网页读，结果一样
        pasted = paste(self.tee_page())
        for result in (live, pasted):
            rows = result["products"]
            self.assertEqual([(p["name"], p["unit_cost"], p["barcode"], p["source_url"]) for p in rows], expected)
            self.assertEqual({(p["release_date"], p["expected_ship_at"]) for p in rows}, {("2027-03-下旬", "2027-03")})
            self.assertTrue(all(p["needs_choice"] for p in rows))

    def test_link_to_one_size_read_from_the_page(self) -> None:
        link = f"{self.TEE_LINK}?variant=68817801871635"
        [got] = scrape(link, {link: self.tee_page()})["products"]
        self.assertEqual((got["barcode"], got["source_url"], got["needs_choice"]), ("4533773747583", link, False))

    def test_size_links_written_without_the_domain(self) -> None:
        # cocollabo.net 的结构化数据里，各尺码的网址不带域名
        link = "https://www.cocollabo.net/products/4570140164796"

        def size(name: str, sku: str, number: int) -> dict:
            path = f"/products/4570140164796?variant={number}"
            return {"@type": "Offer", "name": name, "price": 7700.0, "sku": sku, "url": path}

        offers = [size("M", "4570140164796", 48373467349204), size("L", "4570140164802", 48446147133652)]
        rows = paste(
            f"""<html><head>{SHOPIFY_CSS}<link rel="canonical" href="{link}">
            {ld({"@type": "Product", "name": "大穢 ロンT", "gtin13": "4570140164796", "offers": offers})}</head></html>"""
        )["products"]
        self.assertEqual(
            [(row["name"], row["barcode"], row["source_url"]) for row in rows],
            [
                ("大穢 ロンT - M", "4570140164796", f"{link}?variant=48373467349204"),
                ("大穢 ロンT - L", "4570140164802", f"{link}?variant=48446147133652"),
            ],
        )

    def test_ship_date_not_decided_yet_and_jan_only_in_the_product_code(self) -> None:
        title = "ボンボンドロップシール ペコリーノ ＜■月■日(■)より発送予定＞"
        answer = item(
            "4550391101702",
            title,
            variant(1, "Default Title", "605", "4550391101702"),
            body_html="<p>＜発送は■月■日(■)より順次開始予定＞</p><p>【JAN】 4550391101702</p>",
        )
        [got] = scrape(f"{self.SHOP}/products/4550391101702", {f"{self.SHOP}/products/4550391101702.json": answer})["products"]
        self.assertEqual((got["name"], got["unit_cost"], got["barcode"]), (title, 605.0, "4550391101702"))
        self.assertIsNone(got["release_date"])

    def test_page_that_is_gone_is_not_a_product(self) -> None:
        url = f"{self.SHOP}/products/4533773790602"
        html = f"""<head><title>404 Not Found</title><meta property="og:type" content="website">{SHOPIFY_CSS}</head>
            <p>お探しのページは見つかりませんでした。</p><a href="/collections/all">すべての商品</a>"""
        with self.assertRaisesRegex(ValueError, "不存在了"):
            page.read_page(html, url)
        # 品名里的 404 不是「找不到页面」
        doll = "<title>404小隊 アクリルスタンド</title><h1>404小隊 アクリルスタンド</h1><p>1,760円（税込）</p>"
        self.assertEqual(page.read_page(doll, url)["products"][0]["name"], "404小隊 アクリルスタンド")


class FumoCollectionTests(NewShopCase):
    SHOP = "https://www.fumo-collection.com"
    LINK = f"{SHOP}/products/fumocollection-keyboard-92-mp-konomi"
    NAME = "甘狼このみ × ふもコレ キーボード (VARMILO) 日本語配列"
    # 每一页最上面都有
    NOTICE = """<p>【年末年始休業のお知らせ】<br>
        誠に勝手ながら、2026年12月29日（火）から2027年1月3日（日）までの期間を年末年始休業とさせていただきます。<br>
        2026年12月28日（月）14時以降のご注文につきましては、2027年1月4日（月）より順次発送いたします。</p>"""

    def product_page(self) -> str:
        offers = [
            {"@type": "Offer", "name": name, "price": price, "url": f"{self.LINK}?variant={number}"}
            for number, name, price in (
                (68280113561899, "VARMILO静電容量 サクラ軸(V3)", 31980.0),
                (68280113692971, "VARMILO ラピッドトリガー軸 +￥1,600", 33580.0),
            )
        ]
        return f"""<html><head>{SHOPIFY_CSS}<link rel="canonical" href="{self.LINK}">
            {ld({"@type": "Product", "name": self.NAME, "offers": offers})}</head>{self.NOTICE}<h1>{self.NAME}</h1>
            <span>予約期間 2027年1月10日 23:59まで</span><p class="fumo-ship-month">2027年5月頃発送予定</p></html>"""

    def test_ship_date_is_the_product_s_own_not_the_year_end_notice(self) -> None:
        answer = item(
            "fumocollection-keyboard-92-mp-konomi",
            self.NAME,
            variant(68280113561899, "VARMILO静電容量 サクラ軸(V3)", "31980", "fc-mlp01A-kb92-amk-sakura"),
            variant(68280113692971, "VARMILO ラピッドトリガー軸 +￥1,600", "33580", "fc-mlp01A-kb92-amk-rt"),
        )
        live = scrape(self.LINK, {f"{self.LINK}.json": answer, self.LINK: self.product_page()})
        for result in (live, paste(self.product_page())):
            self.assertEqual(
                [(p["name"], p["unit_cost"], p["release_date"], p["source_url"]) for p in result["products"]],
                [
                    (f"{self.NAME} - VARMILO静電容量 サクラ軸(V3)", 31980.0, "2027-05", f"{self.LINK}?variant=68280113561899"),
                    (f"{self.NAME} - VARMILO ラピッドトリガー軸 +￥1,600", 33580.0, "2027-05", f"{self.LINK}?variant=68280113692971"),
                ],
            )

    def test_product_in_stock_has_no_ship_date(self) -> None:
        url = f"{self.SHOP}/products/fumocollection-magictowel-shigureui"
        data = {"@type": "Product", "name": "しぐれうい × ふもコレ マジックタオル", "offers": [{"price": 4980.0}]}
        result = page.read_page(f"{ld(data)}{self.NOTICE}<h1>マジックタオル</h1>", url)
        self.assertIsNone(result["products"][0]["release_date"])
        self.assertIn("没读到：JAN、发货时间", result["message"])

    def test_cards_show_the_lowest_price_and_points(self) -> None:
        def card(handle: str, name: str, image: str, price: str, points: str) -> str:
            link = f"/products/{handle}"
            return f"""<product-card class="product-card"><a href="{link}"><img src="//cdn.example/files/{image}?v=1"></a>
                <a href="{link}">{name}</a><sale-price><span>¥</span>{price}<span>(税込)</span></sale-price>
                <span><sale-price>{points}</sale-price>ポイント</span></product-card>"""

        cards = card(
            "fumocollection-keyboard-92-njsj-kaida",
            "にじさんじ × ふもコレ キーボード 甲斐田晴",
            "kb-kaida1_18.jpg",
            '31,980 <span class="from_price">〜</span>',
            "290",
        ) + card("fumocollection-blanket-gim", "ふもコレ × 学園アイドルマスター ブランケット", "blanket-1.jpg", "9,980", "90")
        rows = page.read_page(f'<product-list class="product-list">{cards}</product-list>', f"{self.SHOP}/search?q=a")["products"]
        self.assertEqual(
            [(p["name"], p["unit_cost"], p["image_url"]) for p in rows],
            [
                ("にじさんじ × ふもコレ キーボード 甲斐田晴", 31980.0, "https://cdn.example/files/kb-kaida1_18.jpg?v=1"),
                ("ふもコレ × 学園アイドルマスター ブランケット", 9980.0, "https://cdn.example/files/blanket-1.jpg?v=1"),
            ],
        )


class JumpShopTests(NewShopCase):
    SHOP = "https://jumpshop-benelic.com"

    def test_product_number_is_not_a_barcode_and_the_release_day_is_a_tag(self) -> None:
        # 18072075 是店里的商品编号，碰巧通过 JAN-8 的校验
        name = "『僕のヒーローアカデミア』バースデイ名場面ジオラマフィギュア　麗日お茶子"
        tags = ["20261227", "2612BD", "オープン", "僕のヒーローアカデミア", "商品種別:通常商品"]
        listed = item("18072075", name, variant(1, "Default Title", "1650", "18072075"), tags=tags)["product"]
        detail = item(
            "18072075", name, variant(1, "Default Title", "1650", "18072075", "4530430579105"), tags=", ".join(tags)
        )
        collection = f"{self.SHOP}/collections/new/products.json?limit=250"
        pages = {collection: {"products": [listed]}}
        [without] = scrape(f"{self.SHOP}/collections/new", pages)["products"]
        self.assertEqual(without["barcode"], "")
        pages[f"{self.SHOP}/products/18072075.json"] = detail
        for url in (f"{self.SHOP}/collections/new", f"{self.SHOP}/collections/new/products/18072075"):
            [got] = scrape(url, pages)["products"]
            self.assertEqual((got["name"], got["unit_cost"], got["barcode"]), (name, 1650.0, "4530430579105"))
            self.assertEqual((got["release_date"], got["expected_ship_at"]), ("2026-12-27", "2026-12"))
            self.assertEqual(got["source_url"], f"{self.SHOP}/products/18072075")

    def test_reprint_mark_is_not_a_date(self) -> None:
        answer = item("00057371", "ONE PIECE メラメラの実のおかき", variant(1, "Default Title", "1760", "00057371"), tags="1215重版, アニメ")
        [got] = scrape(f"{self.SHOP}/products/00057371", {f"{self.SHOP}/products/00057371.json": answer})["products"]
        self.assertEqual((got["release_date"], got["barcode"]), (None, ""))

    def test_collection_written_inside_a_template(self) -> None:
        def card(number: str, name: str, price: str, image: str, badge: str = "") -> str:
            return f"""<a href="/collections/one-piece/products/{number}" class="ci-grid-item "><div class="image-wrapper">{badge}
                <img src="//jumpshop-benelic.com/cdn/shop/files/{image}?v=1&amp;width=2000" alt="{name}"></div>
                <div class="description"><h3>{name}</h3><p class="text-right price">{price}円</p>
                <b data-ip="原作商品">原作商品</b><span>(税込)</span></div></a>"""

        new = '<em class="new"><img src="//jumpshop-benelic.com/cdn/shop/files/new.png?v=5985722922285758344" alt=""></em>'
        cards = (
            card("18072083", "『ONE PIECE』バースデイカードホルダー", "1,540", "4530430579402_01.jpg", new)
            + card("18072177", "『ONE PIECE』フルジップパーカー　XLサイズ", "11,000", "4530430589777_01.jpg")
            + card("18072176", "『ONE PIECE』フルジップパーカー　Lサイズ", "11,000", "4530430589777_01.jpg")
        )
        html = f"""<div class="collection-page__grid ci-grid"></div><template data-collection-card><a><h3></h3></a></template>
            <template data-collection-fallback-template><div class="collection-page__grid ci-grid">{cards}</div></template>"""
        rows = page.read_page(html, f"{self.SHOP}/collections/one-piece")["products"]
        self.assertEqual(
            # 几个尺码共用一张图时，文件名里的条码分不出是哪个尺码的
            [(p["name"], p["unit_cost"], p["barcode"]) for p in rows],
            [
                ("『ONE PIECE』バースデイカードホルダー", 1540.0, "4530430579402"),
                ("『ONE PIECE』フルジップパーカー XLサイズ", 11000.0, ""),
                ("『ONE PIECE』フルジップパーカー Lサイズ", 11000.0, ""),
            ],
        )
        self.assertEqual(rows[0]["image_url"], f"{self.SHOP}/cdn/shop/files/4530430579402_01.jpg?v=1&width=2000")
        self.assertEqual(rows[0]["source_url"], f"{self.SHOP}/products/18072083")


class AlgernonTests(NewShopCase):
    SHOP = "https://market.algernonproduct.co.jp"

    def test_product_page(self) -> None:
        url = f"{self.SHOP}/items/169456644"
        name = "アズールプロミリア アクリルスタンド　シンフォーリア"
        image = "https://baseec-img-mng.akamaized.net/images/item/origin/bb5e.jpg?imformat=generic&amp;im=Resize,width=1200"
        html = f"""<title>{name} | あるじゃんマーケット </title><meta property="og:type" content="product">
            <meta property="og:url" content="{url}"><meta property="og:image" content="{image}">
            <meta property="product:price:amount" content="2750"><h1 class="h4l">{name}</h1>
            <div class="item-price"><span class="price">¥2,750</span>
            <img src="https://static.thebase.in/img/payment/payid/ver2/logo.svg" alt="PAY ID 翌月あと払い"></div>
            <p>購入金額には上限があり、55,000円（税込）までご利用いただけます。</p>
            <p>発送予定：2027年1月11日 から順次発送</p><p>¥10,000以上のご注文で国内送料が無料になります。</p>
            <p>【商品情報】<br>{name}<br>＜JAN＞<br>4570121794820<br>＜素材＞<br>アクリル</p>
            <aside><a href="{self.SHOP}/items/164166005">ミニジオラマアクリル 捌<span class="price">¥990</span></a></aside>"""
        for result in (scrape(url, {url: html}), paste(html)):
            [got] = result["products"]
            self.assertEqual((got["name"], got["unit_cost"], got["barcode"]), (name, 2750.0, "4570121794820"))
            self.assertEqual((got["release_date"], got["expected_ship_at"]), ("2027-01-11", "2027-01"))
            self.assertEqual((got["source_url"], got["image_url"]), (url, image.replace("&amp;", "&")))

    def test_category_and_home_page_written_inside_a_template(self) -> None:
        def card(number: int, name: str, price: str, status: str = "") -> str:
            return f"""<div class="item"><a href="{self.SHOP}/items/{number}"><div class="item-image">
                <img class="lazyload" src="data:image/gif;base64,R0lG" data-src="https://baseec.example/{number}.jpg" alt="{name}"></div>
                <div class="item-title">{name}</div><div class="item-status"><span>{status}</span></div>
                <div class="item-price"><span class="price">¥{price}</span></div></a></div>"""

        html = f"""<div class="main-slider"><a href="{self.SHOP}/items/165532949"><img src="/banner.jpg"></a></div>
            <template id="products-template"><div id="products" class="flex-wrapper">
            {card(167182453, "『勝利の女神：NIKKE』BURST COLLECTION 缶バッジ Vol.10 BOX 全10種", "5,500", "予約商品")}
            {card(107830414, "『勝利の女神：NIKKE』 SPECIAL ARENA COLLECTION Vol.1 BOX 全10種", "11,000", "SOLD OUT")}
            </div></template><a href="{self.SHOP}/load_items/categories/6740809/2">MORE</a>"""
        for url in (f"{self.SHOP}/", f"{self.SHOP}/categories/6740809"):
            result = scrape(url, {url: html})
            self.assertEqual(
                [(p["name"], p["unit_cost"], p["source_url"]) for p in result["products"]],
                [
                    ("『勝利の女神：NIKKE』BURST COLLECTION 缶バッジ Vol.10 BOX 全10種", 5500.0, f"{self.SHOP}/items/167182453"),
                    ("『勝利の女神：NIKKE』 SPECIAL ARENA COLLECTION Vol.1 BOX 全10種", 11000.0, f"{self.SHOP}/items/107830414"),
                ],
            )
            self.assertEqual(result["products"][0]["image_url"], "https://baseec.example/167182453.jpg")
            self.assertIn("1 件标着已售完", result["message"])


class VillageVanguardTests(NewShopCase):
    URL = "https://villagevanguard.stores.jp/items/6afc11af9b7279d1218f5800"

    def test_every_style_has_its_own_price(self) -> None:
        name = "【数量限定受注販売】『ライムライト・レモネードジャム』ヴィレッジヴァンガード限定グッズ第1.5弾発売が決定！！"
        styles = [{"name": "BIGタオル陽見 恵凪", "salesPrice": 8800}, {"name": "クリアファイル 集合", "salesPrice": 800}]
        options = {"preorderStart": "2027年1月中旬", "preorderEnd": "2027年1月下旬", "browsingVariations": styles}
        html = f"""<meta property="og:url" content="{self.URL}"><meta property="product:price:amount" content="8800">
            <h1><a href="/">VILLAGE VANGUARD STORES</a></h1><h1 class="item_name">{name}</h1>
            <section data-item-detail-options-value="{escape(json.dumps(options))}"><p>¥800 〜 ¥8,800 税込</p></section>
            <p>■数量限定受注販売期間■<br>2026年11月20日(金）16:00～2026年12月6日(日)23:59</p>"""
        rows = scrape(self.URL, {self.URL: html})["products"]
        self.assertEqual(
            [(p["name"], p["unit_cost"], p["release_date"]) for p in rows],
            [(f"{name} BIGタオル陽見 恵凪", 8800.0, "2027-01-中旬"), (f"{name} クリアファイル 集合", 800.0, "2027-01-中旬")],
        )

    def test_robot_check_is_not_a_product(self) -> None:
        html = """<title>Captcha Challenge - STORES</title>
            <h1 class="error-heading">ロボットによる操作ではないことを確認します。</h1>"""
        for read in (lambda: scrape(self.URL, {self.URL: html}), lambda: paste(html), lambda: page.read_page(html, self.URL)):
            with self.assertRaises(ValueError):
                read()


class HolidayNoticeTests(NewShopCase):
    def test_when_orders_placed_over_the_holidays_ship_is_not_the_product_s_date(self) -> None:
        for text, expected in (
            ("12月21日(月) 00:00以降のご注文は、2027年1月5日(火)から順次発送いたします。", None),
            ("年末年始休業のため、1月5日より順次発送いたします。", None),
            ("発送予定：1月下旬より順次発送（年末年始休業を除く）", "2027-01-下旬"),
            ("12月28日14時以降のご注文は1月4日より順次発送いたします。\n2027年3月下旬以降順次発送予定", "2027-03-下旬"),
            # 只写到旬，或隔了一个多月：是这件商品的下一批（Anique、HMV）
            ("配送時期：2次配送(2/25以降のご注文)：2026年7月中旬頃より順次配送予定", "2026-07-中旬"),
            ("Nevermind(帯付)※2026/12/14以降のご注文は～2027/2/11以降のお届けとなります", "2027-02-11"),
        ):
            with self.subTest(text):
                self.assertEqual(release_text.extract_release(text), expected)


if __name__ == "__main__":
    unittest.main()
