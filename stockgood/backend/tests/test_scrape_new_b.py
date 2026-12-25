from __future__ import annotations

"""一迅社, 京アニショップ, 箔一, コーエーテクモ. Samples are cut down from pages saved on 2026-12-25."""

import unittest
from datetime import date
from unittest.mock import patch

import httpx
from fake_web import paste, scrape

from app.scrapers import page, release_text
from app.scrapers.page import read_page
from app.scrapers.page_status import refusal_message
from app.scrapers.product_links import clean_product_url, is_known_shop, product_id_in_link

CDN = "https://makeshop-multi-images.akamaized.net"
ICHIJIN = "https://www.ichijin-shop.jp"
KYOANI = "https://kyoanishop.com"
FILLER = "<p>" + "平素より格別のご愛顧を賜り厚く御礼申し上げます。" * 20 + "</p>"


class Dated(unittest.TestCase):
    def setUp(self) -> None:
        for target in (release_text, page):
            patcher = patch.object(target, "today_jst", lambda: date(2026, 12, 25))
            patcher.start()
            self.addCleanup(patcher.stop)

    def one(self, url: str, body: str) -> dict:
        products = scrape(url, {url: body})["products"]
        self.assertEqual(len(products), 1)
        return products[0]


def ichijin_page(name: str, price: str, item_id: str, code: str, note: str, viewed: str = "") -> str:
    return f"""<title>{name} | 百合姫,ささやくように恋を唄う | 一迅社オンラインショップ</title>
        <meta property="og:type" content="website">
        <meta property="og:image" content="{CDN}/ichijinshop/itemimages/{item_id}.jpg">
        <h1 class="logo"><a href="/"><img src="logo.png" alt="一迅社オンラインショップ"></a></h1>
        <div class="item-detail"><h2 class="item-detail-title">{name}</h2>
        <p class="item-price-text">￥<span data-id="makeshop-item-price:1">{price}</span>（税込）</p>
        <p class="item-point-text"><span data-id="makeshop-item-point:1">69</span>ポイント還元</p>
        <div class="item-detail-text">{note}</div>
        <div class="item-detail-text">
            商品コード：{code}<br>
            販売者：株式会社一迅社<br>【2～3週間前後で順次発送】<br></div>
        <div class="item-detail-soldout outstock"><span>※現在この商品は在庫切れです(再販時期未定)</span></div></div>
        <h2 class="section-title section-title-checked">最近チェックした商品</h2>
        <ul class="item-list checked-list">{viewed}</ul>"""


class IchijinTests(Dated):
    def test_product_code_is_the_jan_and_viewed_products_do_not_give_the_date(self) -> None:
        name = "【再販】【ささやくように恋を唄う】トレーディング名場面アクリルコースター（コンプリートセット）【2～3週間前後で順次発送】"
        viewed = f"""<li><div class="item-list-img checked-list-img"><a href="/view/item/000000001218">
            <img src="{CDN}/ichijinshop/itemimages/000000001218_WOAbmhL.jpg" alt=""></a></div>
            <dl class="item-info"><dt class="item-info-name"><a href="/view/item/000000001218">
            【予約販売】＜コミック＞梟と番様（3） ★同時購入対象★【2027年3月上旬お届け予定】（tkh）</a></dt>
            <dd class="item-info-price">￥814(税込)</dd></dl></li>"""
        url = f"{ICHIJIN}/view/item/000000000355"
        note = "<strong>販売開始：2025年6月4日（水）12時～</strong><br>サイズ：約9cm×9cm"
        got = self.one(
            f"{url}?category_page_id=ct66",
            ichijin_page(name, "6,930", "000000000355_CA0XpyU", "0_4570127610704", note, viewed),
        )
        self.assertEqual(got["name"], name)
        self.assertEqual(got["unit_cost"], 6930.0)
        self.assertEqual(got["barcode"], "4570127610704")
        self.assertEqual(got["image_url"], f"{CDN}/ichijinshop/itemimages/000000000355_CA0XpyU.jpg")
        self.assertEqual(got["source_url"], url)
        # 「2～3週間前後」没有具体日期；3月上旬是最近看过的另一件商品的
        self.assertIsNone(got["release_date"])

    def test_set_of_two_books_takes_neither_of_their_codes(self) -> None:
        name = "【同時購入特典付き】 ＜ノベル＞梟と番様（4）＆＜コミック＞梟と番様（3）【2027年3月上旬お届け予定】（tkh）"
        code = "0_9784825103481_9784825103221"
        note = "販売期間：2026年12月25日(金)12：00～2027年1月13日(水)23：59"
        got = self.one(
            f"{ICHIJIN}/view/item/000000001219",
            ichijin_page(name, "2,354", "000000001219_Zu7LRua", code, note),
        )
        self.assertEqual((got["name"], got["unit_cost"], got["barcode"]), (name, 2354.0, ""))
        self.assertEqual((got["expected_ship_at"], got["expected_ship_period"]), ("2027-03", "early"))

    def test_category_where_everything_is_sold_out_shows_no_price(self) -> None:
        cards = "".join(
            f"""<li><div class="item-list-img"><a href="/view/item/{item_id}?category_page_id=ct96">
            <img src="{CDN}/ichijinshop/itemimages/{image}.jpg" alt="{name}"></a></div>
            <dl class="item-info"><dt class="item-info-name">
            <a href="/view/item/{item_id}?category_page_id=ct96">{name}</a></dt>
            <dd class="item-info-price">SOLD OUT</dd></dl></li>"""
            for item_id, image, name in (
                ("000000000338", "000000000338_67RrHpf", "【愛日と花嫁】チャーム付きアクリルスタンド（ルカ）"),
                ("000000000339", "000000000339_ODp9E5l", "【愛日と花嫁】チャーム付きアクリルスタンド（クロ）"),
            )
        )
        url = f"{ICHIJIN}/view/category/ct96"
        html = f"""<title>gateau | 一迅社オンラインショップ</title><link rel="canonical" href="{url}">
            <h2 class="section-title">gateau</h2><ul class="item-list newitems-list">{cards}</ul>"""
        for result in (scrape(url, {url: html}), paste(html)):
            rows = result["products"]
            self.assertEqual(
                [(row["name"][-4:], row["unit_cost"], row["source_url"]) for row in rows],
                [
                    ("（ルカ）", None, f"{ICHIJIN}/view/item/000000000338"),
                    ("（クロ）", None, f"{ICHIJIN}/view/item/000000000339"),
                ],
            )
            self.assertIn("2 件标着已售完", result["message"])

    def test_page_of_a_product_no_longer_sold(self) -> None:
        gone = """<title>申し訳ございません。<br />現在、この商品は取り扱っておりません。</title>
            <p class="error-message">申し訳ございません。<br />現在、この商品は取り扱っておりません。</p>
            <a href="/" class="button">ショップのトップページへ</a>"""
        url, error = f"{ICHIJIN}/view/item/000000000009", f"{ICHIJIN}/view/error/001-001"
        moved = httpx.Response(302, headers={"location": error})
        with self.assertRaisesRegex(ValueError, "不存在了（404）"):
            scrape(url, {url: moved, error: httpx.Response(404, html=gone)})
        with self.assertRaisesRegex(ValueError, "不是商品页"):
            read_page(gone, error)
        with self.assertRaises(ValueError):
            paste(gone)


class KyoaniTests(Dated):
    def product(self, item_id: str, name: str, price: str, spec: str) -> dict:
        url = f"{KYOANI}/view/item/{item_id}"
        return self.one(
            f"{url}?category_page_id=goods_104",
            f"""<title>{name}</title><meta property="og:type" content="product">
            <meta property="og:url" content="{url}">
            <meta property="og:image" content="{CDN}/kyoanibtc/shopimages/72/31/1_{item_id}.jpg?1704952486">
            <script type="application/ld+json">{{"@type": "Product", "name": "{name}"}}</script>
            <div class="item-name">{name}</div>
            <p class="item-price">&yen;<span data-id="makeshop-item-price:1">{price}</span>
            <span class="item-price-tax">(税込)</span></p>
            <div class="item-spec">{spec}</div>
            <div id="recently"><div>最近チェックした商品</div>
            <a class="vertical-align-item" href="/view/item/000000003815">
            <img src="{CDN}/kyoanibtc/itemimages/000000003815_16WtKSx.jpg" alt="">
            <p class="item-list-name">スペシャルメッセージブック『みんなとフィーネ』【2027年3月18日発売】</p>
            <p class="item-list-price">&yen;4,950(税込)</p></a></div>""",
        )

    def test_stock_item_has_the_jan_and_no_date(self) -> None:
        name = "Free!-Dive to the Future- アクリルスタンド【尚】【在庫品】"
        got = self.product(
            "000000003172",
            name,
            "1,980",
            """<ul><li>型番 ： <span class="number">KYOG-FR1156</span></li></ul><ul>
            <li>JAN/ISBN ： <span class="normal">4582725150902</span></li>
            <li>発送予定 ： <span class="normal">通常発送</span></li></ul>""",
        )
        self.assertEqual((got["name"], got["unit_cost"], got["barcode"]), (name, 1980.0, "4582725150902"))
        self.assertEqual(
            got["image_url"], f"{CDN}/kyoanibtc/shopimages/72/31/1_000000003172.jpg?1704952486"
        )
        self.assertEqual(got["source_url"], f"{KYOANI}/view/item/000000003172")
        # 3月18日是最近看过的另一件商品的发售日
        self.assertIsNone(got["release_date"])

    def test_book_has_an_isbn(self) -> None:
        got = self.product(
            "000000003900",
            "劇場版 Free!RW イラストメイキングブック【#on my day off】【2027年3月下旬発送予定】",
            "6,600",
            "<ul><li>型番：KYOG-FR1289</li><li>JAN/ISBN：9784910052755 </li></ul>",
        )
        self.assertEqual(got["barcode"], "9784910052755")
        self.assertEqual((got["expected_ship_at"], got["expected_ship_period"]), ("2027-03", "late"))

    def test_home_page_takes_the_cards_and_not_the_picture_slides(self) -> None:
        slides = "".join(
            f"""<div class="swiper-slide"><a href="/view/item/{item_id}">
            <img src="https://gigaplus.makeshop.jp/kyoanibtc/_assets/images/slide/{n}.webp" alt="{alt}"></a></div>"""
            for item_id, n, alt in (
                ("000000003921", "slide-0283", "CanvasReArt響け！ユーフォニアム３"),
                ("000000003785", "slide-0260-02", "KAエスマ文庫『MOON FIGHTERS! 02』"),
            )
        )
        cards = "".join(
            f"""<div class="swiper-slide"><a href="/view/item/{item_id}">
            <img src="{CDN}/kyoanibtc/itemimages/{item_id}_a.jpg" alt="{name}"><div class="reservation">予約</div>
            <p class="item-list-name">{name}</p><p class="item-list-price">&yen;{price}
            <span class="item-list-price-tax">(税込)</span></p></a></div>"""
            for item_id, name, price in (
                ("000000003924", "【特装版Blu-ray】『最終楽章 響け！ユーフォニアム』後編【2027年3月24日発売】", "13,200"),
                ("000000003921", "Canvas ReArt Collection【響け！ユーフォニアム３_13_C.9】【2027年3月下旬発送予定】", "4,620"),
            )
        )
        html = f"""<title>京アニショップ！</title>
            <div class="js-mainSwiper"><div class="swiper-wrapper">{slides}</div></div>
            <div class="js-newarrivalsSwiper"><div class="swiper-wrapper">{cards}</div></div>"""
        rows = scrape(f"{KYOANI}/", {f"{KYOANI}/": html})["products"]
        self.assertEqual(
            [(row["source_url"][-4:], row["unit_cost"], row["release_date"]) for row in rows],
            [("3921", 4620.0, "2027-03-下旬"), ("3924", 13200.0, "2027-03-24")],
        )
        self.assertTrue(rows[0]["name"].startswith("Canvas ReArt Collection【"))


# 两家的公告照原文，只删了后半段。店里真实的商品页还没见过
HAKUICHI_NOTICE = """<!doctype html><html lang="ja"><head><meta name="robots" content="noindex">
    <title>ウェブサイト一時停止のお知らせ｜HAKUICHI STYLE</title></head><body>
    <header><div class="brand">HAKUICHI STYLE</div></header><main>
    <h1>ウェブサイト一時停止のお知らせ</h1>
    <p>当社では、お客様に安心してご利用いただける環境を維持するため、安全性が確認できるまでウェブサイトの公開を一時停止しております。</p>
    <p>復旧時期は現時点では未定ですが、対応が完了し、安全性が確認でき次第、順次サービスを再開いたします。</p>
    <a href="https://www.rakuten.co.jp/hakuichi/">楽天市場　KINKA COSMETICS</a></main></body></html>"""
KOEI_NOTICE = f"""<html><head><title>※重要※システム メンテナンスのお知らせ</title></head><body><h1>お知らせ</h1>
    平素は株式会社コーエーテクモゲームスをご愛顧いただき、誠にありがとうございます。<br>
    現在、下記時間帯についてメンテナンスを行っております。<br><b>■メンテナンス日時 </b>：10月21日(水) 20:00　～　未定
    <b>■「ネオロマンス」シリーズ新作グッズのご予約に関しまして</b>{FILLER}
    <a href="https://www.amiami.jp/top/detail/detail?scode=GOODS-04915360">★ご予約はこちらから</a></body></html>"""


class ClosedShopTests(Dated):
    def test_links_are_product_links_of_known_shops(self) -> None:
        for url, product_id in (
            ("https://hakuichi.jp/products/detail.php?product_id=1188", "1188"),
            ("https://shop.koeitecmo.com/products/detail/36668", "36668"),
            ("https://shop.koeitecmo.com/brand/2/products/detail/31807", "31807"),
        ):
            with self.subTest(url):
                self.assertTrue(is_known_shop(url))
                self.assertEqual(product_id_in_link(url), product_id)
                self.assertEqual(clean_product_url(f"{url}{'&' if '?' in url else '?'}utm_source=x"), url)
        self.assertEqual(product_id_in_link("https://shop.koeitecmo.com/products/list?title_id=5"), "")
        self.assertEqual(product_id_in_link("https://hakuichi.jp/products/list.php?category_id=5"), "")

    def test_link_to_a_shop_that_is_closed_for_maintenance(self) -> None:
        hakuichi = "https://hakuichi.jp/products/detail.php?product_id=1188"
        with self.assertRaisesRegex(ValueError, "^hakuichi.jp 正在维护.*恢复后再抓"):
            scrape(hakuichi, {hakuichi: httpx.Response(503, html=HAKUICHI_NOTICE)})
        notice = "https://shopmente.koeitecmo.com/"
        for path in ("products/detail/36668", "brand/2/products/detail/31807", "products/list?title_id=5", ""):
            url = f"https://shop.koeitecmo.com/{path}"
            moved = httpx.Response(302, headers={"location": notice})
            with self.subTest(url), self.assertRaisesRegex(ValueError, "^shop.koeitecmo.com 正在维护"):
                scrape(url, {url: moved, notice: KOEI_NOTICE})

    def test_pasted_maintenance_notice(self) -> None:
        for html in (HAKUICHI_NOTICE, KOEI_NOTICE):
            with self.subTest(html[:80]), self.assertRaisesRegex(ValueError, "维护公告.*再复制一次"):
                paste(html)
        # 知道网址时也不能变成一件叫「お知らせ」的商品
        with self.assertRaisesRegex(ValueError, "正在维护"):
            read_page(KOEI_NOTICE, "https://shop.koeitecmo.com/products/detail/36668")

    def message(self, html: str, status: int = 200) -> str:
        url = "https://vvstore.jp/products/detail/1"
        return refusal_message(url, status=status, final_url=url, html=html)

    def test_other_ways_to_write_the_notice(self) -> None:
        for html in (
            "<title>ただいまメンテナンス中です</title>",
            f"<title>【メンテナンス中】ストア</title>{FILLER}",
            f"<title>緊急メンテナンス中につきご利用いただけません</title>{FILLER}",
            f"<title>オンラインショップ臨時休止のお知らせ</title>{FILLER}",
            "<title>ストア</title><p>現在、サーバーメンテナンスを行っております。しばらくお待ちください</p>",
            "<title>Site under maintenance</title>",
        ):
            for status in (200, 503):
                with self.subTest(html[:60], status=status):
                    self.assertIn("正在维护", self.message(html, status))
        self.assertIn("要排队", self.message("<title>Service Unavailable</title>", 503))

    def test_pages_that_only_mention_maintenance(self) -> None:
        cart = '<a href="/cart">カート</a>'
        for html in (
            # DOLK 的分类和新闻，LIFETUNES MALL 每一页上的横幅，ふもコレ 的键盘说明
            f"<title>カテゴリー一覧｜DOLK（ドルク）</title>{cart}<a>メンテナンス (339)</a>",
            f"<title>DOLK（ドルク）</title>{cart}<a>システムメンテナンス実施のご案内【12/17(木)22:30 ～ 実施】</a>",
            f"<title>缶バッジ : 小学館百貨店</title>{cart}<a>払込用紙による後払い決済 一時停止のお知らせ</a>",
            f"<title>甘狼このみ × ふもコレ キーボード</title>{cart}<p>Fn + F8 一時停止/再生</p>",
            f"<title>初音ミク メンテナンス中 フィギュア</title>{cart}{FILLER}",
            "<title>ドール用メンテナンスオイル</title><p>1,100円</p>",
            "<title>缶バッジ</title><a>システムメンテナンスのお知らせ</a><p>550円</p>",
        ):
            with self.subTest(html[:60]):
                self.assertEqual(self.message(html), "")


if __name__ == "__main__":
    unittest.main()
