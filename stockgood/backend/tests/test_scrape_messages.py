from __future__ import annotations

"""When nothing can be scraped, the message says why and what to do next."""

import unittest

import httpx
from fake_web import paste, scrape

from app.scrapers.page_status import clean_link, refusal_message

PRODUCT = "https://amnibus.com/products/detail/138665"
FILLER = "<p>" + "ショップからのお知らせです。" * 10 + "</p>"


class ScrapeMessageTests(unittest.TestCase):
    def fails(self, pattern: str, url: str, pages: dict) -> None:
        with self.assertRaisesRegex(ValueError, pattern):
            scrape(url, pages)

    def test_link_is_taken_out_of_the_line(self) -> None:
        self.assertEqual(clean_link(" wego.jp/products/a#x "), "https://wego.jp/products/a")
        self.assertEqual(clean_link("缶バッジ https://wego.jp/products/a"), "https://wego.jp/products/a")

    def test_text_that_is_not_a_link(self) -> None:
        for text in (
            "S.H.Figuarts 孫悟空 - 4573102661234",
            "location:location.pathname",
            'data-src="a.jpg" alt="x"',
            "https://缶バッジ",
            "http://127.0.0.1:8000/api/items",
            "http://localhost/",
        ):
            with self.subTest(text), self.assertRaisesRegex(ValueError, "不是商品链接"):
                clean_link(text)
        with self.assertRaisesRegex(ValueError, "几个链接"):
            clean_link("https://a.jp/1 https://a.jp/2")

    def test_shop_refuses_or_product_is_gone(self) -> None:
        self.fails("不存在了（404）", PRODUCT, {PRODUCT: 404})
        self.fails(r"拒绝了自动抓取（403）。请用浏览器打开", PRODUCT, {PRODUCT: 403})
        self.fails("太频繁（429）", PRODUCT, {PRODUCT: 429})
        self.fails("要排队或通过机器人检查", PRODUCT, {PRODUCT: 202})
        self.fails("暂时出错（500）", PRODUCT, {PRODUCT: 500})

    def test_product_link_that_lands_on_the_home_page(self) -> None:
        home = "https://amnibus.com/"
        pages = {
            PRODUCT: httpx.Response(302, headers={"location": home}),
            home: f"<title>AMNIBUS</title>{FILLER}",
        }
        self.fails("没有打开这个页面，转到了 https://amnibus.com/", PRODUCT, pages)

    def test_shop_that_closed_lands_on_the_platform_home_page(self) -> None:
        shop, platform = "https://closed.thebase.in/", "https://thebase.com/"
        pages = {
            shop: httpx.Response(302, headers={"location": platform}),
            platform: f"<title>BASE</title>{FILLER}",
        }
        self.fails("店铺已关闭、搬走", shop, pages)

    def test_waiting_room_is_recognised_but_product_text_is_not(self) -> None:
        def message(html: str) -> str:
            return refusal_message(PRODUCT, status=200, final_url=PRODUCT, html=html)

        self.assertIn("要排队", message("<title>Just a moment...</title>"))
        self.assertIn("要排队", message("<p>ただいまアクセスが集中しています</p>"))
        self.assertIn("要排队", message("<div>Powered and protected by</div><a>Privacy</a>"))
        self.assertEqual(message(f"<title>ROBOT魂 缶バッジ</title>{FILLER}"), "")
        self.assertEqual(
            message(f"<title>缶バッジ</title><p>アクセスが集中して遅れる場合があります</p>{FILLER * 3}"), ""
        )

    def test_pages_without_products(self) -> None:
        cart = "https://karaokemanekineko-onlineshop.com/shop/cart/cart.aspx?rules=141"
        self.fails("购物车、会员或订单页", cart, {})
        about = "https://amnibus.com/about"
        self.fails("不是商品页，源代码里也没有商品列表", about, {about: f"<title>会社概要</title>{FILLER}"})
        spa = "https://edith-online.com/products"
        self.fails("靠脚本加载.*Copy outerHTML", spa, {spa: '<div id="__nuxt"></div><script>1</script>'})
        # 只有一段脚本，网页要靠它再取一次。「查看网页源代码」看到的也是这个
        shell = "https://p-bandai.jp/item/item-1000252452/"
        self.fails("靠脚本加载.*Copy outerHTML", shell, {shell: "<script>sendXhr()</script>"})

    def test_pasted_order_page_of_an_unknown_shop_is_not_read_as_a_product(self) -> None:
        html = f"<html><title>注文履歴</title><body><h1>注文履歴</h1><p>1,000円</p>{FILLER}</body></html>"
        with self.assertRaisesRegex(ValueError, "看起来是订单页"):
            paste(html)

    def test_pasted_product_pages_are_not_taken_for_order_pages(self) -> None:
        # EC-CUBE 的商品页有 ec-imageGrid、店名和价格，说明里还提到注文番号
        eeo = """<html><link rel="canonical" href="https://eeo.today/store/101/products/detail/320739">
            <title>缶バッジ</title><h1>缶バッジ</h1><p class="price">￥550(税込)</p>
            <div class="ec-imageGrid"><a href="/store/101/products/detail/1">関連商品</a></div>
            <p>納品書に記載されるご注文番号は1件分のみとなります。</p></html>"""
        self.assertEqual([p["name"] for p in paste(eeo)["products"]], ["缶バッジ"])
        # BASE 店铺首页的商品格子和订单页用同样的 class
        cards = "".join(
            f'<li><a href="https://shop.chara-pic.com/items/{n}"><div class="itemList__title">{name} ¥{price}</div></a></li>'
            for n, name, price in ((156112052, "缶バッジ", 550), (156112053, "アクリルスタンド", 1800))
        )
        base = f'<html><script src="https://static.thebase.in/a.js"></script><ul>{cards}</ul></html>'
        self.assertEqual([p["unit_cost"] for p in paste(base)["products"]], [550.0, 1800.0])

    def test_pasted_page_that_shows_no_product(self) -> None:
        for html in (
            # 网址和价格都没有，剩下的只是网页标题
            f"<html><title>買い物かご</title><body>{FILLER}</body></html>",
            # 首页上的金额不是哪个商品的价格
            f'<html><link rel="canonical" href="https://www.nekobu.com/"><h1>猫部</h1><p>3,739円</p>{FILLER}</html>',
        ):
            with self.subTest(html[:60]), self.assertRaisesRegex(ValueError, "没有认出商品"):
                paste(html)

    def test_pasted_security_check_page(self) -> None:
        for html in (
            "<html><title>请稍候…</title><h1>www.amiami.jp</h1><p>正在进行安全验证</p></html>",
            f"<html><title>Just a moment...</title><body>{FILLER}</body></html>",
        ):
            with self.subTest(html[:40]), self.assertRaisesRegex(ValueError, "排队或安全检查页面.*再复制一次"):
                paste(html)

    def test_page_translated_by_the_browser(self) -> None:
        cards = "".join(
            f'<li><a href="https://p-bandai.jp/item/item-{n}/">变身腰带 {n}</a><p>3,960日元</p></li>' for n in (1, 2)
        )
        with self.assertRaisesRegex(ValueError, "被浏览器翻译过.*关掉浏览器的翻译"):
            paste(f'<html class="translated-ltr" lang="zh-CN"><ul>{cards}</ul>{FILLER}</html>')
        page = f"""<html><link rel="canonical" href="{PRODUCT}"><h1 _msthash="1">徽章</h1>
            <p class="price">550円(税込)</p></html>"""
        self.assertIn("品名可能不是原文", paste(page)["message"])


if __name__ == "__main__":
    unittest.main()
