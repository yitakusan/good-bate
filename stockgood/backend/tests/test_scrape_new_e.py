from __future__ import annotations

"""victor-store.jp, official-goods-store.jp, team-ec.jp and dolk.jp. Samples are cut down from real pages."""

import unittest
from datetime import date
from unittest.mock import patch

import httpx
from fake_web import paste, scrape

from app.scrapers import page, release_text
from app.scrapers.product_links import clean_product_url, product_id_in_link

VICTOR = "https://victor-store.jp"
MURKET = "https://murket-image-resource.murket.jp/imgtf?p=pro"
OGS = "https://official-goods-store.jp"
OGS_IMG = "https://assets.official-goods-store.jp/product"
TEAM = "https://team-ec.jp"
TEAM_IMG = "https://team-ec.jp/s3/skiyaki/uploads/image/file"
DOLK = "https://dolk.jp"


class FrozenDate(unittest.TestCase):
    def setUp(self) -> None:
        for target in (release_text, page):
            patcher = patch.object(target, "today_jst", lambda: date(2026, 12, 25))
            patcher.start()
            self.addCleanup(patcher.stop)

    def refused(self, url: str, body: str | httpx.Response) -> str:
        with self.assertRaises(ValueError) as caught:
            scrape(url, {url: body})
        return str(caught.exception)


def victor_page(name: str, number: int, price: int, released: str, menu: str = "") -> str:
    return f"""<title>{name} | VICTOR ONLINE STORE</title>
        <script type="application/ld+json">{{"@type": "Product", "sku": "{number}", "name": "{name}",
        "image": "https://murket.example/{number}.jpg", "brand": {{"@type": "Brand", "name": "VICTOR ONLINE STORE"}},
        "offers": {{"@type": "Offer", "url": "{VICTOR}/item/{number}", "price": {price}, "priceCurrency": "JPY"}}}}</script>
        <span class="item-detail-page-heading__category-name">アルバムCD</span>
        <h1 class="page-heading__text item-detail-page-heading__text">{name}</h1>
        <div class="item-detail-main__item"><span>発売日：</span><span>{released}</span></div>
        <div class="item-detail-main__item"><span>商品番号：</span><span>VOSF-13877</span></div>{menu}"""


def victor_menu(shown: str = "商品を選択してください") -> str:
    def option(number: int, size: str, mark: str = "") -> str:
        return f"""<div class="item-detail-variation"><a href="/item/{number}">
            <div class="c-text-bold item-detail-variation__text">{size}</div>
            <div class="item-detail-variation__price-wrapper">{mark}
            <span class="item-detail-variation__price">12,000円(税込) </span></div></a></div>"""

    return f"""<div class="item-detail-variation-outer"><div class="item-detail-variation">
        <div class="item-detail-variation__text">{shown}</div></div></div>
        <div class="item-detail-variation-items" style="display:none;">{option(112396, "Mサイズ")}
        {option(112397, "Lサイズ")}
        {option(112398, "XLサイズ", '<span class="item-detail-variation__soldout">SOLD OUT</span>')}</div>"""


def victor_card(number: int, name: str, price: str) -> str:
    return f"""<swiper-slide class="top-pickup-item"><a href="/item/{number}?unselected=1">
        <img alt="{name}の画像" src="https://resource-frontend.murket.jp/img/b.png"
        style="background-image:url({MURKET}%2F{number}.jpg&amp;svc=murket);">
        <p><span class="top-pickup-item__category-name">アルバムCD</span></p>
        <p class="top-pickup-item__title">{name}</p><p class="top-pickup-item__artist">SPECIAL OTHERS</p>
        <p>{price}</p><p class="top-pickup-item__date">発売日 2027/02/24</p></a></swiper-slide>"""


class VictorTests(FrozenDate):
    SET = "SPECIAL OTHERS Ⅲ | VICTOR ONLINE STORE 限定セット | 2CD+Tシャツ"

    def test_the_name_keeps_everything_after_the_bar(self) -> None:
        name = "#7 | VICTOR ONLINE STORE限定セット | CD＋Tシャツ＋キーホルダー(オリジナル配送ボックスでお届け)"
        url = f"{VICTOR}/item/100876/"
        [got] = scrape(url, {url: victor_page(name, 100876, 9350, "2025年04月23日")})["products"]
        self.assertEqual((got["name"], got["unit_cost"]), (name, 9350.0))
        self.assertEqual((got["source_url"], got["barcode"]), (f"{VICTOR}/item/100876", ""))
        self.assertEqual((got["release_date"], got["expected_ship_at"]), ("2025-04-23", None))

    def test_every_size_has_its_own_link(self) -> None:
        url = f"{VICTOR}/item/112396"
        rows = scrape(url, {url: victor_page(self.SET, 112396, 12000, "2027年02月24日", victor_menu())})["products"]
        self.assertEqual(
            [(row["name"], row["unit_cost"], row["source_url"], row["needs_choice"]) for row in rows],
            [
                (f"{self.SET} (Mサイズ)", 12000.0, f"{VICTOR}/item/112396", True),
                (f"{self.SET} (Lサイズ)", 12000.0, f"{VICTOR}/item/112397", True),
                (f"{self.SET} (XLサイズ)", 12000.0, f"{VICTOR}/item/112398", True),
            ],
        )
        self.assertEqual({row["expected_ship_at"] for row in rows}, {"2027-02"})

    def test_the_chosen_size_is_the_only_row(self) -> None:
        url = f"{VICTOR}/item/112397"
        html = victor_page(self.SET, 112397, 12000, "2027年02月24日", victor_menu("Lサイズ"))
        [got] = scrape(url, {url: html})["products"]
        self.assertEqual((got["name"], got["source_url"]), (f"{self.SET} (Lサイズ)", url))
        self.assertFalse(got["needs_choice"])

    def test_the_home_page_lists_products_not_categories(self) -> None:
        url = f"{VICTOR}/"
        cards = (
            victor_card(112396, self.SET, "¥12,000(税込)"),
            victor_card(112514, "15th Anniversary Best｜VICTOR ONLINE STORE限定セット｜3CD＋Blu-ray", "¥13,200(税込)"),
            victor_card(110267, "CHECK！ | VICTOR ONLINE STORE限定セット | 初回限定盤", "¥6,600(税込)"),
        )
        rows = scrape(url, {url: f"<title>VICTOR ONLINE STORE</title>{''.join(cards)}"})["products"]
        self.assertEqual(
            [(row["name"], row["unit_cost"]) for row in rows],
            [
                (self.SET, 12000.0),
                ("15th Anniversary Best｜VICTOR ONLINE STORE限定セット｜3CD＋Blu-ray", 13200.0),
                ("CHECK！ | VICTOR ONLINE STORE限定セット | 初回限定盤", 6600.0),
            ],
        )
        self.assertEqual(rows[0]["source_url"], f"{VICTOR}/item/112396")
        self.assertEqual(rows[0]["image_url"], f"{MURKET}%2F112396.jpg&svc=murket")

    def test_a_missing_page_is_not_a_product(self) -> None:
        url = f"{VICTOR}/item/99999999"
        html = """<title>NotFoundエラー | VICTOR ONLINE STORE</title>
            <h1 class="c-caution__heading">お探しのページが見つかりません。</h1>"""
        self.assertIn("不存在了", self.refused(url, httpx.Response(404, html=html)))
        with self.assertRaises(ValueError):
            page.read_page(html, url, pasted=True)


def ogs_page(store: str, code: str, name: str, price: str, info: str, stock: str = "") -> str:
    return f"""<title>{name} - HKT48 OFFICIAL GOODS STORE</title>
        <ul class="slides"><li><img id="product-main-image" src="{OGS_IMG}/{code}/a.jpg"></li>
        <li><img src="{OGS_IMG}/{code}/b.jpg"></li></ul>
        <h1 class="ogs-v2-product-title">{name}</h1>
        <p class="ogs-v2-product-price">¥{price}<span class="ogs-v2-product-price-tax"> (税込) </span></p>
        {stock or '<input type="hidden" id="product_did" value="263307">'}{info}
        <h1 class="ogs-v2-text">この商品をシェアする</h1>
        <a href="https://social-plugins.line.me/lineit/share?url={OGS}/{store}/v2/product/detail/{code}">LINE</a>"""


def ogs_card(store: str, code: str, name: str, price: str) -> str:
    return f"""<li class="ogs-v2-top-list-item"><a href="/{store}/v2/product/detail/{code}">
        <img src="{OGS_IMG}/{code}/a.jpg"><img src="https://assets.official-goods-store.jp/label/HKT-L-001.png">
        <p class="ogs-v2-text size-small ogs-v2-top-list-text-title"> {name} </p>
        <p class="ogs-v2-text size-small ogs-v2-top-list-price"> ¥{price} (税込) </p></a></li>"""


class OfficialGoodsStoreTests(FrozenDate):
    PHOTO = "2026年12月度 個別生写真5枚セット Vol.2 生野 莉奈"

    def test_product_with_its_store_and_ship_date(self) -> None:
        url = f"{OGS}/hkt48/v2/product/detail/HKT1193-001"
        html = ogs_page("hkt48", "HKT1193-001", self.PHOTO, "1,200", "<p>2027年1月下旬以降順次発送予定</p>")
        # 网页里只有分享按钮上写着自己的网址，粘贴时靠它
        for result in (scrape(url, {url: html}), paste(html)):
            [got] = result["products"]
            self.assertEqual((got["name"], got["unit_cost"], got["source_url"]), (self.PHOTO, 1200.0, url))
            self.assertEqual(got["shop"], "official-goods-store.jp/hkt48")
            self.assertEqual(got["image_url"], f"{OGS_IMG}/HKT1193-001/a.jpg")
            self.assertEqual((got["expected_ship_at"], got["expected_ship_period"]), ("2027-01", "late"))

    def test_the_day_of_picking_up_at_the_venue_is_not_a_ship_date(self) -> None:
        url = f"{OGS}/tgs/v2/product/detail/TGS001"
        info = """<div>現在販売しておりません</div><div id="product_detail_info"><span>会場受取 開催前予約</span><br>
            受注期間：9/18(水)20:00〜9/25(水)12:00<br>商品受取：千葉 幕張メッセ<br>
            【ビジネスデイ】9/26(木)27(金) <br>【一般公開日】9/28(土),9/29(日)</div>"""
        html = ogs_page("tgs", "TGS001", "メインビジュアル カラーTシャツ ブラック", "4,200", info)
        result = scrape(url, {url: html})
        [got] = result["products"]
        self.assertEqual((got["unit_cost"], got["shop"]), (4200.0, "official-goods-store.jp/tgs"))
        self.assertEqual((got["release_date"], got["expected_ship_at"]), (None, None))
        self.assertIn("没读到：JAN、发货时间", result["message"])

    def test_a_menu_of_sizes(self) -> None:
        # 选单的写法来自网页脚本（#product_did），还没有遇到真有尺码的商品页
        url = f"{OGS}/tgs/v2/product/detail/TGS001"
        menu = """<select id="product_did"><option value="">選択してください</option>
            <option value="1">M</option><option value="2">L</option></select>"""
        rows = scrape(url, {url: ogs_page("tgs", "TGS001", "カラーTシャツ", "4,200", "", menu)})["products"]
        self.assertEqual([row["name"] for row in rows], ["カラーTシャツ (M)", "カラーTシャツ (L)"])

    def test_the_front_page_of_one_store(self) -> None:
        url = f"{OGS}/hkt48"
        cards = (
            ogs_card("hkt48", "HKT1193-001", self.PHOTO, "1,200"),
            ogs_card("hkt48", "HKT1193-002", "2026年12月度 個別生写真5枚セット Vol.2 石川 歩実優", "1,200"),
        )
        html = f"<title>HKT48 OFFICIAL GOODS STORE</title><ul>{''.join(cards)}</ul>"
        rows = scrape(url, {url: html})["products"]
        self.assertEqual(
            [(row["name"], row["unit_cost"]) for row in rows],
            [(self.PHOTO, 1200.0), ("2026年12月度 個別生写真5枚セット Vol.2 石川 歩実優", 1200.0)],
        )
        self.assertEqual(rows[0]["source_url"], f"{OGS}/hkt48/v2/product/detail/HKT1193-001")
        self.assertEqual(rows[0]["image_url"], f"{OGS_IMG}/HKT1193-001/a.jpg")


def team_stock(kind: str, style: str, price: int) -> str:
    return f"""<div class="stock"><form action="/cart/stocks" method="post">
        <input type="hidden" name="stock_price" value="{price}">
        <input type="hidden" name="{kind}_name" value="{style}"></form></div>"""


def team_page(link: str, name: str, price: str, description: str, *stocks: str) -> str:
    return f"""<title>{name} | 『作品名』 | ティームストア</title>
        <meta property="og:type" content="product"><meta property="og:url" content="{link}">
        <meta property="og:title" content="{name}"><meta property="og:image" content="{TEAM_IMG}/1/a.jpg">
        <div id="js-product-text"><div class="title-name">『作品名』</div><div class="product-name"><h3>{name}</h3></div>
        <div class="product-price"><span>{price}</span><small>（税込）</small></div>
        <div class="product-description">{description}<p>※2027年1月17日（日）までにご予約いただくと、確実にお買い求めいただけます。</p></div>
        <div class="pre-order"><span>発送予定</span><p>2027年2月下旬<br>発送が遅れる場合がございます。</p></div>
        <div class="stock-container">{''.join(stocks)}</div></div>"""


def team_card(number: int, name: str, price: str, extra: str = "") -> str:
    return f"""<li class="products-list-item"><a href="/product/{number}/%E3%80%902027%E5%B9%B4%E3%80%91">
        <img alt="{name}" src="{TEAM_IMG}/{number}/list.jpg"><div class="artist-name">『作品名』</div>
        <h2 class="product-name">{name}</h2><div class="price">{price}<small>(税込)</small></div>{extra}</a></li>"""


class TeamStoreTests(FrozenDate):
    def test_single_and_box_have_their_own_price_and_jan(self) -> None:
        name = "【2027年2月下旬発売】『銀河特急 ミルキー☆サブウェイ』【すたんどるちぇ】 トレーディング缶バッジ（全8種）"
        link = f"{TEAM}/product/83597/%E3%80%902027%E5%B9%B42%E6%9C%88%E4%B8%8B%E6%97%AC%E7%99%BA%E5%A3%B2%E3%80%91"
        html = team_page(
            link,
            name,
            "550円 - 4,400円",
            """<p>【パッケージ版】<br>JAN：4573691049024<br>本体価格：500円＋税</p>
            <p>【ボックス版】<br>JAN：4573691049031<br>パッケージ8個入り<br>本体価格：4,000円＋税</p>""",
            team_stock("size", "パッケージ版　500円＋税", 550),
            team_stock("size", "ボックス版　4,000円+税", 4400),
        )
        # 只写编号的链接也能打开，存下的是带品名的那种
        for url in (link, f"{TEAM}/product/83597"):
            rows = scrape(url, {url: html})["products"]
            self.assertEqual(
                [(row["name"], row["unit_cost"], row["barcode"]) for row in rows],
                [
                    (f"{name} (パッケージ版)", 550.0, "4573691049024"),
                    (f"{name} (ボックス版)", 4400.0, "4573691049031"),
                ],
            )
            self.assertEqual({row["source_url"] for row in rows}, {link})
            self.assertEqual({(row["expected_ship_at"], row["expected_ship_period"]) for row in rows}, {("2027-02", "late")})

    def test_each_character_gets_the_jan_written_on_its_line(self) -> None:
        url = f"{TEAM}/product/80750"
        html = team_page(
            url,
            "ビジュアルタオル（全8種）",
            "3,850円",
            """<p>JAN<br>ビジュアルタオル【桜 遥】【すたんどるちぇ】：4573691028272<br>
            ビジュアルタオル【蘇枋 隼飛】【すたんどるちぇ】：4573691028289</p>""",
            team_stock("color", "蘇枋 隼飛", 3850),
            team_stock("color", "桜 遥", 3850),
            team_stock("color", "梶 蓮", 3850),
        )
        rows = scrape(url, {url: html})["products"]
        self.assertEqual(
            [(row["name"], row["barcode"]) for row in rows],
            [
                ("ビジュアルタオル（全8種） (蘇枋 隼飛)", "4573691028289"),
                ("ビジュアルタオル（全8種） (桜 遥)", "4573691028272"),
                ("ビジュアルタオル（全8種） (梶 蓮)", ""),
            ],
        )

    def test_a_product_without_styles(self) -> None:
        url = f"{TEAM}/product/80868"
        html = team_page(
            url,
            "ビジュアルクロス（全1種）",
            "3,300円",
            "<p>JAN<br>ビジュアルクロス　パステルMODE：4573691027282<br>本体価格：各3,000円＋税</p>",
            '<div class="stock"><input type="hidden" name="stock_price" value="3300"></div>',
        )
        [got] = scrape(url, {url: html})["products"]
        self.assertEqual((got["name"], got["unit_cost"]), ("ビジュアルクロス（全1種）", 3300.0))
        self.assertEqual((got["barcode"], got["image_url"]), ("4573691027282", f"{TEAM_IMG}/1/a.jpg"))

    def test_the_list_shows_product_names_and_the_lowest_price(self) -> None:
        url = f"{TEAM}/products"
        cards = (
            team_card(83598, "トレーディングアクリルカード（全8種）", "660円 - 5,280円"),
            team_card(80868, "ビジュアルクロス（全1種）", "3,300円", "<span>SOLD OUT</span>"),
        )
        html = f"""<title>商品一覧 | ティームストア</title><meta name="twitter:domain" content="team-ec.jp">
            <ul>{''.join(cards)}</ul>"""
        # 作品页没写自己的网址，粘贴时从 twitter:domain 知道是哪家店
        for result in (scrape(url, {url: html}), paste(html)):
            rows = result["products"]
            self.assertEqual(
                [(row["name"], row["unit_cost"]) for row in rows],
                [("トレーディングアクリルカード（全8種）", 660.0), ("ビジュアルクロス（全1種）", 3300.0)],
            )
            self.assertEqual(rows[0]["source_url"], f"{TEAM}/product/83598/%E3%80%902027%E5%B9%B4%E3%80%91")
            self.assertEqual(rows[0]["image_url"], f"{TEAM_IMG}/83598/list.jpg")
            self.assertIn("1 件标着已售完", result["message"])


class DolkTests(FrozenDate):
    HOME = """<title>DOLK（ドルク）</title><ul>
        <li class="ItemList"><div class="ILImg"><img src="/img/icon/icon601.png">
        <a href="/portal/itemDetail/?ItmID=253105"><img src="/ReUp/Item/ItmMainImg1.jpg
        "></a></div><div class="ILName"><span>Kani BOOM Doll</span><div class="tooltip-wrapper">
        <a href="/portal/itemDetail/?ItmID=253105"> 【期間限定】神音&amp;神乐 W Head + Gift (H... </a>
        <div class="tooltip-text"> 【期間限定】神音&amp;神乐 W Head + Gift (Human ears + Butterfly ears) </div></div></div>
        <p class="ILPrice">¥ 34,300<span>（税込）</span></p></li>
        <li class="ItemList"><div class="ILImg"><a href="/portal/itemDetail/?ItmID=251379">
        <img src="/ReUp/Item/ItmMainImg2.jpg"></a></div><div class="ILName"><span>キャラクタードール</span>
        <pre><a href="/portal/itemDetail/?ItmID=251379">『ウマ娘 プリティダービー』よりライスシャワーキャストドールが登場！</a></pre></div>
        <p class="ILPrice">¥ 159,500<span>（税込）</span></p></li></ul>"""

    def test_the_whole_name_is_in_the_tooltip(self) -> None:
        [got] = scrape(f"{DOLK}/", {f"{DOLK}/": self.HOME})["products"]
        self.assertEqual(got["name"], "【期間限定】神音&神乐 W Head + Gift (Human ears + Butterfly ears)")
        self.assertEqual((got["unit_cost"], got["source_url"]), (34300.0, f"{DOLK}/portal/itemDetail/?ItmID=253105"))
        self.assertEqual(got["image_url"], f"{DOLK}/ReUp/Item/ItmMainImg1.jpg")

    def test_categories_and_campaigns_are_not_products(self) -> None:
        categories = """<title>カテゴリー一覧｜DOLK（ドルク）</title><h2>カテゴリー一覧</h2><ul><li>
            <a href="javascript:void(0);" onclick="menuSearchBySideCategory('1', 0, 99)">ドール(28,174)</a></li></ul>"""
        campaign = """<title>学園アイドルマスター「篠澤 広」キャストドール 受注開始！｜DOLK（ドルク）</title>
            <a href="https://dolk.jp/portal/itemDetail/?ItmID=246331"><img src="img/index/bnr.png"></a>
            <p class="mark">販売価格</p><p class="txt">148,500円<span>(税込・送料別)</span></p>"""
        self.assertTrue(self.refused(f"{DOLK}/portal/category/list", categories))
        self.assertTrue(self.refused(f"{DOLK}/pages/gakuen.idolmaster/hiro/", campaign))


class LinkTests(unittest.TestCase):
    def test_links_that_carry_a_product_number(self) -> None:
        for url, number, cleaned in (
            (f"{VICTOR}/item/112397?unselected=1", "112397", f"{VICTOR}/item/112397"),
            (f"{OGS}/tgs/v2/product/detail/TGS001?utm_source=x", "TGS001", f"{OGS}/tgs/v2/product/detail/TGS001"),
            (f"{TEAM}/product/80868/%E3%80%902027?utm_source=x", "80868", f"{TEAM}/product/80868/%E3%80%902027"),
            (
                f"{DOLK}/portal/itemDetail/?ItmID=252837&breadcrumb=no",
                "252837",
                f"{DOLK}/portal/itemDetail/?ItmID=252837",
            ),
        ):
            self.assertEqual(product_id_in_link(url), number)
            self.assertEqual(clean_product_url(url), cleaned)

    def test_the_same_shapes_mean_nothing_on_other_shops(self) -> None:
        for url in (
            "https://x.jp/item/112397",
            "https://x.jp/product/2026/news",
            f"{VICTOR}/artist/6269",
            f"{OGS}/hkt48/v2/product/list/?p=2",
            f"{TEAM}/products",
            f"{DOLK}/portal/itemList/newItem?SearchBean.newItemImcId=10",
        ):
            self.assertEqual(product_id_in_link(url), "", url)


if __name__ == "__main__":
    unittest.main()
