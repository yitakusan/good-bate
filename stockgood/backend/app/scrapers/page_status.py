"""抓不到商品时说清楚原因：不是链接、已下架、被拒绝、要排队、网站故障或维护、不是商品页。

店铺拒绝自动访问时不绕过，只请用户改用「粘贴网页源代码」。每条提示都写明下一步怎么做。
"""

from __future__ import annotations

import html as html_lib
import re
from urllib.parse import urlparse

from bs4 import BeautifulSoup

from app.scrapers.product_links import is_product_link, product_id_in_link, shop_host

PASTE_HINT = "用浏览器打开这个页面，右键「查看网页源代码」，全选复制后粘贴到抓取框。"
ELEMENTS_HINT = (
    "在浏览器里按 F12，在 Elements 里右键最上面的 <html>，"
    "选 Copy → Copy outerHTML，再粘贴到抓取框。"
)
TRANSLATED_HINT = "请关掉浏览器的翻译，再复制一次。"

_LINK_RE = re.compile(r"https?://\S+", re.I)
_HOST_RE = re.compile(r"(?:[\w-]+\.)+[a-z]{2,}", re.I)
_WAITING_HOSTS = (".queue-it.net",)
_WAITING_RE = re.compile(
    r"captcha|just a moment|robot check|混み(?:あ|合)って|混雑して|アクセスが集中"
    r"|请稍候|安全验证|しばらくお待ちください|powered and protected by",
    re.I,
)
# 整个网站暂停的公告。「メンテナンス」也是商品分类（人偶、模型的保养用品），所以只认公告的说法
_CLOSED_RE = re.compile(
    r"メンテナンス(?:の?実施)?中(?:です|につき|の(?:ため|為)|(?=[\s。、,!！】]|$))"
    r"|メンテナンス(?:を(?:行|おこな|実施し)って|の(?:ため|為)[、,\s])"
    r"|(?:サイト|ショップ|ストア|サービス)[^。]{0,8}(?:一時|臨時)[^。]{0,3}(?:停止|休止|閉鎖|中断)"
    r"|(?:under|down for|undergoing|scheduled)\s+maintenance",
    re.I,
)
# 正文里的「メンテナンスのお知らせ」可能只是一条新闻的链接，写在标题里才是公告
_CLOSED_TITLE_RE = re.compile(r"メンテナンス(?:中|の?実施)?(?:の?お知らせ|モード)")
# 平时的页面都有购物车；维护公告上没有
_CART_RE = re.compile(r"カート|かご|カゴ|\bcart\b", re.I)
_HIDDEN_RE = re.compile(
    r"<!--.*?-->|<(script|style|noscript|template|head)\b.*?</\1\s*>", re.S | re.I
)
_TITLE_RE = re.compile(r"<title[^>]*>(.*?)</title>", re.I | re.S)
# ecbeing 的店：商品撤下后网址还在，页面上只剩这句话和全店的菜单
_GONE_RE = re.compile(r"ご指定の商品は販売終了か、ただ今お取扱いできない商品です")
# 「404小隊」是少女前线的队名，单独一个 404 不算
_MISSING_TITLE_RE = re.compile(
    r"^\s*404\s*(?:[｜|:-]|not\s*found|エラー|$)|^\s*not\s*found|(?:ページ|商品)[がはを][^。]{0,12}見つかりません",
    re.I,
)
_AGE_CHECK_RE = re.compile(r"年齢(?:認証|確認)")
_MEMBER_PATH_RE = re.compile(
    r"/(?:cart|mypage|login|checkouts?|account|orders?|order_?history|customer)(?:[/._]|$)", re.I
)
_ORDER_HEADING_RE = re.compile(r"注文履歴|購入履歴|注文詳細|ご?注文内容|注文番号|注文情報")
# WOVN.io：网站自己按浏览器语言翻译（プレミアムバンダイ），原文留在注释和 data- 属性里
_WOVN_TEXT_RE = re.compile(r"<!--wovn-src:(.*?)-->[^<]*", re.S)
_WOVN_ATTR_RE = re.compile(
    r"\s([\w-]+)=\"[^\"<>]*\"([^<>]*?)\sdata-wovn-src:-original-\1=\"([^\"]*)\""
)
# Edge、Chrome 自带的翻译，原文已经不在页面里
_BROWSER_TRANSLATED_RE = re.compile(
    r"_istranslated=|_msthash=|<html[^>]*class=[\"'][^\"'>]*\btranslated-(?:ltr|rtl)\b", re.I
)


def is_site_address(url: str) -> bool:
    """网址用的是正常域名。抓取接口对顾客公开，不能让人借它打开 localhost 或内网 IP。"""
    try:
        return bool(_HOST_RE.fullmatch(urlparse(url).hostname or ""))
    except ValueError:
        return False


def clean_link(text: str) -> str:
    """用户填的一行 → 网址。网址前后带了别的字时只取网址；没有网址时报错。"""
    raw = (text or "").strip()
    links = _LINK_RE.findall(raw)
    if len(links) > 1:
        raise ValueError("这一行里有几个链接。请每行只放一个。")
    url = links[0] if links else f"https://{raw}"
    if re.search(r"\s", url) or not is_site_address(url):
        raise ValueError(
            f"这不是商品链接：{raw[:60]}。每行放一个以 https:// 开头的网址；"
            "整页源代码请直接粘贴到抓取框。"
        )
    return url.split("#")[0]


def undo_site_translation(html: str) -> str:
    """网站自己翻成中文的页面 → 还原成日文。没翻译过的原样返回。"""
    if "wovn-src:" not in html:
        return html
    html = _WOVN_TEXT_RE.sub(lambda m: html_lib.escape(m.group(1), quote=False), html)
    return _WOVN_ATTR_RE.sub(r' \1="\3"\2', html)


def is_browser_translated(html: str) -> bool:
    return bool(_BROWSER_TRANSLATED_RE.search(html or ""))


def age_check_message(url: str, soup: BeautifulSoup, *, pasted: bool) -> str:
    """整页只有「年齢認証」的页面（メロンブックス 的 R18 作品）。不代替用户确认；不是这种页面时返回空字符串。"""
    titles = soup.find_all("h1") or soup.find_all("h2")
    if not any(_AGE_CHECK_RE.fullmatch(tag.get_text(strip=True)) for tag in titles):
        return ""
    if pasted:
        return "粘贴的是年龄确认页。请在浏览器里确认年龄、看到商品以后，再复制一次。"
    return (
        f"{shop_host(url)} 的这一页要先确认年龄（R18）才看得到，自动抓取进不去。"
        "请用浏览器打开并确认年龄，看到商品以后右键「查看网页源代码」，全选复制后粘贴到抓取框。"
    )


def visible_text(html: str) -> str:
    """页面上看得到的字。脚本加载的空壳页、机器人检查页几乎是空的。"""
    text = re.sub(r"<[^>]+>", " ", _HIDDEN_RE.sub(" ", html or ""))
    return re.sub(r"\s+", " ", text).strip()


def is_waiting_page(html: str) -> bool:
    """排队页、机器人检查页。正文只看很短的页面：普通商品页的说明里也会提到「アクセスが集中して…」"""
    title = _TITLE_RE.search(html or "")
    text = visible_text(html)
    notice = (title.group(1) if title else "") + (text if len(text) < 400 else "")
    return bool(_WAITING_RE.search(notice))


def is_gone_page(html: str) -> bool:
    return bool(_GONE_RE.search(html or ""))


def is_closed_page(html: str) -> bool:
    """整个网站在维护，打开哪个商品都是同一张公告。标题就是公告，或整页只有几句话。

    商品页的横幅、说明里也会提到「メンテナンス」，但那样的页面有购物车，标题是品名。
    """
    text = visible_text(html)
    if _CART_RE.search(text):
        return False
    found = _TITLE_RE.search(html or "")
    title = found.group(1) if found else ""
    notice = f"{title} {text}" if len(text) < 400 else title
    return bool(_CLOSED_TITLE_RE.search(title) or _CLOSED_RE.search(notice))


def closed_message(url: str, *, pasted: bool = False) -> str:
    if pasted:
        return (
            "粘贴的是网站的维护公告，网站现在暂停开放，里面没有商品。"
            "请等网站恢复后，打开商品页再复制一次。"
        )
    return f"{shop_host(url)} 正在维护，网站暂停开放，现在看不到商品。请等网站恢复后再抓。"


def is_missing_page(html: str) -> bool:
    title = _TITLE_RE.search(html or "")
    return bool(title and _MISSING_TITLE_RE.search(title.group(1)))


def is_notice_page(html: str) -> bool:
    """「找不到页面」、排队页、验证页：上面的标题不是品名。"""
    return is_missing_page(html) or is_waiting_page(html)


def no_answer_message(url: str) -> str:
    return f"{shop_host(url)} 没有响应。请稍后再试，或先在浏览器确认网站能打开。"


def gone_message(url: str, detail: str = "") -> str:
    shop = shop_host(url)
    return (
        f"{f'{shop} 的' if shop else ''}这个页面不存在了{detail}，商品可能已下架，或链接不完整。"
        "请先在浏览器确认。"
    )


def refusal_message(url: str, *, status: int, final_url: str, html: str) -> str:
    """网页打不开或打开的不是要的那一页时的原因；正常时返回空字符串。"""
    shop = shop_host(url)
    waiting = shop_host(final_url).endswith(_WAITING_HOSTS) or is_waiting_page(html)
    if status in (404, 410):
        return gone_message(url, f"（{status}）")
    if status == 429:
        return f"{shop} 提示访问太频繁（429）。请过几分钟再抓。"
    if is_closed_page(html):
        return closed_message(url)
    if status in (202, 503) or waiting:
        return f"{shop} 现在要排队或通过机器人检查，自动抓取进不去。请稍后再试，或{PASTE_HINT}"
    if status in (401, 403):
        return f"{shop} 拒绝了自动抓取（{status}）。请{PASTE_HINT}"
    if status >= 500:
        return f"{shop} 网站暂时出错（{status}）。请稍后再试。"
    if status != 200:
        return f"{shop} 的页面打不开（{status}）。请{PASTE_HINT}"
    if left_requested_page(url, final_url):
        return (
            f"{shop} 没有打开这个页面，转到了 {final_url}。"
            "可能已下架，或店铺已关闭、搬走，请先在浏览器确认。"
        )
    return ""


def left_requested_page(url: str, final_url: str) -> bool:
    """要的是商品页，网站却转到了首页或别的页面；或者整家店转到了别的网站的首页。"""
    if is_product_link(final_url):
        return False
    if product_id_in_link(url):
        return True
    asked_home = not urlparse(url).path.strip("/")
    got_home = not urlparse(final_url).path.strip("/")
    return got_home and (not asked_home or shop_host(url) != shop_host(final_url))


def member_page_message(url: str) -> str:
    """购物车、会员、订单页要登录，自动抓取看不到。不是这类链接时返回空字符串。"""
    if is_product_link(url) or not _MEMBER_PATH_RE.search(urlparse(url).path):
        return ""
    return f"这是购物车、会员或订单页的链接，要登录才看得到内容，自动抓取进不去。请{PASTE_HINT}"


def looks_like_order_page(headings: str) -> bool:
    """标题写着「注文履歴」「ご注文内容」的页面。订单由各店的订单解析处理，不能当商品页读。"""
    return bool(_ORDER_HEADING_RE.search(headings))


def unreadable_message(url: str, html: str, *, pasted: bool) -> str:
    """页面拿到了，但里面没有商品。"""
    shop = shop_host(url) or "这个页面"
    if is_missing_page(html):
        return gone_message(url)
    if pasted and is_browser_translated(html):
        return f"这一页被浏览器翻译过，价格和品名都不是原文，认不出商品。{TRANSLATED_HINT}"
    if pasted and is_waiting_page(html):
        return "粘贴的是网站的排队或安全检查页面。请等浏览器里显示出商品，再复制一次。"
    if len(visible_text(html)) < 40:
        if pasted:
            return f"粘贴的源代码里没有商品内容，这个网站靠脚本加载。请{ELEMENTS_HINT}"
        # プレミアムバンダイ 也是这样：「查看网页源代码」看到的同样是空白页，只能从 Elements 复制
        return f"{shop} 的内容靠脚本加载，自动抓取读不到商品。请打开这个页面，{ELEMENTS_HINT}"
    if pasted:
        return (
            "粘贴的内容里没有认出商品。请确认复制的是商品页或列表页的整页源代码；"
            f"如果是，请{ELEMENTS_HINT}"
        )
    return (
        f"{shop} 的这个链接不是商品页，源代码里也没有商品列表。请换成单个商品的链接；"
        f"如果页面上看得到商品，请{ELEMENTS_HINT}"
    )
