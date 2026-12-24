from __future__ import annotations

"""Category, series and search pages give one row per product on that page."""

import json
import unittest

from fake_web import paste, scrape

GK = "https://www.store-gk.com"


def card(number: int, name: str, price: str, extra: str = "") -> str:
    link = f"/shopdetail/{number:012d}/ct269/page1/recommend/"
    return f"""<li><a href="{link}"><img src="/img/loading.gif" data-src="/itemimages/{number}.jpg"></a>
        <p class="name"><a href="{link}">{name}</a></p><p>{price}</p>{extra}</li>"""


def gk_page(*cards: str) -> str:
    return f"""<title>アークナイツ | GK Store</title>
        <nav><a href="/shopdetail/000000009001/">ナビの商品</a></nav>
        <ul class="item-list">{''.join(cards)}</ul>
        <ul class="recent-viewed">{card(8001, '最近見た商品A', '100円(税込)')}
        {card(8002, '最近見た商品B', '100円(税込)')}{card(8003, '最近見た商品C', '100円(税込)')}</ul>
        <footer>{card(7001, 'フッターの商品', '100円(税込)')}</footer>"""


class ListPageTests(unittest.TestCase):
    def test_every_product_of_the_list_and_nothing_around_it(self) -> None:
        url = f"{GK}/shopbrand/ct269/"
        html = gk_page(
            card(6105, "「2月下旬頃以降発送」缶バッジ エリカ", "500円(税抜) 550円(税込)"),
            card(6106, "アクリルスタンド", "1,650円(税込)", "<b>SOLD OUT</b>"),
            card(6107, "色紙コレクション", "近日公開"),
        )
        result = scrape(url, {url: html})
        rows = result["products"]
        self.assertEqual(
            [(row["name"], row["unit_cost"]) for row in rows],
            [("「2月下旬頃以降発送」缶バッジ エリカ", 550.0), ("アクリルスタンド", 1650.0), ("色紙コレクション", None)],
        )
        self.assertEqual(rows[0]["source_url"], f"{GK}/shopdetail/000000006105/")
        self.assertEqual(rows[0]["image_url"], f"{GK}/itemimages/6105.jpg")
        self.assertEqual(rows[0]["expected_ship_period"], "late")
        # 列表页的商品不默认勾选，也不把内部标记带出去
        self.assertTrue(all(row["needs_choice"] for row in rows))
        self.assertFalse(any("sold_out" in row for row in rows))
        self.assertIn("列表页读到 3 件（只含这一页）", result["message"])
        self.assertIn("1 件标着已售完，1 件没写价格", result["message"])
        self.assertIn("列表页没写 JAN", result["message"])

    def test_names_that_begin_like_a_label(self) -> None:
        url = f"{GK}/shopbrand/ct269/"
        html = gk_page(
            card(6105, "再販：ステンドグラス風アクリルパネル", "550円(税込)", "<p>予約受付中</p>"),
            card(6106, "New Part3 フチ子 旗のフチ子", "509円(税込)"),
            card(6107, "うちわ", "880円(税込)"),
        )
        rows = scrape(url, {url: html})["products"]
        self.assertEqual(
            [row["name"] for row in rows],
            ["再販：ステンドグラス風アクリルパネル", "New Part3 フチ子 旗のフチ子", "うちわ"],
        )

    def test_products_whose_name_is_not_in_the_source_are_counted(self) -> None:
        url = f"{GK}/shopbrand/ct269/"
        html = gk_page(
            card(6105, "缶バッジ エリカ", "550円(税込)"),
            card(6106, "タイムセール 20%OFF", "440円(税込)"),
            card(6107, "", "880円(税込)"),
        )
        result = scrape(url, {url: html})
        self.assertEqual([row["name"] for row in result["products"]], ["缶バッジ エリカ"])
        self.assertIn("列表页读到 1 件", result["message"])
        self.assertRegex(result["message"], "另有 2 件在源代码里没写品名，没有读.*Copy outerHTML")

    def test_eight_digit_product_numbers_are_not_barcodes(self) -> None:
        # 17500012 碰巧通过 JAN-8 的校验
        url = "https://www.hmv.co.jp/select/vinyl/list/"
        cards = "".join(
            f'<li><a href="https://www.hmv.co.jp/product/detail/{number}">{name}</a><p>5,500円(税込)</p></li>'
            for number, name in ((17500012, "Wings Over America"), (17416455, "Nevermind"))
        )
        result = scrape(url, {url: f"<ul>{cards}</ul>"})
        self.assertEqual([row["barcode"] for row in result["products"]], ["", ""])
        self.assertIn("列表页没写 JAN", result["message"])
        # 13 位的条码当商品编号的店照样读
        url = "https://jumpcs.shueisha.co.jp/shop/r/r20082/"
        cards = "".join(
            f'<li><a href="/shop/g/g{number}/">{name}</a><p>770円(税込)</p></li>'
            for number, name in ((4530430599066, "缶バッジ"), (4530430599363, "ジオラマフィギュア"))
        )
        rows = scrape(url, {url: f"<ul>{cards}</ul>"})["products"]
        self.assertEqual([row["barcode"] for row in rows], ["4530430599066", "4530430599363"])

    def test_pasted_list_page_without_its_address(self) -> None:
        html = gk_page(card(6105, "缶バッジ エリカ", "550円(税込)"), card(6106, "アクリルスタンド", "1,650円(税込)"))
        html = html.replace('href="/', f'href="{GK}/').replace('data-src="/', f'data-src="{GK}/')
        rows = paste(f"<html><body>{html}</body></html>")["products"]
        self.assertEqual([row["shop"] for row in rows], ["store-gk.com", "store-gk.com"])
        self.assertEqual(rows[1]["source_url"], f"{GK}/shopdetail/000000006106/")

    def test_pasted_makeshop_list_with_relative_links_is_known_by_its_image_server(self) -> None:
        html = gk_page(card(6105, "缶バッジ エリカ", "550円(税込)"), card(6106, "アクリルスタンド", "1,650円(税込)"))
        html = html.replace("GK Store", "THEキャラSHOP").replace(
            'data-src="/', 'data-src="https://makeshop-multi-images.akamaized.net/thechara55/'
        )
        rows = paste(f"<html><body>{html}</body></html>")["products"]
        self.assertEqual({row["shop"] for row in rows}, {"the-chara.com"})
        self.assertEqual(rows[0]["source_url"], "https://www.the-chara.com/shopdetail/000000006105/")
        # 认不出是哪家店时，补不全的链接不留
        rows = paste(f"<html><body>{html.replace('thechara55', 'other')}</body></html>")["products"]
        self.assertEqual([(row["shop"], row["source_url"]) for row in rows], [("", ""), ("", "")])

    def test_sale_price_not_the_struck_out_one(self) -> None:
        url = "https://vvstore.jp/products/list?sale[]=1"
        cards = "".join(
            f'''<li><a href="https://vvstore.jp/products/detail/{number}"><p class="name">{name}</p></a>
            <p class="original_price">￥{old}<span>(税込)</span></p><p class="item_price sale">￥{now}<span>(税込)</span></p></li>'''
            for number, name, old, now in ((5031870, "キャラスタンド", "1,800", "900"), (5031884, "ネームバッジ", "1,100", "550"))
        )
        rows = scrape(url, {url: f"<ul>{cards}</ul>"})["products"]
        self.assertEqual([row["unit_cost"] for row in rows], [900.0, 550.0])

    def test_a_date_alone_on_the_card_is_the_release_date(self) -> None:
        url = "https://store.kadokawa.co.jp/shop/r/r0101/"
        cards = "".join(
            f'''<li><a href="/shop/g/g{number}/">{name}</a><p>予約受付中</p><p>{date}</p><p>4,950 円</p></li>'''
            for number, name, date in (
                (322607000683, "U35画集", "2099年2月19日"),
                (322609002322, "藍渓鎮 (6)", "2099年02月27日発売"),
                (322600000001, "定期購読 １年", "--"),
            )
        )
        rows = scrape(url, {url: f"<ul>{cards}</ul>"})["products"]
        self.assertEqual([row["release_date"] for row in rows], ["2099-02-19", "2099-02-27", None])

    def test_product_page_with_related_products_stays_one_product(self) -> None:
        url = f"{GK}/shopdetail/000000006105/"
        html = f"""<div id="itemInfo"><h2>缶バッジ エリカ</h2>
            <table><tr id="M_usualValue"><td>価格 : 550円（税抜500円）</td></tr></table></div>
            <h3>おすすめ商品</h3>{gk_page(card(1, 'おすすめA', '100円(税込)'), card(2, 'おすすめB', '200円(税込)'))}"""
        rows = scrape(url, {url: html})["products"]
        self.assertEqual([(row["name"], row["unit_cost"]) for row in rows], [("缶バッジ エリカ", 550.0)])

    def test_yahoo_series_page_lists_its_items(self) -> None:
        shop = "https://store.shopping.yahoo.co.jp/sweets-paradise"
        items = [("a1", "缶バッジ A", 550), ("a2", "缶バッジ B", 660)]
        ld = {
            "@type": "ItemList",
            "itemListElement": [
                {"item": {"@type": "Product", "name": name, "url": f"{shop}/{code}.html", "offers": {"price": price}}}
                for code, name, price in items
            ],
        }
        cards = "".join(
            f'<li><a href="{shop}/{code}.html">{name}</a><p>{price}円</p></li>' for code, name, price in items
        )
        url = f"{shop}/cafe.html"
        html = f'<h1>コラボカフェ</h1><script type="application/ld+json">{json.dumps(ld)}</script><ul>{cards}</ul>'
        rows = scrape(url, {url: html})["products"]
        self.assertEqual([(row["name"], row["unit_cost"]) for row in rows], [("缶バッジ A", 550.0), ("缶バッジ B", 660.0)])
        self.assertEqual({row["shop"] for row in rows}, {"sweets-paradise"})


if __name__ == "__main__":
    unittest.main()
