from __future__ import annotations

"""セブンネット, メロンブックス and ボークス ドルフィー. Samples are cut down from real pages."""

import unittest
from datetime import date
from unittest.mock import patch

from fake_web import paste, scrape

from app.scrapers import page, release_text

SEVEN = "https://7net.omni7.jp"
MELON = "https://www.melonbooks.co.jp"
VOLKS = "https://dollfie.ec.volks.co.jp"


class FrozenDateTests(unittest.TestCase):
    def setUp(self) -> None:
        for target in (release_text, page):
            patcher = patch.object(target, "today_jst", lambda: date(2026, 12, 25))
            patcher.start()
            self.addCleanup(patcher.stop)

    def one(self, url: str, body: str) -> dict:
        products = scrape(url, {url: body})["products"]
        self.assertEqual(len(products), 1)
        return products[0]

    def rows(self, url: str, body: str) -> tuple[list[dict], str]:
        result = scrape(url, {url: body})
        return result["products"], result["message"]


class SevenNetTests(FrozenDateTests):
    def product(self, code: str, name: str, price: str, label: str, value: str, released: str) -> str:
        folder = f"{SEVEN}/on/demandware.static/-/Sites-goodsGame-m-catalog/ja_JP/dw4de59049/033131"
        whole, _, cents = price.partition(".")
        return f"""<title>{name} - 通販｜セブンネットショッピング</title>
            <meta property="og:image" content="{folder}/{code}.jpg"><meta property="og:type" content="article">
            <link rel="canonical" href="{SEVEN}/detail/{code}.html">
            <script type="application/ld+json">{{"@type":"Product","name":"{name}","mpn":"{code}","sku":"{code}",
            "offers":{{"url":{{}},"@type":"Offer","priceCurrency":"JPY","price":"{price}"}}}}</script>
            <h1 class="product-name">{name}</h1><p class="c-txt">{released}</p>
            <dl class="p-lstDetail"><dt>{label}</dt><dd>{value}</dd></dl>
            <span class="c-price__txtPrice">&yen;{whole}</span>
            {f'<span class="c-price__txtPriceDec">.{cents}</span>' if cents else ''}
            <span class="c-price__txtTax">税込</span><p>宅配（送料¥550税込）</p>
            <p>発送目安</p><p>発売日前日～2日で発送</p>"""

    def test_price_with_decimals_and_jan_in_the_model_number(self) -> None:
        name = "綱啓永／「TSUNA HOUSE 2026」／ランダムつなマルチャーム"
        got = self.one(
            f"{SEVEN}/detail/2190055853.html?intpr=7ns_a&intpr=7ns_b",
            self.product(
                "2190055853", name, "500.50", "型番（品番）", "4544292127985", "予約発売日：2027年01月14日"
            ),
        )
        self.assertEqual((got["name"], got["unit_cost"]), (name, 500.5))
        self.assertEqual((got["barcode"], got["release_date"]), ("4544292127985", "2027-01-14"))
        self.assertTrue(got["image_url"].endswith("/2190055853.jpg"))
        self.assertEqual(got["source_url"], f"{SEVEN}/detail/2190055853.html")

    def test_goods_sold_with_an_isbn(self) -> None:
        got = self.one(
            f"{SEVEN}/detail/1107788165.html",
            self.product(
                "1107788165", "ちいかわ エコバッグ", "1540", "ISBN", "978-4-910419-79-4", "発売日：2026年12月"
            ),
        )
        self.assertEqual((got["unit_cost"], got["barcode"]), (1540.0, "9784910419794"))
        self.assertEqual(got["release_date"], "2026-12")

    def test_other_model_numbers_are_not_barcodes(self) -> None:
        # 最后一个的校验位不对
        for code in ("TMG-02", "49123456", "4544292127986"):
            got = self.one(
                f"{SEVEN}/detail/2190055853.html",
                self.product("2190055853", "缶バッジ", "550", "型番（品番）", code, "発売日：2026/12/11"),
            )
            self.assertEqual((got["barcode"], got["release_date"]), ("", "2026-12-11"))

    def test_category_page(self) -> None:
        def card(code: str, name: str, price: str, cents: str, button: str, before: str = "") -> str:
            return f"""<li><div data-link-href="/detail/{code}.html" class="c-cardLst__lnk">
                <div class="c-cardLst__img"><a href="/detail/{code}.html"><img src="/dw/{code}.jpg?sw=640" alt="{name}"></a></div>
                <div class="c-cardLst__content"><a href="/detail/{code}.html" class="c-cardLst__ttl">{name}</a></div>
                <div class="c-cardLst__footer">{before}<div class="c-price"><span class="c-price__set">
                <span class="c-price__txtPrice">&yen;{price}</span> <span class="c-price__txtPriceDec">{cents}</span>
                <span class="c-price__txtTax">税込</span></span></div><button>{button}</button></div></div></li>"""

        before = """<div class="c-price"><p class="c-price__txtMsrp">メーカー希望小売価格</p><div class="c-price__set">
            <span class="c-price__txtStrike">&yen;26,800<span class="c-price__txtStrikeDec">.40</span></span>
            <span class="c-price__txtDiscount">50%(&yen;13,400)OFF</span></div></div>"""
        rows, message = self.rows(
            f"{SEVEN}/basic/033161?sort=best",
            f"""<title>アニメグッズ - 通販｜セブンネットショッピング</title><h1>アニメグッズ</h1>
            <ul class="c-cardLst">{card('2110695509', 'ブースターパック【OP-17】', '5,781', '.60', '販売終了')}
            {card('2110693639', 'アドマイヤベガ【再販】', '13,400', '.20', 'カートに入れる', before)}
            {card('1107788166', 'ちいかわ カフェカップポーチ', '2,640', '', '在庫なし')}</ul>""",
        )
        self.assertEqual(
            [(row["name"], row["unit_cost"]) for row in rows],
            [
                ("ブースターパック【OP-17】", 5781.6),
                ("アドマイヤベガ【再販】", 13400.2),
                ("ちいかわ カフェカップポーチ", 2640.0),
            ],
        )
        self.assertEqual(rows[0]["source_url"], f"{SEVEN}/detail/2110695509.html")
        self.assertEqual(rows[0]["image_url"], f"{SEVEN}/dw/2110695509.jpg?sw=640")
        self.assertIn("2 件标着已售完", message)

    def test_error_page_and_top_page_are_not_products(self) -> None:
        text = "<p>表示期間が終了しているページの可能性があります。アドレス（URL）が正しく入力されていない可能性があります。</p>"
        error = f"""<title>404｜セブンネットショッピング</title><h1>ご指定のページにアクセスできませんでした</h1>{text}
            <link rel="canonical" href="{SEVEN}/detail/2190055853.html">"""
        with self.assertRaisesRegex(ValueError, "不存在了"):
            paste(error)
        top = f"""<title>セブンネットショッピング</title><meta property="og:image" content="/images/logos/img-logo-7ns.svg">
            <h1>セブンネットショッピング</h1><p>2027/1/20(水)発売！</p>
            <a href="/detail/2190055853.html">ランダムつなマルチャーム</a>{text}"""
        with self.assertRaisesRegex(ValueError, "不是商品页"):
            scrape(f"{SEVEN}/top", {f"{SEVEN}/top": top})


class MelonbooksTests(FrozenDateTests):
    def test_product_page_with_linked_works_and_a_coupon(self) -> None:
        html = f"""<title>つのまきあーと4 通販 - メロンブックス</title><meta property="og:type" content="article">
            <meta property="og:title" content="つのまきあーと4（ラジアルエンジン）の通販・購入はメロンブックス">
            <meta property="og:image" content="https://melonbooks.akamaized.net/resize_image.php?image=212001637932.jpg&amp;width=300">
            <div class="item-header"><span class="item-notes">専売</span><h1 class="page-header">つのまきあーと4</h1>
            <p class="author-name"><a>ラジアルエンジン</a></p></div>
            <p class="price mt16"><span class="price--currency">¥</span> <span class="price--value">1,571&nbsp;</span>
            <span class="price--tax-included">（税込）</span></p><p class="point">3%（42ポイント）還元</p>
            <span class="product-info__release-date">発売日：2026年12月下旬</span>
            <span>予約グループ：C109-2026年12月28日～2027年01月31日</span>
            <ul class="mat_btn"><li><a href="{MELON}/products/detail.php?product_id=4020187"><span>つのまきあーと4</span>
            <span class="yen">&yen;1,571</span></a></li><li><a href="{MELON}/products/detail.php?product_id=4020186">
            <span>冬晴レ</span><span class="yen">&yen;990</span></a></li></ul>
            <p>一番お得なクーポン適用時 <span class="price--value">1559</span>（税込）</p>
            <table><tr><th>作家名</th><td>ふーみ</td></tr><tr><th>発行日</th><td>2026/12/31</td></tr></table>"""
        for link in (
            f"{MELON}/detail/detail.php?product_id=4020187&nrdp=1",
            f"{MELON}/products/detail.php?product_id=4020187",
        ):
            got = self.one(link, html)
            self.assertEqual((got["name"], got["unit_cost"]), ("つのまきあーと4", 1571.0))
            self.assertEqual((got["release_date"], got["expected_ship_at"]), ("2026-12-下旬", "2026-12"))
            self.assertEqual(got["source_url"], f"{MELON}/detail/detail.php?product_id=4020187")
            self.assertIn("image=212001637932.jpg", got["image_url"])

    def test_jan_or_isbn_is_only_in_the_stock_script(self) -> None:
        for code, jan in (
            ("9784046610140", "9784046610140"),
            ("4534530166449", "4534530166449"),
            ("2120016379322", ""),  # 2 开头的是店里自己的编号
        ):
            url = f"{MELON}/detail/detail.php?product_id=3964504"
            got = self.one(
                url,
                f"""<title>魔法世界の受付嬢になりたいです 10 通販 - メロンブックス</title>
                <h1 class="page-header">魔法世界の受付嬢になりたいです 10</h1><span class="price--value">979&nbsp;</span>円（税込）
                <script>$(function(){{ zaiko({{
                    product_code:'{code}',
                    product_name:'魔法世界の受付嬢になりたいです 10' }}); }});</script>""",
            )
            self.assertEqual(got["barcode"], jan)

    def test_list_page_does_not_take_the_bonus_for_the_name(self) -> None:
        def card(code: str, name: str, price: str, badge: str = "", label: str = "", state: str = "予約開始") -> str:
            link = f"/detail/detail.php?product_id={code}"
            return f"""<li class="product_{code}"><div class="item-image"><a href="{link}" title="{name}">{badge}
                <div class="item-thumbnail"><img src="//melonbooks.akamaized.net/img/pic/now_printing.jpeg"
                data-src="//melonbooks.akamaized.net/resize_image.php?image={code}.jpg" alt="{name}"></div></a></div>
                <div class="item-meta">{label}<a href="{link}"><p class="item-ttl product_title">{name}</p></a>
                <p class="ancillary_info"><a href="/circle/index.php?circle_id=1" title="サークル">サークル</a></p>
                <p class="item-state">{state}</p><p class="item-price">{price}</p></div></li>"""

        rows, message = self.rows(
            f"{MELON}/tags/index.php?tag=c109-new-arrival",
            f"""<title>C109同人超新刊特集 - メロンブックス</title><h1 class="page-header">C109同人超新刊特集</h1><div class="item-list"><ul>
            {card('4032433', 'イラスト集2【メロン限定特典付】', '&yen;1,430', '<div class="privilege_title">A4クリアファイル</div>')}
            {card('3878413', '第1巻 完全生産限定版 Blu-ray', '&yen;23,100', label='''<a class="pop_link"
                href="/tags/index.php?tag=av"><p class='item-ttl pop'>当選確率2倍対象商品</p></a>''')}
            {card('3995687', '六分街事情1', '<span class="org-price">&yen;770</span><span>&yen;539</span>')}
            {card('38642', 'ダンボール(10枚セット)', '&yen;1,430', state='売り切れ')}</ul></div>""",
        )
        self.assertEqual(
            [(row["name"], row["unit_cost"]) for row in rows],
            [
                ("イラスト集2【メロン限定特典付】", 1430.0),
                ("第1巻 完全生産限定版 Blu-ray", 23100.0),
                ("六分街事情1", 539.0),
                ("ダンボール(10枚セット)", 1430.0),
            ],
        )
        self.assertEqual(rows[0]["source_url"], f"{MELON}/detail/detail.php?product_id=4032433")
        self.assertEqual(rows[0]["image_url"], "https://melonbooks.akamaized.net/resize_image.php?image=4032433.jpg")
        self.assertIn("1 件标着已售完", message)

    def test_age_check_is_left_to_the_user(self) -> None:
        url = f"{MELON}/detail/detail.php?product_id=4000000"
        html = f"""<title>作品名 通販 - メロンブックス</title><meta property="og:url" content="{url}">
            <meta property="og:image" content="https://melonbooks.akamaized.net/resize_image.php?image=1.jpg">
            <h2 class="g-header_logo"><a href="/"></a></h2><div class="page-header"><h2>年齢認証</h2></div>
            <p>ここから先は年齢制限のかかっている作品を取り扱うページとなります。</p>
            <a href="/detail/detail.php?product_id=4000000&amp;adult_view=1">表示する</a>"""
        with self.assertRaisesRegex(ValueError, "确认年龄（R18）.*粘贴到抓取框"):
            scrape(url, {url: html})
        with self.assertRaisesRegex(ValueError, "粘贴的是年龄确认页"):
            paste(html)
        # 普通商品页里藏着的确认框不算
        got = self.one(url, f"<h1>作品名</h1><p class='price'>¥550（税込）</p>{html}")
        self.assertEqual((got["name"], got["unit_cost"]), ("作品名", 550.0))


class DollfieTests(FrozenDateTests):
    def test_product_page(self) -> None:
        name, code = "想いでの街、原宿 アニバーサリードレス・白姫 2026 Ver.", "4518992460833"
        html = f"""<title>{name} | ボークス公式 ドルフィーオンラインストア</title>
            <meta property="og:image" content="{VOLKS}/client_info/VOLKS/itemimage/{code}/{code}_a.jpg">
            <meta property="og:type" content="product"><meta property="og:url" content="{VOLKS}/category/D_FASHION/{code}.html">
            <script type="application/ld+json">{{"@type":"Product","name":"{name}","sku":"{code}","offers":{{"@type":"Offer",
            "url":"{VOLKS}/item/{code}.html","priceCurrency":"JPY","price":"18700"}}}}</script>
            <p>COMING SOON</p><h1>{name}</h1><p>18,700円（税込）</p><p>本体価格：17,000円</p>
            <p>発売日： 2027年 01月 16日</p><p>10:00</p><p>対応サイズ</p><p>SD、SDB、SD13、SDGr</p>
            <h2>こちらもいかが？</h2><a href="{VOLKS}/item/4518992410654.html">SD レース付きソックス（白）</a><p>1,650円（税込）</p>"""
        # 同一商品从哪个分类点进去，链接都写成一种
        for link in (f"{VOLKS}/category/D_FASHION/{code}.html", f"{VOLKS}/item/{code}.html"):
            got = self.one(link, html)
            self.assertEqual((got["name"], got["unit_cost"], got["barcode"]), (name, 18700.0, code))
            self.assertEqual((got["release_date"], got["expected_ship_at"]), ("2027-01-16", "2027-01"))
            self.assertEqual(got["source_url"], f"{VOLKS}/item/{code}.html")
            self.assertTrue(got["image_url"].endswith(f"/{code}_a.jpg"))

    def test_category_page(self) -> None:
        def item(code: str, name: str, price: str, state: str) -> str:
            link = f"{VOLKS}/category/D_FASHION/{code}.html"
            return f"""<li><div class="img"><a href="{link}"><img src="/client_info/VOLKS/itemimage/{code}/{code}_thum.jpg"
                alt="{name}"></a></div><p class="icon"><img src="/client_info/VOLKS/view/userweb/images/icon_store_ja_small.png"
                alt="店舗受取可能"></p><p><a href="{link}">{name}</a></p><p>{price}円（税込）</p><p>{state}</p></li>"""

        for path in ("D_FASHION/", "D_FASHION.html"):
            rows, message = self.rows(
                f"{VOLKS}/category/{path}",
                f"""<title>ファッション | ボークス公式 ドルフィーオンラインストア</title><h1>ファッション</h1><ul class="item_list">
                {item('4518992460833', '想いでの街、原宿 アニバーサリードレス・白姫 2026 Ver.', '18,700', '準備中')}
                {item('2300000106312', '番傘', '1,540', '商品入荷待ち')}
                {item('2300000166408', 'VOLKS NEWS Vol.114（GLOBAL会員様0円販売）', '0', '')}
                {item('4518992459592', '花色夢幻少女（赤彼岸花）・ミニ', '11,000', '完売しました')}</ul>""",
            )
            self.assertEqual(
                [(row["name"], row["unit_cost"], row["barcode"]) for row in rows],
                [
                    ("想いでの街、原宿 アニバーサリードレス・白姫 2026 Ver.", 18700.0, "4518992460833"),
                    # 23 开头的是店里自己的编号，不是条码
                    ("番傘", 1540.0, ""),
                    ("VOLKS NEWS Vol.114（GLOBAL会員様0円販売）", None, ""),
                    ("花色夢幻少女（赤彼岸花）・ミニ", 11000.0, "4518992459592"),
                ],
            )
            self.assertEqual(rows[1]["source_url"], f"{VOLKS}/item/2300000106312.html")
            self.assertIn("2 件标着已售完", message)


if __name__ == "__main__":
    unittest.main()
