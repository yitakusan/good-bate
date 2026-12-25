from __future__ import annotations

"""PARCO, Toei Animation and LIFETUNES MALL (all ecbeing). Samples are cut down from real pages."""

import unittest
from datetime import date
from unittest.mock import patch

import httpx
from fake_web import paste, scrape

from app.scrapers import page, release_text

PARCO = "https://online.parco.jp"
TOEI = "https://store.toei-anim.co.jp"
LIFETUNES = "https://lifetunes-mall.jp"


def ld_product(name: str, code: str, price: int, release: str) -> str:
    return f"""<script type="application/ld+json">{{"@context":"http:\\/\\/schema.org\\/", "@type":"Product",
    "name":"{name}", "mpn":"{code}", "releaseDate":"{release}",
    "offers":{{"@type":"Offer", "price":{price}, "priceCurrency":"JPY"}}}}</script>"""


class ShopTests(unittest.TestCase):
    def setUp(self) -> None:
        for target in (release_text, page):
            patcher = patch.object(target, "today_jst", lambda: date(2026, 12, 25))
            patcher.start()
            self.addCleanup(patcher.stop)

    def one(self, url: str, body: str | httpx.Response) -> dict:
        products = scrape(url, {url: body})["products"]
        self.assertEqual(len(products), 1)
        return products[0]


def parco_page(
    code: str, name: str, price: int, sale_start: str, *, image: str, gallery: str = "", menu: str = "", text: str = ""
) -> str:
    return f"""<link rel="canonical" href="{PARCO}/shop/g/g{code}/">
    <title>{name}｜ CAPCOM STORE SENDAI｜仙台PARCO | ONLINE PARCO（オンラインパルコ）</title>
    <meta property="og:type" content="product"><meta property="og:image" content="{PARCO}{image}">
    <div class="block-header"><a href="/shop/t/t3158/">年末年始のお問い合わせおよび発送対応について</a></div>
    <main class="pane-main"><div class="block-goods-detail  goods-gacha">{gallery}
    <input type="hidden" name="goods" value="{code}" id="goods_for_add_cart">
    <div class="block-goods-shop-name"><a href="/shop/c/cs029305/">CAPCOM STORE SENDAI</a></div>
    <h1 class="h1 block-goods-name--text js-enhanced-ecommerce-goods-name">{name}</h1>
    <div class="block-goods-price--price price">￥{price:,}<span class="tax">税込</span></div>
    {text}
    <div class="block-goods-favorite"><a class="js-animation-bookmark" data-goods="{code}"
     href="{PARCO}/shop/customer/bookmark.aspx?goods={code}"></a></div>
    {menu * 2}</div></main>
    {ld_product(name, code, price, sale_start)}
    <p>お買物で最大1,500円分のPARCOポイント進呈</p>"""


def parco_picture(src: str, color: str) -> str:
    return f"""<div class="block-goods-gallery--color-variation-src"><figure class="img-center">
    <img src="/img/usr/lazyloading.png" data-src="{src}" class="lazyload"></figure>
    <p class="block-goods-detail--color-variation-goods-color-name">{color}</p></div>"""


def parco_menu(*colors: tuple[str, str, list[tuple[str, str]]]) -> str:
    """The same menu is in the page twice: once for the cart, once for the favourites."""
    lines = ""
    for color, thumb, sizes in colors:
        buttons = "".join(
            f"""<div class="block-color-size-with-cart--btn-list-item"><div class="block-color-size-with-cart--btn-list-item">
            <div class="block-color-size-with-cart--size-item-term">{size} / <span style="color:red">在庫なし</span></div>
            <div class="block-variation-no-stock--message">完売しました</div>
            <div class="block-variation-favorite"><div class="block-goods-favorite"><a class="block-variation-favorite--btn"
             data-goods="{code}" href="{PARCO}/shop/customer/bookmark.aspx?goods={code}"></a></div></div></div></div>"""
            for size, code in sizes
        )
        lines += f"""<div class="block-color-size-with-cart--color-line">
        <div class="block-color-size-with-cart--color-item-term" title="{color}"><figure class="img-center">
        <img src="/img/usr/lazyloading.png" data-src="{thumb}" alt="{color}"><figcaption>{color}</figcaption></figure></div>
        <div class="block-color-size-with-cart--btn-items">{buttons}</div></div>"""
    return f"""<div class="block-goods-variation-modal"><div class="block-variation">
    <div class="block-color-size-with-cart--item-list">{lines}</div></div></div>"""


class ParcoTests(ShopTests):
    def test_name_keeps_what_follows_the_bar(self) -> None:
        url = f"{PARCO}/shop/g/gP027799-08541/"
        html = parco_page(
            "P027799-08541",
            "攻殻機動隊展｜アクリルスタンド01　GITS",
            2420,
            "2026/09/28 12:00:00",
            image="/img/S027799/goods/L/P027799-08541.jpg",
            text='<span class="ff-rb">販売期間 2026年09月28日 12時00分 〜 2027年03月31日 23時59分</span>',
        )
        result = scrape(f"{url}?utm_source=x", {f"{url}?utm_source=x": html})
        got = result["products"][0]
        self.assertEqual(got["name"], "攻殻機動隊展｜アクリルスタンド01　GITS")
        self.assertEqual((got["unit_cost"], got["shop"]), (2420.0, "online.parco.jp"))
        self.assertEqual(got["image_url"], f"{PARCO}/img/S027799/goods/L/P027799-08541.jpg")
        self.assertEqual(got["source_url"], url)
        # 販売期間 是开始接单的日子，页面上没写什么时候发货
        self.assertIsNone(got["release_date"])
        self.assertTrue(result["message"].endswith("没读到：JAN、发货时间"))
        self.assertEqual(paste(html)["products"], [got])

    def test_each_character_has_its_own_link_and_picture(self) -> None:
        url = f"{PARCO}/shop/g/gP029305-01157/"
        folder = "/img/S029305/goods"
        colors = (("白上フブキ2000016957020", "P029305-01158"), ("戌神ころね2000016957051", "P029305-01161"))
        html = parco_page(
            "P029305-01157",
            "ロックマン&#215;ホロライブ ジオラマアクリルスタンド",
            2860,
            "2026/08/28 12:00:00",
            image=f"{folder}/L/P029305-01157.jpg",
            gallery="".join(parco_picture(f"{folder}/9/{code}.jpg", color) for color, code in colors)
            + parco_picture(f"{folder}/L/P029305-01157.jpg", ""),
            menu=parco_menu(*((color, f"{folder}/S/{code}.jpg", [("", code)]) for color, code in colors)),
        )
        rows = scrape(url, {url: html})["products"]
        name = "ロックマン×ホロライブ ジオラマアクリルスタンド"
        self.assertEqual(
            [(row["name"], row["source_url"], row["image_url"]) for row in rows],
            [
                (f"{name} (白上フブキ)", f"{PARCO}/shop/g/gP029305-01158/", f"{PARCO}{folder}/9/P029305-01158.jpg"),
                (f"{name} (戌神ころね)", f"{PARCO}/shop/g/gP029305-01161/", f"{PARCO}{folder}/9/P029305-01161.jpg"),
            ],
        )
        # 款式名后面的 2000016957020 是店内条码，不是 JAN
        self.assertEqual({(row["unit_cost"], row["barcode"], row["needs_choice"]) for row in rows}, {(2860.0, "", True)})

    def test_sizes_of_one_color(self) -> None:
        url = f"{PARCO}/shop/g/gP027049-00806/"
        folder = "/img/S027049/goods"
        html = parco_page(
            "P027049-00806",
            "【2027年福袋】VENEXレディース　ネイビーセット",
            24200,
            "2026/12/05 14:30:48",
            image=f"{folder}/L/P027049-00806.jpg",
            gallery=parco_picture(f"{folder}/9/P027049-00806.jpg", "ネイビー"),
            menu=parco_menu(
                (
                    "ネイビー",
                    f"{folder}/S/P027049-00804.jpg",
                    [("M", "P027049-00806"), ("L", "P027049-00805"), ("XL", "P027049-00804")],
                )
            ),
            text='<div class="block-goods-comment4">■1月1日以降、順次お届けいたします。<br/>お申し込み後のキャンセルはできません。</div>',
        )
        rows = scrape(url, {url: html})["products"]
        name = "【2027年福袋】VENEXレディース　ネイビーセット"
        self.assertEqual(
            [(row["name"], row["source_url"][-7:]) for row in rows],
            [(f"{name} (ネイビー / M)", "-00806/"), (f"{name} (ネイビー / L)", "-00805/"), (f"{name} (ネイビー / XL)", "-00804/")],
        )
        self.assertEqual({row["image_url"] for row in rows}, {f"{PARCO}{folder}/9/P027049-00806.jpg"})
        self.assertEqual({(row["release_date"], row["expected_ship_at"]) for row in rows}, {("2027-01-01", "2027-01")})

    def test_made_to_order_goods_ship_later_than_the_sale_starts(self) -> None:
        got = self.one(
            f"{PARCO}/shop/g/gP027801-06207/",
            parco_page(
                "P027801-06207",
                "【EC受注限定商品】BLEACH 特大タペストリー（7種）",
                9500,
                "2026/09/18 12:00:00",
                image="/img/S027801/goods/L/P027801-06206.jpg",
                text="""<div class="block-goods-comment">※受注商品のため2027年2月上旬以降順次発送予定</div>
                <span>販売期間 2026年09月18日 12時00分 〜 2026年12月27日 23時59分</span>""",
            ),
        )
        self.assertEqual(got["release_date"], "2027-02-上旬")
        self.assertEqual((got["expected_ship_at"], got["expected_ship_period"]), ("2027-02", "early"))

    def test_withdrawn_product_is_not_a_product(self) -> None:
        url = f"{PARCO}/shop/g/gP028183-00308/"
        html = f"""<title> | ONLINE PARCO（オンラインパルコ）</title><link rel="canonical" href="{url}">
        <main class="pane-main"><div class="block-common-alert"><p class="block-common-alert--message">
        申し訳ございません。<br>ご指定の商品は販売終了か、ただ今お取扱いできない商品です。<br><br></p></div></main>
        <p>お買物で最大1,500円分のPARCOポイント進呈</p>"""
        for read in (lambda: scrape(url, {url: httpx.Response(404, html=html)}), lambda: paste(html)):
            with self.assertRaisesRegex(ValueError, "online.parco.jp 的这个页面不存在了"):
                read()

    def test_list_page(self) -> None:
        url = f"{PARCO}/shop/e/e10000193/"
        shop = "CAPCOM STORE SENDAI"
        cards = "".join(
            f"""<dl class="block-thumbnail-t--goods"><dt class="block-thumbnail-t--goods-image">
            <a href="/shop/g/g{code}/" title="{shop}"><img alt="{shop}" src="/img/usr/lazyloading.png"
             data-src="/img/S029305/goods/S/{code}.jpg"></a></dt><dd class="block-thumbnail-t--goods-description">
            <div class="block-thumbnail-t--goods-name"><a href="/shop/g/g{code}/" title="{name}">{name}</a></div>
            <div class="block-thumbnail-t--price price">￥{price}</div>{was}</dd></dl>"""
            for code, name, price, was in (
                ("P029305-01157", "ロックマン&#215;ホロライブ ジオラマアクリルスタンド", "2,860", ""),
                (
                    "P000531-00158",
                    "LELLD BODY SOAP  MOISTURE RICH(モイスチャーリッチ)【ボディソープ】",
                    "2,574",
                    '<div class="block-thumbnail-t--default-price default-price"> ￥2,860</div>',
                ),
            )
        )
        rows = scrape(url, {url: f'<ul class="block-thumbnail-t"><li>{cards}</li></ul>'})["products"]
        self.assertEqual(
            [(row["name"], row["unit_cost"], row["image_url"][-17:]) for row in rows],
            [
                ("ロックマン×ホロライブ ジオラマアクリルスタンド", 2860.0, "P029305-01157.jpg"),
                ("LELLD BODY SOAP MOISTURE RICH(モイスチャーリッチ)【ボディソープ】", 2574.0, "P000531-00158.jpg"),
            ],
        )
        self.assertEqual(rows[0]["source_url"], f"{PARCO}/shop/g/gP029305-01157/")


def toei_page(code: str, name: str, price: str, jan: str, date_cell: str, period: str = "") -> str:
    """Every page carries the og: tags of the front page."""
    return f"""<link rel="canonical" href="{TOEI}/shop/g/g{code}/">
    <title>{name}: 雑貨｜東映アニメーションオフィシャルストア</title>
    <meta property="og:url" content="{TOEI}/"><meta property="og:title" content="東映アニメーションオフィシャルストア">
    <meta property="og:site_name" content="東映アニメーションオフィシャルストア">
    <meta property="og:description" content="雑貨、ぬいぐるみ、アパレルをはじめ、ONE PIECE 麦わらストア・プリキュアプリティストアのグッズも多数取り扱っています。">
    <meta property="og:image" content="{TOEI}/img/usr/img-ogp.jpg">
    <h1 id="sitelogo"><a href="/shop/"><img src="/img/usr/common/logo.png" alt="東映アニメーションオフィシャルストア"></a></h1>
    <div class="navitopicpath_"><a href="{TOEI}/shop/">ホーム</a>&gt;<a href="/shop/c/c16/">雑貨</a></div>
    <h1 class="goods_name_"><span>{name}</span></h1>
    <div class="img_L_"><img src="{TOEI}/img/goods/L/{code}-l.jpg" class="src_l_"></div>
    <div class="goodscomment2_">JANコード：{jan}</div><div class="top_comment_">{period}</div>
    <table class="formdetail_ goodsspec_"><tr><th>販売価格 : </th><td id="spec_price"><span class="price_">
    {price}円<br><span class="small_">(税込)</span></span></td></tr>
    <tr><th>発売日 : </th>{date_cell}</tr></table><input name="goods" type="hidden" value="{code}">
    <h2>関連商品</h2><div class="StyleT_Item_"><a class="goods_name_" href="/shop/g/gHBYRKR-003374/"
     title="【楽園追放 心のレゾナンス】トレーディング缶バッジ"><img class="lazy" data-original="{TOEI}/img/goods/S/HBYRKR-003374-s.jpg"></a>
    <div class="price_">440円</div></div><p>15,000円以上購入で送料無料　※一部大型商品などを除く</p>"""


def shift_jis(html: str) -> httpx.Response:
    return httpx.Response(
        200, headers={"content-type": "text/html; charset=shift_jis"}, content=html.encode("cp932")
    )


class ToeiTests(ShopTests):
    def test_product_page(self) -> None:
        html = toei_page(
            "HBYRKR-003466",
            "【楽園追放 心のレゾナンス】アクリルスタンド ガブリエル",
            "1,650",
            "4580822003466",
            '<td id="spec_release_dt">2026/11/19</td>',
        )
        url = f"{TOEI}/shop/g/gHBYRKR-003466/"
        got = self.one(url, shift_jis(html))
        self.assertEqual(got["name"], "【楽園追放 心のレゾナンス】アクリルスタンド ガブリエル")
        self.assertEqual((got["unit_cost"], got["barcode"]), (1650.0, "4580822003466"))
        self.assertEqual(got["image_url"], f"{TOEI}/img/goods/L/HBYRKR-003466-l.jpg")
        self.assertEqual((got["release_date"], got["expected_ship_at"]), ("2026-11-19", None))
        # 全站共用的说明里写着 ONE PIECE，不是这件商品的作品
        self.assertEqual(got["ip"], "")
        self.assertEqual(paste(html)["products"], [got])

    def test_order_period_is_not_the_release_date(self) -> None:
        got = self.one(
            f"{TOEI}/shop/g/gONP04865P1/",
            shift_jis(
                toei_page(
                    "ONP04865P1",
                    "【ワンピース】『ONE PIECE HEROINES』セイコー コラボウオッチ",
                    "46,200",
                    "4960919545084",
                    '<td id="spec_release_comment">2027年07月予定</td>',
                    "<p>【受付期間】2026/12/18 13:00～2027/01/17 23:59</p>",
                )
            ),
        )
        self.assertEqual((got["release_date"], got["expected_ship_at"]), ("2027-07", "2027-07"))
        self.assertEqual((got["unit_cost"], got["ip"]), (46200.0, "海贼王"))

    def test_list_page(self) -> None:
        url = f"{TOEI}/shop/e/eev-new/"
        goods = (("ADG00001P1", "【デジモン】ドット絵ラバーキーホルダーver.1 アグモン", "880"), ("ADG00047P1", "【デジモン】ドット絵パーカー", "7,700"))
        cards = "".join(
            f"""<div class="StyleT_Item_"><div class="img_"><span class="icon_area_"><img src="/img/sys/new.gif"></span>
            <!--<a class="goods_name_" href="/shop/g/g{code}/"><img src="{TOEI}/img/goods/S/{code}-s.jpg" ></a>-->
            <a class="goods_name_" href="/shop/g/g{code}/" title="{name}"><img class="lazy" data-original="{TOEI}/img/goods/S/{code}-s.jpg" alt="{name}"></a></div>
            <div class="name_"><div class="name1_"><a class="goods_name_" href="/shop/g/g{code}/" title="{name}">{name}</a></div></div>
            <div class="price_">{price}円</div></div>"""
            for code, name, price in goods
        )
        rows = scrape(url, {url: shift_jis(f'<h1>新着商品</h1><div class="StyleT_Line_">{cards}</div>')})["products"]
        self.assertEqual(
            [(row["name"], row["unit_cost"], row["image_url"]) for row in rows],
            [
                (name, float(price.replace(",", "")), f"{TOEI}/img/goods/S/{code}-s.jpg")
                for code, name, price in goods
            ],
        )


def lifetunes_page(code: str, name: str, price: int, sale_start: str, *, image: str, note: str = "", menu: str = "") -> str:
    return f"""<link rel="canonical" href="{LIFETUNES}/shop/g/g{code}/">
    <title>{name} : サンデープレミアムSHOP | 小学館公式総合通販サイト LIFETUNES MALL（ライフチューンズ モール）</title>
    <meta property="og:type" content="product"><meta property="og:image" content="{LIFETUNES}{image}">
    <p>【年末年始休業のお知らせ】2026/12/28〜2027/1/4は休業とさせていただきます。</p>
    <div class="block-goods-detail"><div class="block-text--goods-shopName"><span>サンデープレミアムSHOP</span></div>
    <div class="block-text--goods-name2">タカラトミー</div>
    <h1 class="h1 block-goods-name--text js-enhanced-ecommerce-goods-name">{name}</h1>
    <div class="block-goods-price--price price"> {price:,}円</div>{note}
    <dl class="goods-detail-description block-goods-code"><dt>商品コード</dt><dd id="spec_goods">{code}</dd></dl>
    <dl class="goods-detail-description block-goods-release-dt"><dt>発売日</dt><dd id="spec_release_dt">{sale_start}</dd></dl>
    {menu}<dt>□ お取り寄せ</dt><dd>お取り寄せ商品です。通常2週間以内にお届けいたします。</dd></div>
    {ld_product(name, code, price, sale_start)}"""


class LifetunesTests(ShopTests):
    def test_the_note_under_the_price_beats_the_day_orders_open(self) -> None:
        for code, note, sale_start, expected in (
            (
                "L20260293",
                "受注締め切り：10月30日（金）<br><br>2027年2月より順次発送予定<br><br>※お支払いはクレジットカード払いのみ。",
                "2026/09/28 11:00:00",
                ("2027-02", "2027-02"),
            ),
            ("L20260339", "2027年1月30日（土）発売", "2026/12/08 12:00:00", ("2027-01-30", "2027-01")),
            ("A98060007", "※2027年1月頃の発送予定となります。", "2026/11/25", ("2027-01", "2027-01")),
            ("A98066001", "", "2026/11/19", ("2026-11-19", None)),
        ):
            with self.subTest(code):
                got = self.one(
                    f"{LIFETUNES}/shop/g/g{code}/",
                    lifetunes_page(
                        code,
                        "【BOX】『名探偵コナン』 TCG Case-EX01 PREMIUM MYSTERY BEST",
                        6600,
                        sale_start,
                        image=f"/img/3010/goods/L/{code}-01.jpg",
                        note=f'<div class="block-comment-reservation"><img src="/img/icon/detail_icon_007.gif"><br><span>{note}</span></div>',
                    ),
                )
                self.assertEqual((got["release_date"], got["expected_ship_at"]), expected)
                self.assertEqual(got["name"], "【BOX】『名探偵コナン』 TCG Case-EX01 PREMIUM MYSTERY BEST")
                self.assertEqual(got["image_url"], f"{LIFETUNES}/img/3010/goods/L/{code}-01.jpg")
                self.assertEqual((got["unit_cost"], got["barcode"]), (6600.0, ""))

    def test_each_character_has_its_own_code_price_and_picture(self) -> None:
        # 网页上每款都是 1,381 円，这里改了一款，看各款是否取自己的价格
        styles = (("鉄刃", "L2025085110", "1,381", "03"), ("峰さやか", "L2025085120", "1,400", "04"))
        items = "".join(
            f"""<div class="block-color-with-cart--item"><div title="{color}" class="block-color-with-cart--item-term">
            <figure class="img-center"><img src="/img/usr/lazyloading.png" data-src="/img/3010/goods/9/L20250851-{number}.jpg"></figure>
            <span>{color}</span></div><div class="block-variation-items--detail"><div class="block-variation-items--detailTop">
            <div class="block-variation-items--size-item-term"><span></span></div>
            <div class="block-variation-items--stockMsg">在庫：<span>△</span></div></div>
            <div class="block-goods-price--price price">{price}円</div>
            <a href="/shop/cart/cart.aspx?goods={code}">カートに入れる</a>
            <div class="block-variation-favorite"><a class="block-variation-favorite--btn"
             href="{LIFETUNES}/shop/customer/bookmark.aspx?goods={code}&crsirefo_hidden=0"></a></div></div></div>"""
            for color, code, price, number in styles
        )
        url = f"{LIFETUNES}/shop/g/gL2025085110/"
        html = lifetunes_page(
            "L2025085110",
            "TVアニメ『真･侍伝YAIBA』 第1弾 ラバーフィギュア",
            1381,
            "2025/12/24 12:00:00",
            image="/img/3010/goods/L/L20250851-01.jpg",
            menu=f'<div class="block-variation"><div class="block-color-with-cart--item-list">{items}</div></div>',
        )
        rows = scrape(url, {url: html})["products"]
        self.assertEqual(
            [(row["name"], row["unit_cost"], row["source_url"], row["image_url"]) for row in rows],
            [
                (
                    f"TVアニメ『真･侍伝YAIBA』 第1弾 ラバーフィギュア ({color})",
                    float(price.replace(",", "")),
                    f"{LIFETUNES}/shop/g/g{code}/",
                    f"{LIFETUNES}/img/3010/goods/9/L20250851-{number}.jpg",
                )
                for color, code, price, number in styles
            ],
        )

    def test_list_page_names_the_product_not_the_shop_or_the_maker(self) -> None:
        url = f"{LIFETUNES}/shop/c/c3010I030/"
        goods = (("L20260339", "【BOX】『名探偵コナン』 TCG Case-EX01 PREMIUM MYSTERY BEST", "6,600"), ("L20260299", "『名探偵コナン』 TCG デッキケース Vol.2", "880"))
        cards = "".join(
            f"""<dl class="block-thumbnail-t--goods"><dt class="block-thumbnail-t--goods-image">
            <a href="/shop/g/g{code}/" title="{name}"><img alt="{name}" src="/img/usr/lazyloading.png" data-src="/img/3010/goods/S/{code}-01.jpg"></a></dt>
            <dd class="block-thumbnail-t--goods-description"><div class="block-text--goods-shopName"><span>サンデープレミアムSHOP</span></div>
            <div class="block-text--goods-name2">タカラトミー</div>
            <div class="block-thumbnail-t--goods-name"><a href="/shop/g/g{code}/" title="{name}">{name}</a></div>
            <div class="block-thumbnail-t--price price"> {price}円</div></dd></dl>"""
            for code, name, price in goods
        )
        rows = scrape(url, {url: f'<ul class="block-thumbnail-t"><li>{cards}</li></ul>'})["products"]
        self.assertEqual(
            [(row["name"], row["unit_cost"], row["source_url"]) for row in rows],
            [(name, float(price.replace(",", "")), f"{LIFETUNES}/shop/g/g{code}/") for code, name, price in goods],
        )


if __name__ == "__main__":
    unittest.main()
