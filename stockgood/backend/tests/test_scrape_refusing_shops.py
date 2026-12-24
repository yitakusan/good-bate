from __future__ import annotations

"""Shops that refuse automatic access, so their pages arrive by paste (1999 and STORES also by curl).

Samples are cut down from the real pages.
"""

import json
import unittest
from datetime import date
from html import escape
from unittest.mock import patch

import httpx
from fake_web import paste, scrape

from app.scrapers import page, release_text


def ld(data: object) -> str:
    return f'<script type="application/ld+json">{json.dumps(data, ensure_ascii=False)}</script>'


def og_url(url: str) -> str:
    return f'<meta property="og:url" content="{url}">'


class RefusingShopTests(unittest.TestCase):
    def setUp(self) -> None:
        for target in (release_text, page):
            patcher = patch.object(target, "today_jst", lambda: date(2026, 12, 23))
            patcher.start()
            self.addCleanup(patcher.stop)

    def one(self, html: str) -> dict:
        products = paste(html)["products"]
        self.assertEqual(len(products), 1)
        return products[0]

    def refused(self, html: str) -> str:
        with self.assertRaises(ValueError) as caught:
            paste(html)
        return str(caught.exception)


class ZozoTests(RefusingShopTests):
    GOODS = "https://zozo.jp/shop/zozospot/goods/101455536/"

    def goods_page(self, *styles: tuple[str, str, str, str | None]) -> str:
        """styles: did, 颜色, 尺码, 予約のお届け日。"""
        products = [
            {
                "@type": "Product",
                "sku": did,
                "name": "ブレイクマイケース×ZOZOTOWN　Tシャツ",
                "image": f"https://c.imgz.jp/536/102455536/{did}_d_500.jpg",
                "brand": {"@type": "Brand", "name": "ZOZOSPOT"},
                "color": color,
                "offers": {"@type": "Offer", "price": 7150, "url": f"{self.GOODS}?did={did}"},
            }
            for did, color, _, _ in styles
        ]
        shelves = [
            {"goodsDetailId": int(did), "sizeName": size, "reserveDeliveryDatetime": arrives}
            for did, _, size, arrives in styles
        ]
        data = {
            "props": {
                "pageProps": {"frontServerResult": {"goodsShelfInfo": {"shelves": shelves}}}
            }
        }
        shown = "<p>お届け</p><p>2027年1月下旬</p>" if any(style[3] for style in styles) else ""
        return (
            f"{og_url(self.GOODS + '?did=' + styles[0][0])}<h1>ブレイクマイケース×ZOZOTOWN　Tシャツ</h1>"
            f"<p>ツケ払いならお支払いは2月24日まで</p>{shown}{ld(products)}"
            f'<script id="__NEXT_DATA__" type="application/json">{json.dumps(data)}</script>'
        )

    def test_every_colour_and_size_is_a_row_named_like_the_order_page(self) -> None:
        got = paste(
            self.goods_page(
                ("163426198", "その他1", "M", None),
                ("163426199", "その他1", "L", "2027-01-25T00:00:00+09:00"),
            )
        )["products"]
        self.assertEqual(
            [row["name"] for row in got],
            [
                "ブレイクマイケース×ZOZOTOWN　Tシャツ（その他1 / M）",
                "ブレイクマイケース×ZOZOTOWN　Tシャツ（その他1 / L）",
            ],
        )
        self.assertEqual([row["source_url"] for row in got], [f"{self.GOODS}?did=163426198", f"{self.GOODS}?did=163426199"])
        self.assertEqual({row["shop"] for row in got}, {"zozo.jp/zozospot"})
        self.assertEqual({row["unit_cost"] for row in got}, {7150.0})
        self.assertEqual([row["release_date"] for row in got], [None, "2027-01-下旬"])
        self.assertTrue(all(row["needs_choice"] for row in got))
        self.assertTrue(got[1]["image_url"].endswith("/163426199_d_500.jpg"))

    def test_only_one_style_needs_no_choice(self) -> None:
        html = self.goods_page(("171303492", "その他1", "FREE", None))
        got = self.one(f"{html}<p>※2027年2月中旬より順次発送いたします。</p>")
        self.assertTrue(got["name"].endswith("（その他1 / FREE）"))
        self.assertFalse(got.get("needs_choice"))
        self.assertEqual(got["release_date"], "2027-02-中旬")

    def test_list_is_read_from_the_page_data(self) -> None:
        # 滚动到之前，卡片里没有图片，也就没有写在图片说明里的品名
        def goods(did: int, link: str, name: str, color: str, **more: object) -> dict:
            return {
                "goodsDetailId": did,
                "goodsUrl": f"/shop/{link}/?did={did}",
                "goodsName": name,
                "colorName": color,
                "goodsImageUrl": f"https://c.imgz.jp/018/{did}_d_500.jpg",
                "properPrice": "¥3,850",
                "salePrice": "¥2,695",
                "discountPercent": "0%",
                "isSoldOut": False,
                **more,
            }

        listed = [
            goods(163766656, "zozospot/goods/101706018", "B2変形タペストリー", "その他2"),
            goods(163766655, "zozospot/goods/101706018", "B2変形タペストリー", "その他1", isSoldOut=True),
            goods(
                163428222,
                "heather/goods-sale/101456292",
                "ミニワンピース",
                "レッド",
                properPrice="¥9,900",
                salePrice="¥7,920",
                discountPercent="20%",
            ),
        ]
        cards = "".join(
            f"""<div><a href="{row['goodsUrl']}"><div></div></a><b>ZOZOSPOT</b><div>その他雑貨</div>
            <div>{row['properPrice']}</div></div>"""
            for row in listed
        )
        data = {"props": {"pageProps": {"goodsCatalogContents": {"goods": listed}}}}
        got = paste(
            f"{og_url('https://zozo.jp/shop/zozospot/')}<h1>ZOZOSPOT</h1><div>{cards}</div>"
            f'<script id="__NEXT_DATA__" type="application/json">{json.dumps(data)}</script>'
        )
        zozo = "https://zozo.jp/shop"
        self.assertEqual(
            [(row["name"], row["unit_cost"], row["shop"], row["source_url"]) for row in got["products"]],
            [
                (
                    "B2変形タペストリー（その他2）",
                    3850.0,
                    "zozo.jp/zozospot",
                    f"{zozo}/zozospot/goods/101706018/?did=163766656",
                ),
                (
                    "B2変形タペストリー（その他1）",
                    3850.0,
                    "zozo.jp/zozospot",
                    f"{zozo}/zozospot/goods/101706018/?did=163766655",
                ),
                (
                    "ミニワンピース（レッド）",
                    7920.0,
                    "zozo.jp/heather",
                    f"{zozo}/heather/goods/101456292/?did=163428222",
                ),
            ],
        )
        self.assertIn("1 件标着已售完", got["message"])

    def test_sold_out_goods_are_gone(self) -> None:
        self.assertIn(
            "可能已下架",
            self.refused(
                "<title>この商品は売り切れなどの理由により表示しておりません - ZOZOTOWN</title>"
                '<link rel="canonical" href="https://zozo.jp/shop/zozospot/nogoods/">'
            ),
        )


class HobbySearchTests(RefusingShopTests):
    def test_product_and_list_links(self) -> None:
        url = "https://www.1999.co.jp/11350341"
        got = scrape(
            url,
            {
                url: f"""<link rel="canonical" href="{url}">
                <meta property="og:image" content="https://www.1999.co.jp/itbig135/11350341.jpg">
                <h1></h1><h1>『デート・ア・ライブ』トレーディングホログラム缶バッジ (9個セット)</h1>
                <div id="masterBody_salesDate">発売日：2027年6月中旬</div>
                <div class="c-product-detail__info-price-element">¥4,207</div>
                <dl class="c-spec"><dt>JANコード</dt><dd>4550687146684</dd></dl>"""
            },
        )["products"]
        self.assertEqual(len(got), 1)
        self.assertEqual((got[0]["unit_cost"], got[0]["barcode"]), (4207.0, "4550687146684"))
        self.assertEqual(got[0]["release_date"], "2027-06-中旬")

        def card(item: str, when: str, name: str, price: str, before: str) -> str:
            return f"""<div class="c-product-list__item"><div class="c-card">
                <a class="c-card__th-links" href="/{item}"><img src="/itbig153/{item}.jpg" alt="{name}">
                <ul class="c-card__tags-list"><li data-tags="new">予約品</li></ul></a>
                <a class="c-card__info-links" href="/{item}"><span><div class="c-card__maker">{when}</div></span>
                <div class="c-card__title">{name}</div></a>
                <div class="c-card__price"><div class="c-card__price-tags-discount"><span>14</span>%OFF</div>
                <div class="c-card__price-element">¥<span>{price}</span></div>
                <div class="c-card__price-proper"> ¥ <del>{before}</del> </div></div></div></div>"""

        url = "https://www.1999.co.jp/list/4422/7/1"
        got = scrape(
            url,
            {
                url: '<h1></h1><div class="c-product-list">'
                + card("11536262", "2月 発売予定", "SAKAMOTO DAYS 缶バッジ (11個セット)", "4,682", "5,445")
                + card("11534688", "3月再販 発売予定", "狼と香辛料 缶バッジ (8個セット)", "3,027", "3,520")
                + "</div>"
            },
        )["products"]
        self.assertEqual(
            [(row["source_url"][-8:], row["unit_cost"], row["release_date"]) for row in got],
            [("11536262", 4682.0, "2027-02"), ("11534688", 3027.0, "2027-03")],
        )
        self.assertEqual(got[0]["image_url"], "https://www.1999.co.jp/itbig153/11536262.jpg")

    def test_unknown_product_lands_on_the_home_page(self) -> None:
        home = "https://www.1999.co.jp/"
        with self.assertRaisesRegex(ValueError, "没有打开这个页面"):
            scrape(
                f"{home}19999999",
                {
                    f"{home}19999999": httpx.Response(302, headers={"location": home}),
                    home: "<title>ホビーサーチ - 通販</title><p>¥2,200</p>",
                },
            )


class StoresTests(RefusingShopTests):
    SHOP = "https://shibuyatsutaya.stores.jp"
    # 每一页都有的购物车弹窗
    CART = '<ul><li class="item_name">アイテム名</li></ul>'

    def test_product_already_past_its_shipping_month(self) -> None:
        url = f"{self.SHOP}/items/6a229233e37c5b1427388747"
        html = f"""{og_url(url)}<meta property="product:price:amount" content="660">
            <h1 class="item_name">【負けヒロインが多すぎる！】ステッカー</h1>
            <p>【発送時期】2026年8月下旬より順次発送</p>{self.CART}"""
        for got in (self.one(html), scrape(url, {url: html})["products"][0]):
            self.assertEqual((got["name"], got["unit_cost"]), ("【負けヒロインが多すぎる！】ステッカー", 660.0))
            self.assertEqual(got["release_date"], "2026-08-下旬")
            self.assertIsNone(got["expected_ship_at"])

    def item_page(self, url: str, name: str, variations: list[tuple[str | None, int]], **ld_extra: str) -> str:
        """variations: 款式名, 价格。只有一个款式时网站不写名字。"""
        price = variations[0][1]
        options = {
            "itemName": name,
            "salesPrice": price,
            "browsingVariations": [
                {"id": str(n), "name": style, "salesPrice": yen, "quantity": 0}
                for n, (style, yen) in enumerate(variations)
            ],
        }
        if "gtin" in ld_extra:
            options |= {"preorderStart": "2027年2月上旬", "preorderEnd": "2027年2月中旬"}
        return f"""{og_url(url)}<meta name="twitter:site" content="@stores_jp">
            <meta property="product:price:amount" content="{price}">
            <meta property="og:image" content="https://imagedelivery.net/x/a.jpg/fit=scale-down,w=1200">
            {ld([{"@type": "Product", "name": name, "offers": {"price": price}, **ld_extra}])}
            <h1><a href="/">NEEDY GIRL OVERDOSE OFFICIAL STORE</a></h1>
            <p>販売期間</p><p>2026/12/17 20:00 〜 2027/01/17 23:59</p>
            <section data-item-detail-options-value="{escape(json.dumps(options))}">
            <h1 class="item_name">{name}</h1></section>{self.CART}"""

    def test_every_style_is_a_row(self) -> None:
        url = f"{self.SHOP}/items/6735ab57dacada00b8142fd4"
        got = paste(self.item_page(url, "AKIRA REMIX ポスター", [("WHITE", 1320), ("BLACK", 1430)]))["products"]
        self.assertEqual(
            [(row["name"], row["unit_cost"], row["needs_choice"]) for row in got],
            [("AKIRA REMIX ポスター WHITE", 1320.0, True), ("AKIRA REMIX ポスター BLACK", 1430.0, True)],
        )

    def test_shop_on_its_own_domain(self) -> None:
        url = "https://internetangel.shop/items/6b1f57ba3ccce618c89c8733"
        name = "【ニディガ展5事前通販】ぴえん猫グラフィックT"
        got = self.one(self.item_page(url, name, [(None, 6600)], gtin="4573630294782"))
        self.assertEqual((got["name"], got["shop"]), (name, "internetangel.shop"))
        self.assertEqual((got["unit_cost"], got["barcode"]), (6600.0, "4573630294782"))
        self.assertEqual((got["release_date"], got["expected_ship_at"]), ("2027-02-上旬", "2027-02"))
        self.assertFalse(got.get("needs_choice"))

        styles = [("M", 6600), ("L", 6600)]
        got = paste(self.item_page(url, name, styles, gtin="4573630294782"))["products"]
        self.assertEqual([(row["name"][-2:], row["barcode"]) for row in got], [(" M", ""), (" L", "")])

    def test_category_page_is_a_list(self) -> None:
        def card(item: str, name: str, price: str = "") -> str:
            shown = f'<span class="c-itemList__item-price-number" aria-label="{price}円"> ¥{price} </span>'
            return f"""<li id="{item}" class="c-itemList__item">
                <a class="c-itemList__item-link" href="/items/{item}"><p class="c-itemList__item-image">
                <st-lazy-image :ratio="1.0" src="https://imagedelivery.net/x/{item}.jpg/fit=cover,w=460" alt="{name}">
                </st-lazy-image></p><p class="c-itemList__item-name">{name}</p>
                {shown if price else "<p>SOLD OUT</p>"}</a></li>"""

        # 卖完的商品不写价格。小分类里可能只剩一件有价格
        got = paste(
            f"""{og_url(self.SHOP + "/categories/6a227b5d191eb713f1a463da")}
            <h1 class="c-menu__title"><a href="/">SHIBUYA TSUTAYA</a></h1>{self.CART}
            <h1>CATEGORY 負けヒロインが多すぎる！</h1><ul class="c-itemList__list">"""
            + card("6a2295419391c40745ecfc29", "トートバッグ／デフォルメ", "2,750")
            + card("6a2291c6b2c71d143f2a9b99", "アクリルスタンド／八奈見杏菜")
            + "</ul>"
        )["products"]
        self.assertEqual(
            [(row["name"], row["unit_cost"]) for row in got],
            [("トートバッグ／デフォルメ", 2750.0), ("アクリルスタンド／八奈見杏菜", None)],
        )
        self.assertEqual(got[0]["source_url"], f"{self.SHOP}/items/6a2295419391c40745ecfc29")
        self.assertIn("6a2295419391c40745ecfc29.jpg", got[0]["image_url"])

    def test_ended_product(self) -> None:
        url = f"{self.SHOP}/items/600000000000000000000000"
        ended = httpx.Response(404, html=f"{og_url(url)}<h1>SHIBUYA TSUTAYA</h1>")
        with self.assertRaisesRegex(ValueError, "不存在了（404）"):
            scrape(url, {url: ended})


class BicCameraTests(RefusingShopTests):
    def test_delivery_estimate_is_not_the_release_date(self) -> None:
        got = self.one(
            f"""{og_url("https://www.biccamera.com/bc/item/15189149/")}
            {ld({"@type": "Product", "name": "アクリルスタンド アイ", "offers": {"price": "1980"}})}
            <p>送料無料、 あと8時間51分以内のご注文で 東京都豊島区東池袋 に<b>12月25日(金)</b>お届け</p>
            <table><tr><th>メーカー発売日</th><td>2026年12月</td></tr></table>
            <script>var goods = {{"goodsStkNo":"4580880630215","stock":1}};</script>"""
        )
        self.assertEqual(got["release_date"], "2026-12")
        self.assertEqual(got["barcode"], "4580880630215")

    def test_list_names_leave_the_maker_out(self) -> None:
        def card(item: str, name: str) -> str:
            url = f"https://www.biccamera.com/bc/item/{item}/"
            return f"""<li class="prod_box sku{item}" data-item-name="{name}" data-item-brand="ブランチアウト">
                <p class="bcs_image"><a href="{url}">
                <img src="https://image.biccamera.com/img/{item}_A01.jpg?sr.dw=320" alt="{name}"></a></p>
                <p class="bcs_title"><a href="{url}" class="bcs_item">ブランチアウト　{name}</a></p>
                <p class="bcs_star"><a href="{url}#reviewBox"><img src="/star.png" alt="{name}のレビュー"> (9) </a></p>
                <p class="bcs_price"><span class="val">2,680</span><span>円</span></p>
                <p class="bcs_nouki"><span>送料無料、</span><span>12月27日（日）</span>お届け </p></li>"""

        got = paste(
            "<title>「アクリルスタンド」 の検索結果</title><ul>"
            + card("14792298", "『ウマ娘　プリティーダービー』　アクリルスタンド　スティルインラブ")
            + card("14792299", "『ウマ娘　プリティーダービー』　アクリルスタンド　アドマイヤグルーヴ")
            + "</ul>"
        )["products"]
        self.assertEqual(got[0]["name"], "『ウマ娘 プリティーダービー』 アクリルスタンド スティルインラブ")
        self.assertEqual([row["release_date"] for row in got], [None, None])
        self.assertEqual({row["shop"] for row in got}, {"biccamera.com"})


class AnimateTests(RefusingShopTests):
    SITE = "https://www.animate-onlineshop.jp"

    def test_product_link_is_written_as_on_order_pages(self) -> None:
        html = f"""<link rel="canonical" href="{self.SITE}/pn/%E9%AC%BC%20%E7%82%AD/pd/3393435/">
            <h1>【グッズ-ぬいぐるみ】鬼滅の刃 ゆらふわぬいぐるみ 竈門炭治郎</h1>
            <p class="price new_price">2,800<span>円</span><span>(税込)</span></p>
            <p class="release"><span class="num">2027/10/13 発売</span></p>
            <p>JANコード：4534530627223</p><p>8,800円 (税込)以上で 送料無料</p>"""
        got = self.one(html)
        self.assertEqual(got["source_url"], f"{self.SITE}/pn/%E9%AC%BC+%E7%82%AD/pd/3393435/")
        self.assertEqual((got["unit_cost"], got["barcode"]), (2800.0, "4534530627223"))
        self.assertEqual(got["release_date"], "2027-10-13")
        # 短链接也能打开。别的商品的页面不能套用
        short = f"{self.SITE}/pd/3393435/"
        self.assertEqual(scrape(short, {short: html})["products"], [got])
        other = f"{self.SITE}/pd/3393436/"
        self.assertEqual(scrape(other, {other: html})["products"][0]["source_url"], other)

    def test_list_without_its_address(self) -> None:
        def card(item: str, jan: str, name: str, when: str) -> str:
            link = f"/pn/%E3%81%AC+A/pd/{item}/"
            return f"""<li><div class="item_list_thumb"><a href="{link}"><img title="{name}"
                src="https://tc-animate.techorus-cdn.com/resize_image/resize_image.php?image={jan}_1_1797246315.jpg&amp;width=400"></a></div>
                <h3><a href="{link}" title="{name}">{name}</a></h3>
                <p class="price"><font class="notranslate">4,950</font>円(税込)</p>
                <p class="stock">販売状況：<span>予約受付中</span></p><p class="release">発売日：{when}</p></li>"""

        menu = "".join(f'<a href="{self.SITE}/c/{n}/">グッズ</a>' for n in range(6))
        got = paste(
            f'<title>キャラクターアイテム | アニメイト</title>{menu}<a href="https://twitter.com/animateonline">X</a><ul>'
            + card("3674244", "4570232591264", "【グッズ-ぬいぐるみ】ファム・スール", "2027年06月 中 発売予定")
            + card("3671168", "4970381942335", "【グッズ-マスコット】Identity V", "2027/04/24 発売")
            + "</ul>"
        )["products"]
        self.assertEqual(
            [(row["shop"], row["barcode"], row["release_date"]) for row in got],
            [
                ("animate-onlineshop.jp", "4570232591264", "2027-06"),
                ("animate-onlineshop.jp", "4970381942335", "2027-04-24"),
            ],
        )
        self.assertEqual(got[0]["source_url"], f"{self.SITE}/pn/%E3%81%AC+A/pd/3674244/")


class PremiumBandaiTests(RefusingShopTests):
    def card(self, item: str, name: str) -> str:
        return f"""<li class="heightLine-group2"><a href="/item/item-{item}/">
            <img src="https://bandai-a.akamaihd.net/bc/img/model/m/{item}_1.jpg" alt="{name}" width="120"></a>
            <p class="itemslist_name"><a class="bl-bigger" href="/item/item-{item}/"><span>{name}</span>
            <span class="price">3,960円（税込）</span> <span class="start">開始：12/14 8時</span></a></p></li>"""

    def test_every_section_of_the_new_arrivals(self) -> None:
        menu = "".join(f'<a href="https://p-bandai.jp/contents/{n}/">案内</a>' for n in range(6))
        result = paste(
            f"<title>新着商品一覧</title>{menu}<div class='itemlist_all'>"
            f"<h2>本日の新着商品</h2><ul class='item_wrap'>"
            f"{self.card('1000259405', '仮面ライダーゼッツ ザ・レディ...')}{self.card('1000259406', 'ウルトラマンZ タグ')}</ul>"
            f"<h2>先週の新着商品</h2><ul class='item_wrap itemlastweek bigger-link'>"
            + "".join(self.card(str(n), f"名探偵プリキュア！ 色紙 {n}") for n in range(1000259407, 1000259410))
            + "</ul></div>"
        )
        self.assertEqual(
            [row["source_url"] for row in result["products"]],
            [f"https://p-bandai.jp/item/item-{n}/" for n in range(1000259405, 1000259410)],
        )
        self.assertIn("1 件的品名被网站截短了", result["message"])

    def test_search_results_on_the_search_subdomain(self) -> None:
        def card(item: str, name: str) -> str:
            return f"""<li class="pb25Search-product-list__item"><a href="https://p-bandai.jp/item/item-{item}/">
                <p class="pb25Search-product-name">{name}</p></a>
                <p class="pb25Search-product-foot__price">￥880</p></li>"""

        got = paste(
            "<!-- saved from url=(0040)https://search.p-bandai.jp/?lang=ja&page=1 -->"
            f"<ul>{card('1000262974', 'ガシャポン 仮面ライダー')}{card('1000262975', 'ガシャポン ガンダム')}</ul>"
        )["products"]
        self.assertEqual([row["shop"] for row in got], ["p-bandai.jp", "p-bandai.jp"])

    def test_page_translated_by_the_site_is_read_in_japanese(self) -> None:
        got = self.one(
            f"""{ld({"@type": "Product", "offers": {"price": "3960"}})}
            {og_url("https://p-bandai.jp/item/item-1000252452/")}
            <h1><!--wovn-src:仮面ライダー & ゼロワン 変身ベルト-->假面骑士 &amp; 零一 变身腰带</h1>
            <p><!--wovn-src:予約受付終了-->预约受理结束</p><p><!--wovn-src:2026年7月31日(金) 23時-->2026年7月31日 23点</p>
            <p><!--wovn-src:発送日-->发货日期</p><p><!--wovn-src:2027年11月18日発送-->2027年11月18日发送</p>"""
        )
        self.assertEqual(got["name"], "仮面ライダー & ゼロワン 変身ベルト")
        self.assertEqual(got["release_date"], "2027-11-18")

    def test_list_translated_by_the_site_is_read_in_japanese(self) -> None:
        def card(item: str) -> str:
            link = f"https://p-bandai.jp/item/item-{item}/"
            return f"""<li><a href="{link}"><img src="https://bandai-a.akamaihd.net/bc/img/model/m/{item}_1.jpg"
                alt="假面骑士Zett The Lady" width="120" data-wovn-src:-original-alt="仮面ライダーゼッツ ザ・レディ"></a>
                <p class="itemslist_name"><a href="{link}"><span><!--wovn-src:仮面ライダーゼッツ ザ・レディ-->假面骑士Zett The Lady</span>
                <span class="price"><!--wovn-src:9,900円（税込）-->9,900日元（税込）</span></a></p></li>"""

        got = paste(f"<ul class='item_wrap'>{card('1000259405')}{card('1000259406')}</ul>")["products"]
        self.assertEqual(
            {(row["name"], row["unit_cost"]) for row in got}, {("仮面ライダーゼッツ ザ・レディ", 9900.0)}
        )


class CyStoreTests(RefusingShopTests):
    SITE = "https://cystore.com/Form"

    def test_product(self) -> None:
        got = self.one(
            f"""{og_url(self.SITE + "/Product/ProductDetail.aspx?pid=4570142024586")}
            {ld({"@type": "Product", "name": "GBVSR アクリルマグネット（再生産版）", "offers": {"price": "880"},
                 "image": "https://cystore.com/Contents/ProductImages/0/4570142024586_M.jpg"})}
            <p>予約販売期間：2026年10月19日(月)14:59まで</p><p>2027年1月末までに発送予定</p>"""
        )
        self.assertEqual((got["barcode"], got["release_date"]), ("4570142024586", "2027-01-下旬"))

    def test_error_page_is_not_a_product(self) -> None:
        self.refused(
            f"""{og_url(self.SITE + "/Error.aspx?404;http://cystore.com:80/Form/Product/ProductDetail.aspx?pid=4570142019186")}
            <title>CyStore</title><h1>エラー情報 Error</h1><p>{"ページが見つかりませんでした。" * 5}</p>"""
        )

    def test_list_names_leave_the_series_out(self) -> None:
        def card(jan: str, name: str) -> str:
            link = f"/Form/Product/ProductDetail.aspx?shop=0&amp;pid={jan}"
            return f"""<div class="product__item"><div class="product__item--image"><a href="{link}&amp;cat=005">
                <img src="/Contents/ProductImages/0/{jan}_L.jpg" alt="{name}"></a></div>
                <div class="product__item--name"><span class="product__item--brand">Granblue Fantasy Versus: Rising</span>
                <a class="product__item--name-link" href="{link}">{name}</a></div>
                <span class="product__price--numeric"> ¥4,950 </span><span> (税込) </span>
                <span class="c-cicon__list-item--6">販売終了</span></div>"""

        result = paste(
            f"""{og_url(self.SITE + "/Product/ProductList.aspx?pgi=GBF_GBVSR&sort=99")}
            <div class="productlist__container">{card("4570142027754", "GBVSR BIGアクリルスタンド / イド")}
            {card("4570142024586", "GBVSR BIGアクリルスタンド / ジータ")}</div>"""
        )
        got = result["products"][0]
        self.assertEqual(got["name"], "GBVSR BIGアクリルスタンド / イド")
        self.assertEqual(got["source_url"], f"{self.SITE}/Product/ProductDetail.aspx?pid=4570142027754")
        self.assertEqual(got["barcode"], "4570142027754")
        self.assertIn("2 件标着已售完", result["message"])


class AmiamiTests(RefusingShopTests):
    def test_sold_out_product_does_not_take_the_price_of_a_recommended_one(self) -> None:
        name = "ブルーアーカイブ アクリルスタンド"
        product = {"@type": "Product", "name": name, "gtin": "4580136130933", "offers": {"availability": "SoldOut"}}
        got = self.one(
            f"""{og_url("https://www.amiami.jp/top/detail/detail?scode=GOODS-04774839")}{ld(product)}
            <title>{name} -amiami.jp-あみあみオンライン本店-</title>
            <dl><dt>発売日</dt><dd>２７年０７月未定</dd></dl>
            <p>この商品を購入された方はこんな商品も購入しています</p><p>9,320円</p>"""
        )
        self.assertEqual((got["name"], got["barcode"]), (name, "4580136130933"))
        self.assertIsNone(got["unit_cost"])
        self.assertEqual(got["release_date"], "2027-07")


del RefusingShopTests

if __name__ == "__main__":
    unittest.main()
