# FEATURE: ORDER_IMPORT — 抓取商品链接实现原理与解析

本文记录 **当前代码实际行为** (v0.21.0), 不是规划。站点级 DOM 样例仍以 `backend/app/scrapers/templates/` 为准; 调用链地图见 `docs/CODE_INDEX.md` 的 `FEATURE: ORDER_IMPORT`。

抓取只做预览, **不写库存**。写入发生在员工点「导入为一笔订单」之后 (`POST /api/orders`)。测试写操作只用影子库。

---

## 1. 要解决什么

员工 (主界面 Tab「抓取」) 或顾客 (`/apply`) 把日本网店的 **商品 URL、整页 HTML、Elements 片段、Network JSON** 贴进同一输入框, 系统解析成统一货品清单, 勾选后导入成订单明细。

两类输入:

| 模式 | 何时用 | 后端入口 |
|------|--------|----------|
| URL 抓取 | 服务端能直接打开的商品页、列表页 (分类 / 作品 / 搜索结果)、Shopify 店铺和系列 | `scrape_url` |
| 粘贴解析 | 要登录的注文页; 拒绝自动访问的店的商品页和列表页 | `scrape_html_document` |

前端用 `looksLikeHtmlOrJsonPaste` 决定走哪条; 后端 `POST /api/scrape` 看有没有 `html` 字段。商品页和列表页不管从哪条进来, 都由 `scrapers/page.py` 读, 结果一样。

---

## 2. 端到端流程

```text
输入框 (URL 列表 或 HTML/JSON)
        |
        +-- looksLikeHtmlOrJsonPaste? --是--> POST { html } --> scrape_html_document
        |                                    (先认订单页和 JSON, 都不是再读商品页、列表页)
        +-- 否: splitScrapeLines 挑出网址 --> 间隔等待 --> POST { url } --> scrape_url
                                    (站点专用接口, 再 Shopify 接口, 再读商品页、列表页)
        |
        v
ScrapeResult { products[], order_ref, shipping_fee, order_total, message }
        |
        v
appendScrapeProducts  (同一款去重 / 回填 JAN, 累加到清单; needs_choice 的行不自动勾选)
        |
        v
勾选 + 改数量/单价/条码 + 共用注文番号/运费/汇率
        |
        v
POST /api/orders  (一笔订单 + 多行明细; 状态 ordered)
```

公开入口同样引擎: `POST /api/public/scrape` (有频率限制), 顾客勾选后走申请单, 不直接写库存。

---

## 3. 前端

| 文件 | 职责 |
|------|------|
| `frontend/src/App.tsx` | Tab「抓取」: `onScrape` / `appendScrapeProducts` / `onBatchCreate` |
| `frontend/src/ApplyPage.tsx` | `/apply` 同样识别粘贴并调用公开抓取 |
| `frontend/src/scrapePaste.ts` | 粘贴识别、`splitScrapeLines`、`scrapeProductMatchKey`、`mergeScrapeProducts`、各店说明 `SCRAPE_SITE_GUIDE` |
| `frontend/src/scrapeDelay.ts` | 批量 URL 间隔: 一般 350ms; HMV / Bic Camera 1500ms; 失败再加 1000ms。`retryWhenRateLimited`: 公开接口说要等几秒就等完再抓, 最多 5 次 |
| `frontend/src/api.ts` | `scrapeUrl(url, html?)` → `POST /api/scrape`; `publicScrapeUrl` → 公开接口。报错时带上 `retryAfter` |

### 3.1 何时当成「解析 HTML」而不是批量 URL

`looksLikeHtmlOrJsonPaste` 为真时, 按钮文案变成「解析 HTML」, 整段发给后端 `html` (不到 80 字的不算):

1. 以 `{` 或 `[{` 开头: &mall / Yostar / STORES 的 Network JSON
2. 整页 HTML (`<!DOCTYPE html>` / `<html` / 同时有 `<head` `<body` `og:title`)
3. Elements 片段: `order-history-list` / `order-history-product` / `mallSkuId=` + 数量
4. 以 `<` 开头的较长 HTML 片段
5. 从源代码中间开始复制的: 开头不是标签, 但前 12000 字里有 5 个以上结束标签

误把 `https://` 粘在 HTML 前面时, `normalizeHtmlPaste` 会剥掉, 避免 `Invalid IPv6 URL`。

### 3.2 批量 URL

`splitScrapeLines` 逐行找网址:

- 前后带了序号、品名也能挑出来; 两个链接之间漏了换行时, 在下一个 `https://` 断开; 去重
- 没写 `https://` 的, 整行都得是网址才算
- 没有网址的行 (例如「品名 - JAN」) 不发请求, 抓完后提示是哪几行。以前会被当成网址发给后端, 报 502
- HTML 粘贴不会被拆成 URL

抓取 Tab 抓完后, **没抓到的链接和不是链接的行留在输入框里**, 抓到的清掉。只抓一个链接时直接显示后端的 `message`。

### 3.3 清单合并与 JAN 回填

`mergeScrapeProducts` 分两步。先用 `scrapeProductMatchKey` 看是不是同一个商品页:

- 键 = `域名#商品编号`。编号取自参数 `sku` / `pid` / `product_id` / `scode` / `gcode`, 或路径 (`PRODUCT_ID_PATHS`, 每种写法旁边注明是哪些店)。所以同一商品从分类页、推荐栏点进去, 链接尾巴不同也算同一个
- 取不到编号时用 `域名+路径?参数` (去掉 utm 这类来源参数); 没有链接时用品名
- 两个域名是同一家店的, 统一成一个 (`SAME_SHOP`): a.sofmap.com / sofmap.com, medicos-e.net / medicos-e-shop.net, shop.starfolio.co.jp / shop.yostar.co.jp; `*.stores.jp` 都算 stores.jp

再用 `isSameStyle` 看是不是同一款, 因为几个款式常常共用一个链接:

1. 两边链接都带 `?variant=` (Shopify) 或 `?did=` (ZOZO): 参数相同才是同一款
2. 否则比品名, 忽略空格、括号、横线、斜杠: 订单页「品名 (白 / M)」= 商品页「品名 - 白 / M」
3. 品名不同, 但清单里和新抓到的都只有这一行, 而且不是两行都来自订单页: 当成同一款

同一款已在清单中: **不新增行**; 若旧行没有条码、新抓取有 JAN, 则回填 `barcode`。这是「先贴注文 HTML、再贴商品页补 JAN」的实现。

新行默认勾选; `needs_choice=true` 的 (列表页上的商品、同一商品的几个款式) **不自动勾选**, 由用户自己挑, 提示里会写有几条。数量优先用解析出的 `qty`; 单价写入可编辑框。

### 3.4 导入

`onBatchCreate` 调用 `createOrder` (`POST /api/orders`), 不是注释里写的 `createItemsBatch`。

- 共用注文番号: 输入框, 或解析得到的 `order_ref`; 都空则 `SCRAPE-YYYY-MM-DD`
- 运费 JPY: 解析结果或手填
- 下单汇率: 手填, 须 > 0
- 勾选行带上数量 / 单价 / 条码 / 预计发货

`POST /api/items/batch` (`create_items_batch`) 仍存在: 按 `order_ref` 分组建单; 抓取 Tab **当前未调用**。

---

## 4. API 与统一字段

| 方法 | 权限 | 行为 |
|------|------|------|
| `POST /api/scrape` | warehouse | `html` 非空 → `scrape_html_document`; 否则 `scrape_url` |
| `POST /api/public/scrape` | 公开, 30 次 / 60s | 同上引擎。超过时返回 429, `Retry-After` 是还要等几秒, `/apply` 会等完自动继续 |
| `POST /api/orders` | warehouse | 抓取 Tab 实际导入 |

请求 `ScrapeRequest`: `url` 与 `html` 至少一项。

响应 `ScrapeResult`:

```text
kind: "list"          # 永远是列表, 单件也包一层, 方便批量 UI
products: ScrapeProduct[]
message: str          # 给人看的解析摘要, 没读到的项也写在这里
order_ref: str        # 注文番号 (能解析到才有)
shipping_fee: float?  # 运费 JPY
order_total: float?   # 订单合计 (导入时不强制使用)
```

`ScrapeProduct`:

| 字段 | 含义 |
|------|------|
| `name` | 品名 (必要) |
| `shop` | 店名/域名; ZOZO 常为 `zozo.jp/{shop-slug}`。和订单解析用同一个写法 (`preview._SHOP_NAMES`) |
| `unit_cost` | 进货单价 JPY (税込口径以各站为准) |
| `image_url` | 主图 |
| `source_url` | 商品页 URL (匹配键、补 JAN 都靠它)。来源、分类、翻页这些尾巴已去掉 (`product_links.clean_product_url`) |
| `ip` | `IpNormalizer` 从品名、品牌、分类、说明猜作品 IP |
| `barcode` | JAN/EAN (校验位通过才写入) |
| `qty` | 订单行数量; 商品页和列表页留空, 前端靠它分清是不是订单行 |
| `release_date` | 原始发售/配送文案 (如 `2026-07-上旬`) |
| `expected_ship_at` | 映射后的 `YYYY-MM`。商品页、列表页上已经过去的月份不填, 否则新订单一建就显示「已过」 |
| `expected_ship_period` | `early` / `mid` / `late` |
| `needs_choice` | 列表页上的商品、同一商品的几个款式为 true: 进清单, 但不自动勾选 |

内部组装走 `preview._product_dict`: 缺 `ip` 时用 `IpNormalizer`; `release_date` 经 `map_release_to_expected_ship` 拆成预计发货年月与上中下旬。

返回前由 `services/product_catalog.py` 的 `apply_catalog` 用商品库补空字段, 再把结果记进商品库 (表 `product_catalog`)。所以 **调用 `/api/scrape` 会写库**, 试抓请直接调用 `scrape_url` 并把 `STOCKGOOD_DATABASE_PATH` 指到临时文件。Shopify 每个款式各记一条; 订单页只有不带款式的链接时, 按款式名对上才补条码, 对不上就留空。

---

## 5. URL 抓取: `scrape_url`

实现: `backend/app/scrapers/preview.py` 的 `_scrape_link`。先由 `page_status.clean_link` 从这一行里取出网址, 补 https、去掉 hash; 不是网址 (包括 localhost 和 IP) 时直接报错, 不发请求。然后 **按下面顺序短路**, 命中即返回。

### 5.1 站点专用 (httpx 往往过不了墙, 或网页是空壳)

1. **Yostar / StarFolio** `/products/detail/{id}`  
   不抓 HTML, 调 `POST /ecshop-api/api/v1/product/detail` (`product_id` 为 int)。价取 `sku[].price`。

2. **要登录的页面**: 链接是购物车、会员、订单页时, 直接提示改贴源代码。

3. **ufotable** `/product/detail/{id}`: 调网站自己的公开商品接口 (`ufotable.py`)。

### 5.2 Shopify 接口

已知不是 Shopify 的店 (`product_links.is_known_shop`) 跳过这一步。

| 链接 | 接口 |
|------|------|
| `/` 或 `/products` | `/products.json?limit=50&page=1..5`, 最多 250 个商品 |
| `/products/{handle}`, `/collections/.../products/{handle}` | `/products/{handle}.json` |
| `/collections/{handle}` | `/collections/{handle}/products.json?limit=250` |

- 有几个款式时 **每款一行**: 各自的价格、条码、图片, 链接带 `?variant=`。链接里已经写了 `?variant=` 时只取那一款
- 系列接口不带条码: 逐个取商品详情补 JAN。先试 3 个, 有补到才继续, 最多 60 个, 没查的数量写在提示里
- 行数超过 300 时, 多款式的商品只列一行
- bushiroad-store.com 税抜价 × 1.1。bushiroad-store、shop.anique.jp、cocollabo 和 fumo-collection 的发货时间只写在网页上, 会再打开商品页补。JUMP SHOP 的発売日在标签里 (`20261225`)
- 接口没有时 (搜索结果页、专题页、下架的商品、不是 Shopify) 继续往下读网页

### 5.3 读网页: `page.open_page` + `page.read_whole_page`

请求头: 桌面 Chrome UA + `Accept-Language: ja,en;q=0.8,zh;q=0.7`。HMV / Bic Camera 最多 3 次、间隔递增。网站标的编码是 Shift_JIS / EUC-JP 时按带扩展字的版本解码, 否则「髙」「①」「Ⅱ」会变成乱码。读取规则见第 7 节。

`1999.co.jp` 的链接和 STORES 的商品链接常拒绝 httpx, 改用系统自带的 curl 打开 (`curl_fetch.py`, Windows: `curl.exe`), 同样带回状态码和最后到达的网址, 所以下架、拒绝、转到首页也按下表提示。

抓不到时写明原因和下一步 (`page_status.py`):

| 情况 | 提示 |
|------|------|
| 404 / 410 | 页面不存在了, 可能已下架 |
| 429 | 访问太频繁, 过几分钟再抓 |
| 整个网站的维护公告 (`is_closed_page`) | 网站暂停开放, 恢复后再抓。粘贴的也一样 |
| 202 / 503 / 等候页 / 验证页 | 要排队或通过机器人检查: 稍后再试, 或粘贴源代码 |
| 401 / 403 | 拒绝自动抓取: 粘贴源代码 |
| 其他 5xx | 网站暂时出错 |
| 商品链接转到了首页或别的页面 | 可能已下架, 或店铺已关闭、搬走 |
| 页面上几乎没有字 | 靠脚本加载: 从 Elements 复制整页 (用「查看网页源代码」看到的也是空壳) |
| 粘贴的是等候页或安全检查页 | 等浏览器里显示出商品, 再复制一次 |
| 状态码是 200, 内容却是「ページが見つかりません」「販売終了」 | 页面不存在了, 可能已下架 |
| 整页只有「年齢認証」(メロンブックス 的 R18 作品) | 不代替用户确认: 在浏览器里确认年龄, 看到商品后粘贴源代码 |
| 有内容但没有商品 | 不是商品页, 源代码里也没有商品列表 |

**店铺拒绝自动访问时不绕过**: 不给更多店加 curl, 不解验证码, 只提示粘贴源代码。

---

## 6. 粘贴解析: `scrape_html_document`

先还原网站自己做的翻译 (`undo_site_translation`): プレミアムバンダイ 用 WOVN.io 按浏览器语言把网页翻成中文, 原文留在 `<!--wovn-src:...-->` 和 `data-wovn-src:-original-*` 里。浏览器自带的翻译 (Edge、Chrome) 不留原文, 只能提醒关掉翻译再复制。

**顺序即优先级**: 先识别订单页/JSON, 避免注文 HTML 落到单品解析。缺 `ip` 时用品名补猜。识别条件必须是订单页独有的标记: 店名、价格、「注文番号」这几个字在商品页上也会出现。

| 顺序 | 识别 | 解析 |
|------|------|------|
| 1 | STORES Captcha | 直接报错 |
| 2 | STORES 購入詳細 HTML (`.order_history_item`) | 行小计 ÷ 数量 |
| 3 | STORES マイページ SPA 空壳 | 报错, 引导 Elements / Network JSON |
| 4 | STORES 注文 JSON (`/web/customers/orders/{id}`) | 同上口径 |
| 5 | STORES 商品页和列表页 | 交给 `page.read_pasted_page`, 与第 38 步相同 |
| 6 | Yostar ご注文履歴已渲染 HTML (`.delivery-item`) | 单价 `.price-single`，数量 xN；送料；不读邮件重复行 |
| 7 | Yostar `#app` SPA 空壳 | 报错 |
| 8 | Yostar 注文 JSON `/api/v1/order/detail` | 多行 |
| 9 | Yostar 商品 JSON `/api/v1/product/detail` | 单件或 sku |
| 10 | フェリシモ 注文詳細 | 多行 |
| 11 | vvstore ご注文履歴詳細 | 单价 × 数量文本 |
| 12 | sofmap お取引の詳細 | 图 URL 常带 JAN |
| 13 | MakeShop 注文履歴 (`storegk.py`): store-gk / THEキャラ / ツインクル / プリンセスカフェ / miraithings | 小计没标税込时单价 × 1.1, 标了 (ツインクル) 就不乘; 每件的发货时间从品名读; 多笔不合并订单号 |
| 14 | CyStore 購入履歴詳細 | 订单页通常无 JAN |
| 15 | ゲーマーズ 注文履歴 | 行金额是小计; 异步打开商品页取店舗予約用バーコード |
| 16 | アニメイト 注文履歴 | 行金额是小计; 跳过特典 |
| 17 | eeo ご注文履歴詳細 | 邮件正文商品コード可补 JAN |
| 18 | LAFARY Shopify 顾客注文 | 订单页通常无 JAN |
| 19 | MEDICOS 購入履歴詳細 | 邮件 BOXJAN 可补 JAN |
| 20 | &mall HTML 或 shop-order-skus JSON | 相同 SKU 合并; 不填运费 |
| 21 | ZOZO 注文内容の詳細 | 分色 `did` 分行 |
| 22 | ZOZO 注文履歴列表 | 报错, 要求打开详情 |
| 23 | ZOZO gone 文案 | 报下架 |
| 24 | amnibus.com historyCard | 税込单价; 无标价景品为 0; 多笔卡片不合并 |
| 25 | movic.jp / カドスト / TOHO 購入履歴詳細 | 行合计÷数量; 手数料不算运费; 列表页不解析; 13位商品代码校验后可作 JAN; 商品页补 /img/goods/L/ 主图 |
| 26 | Yahoo!ショッピング 注文履歴詳細 | 单价税込; 同链接不同规格不合并; 无 JAN |
| 27 | PONYCANYON STORE (canime.jp) 注文情報詳細 | 单价 / 数量; 页面上没有图、链接、JAN |
| 28 | EDITH ONLINE 注文履歴 | 有图, 没有链接和 JAN; 抓过商品页的由商品库补 |
| 29 | camos store 注文詳細 | 数量 / 単価 / 小計 / 送料 |
| 30 | HMV&BOOKS ご注文のまとめ | 页面上没有配送料和合计 |
| 31 | ホビーストック 注文内容 | 税込价格, 有图和商品链接 |
| 32 | WEGO 注文詳細 | Shopify 主题, 日文标签 |
| 33 | プレミアムバンダイ 注文詳細 | 多行 |
| 34 | 旧版 Shopify 主题的注文詳細 | 多行 |
| 35 | 新版 Shopify 顾客账户「注文アイテム」 | 单价取 `￥n/ユニット` (税込) |
| 36 | online.aniplex.co.jp 注文詳細 | 税込単価; 商品代码不是 JAN |
| 37 | BASE dynamic_receipts 购买确认 | 税込単価; 同链接不同规格不合并; 不读购买者与运单号 |
| 38 | **以上都不是** `page.read_pasted_page` | 按商品页或列表页读 (第 7 节), 和直接抓链接一样 |

订单行 (有 `qty`) 没读到发货时间时, 再从品名里找, 例如「【2027年2月発送】」。品名没写年份时取离今天最近的那一年。

规格写进品名时, 先看品名末尾是不是已经写着 (`styles.is_written`)。只看末尾, 而且字母要单独成词, 否则「T-SHIRT」的 S 码和 M 码会变成同名的两行, 导入时只剩一行。

第 38 步遇到 Shopify 的商品页、系列页时, 用页面里写的网址去商品接口取款式和条码, 取不到再读源代码。标题像订单页 (注文履歴、ご注文内容) 但前面都没认出来的, 报错, 不当商品页读。

都没有读到 → 422, 并写明原因。

---

## 7. 读商品页和列表页: `page.py`

链接抓取和粘贴源代码共用。`read_page` 先分清是哪种页面:

| 页面 | 怎么认 |
|------|--------|
| 商品页 | 网址是商品链接 (`product_links.py` 记着各建站系统的写法); 网址认不出时, 页面自己标明是单个商品 (`og:type`、只有一个有价格的 JSON-LD Product、MakeShop 价格标记) |
| 列表页 | 其余页面里, 同一种容器下的商品卡片有 2 件以上, 至少一件有价格 (`listing.py`)。页面没写自己的网址时, 看商品链接或导航里的完整链接指向哪家店 |
| 都不是 | 报错。首页、分类页、购物车不会再变成「一件商品」 |

`product_links.py`: 一家店用的建站系统已经在 `_PRODUCT_LINKS` 里时, 把域名加进 `_KNOWN_SHOPS`; 否则加一行域名和写法。

### 7.1 商品页

`_PARSERS` (网址 → 该店的 `parse(html, page_url)`) 先读, 读不出价格再用通用规则 `preview.parse_product_html`。通用规则读错的店才需要写自己的 parse。

通用规则:

1. 品名: JSON-LD `name` → `h1` (跳过写成 h1 的店名) → `<title>` → `og:title` (会去掉站点后缀噪音)
2. 主图: 页面画廊优先 (避免 JSON-LD 小图 / 全站 og:image logo)
3. 价格: JSON-LD `offers.price` → `_parse_price_from_page`。`offers` 里只写了库存、没写价格时 (あみあみ 卖完的商品) 留空, 页面上的金额是别的商品的  
   优先 `#selling_price`, 再若干常见价节点, 最后全文。**税抜和税込并列时取税込**; 標準価格、定価旁边还有售价时取售价; 跳过「以上で送料無料」一类门槛
4. ZOZO (`parse_zozo_product_html` 没读到时): shop 用 slug; 无图时用 `c.imgz.jp/{后三位}/{gid}/{gid}_{色}_d_500.jpg`

读到的内容缺价格、JAN、发货时间时, `message` 写明「没读到: ...」。

**在同一页里选的款式** (颜色、尺码、角色): 每款一行, `needs_choice=true`, 品名的写法和这家店的订单行相同, 订单里的同一款才对得上。读到一件商品后由 `styles.split_styles` 分行, 按网页里的写法认, 不按店名:

| 网页里的写法 | 店 | 从哪里读 |
|------|------|------|
| `#valiationSelect` | BASE 的店 (きゃらピク 等) | 选单。源代码里有两份, 只读第一份 |
| `select.makeshop-option-select` | MakeShop 的店 (miraithings) | 选单, 有几个时列出全部组合 |
| `product-size-choise-size` | フェリシモ | 尺码; 各尺码的价格在 JSON-LD 里 |
| `individualItemList` | Yahoo!ショッピング | `#__NEXT_DATA__` |
| `orderno_list` | プレミアムバンダイ | 脚本里的「颜色 + 尺码」组合, 没有的组合写 `noselect` |
| `productSkus` | &mall | `#__NUXT_DATA__` |
| `#product_did` | ZUTOMAYO MART、official-goods-store.jp | 选单 |
| `dolk-select-hidden` | DOLK | 选单, 有几个时列出全部组合, 加价 (`title`) 算进每一行的价格 |

几个选单的组合超过 100 种时不分行, 只留一行, 提示里写明有多少种、价格没算加价。

Shopify 的商品接口打不开时 (多半是粘贴的源代码), 由 `styles.shopify_styles` 从 JSON-LD 的 `hasVariant` 或 `offers` 里读款式, 品名和链接的写法与接口读到的相同。

在自己的解析里分款式的: Shopify、STORES、ZOZO、Aniplex、AMNIBUS、ufotable、StarFolio、ecbeing 的店、VICTOR、ティームストア, 以及ジャンプ公式 (`futureshop.parse_futureshop_page`: 每个尺码有自己的商品编号、链接和 JAN, 但在网页上换尺码时网址不变)。其余的店每个款式有自己的商品页, 不用分。

### 7.2 列表页 (`listing.py`)

除了 ZOZO, 不按店写规则: 找出页面上所有商品链接, 每个商品取「只含它自己」的最大一块作卡片, 带价格的卡片最多的那一组就是列表; 侧栏、页脚、最近浏览不要。一个列表分成几段时 (プレミアムバンダイ 的新着按日期分), 各段都要。

- 只读这一页, 最多 300 件, 不自动翻页; 每行 `needs_choice=true`
- 搜索页在子域名上时 (search.p-bandai.jp), 店名和链接仍用主域名
- 品名前面多写了厂商或作品名时 (Bic Camera、CyStore), 用图片说明里的品名
- 「再販：…」「New Part3 …」这样以状态开头的品名照用; 只有「タイムセール 20%OFF」「予約受付中」这类短文字的不算品名
- 源代码里没写品名的商品 (要滚动到那里才加载) 不放进清单, 提示里写明有几件
- ZOZO 的卡片上不写品名, 只有前几张图片带着说明, 所以读页面自带的资料 (`zozo.parse_zozo_list`)
- 品名被网站截短成「...」的 (プレミアムバンダイ), 提示里写明有几件
- 打折的商品取现在的价格, 不取划掉的原价; 几个款式价格不同时 (「550円 - 4,400円」) 取最低的
- 整页都卖完、不写价格的列表也读, 提示里写明有几件标着已售完
- 商品写在 `<template>` 里、由脚本搬到页面上的列表也读 (JUMP SHOP、BASE 的 Euforia 版面)
- 只有图片的顶部轮播广告不算商品
- 列表页常常不写 JAN 和发货时间, 没有就留空, 需要时再单独抓那个商品的链接
- 靠脚本加载的列表读不到: canime 搜索、&mall 店铺页、EDITH、ufotable、Yostar、chara-pic 分类页

### 7.3 JAN (`backend/app/scrapers/jan.py`)

只接受 **JAN-8 / JAN-13 (含 EAN 校验位)**。12 位 UPC 补前导 0。优先 45/49 开头的日本 JAN-13。

提取顺序 (商品页):

1. JSON-LD `gtin13` / `gtin` / `ean` / `jan` 等
2. meta `product:upc` / `og:upc` / `gtin`
3. `dt/dd`、`th/td` 标注「JANコード」
4. 正文 `JANコード：…`、`＜JAN＞…`、`【JANCD】…`
5. 「型番」「ISBN」一栏里的 13 位数字 (セブンネット)
6. meta `keywords` 里只有一个 JAN 时 (ホビーストック)
7. 页面脚本里的库存编号: Bic Camera 的 `goodsStkNo`、メロンブックス 的 `zaiko({ product_code`, 只有一个时才算
8. 只有一个款式时, 主图文件名就是 JAN (movic、アソビストア、sofmap、animate)

第 5、7 步没有标明是条码, 所以只认 45、49 (日本的条码) 和 978 (书的 ISBN) 开头的; メロンブックス 自己的编号是 2 开头。

商品编号本身就是 JAN 的店 (ジャンプ公式、EDITH、ufotable 等) 用 `jan_from_code`, 只认 13 位。HMV、1999、Bic Camera、gamers 的商品编号是 8 位, 每十个就有一个碰巧通过 JAN-8 的校验。

**不扫**无标注的 13 位数字 (避免统计 ID、BASE 页面噪音)。Shopify 变体 `sku` 只有校验通过才当 JAN。

### 7.4 发售与发货时间 (`release_text.py`)

各站共用。标签和日期同一行、标签单独一行、日期在前 (「3月下旬以降順次発送」)、一段时间 (取开始) 都认。没写年份时取离今天最近的那一年, 「26年07月」是 2026 年。販売期間、予約期間、受注締切、開催期間 不是发货时间, 不取; 「12月25日(金)にお届け」是现货下单后的送达日, 也不取。「10月前半」只取到月份。

放假通知也不取: 「12月28日14時以降のご注文は1月4日より順次発送」。同样的句式也用来写这件商品的下一批 (Anique「2/25以降のご注文：7月中旬頃より順次配送予定」), 所以只有写到哪一天、而且离下单日不到一个月的才当成放假通知。

商品页的取值顺序: 品名里写的 → JSON-LD `releaseDate` → 页面文字。HMV 的页面文字里还有别的版本和新闻的日期。

`2026-07-上旬` → `expected_ship_at=2026-07`, `period=early`; 纯 `YYYY-MM-DD` 只留年月。

### 7.5 IP

`IpNormalizer`: 别名文件 (默认含 女神异闻录 / 明日方舟 / 初音未来 等) 做包含匹配。先看品名, 没有再看品牌、分类、面包屑、页面说明 (`_page_context`)。**不看导航栏**, 那里有全店的作品名。

---

## 8. 各站点解析要点

「粘贴」= 走 `scrape_html_document`; 「URL」= 走 `scrape_url`。单价均为 JPY。

### 8.1 Shopify 通用 (含 bushiroad-store、多数独立店)

- URL: `/products/{handle}.json`、系列 `products.json`、店根最多 250。见 5.2
- 价: 每个款式各自的价格; **bushiroad-store.com 按税抜 × 1.1** (粘贴源代码也一样)
- JAN: 每个款式各自的 `barcode`
- 发售: `body_html`; bushiroad-store、shop.anique.jp 和 cocollabo 的 JSON 里没有, 再抓 HTML 补 (`_SHIP_DATE_ON_PAGE_HOSTS`)。cocollabo 页面上的日期由脚本写出, 源代码里是 `shippingStart`
- 搜索结果页、专题页没有接口, 按列表页读网页 (7.2)
- 新版顾客订单 (`shopify_account.py`): 查看源代码是空的 `#app`，不能解析。检查元素复制已渲染的「注文アイテム」+「注文合計」。单价取 `￥n/ユニット`（税込）。规格写进品名，不按品名合并。注文番号取 `注文 (4227)`。片段里没有店铺域名时店铺留空。商品链接里的 13 位数字是默认那一款的条码, 行里写了规格时不能用

### 8.2 ZOZO (`zozo.py`)

| 页 | 用法 |
|----|------|
| 商品页 URL | 常被 Akamai 403, 引导粘贴 Ctrl+U |
| 商品 HTML | `parse_zozo_product_html`: 每个颜色、尺码各一行 |
| 店铺页、品牌页、搜索页 HTML | `parse_zozo_list`: 每个颜色一件, 品名后面写颜色, 看不出尺码。取自 `#__NEXT_DATA__` 的 `goodsCatalogContents.goods`; 不打折的商品 `salePrice` 也有数, 但页面显示的是 `properPrice` |
| **注文内容の詳細 HTML** | 首选导入路径 |
| 注文履歴列表 | 拒绝, 必须进详情 |

商品页: 每个颜色和尺码是一条 JSON-LD Product (`sku` 就是 did)。尺码和预约商品的お届け时间只写在 `#__NEXT_DATA__` 的 `goodsShelfInfo.shelves` 里, 按 did 对上; 时间是具体的一天, 按页面的写法换成上中下旬。品名 (`品名（颜色 / 尺码）`) 和链接 (`/goods/{gid}/?did={did}`) 与注文行写法相同, 打折时的 `/goods-sale/` 也换回 `/goods/`。页面上没有 JAN。卖完撤下的商品会转到「売り切れなどの理由により表示しておりません」, 报「可能已下架」。

注文行: `.thumbDetail` / `.itemName` / `.colorName` / `.priceNum` / 数量。`source_url` = `/shop/{slug}/goods/{gid}/?did={did}`。品名附颜色。**后端不分色合并; 前端键必须含 did。** 运费/实付从详情表头解析。注文页通常无 JAN。

### 8.3 &mall / 三井ショッピングパーク (`andmall.py`)

| 输入 | 说明 |
|------|------|
| Ctrl+U 整页 | 仅 SSR 首屏 (常 10 件); 「もっと見る」不会进源代码 |
| Elements `ul.order-history-list` outerHTML | 点完もっと見る后再复制 |
| Network `shop-order-skus` JSON | 可多页 |

商品链接是 `/ec/p/{色番}`, 可以直接抓 (通用规则), 颜色和尺码按 7.1 分行。`/ec/product/{色番}` 打不开 (404), 0.19.0 以前从订单页导入的链接是这种写法。店铺页的列表靠脚本加载, 读不到。

合并键: `mallSkuId` → 色番 → URL → 品名。颜色和尺码写进品名 (`品名 (ブラック / M)`), 网站给没有颜色或尺码的商品填的「その他499」「サイズなし」「ONE SIZE」「フリー」不写。发货时间从品名读。 **不解析运费/注文番号** (`order_ref` 空)。若计数器 `shown < total` 且行数不足, 提示改用 Elements/JSON。

### 8.4 vvstore.jp (`vvstore.py`)

ご注文履歴詳細: `.ec-imageGrid` + `.ec-orderProduct__detailPrice` (`￥2,500 × 3`)。合并: `product_id` / URL / 品名。无 JAN。事后抓 `/products/detail/{id}` 可按键回填 JAN。有注文番号与送料。

### 8.5 sofmap.com (`sofmap.py`)

| 页 | 价格 / JAN |
|----|------------|
| `product_detail.aspx?sku=` URL 或 HTML | 特价节点 / JSON-LD; 规格表 `JANコード` |
| お取引の詳細 HTML | 行单价; 图 URL 路径里常能抽出合法 JAN |

合并按 sku。商品链接里的 `sku` 已下架时网站会转到首页, 报「可能已下架」。

### 8.6 cystore.com (`cystore.py`)

購入履歴詳細 `.cartitem`。商品 id 常从图片路径来。订单页通常无 JAN。合并 pid。有送料与注文番号。商品链接会被网站拒绝, 要贴商品页源代码。商品页的 pid 就是 JAN。找不到商品时转到 `/Form/Error.aspx?404;…ProductDetail.aspx?pid=…`, 网址里也有 pid, 但不是商品页。

### 8.7 animate-onlineshop.jp (`animate.py`)

给 AI 的完整说明：[`docs/ORDER_IMPORT_ANIMATE.md`](ORDER_IMPORT_ANIMATE.md)。

マイページ注文履歴 `.order_item`。链接 `/pd/{id}/`。行内「円」多为 **小计**, `unit_cost = 小计 ÷ 点数`。class 含 privilege/tokuten 或特典标题的块 **跳过**。JAN 只取商品图 `image={JAN}_...jpg`，且须通过校验位。ゲーマーズ（`tc-gamers` / `gamers.co.jp`）不走这里。商品链接常被转到排队页, 要贴商品页源代码。链接 `/pn/{品名}/pd/{id}/` 里的空格, 订单页和列表页写成 `+`, 商品页写成 `%20`, 统一成 `+` (gamers 相同), 否则订单和商品页的条码对不上。短链接 `/pd/{id}/` 也能打开, 换成网页自己写的长链接 (`product_links.link_used_in_orders`)。列表页的图片网址 `?image={JAN}_…` 里有条码。

### 8.7b gamers.co.jp (`gamers.py`)

注文履歴里展开的一笔注文。`p.num` 的 N点是数量，旁边的金额是行小计，单价 = 小计 ÷ 数量，税込。配送料・手数料是运费，注文合計金額是合计。不读お届け先和配送伝票番号。一页多个注文番号时不合成一个订单号。订单图文件名不是 JAN。解析后异步打开商品页，取「店舗予約用バーコード」。商品页打不开则条形码留空。商品链接可以直接抓。

### 8.8 eeo.today (`eeo.py`)

ご注文履歴詳細 (EC-CUBE 风格 `.ec-orderDelivery__item`)。pid `/products/detail/{id}`。同页若粘到邮件正文「商品コード」, 按品名回填 JAN。商品页的说明里也写着「ご注文番号」, 不能用它判断是不是订单页 (`is_eeo_order_detail_html` 只看订单页独有的标记)。

### 8.9 lafary.shop (`lafary.py`)

Shopify 顾客「注文 #…」: `table.order-summary` / `line-item` / `sale-price`。合并优先品名 (订单行 handle 可能不全)。订单页通常无 JAN。商品页有几个款式时每款一行, 再按款式名和订单行对上补 JAN。

### 8.10 medicos-e-shop.net (`medicos.py`)

EC-CUBE 購入履歴詳細。pid 来自 `/products/detail/{id}` 或图片文件名。邮件 `BOXJAN` 可回填。合并 pid/品名。商品页的标题带店名, 也没有 og:image, 品名和主图从正文取 (`parse_medicos_product_html`)。

### 8.11 shop.yostar.co.jp / shop.starfolio.co.jp (`yostar.py`)

网站已改名 StarFolio SHOP, 旧域名会跳转过去, 商品编号和接口不变。链接和店名仍统一记成 shop.yostar.co.jp, 和已有订单对得上。

SPA + `ecshop-api`。Ctrl+U 只有 `#app` 空壳, **不能**当商品/注文解析。

| 输入 | 行为 |
|------|------|
| 商品 URL `/products/detail/{id}` | POST product/detail; 价 `sku[].price` |
| 已渲染「ご注文履歴」详情 | `.delivery-item`；单价 `.price-single`，数量 `xN`；`.price-total` 是小计；送料取摘要「送料」，手数料不算运费；邮件正文不重复计行 |
| Network 商品 JSON | 同商品 API |
| Network 注文 JSON (`list[]`) | 品名 + `sku_name`; 合并 `product_id` |

注文页通常无 JAN。Ctrl+U 空壳仍然报错。

### 8.12 STORES `*.stores.jp` 和自有域名的店 (`storesjp.py`)

| 输入 | 行为 |
|------|------|
| `/items/{id}` URL | curl 打开; `h1.item_name` / `product:price:amount` / `p.item_price` |
| 商品页源代码 | 同字段。款式、各款价格和预约商品的发货时间在 `data-item-detail-options-value` 里, 每款一行 |
| 店铺首页、分类页 | 按 7.2 读, 图片在 `<st-lazy-image>` 里 |
| 購入詳細已渲染 HTML | `.order_history_item`; `order_sales_payment_num` 为小计, 单价 = 小计 ÷ 数量 |
| Network `/web/customers/orders/{id}` JSON | `deliveries[].items` 或 `items`; 同样小计 ÷ 数量 |
| Captcha / マイページ空壳 | 明确报错 |

合并 `product_id` (`/items/{hex}`) 加品名, 同一商品的几个款式不合并。注文通常无 JAN; 商品页有时有, 但几个款式只写一个, 分不出是哪一款时留空。

自有域名的店 (internetangel.shop) 从网址认不出是 STORES, 看源代码里有没有上面那个属性。

### 8.13 MakeShop 商品页 (`makeshop.py`, `miraithings.py`) 和注文履歴 (`storegk.py`)

`makeshop.py`: GK Store、THEキャラ、ツインクル、プリンセスカフェ, 以及 `/view/item/{id}`、`/shopdetail/{id}/` 的其他店。版面各不相同, 但价格和主图的标记是 MakeShop 自带的, 所以按标记读。GK Store 是旧版模板: h1 是店名, 全页第一个金额是推荐商品的, 只能读「価格」那一格。主图按文件名里的商品编号认。

miraithings.com 用 `miraithings.py`: 价必须用 **`p.item-price` 第一个 span**, 不要当普通 `¥…円` (该 span 常常只有数字)。T 恤的尺码按 7.1 分行。

注文履歴 (`_MAKESHOP_SHOPS`): 站内链接都不带域名, 用图片服务器上的店铺编号或店名认是哪家。小计没标税込时单价 × 1.1, 标了税込 (ツインクル) 就不乘。每件商品的发货时间写在自己的品名里, 没写的按这笔订单里第一个写了的算; 品名里没有年份时取离下单日最近的那一年。プリンセスカフェ的订单页以前会被认成 store-gk.com。

### 8.14 asobi store (`asobistore.py`)

**已接线**: 商品页, 链接或源代码都行 (`#selling_price`)。每个款式有自己的商品页, JAN 取款式选单里现在选中的那一项, 没有选单时取主图文件名。  
**未接线**: `parse_asobi_order_history_html` (購入履歴文本块、品名旁 JAN) 存在, **没有**进入 `scrape_html_document` 调度。

### 8.15 1999.co.jp HobbySearch (`hobbysearch.py`)

URL + curl, 常被 Cloudflare 拦下, 拦下时贴网页源代码。`parse_1999_html`: 販売価格 (不要用メーカー希望小売価格)、`dl.c-spec` 的 JANコード / シリーズタイトル / 発売日。`/list/…` 这类列表页按 7.2 读。没有这个编号时网站转到首页, 报「没有打开这个页面」。

### 8.16 Yahoo!ショッピング (`yahoo_shopping.py`)

注文履歴詳細整页源代码（须已登录后的 HTML）。`.elPrice` 是税込单价，`.elNum` 的 `×N` 是数量，不把「商品合計」当单价。规格取选项里冒号后的文字，写进品名；同一商品链接的不同规格不合并。订单页无 JAN，图文件名是店铺商品代码。商品页的选项按 7.1 分行，写法和订单一样。

### 8.17 movic.jp (`movic.py`)

購入履歴詳細整页源代码，ムービック和カドスト（`store.kadokawa.co.jp` 的 historydetail）共用。明细表「合計」是行小计，单价 = 合計 ÷ 数量，税込。送料取订单金额表，不取各配送块里的运单号或分箱运费。手数料只出现在提示里，不加进运费。不读 `metatag:cart_item`。配送明细表是同一批商品的重复，不另计。13 位商品代码校验通过才写入条形码；店内代码和字母代码留空。購入履歴列表不解析。订单页没有商品图时，再请求商品链接，取 `img.js-img-source` 里的 `/img/goods/L/` 大图；没有这张图时用 og:image。横幅图不用。商品页打不开则主图留空，其余字段仍可导入。

### 8.18 amnibus.com (`amnibus.py`)

一笔注文的 `historyCard`。数量旁边的价格是税込单价，不是订单合计。小计与合计相同且没有送料行时，运费记 0。无标价的景品行单价记 0。お届け予定日里的「2026年9月中旬」写入预计发货年月和上中下旬。商品代码、景品代码、图片文件名都不是 JAN。多笔 `historyCard` 不合并，需要分开粘贴。

商品页: 単品和 BOX、几个尺码共用一个链接, 每种一行, 品名写法和订单一样 (「… (BOX)」「… (XL)」)。贩卖中读选项 (`productClassId`), 各项有自己的税込价; 贩卖结束后选项没了, 只剩価格栏, 分得出単品和 BOX, 分不出尺码。页面上没有 JAN。发货时间由脚本写进页面, 源代码里没有, 所以另外取脚本用的 `/api/products/stock/{编号}` (`fill_ship_date`)。

### 8.19 online.aniplex.co.jp (`aniplex.py`)

購入履歴中的单笔注文詳細整页源代码（Demandware `Order-Details`）。`.product-summary__item-unit-price` 的単価是税込单价，行内合計是数量乘单价，不能当单价。配送料取 `.shipping-discount-total`，合计取 `.grand-total-sum`。商品代码（如 `MD23-0440001`）和分类文字都不是 JAN。品名斜杠后的作品名写入 IP。「2026年10月より順次お届け予定」只留年月。不读配送先的姓名、地址、电话。一页出现两个注文番号时不合并。

商品页: 有 Blu-ray / DVD 几个版本时, 页面只写「¥27,500 - ¥30,800」。每个版本的价格取自页面点选版本时调用的 Product-Variation 地址 (`fill_editions`), 每个版本一行。同一个回答里有商品代码: 手办的代码就是 JAN (带特典的写成 `SET-4571…`), 其他商品的不是。

### 8.20 BASE dynamic_receipts (`thebase.py`)

`c.thebase.in/dynamic_receipts/{shop}/{注文ID}` 的「ご注文情報照会」整页源代码。`table.itemList` 的商品単価是税込单价，个数列是 `N点`（英文界面为 `Nqty`）。`p.itemList__additionalInfo` 的规格写进品名，所以同一 `/items/{id}` 的两个选项不会并成一行。送料取 `ul.chargeBreakdown`，合计取「合計金額」，不用商品小计当合计。店铺用商品链接的域名。不读购买者、地址、电话、邮箱，也不读配送状况里的运单号。订单页无 JAN。店铺首页和分类页的商品格子也叫 `itemList__title`, 要有注文 ID 才算订单页。商品页走通用规则, 含自有域名的 shop.chara-pic.com, 选项按 7.1 分行。

### 8.21 HMV / Bic Camera (`hmv.py` / `biccamera.py`)

走通用规则。检测空壳 / 等候页后重试。批量抓取前端拉长间隔。HMV 的发售日取 JSON-LD `releaseDate`, 页面文字里有别的版本和新闻的日期。HMV 仍失败则提示 1–2 分钟后再试; Bic Camera 常常不回应自动访问, 提示粘贴源代码。Bic Camera 的 JAN 只写在页面脚本的 `goodsStkNo` 里; 发售日取「メーカー発売日」, 「12月25日(金)お届け」是现货的送达日。

### 8.22 edith-online.com (`edith.py`)

网页由脚本画出, 但数据就在源代码的 `window.__NUXT__` 里: 品名、税込价、发送予定日、作品。JAN 是商品链接最后一段。店名统一记成 `edith-online.jp`, 和订单页一致。列表页靠脚本加载, 读不到。

### 8.23 webshop.ufotable.co.jp (`ufotable.py`)

空壳页, 取网站自己的公开接口 `/UFWE/product/{商品编号}`。发货时间写在说明里 (出荷開始予定日); `releaseDate` 是开始销售的日子, 不能用。Blu-ray / DVD 等几个版本各一行; 链接是某个版本自己的编号时只取那一个。**订单页尚未接入**, 需要一份真实的订单页源代码。

### 8.24 只能粘贴源代码的店

tohoentertainmentonline.com、p-bandai.jp、amiami.jp、cystore.com、zozo.jp 会拒绝自动访问; animate、*.stores.jp、1999.co.jp、biccamera.com 时常拒绝。粘贴源代码后, 商品页和列表页都按第 7 节读, ZOZO、STORES 和 1999 的商品页有自己的解析。其中 8 家的商品页和列表页用整页源代码核对过 (2026-12-24); あみあみ 弹出安全检查, 只在浏览器里看过商品页, 列表页没有核对。

- p-bandai.jp: 网页由脚本另外取来, 「查看网页源代码」只有空壳, 要在 F12 的 Elements 里复制。颜色和尺码按 7.1 分行; 订单页只写品名, 不写款式。发货时间取「発送日」。新着页按日期分成几段, 都读。网页会按浏览器语言翻成中文, 自动还原 (第 6 节开头)
- amiami.jp: 标题后面的「-amiami.jp-あみあみオンライン本店-」去掉。卖完的商品没有价格, 留空。发售日写成「26年07月」

### 8.25 0.21.0 新加的 19 家店 (只有商品页和列表页, 没有接订单页)

| 店 | 系统 | 读法和要注意的 |
|------|------|------|
| online.parco.jp、lifetunes-mall.jp | ecbeing | `ecbeing.py`, 按标记 `block-goods-name--text` 认, 不按店名 (カラオケまねきねこ 也走这里)。品名取 h1, 因为「｜」后面也是品名; `releaseDate` 是开始接单的时间, 不能用; 每个颜色、尺码有自己的编号和链接, 从购物车的选单里读。LIFETUNES 首页只有排行榜在源代码里 |
| store.toei-anim.co.jp | ecbeing 旧版 | 通用规则。每一页的 og 标签都是首页的, 不能用来猜作品 |
| ichijin-shop.jp、kyoanishop.com | MakeShop | `makeshop.py`。几本书合成一套的不取单本的条码 |
| hakuichi.jp、shop.koeitecmo.com | EC-CUBE | **没有见过真实的商品页**: 加进来时 (2026-12-25) 两家都在维护。只登记了链接的写法, 恢复后要用真实网页核对 |
| pochimart.com、fumo-collection.com、jumpshop-benelic.com | Shopify | 走商品接口。fumo 的发货月只写在网页上; JUMP SHOP 的 8 位商品编号不是 JAN-8 |
| market.algernonproduct.co.jp | BASE | 价格取 `product:price:amount`, 正文里第一个税込金额是 Pay ID 的付款上限 |
| villagevanguard.stores.jp | STORES | 同 8.12。只核对到一个商品页, 之后网站要求验证 |
| 7net.omni7.jp | Demandware | 税込价带小数 (`¥1,989 .90`), 照页面写的存 |
| melonbooks.co.jp | 自己的 | R18 作品要先确认年龄, 只能粘贴源代码。条码在查库存的脚本里, 同人志没有 |
| dollfie.ec.volks.co.jp | 自己的 | 商品编号就是 JAN (23 开头的是店里自己的)。同一商品从不同分类点进去网址不同, 统一成 `/item/{编号}.html` |
| victor-store.jp | murket | `murket.py`。品名里本来就有「\|」。尺码各有自己的链接, 已经选了一款时只取那一款 |
| official-goods-store.jp (HKT48 等)、zutomayomart.net | 自己的 | 通用规则。店名记成 `official-goods-store.jp/hkt48`, 各家店的购物车是分开的。会场受取的日子不是发货时间 |
| team-ec.jp | SKIYAKI | `skiyaki.py`。款式各有自己的价格, JAN 写在说明里, 按款式名对上, 对不上就留空 |
| dolk.jp | 自己的 | `dolk.py` 和 `styles._dolk`。没有的商品编号也返回 200。分类总览页和活动页不是商品列表 |

---

## 9. 代码里有、调度未接入

| 模块 | 说明 |
|------|------|
| `asobistore.parse_asobi_order_history_html` | 履历解析已写, 调度未调用。需要一份真实的订单页源代码核对后再接 |

---

## 10. 导入后如何进库存

抓取成功只改前端清单。导入:

1. `POST /api/orders` 建 `orders` + `items` 行, `status=ordered`
2. 同一 `order_ref` 归一单; 运费、汇率写在订单上
3. 之后进库 / 合箱 / 出库走其它 FEATURE, 与抓取引擎无关

`create_items_batch` 按 `order_ref` 分组插入; 空 ref 则每件单独一单。抓取 UI 未走此接口。

---

## 11. 已知限制与踩坑

1. **服务端不是浏览器**: 无登录态、少 cookie、不跑 JS。需登录的注文必须用户粘贴。
2. **Cloudflare / Akamai**: STORES 的商品链接与 1999 用本机 curl 碰运气; ZOZO 商品 URL 基本放弃, 改粘贴。
3. **SPA**: Yostar、STORES マイページ Ctrl+U 是空壳。
4. **&mall もっと見る**: 必须 Elements 或 Network JSON, 不要用「查看网页源代码」。靠脚本加载的列表页 (7.2) 也读不到, 请贴单个商品的链接。
5. **ZOZO 分色**: 丢掉 `?did=` 会把不同色合成一行。
6. **单价口径不统一**: 有的站是标价, 有的是小计÷数量 (animate / STORES)。Bushiroad 要加税, MakeShop 订单看小计有没有标税込。
7. **JAN 经常缺**: 多数注文页没有; 设计是再抓商品页回填。通用提取故意不做「页面上任意 13 位数字」。
8. **同一链接有几个款式**: 每款一行, 不自动勾选。要认是哪一款, 看 `?variant=` / `?did=` 或品名, 不能只看链接, 也不能拿别的款式的条码来补。
9. **Shopify 一次最多 250 个商品**, 其中最多查 60 个的 JAN; 其他店的列表页一次一页、最多 300 件。
10. **IP 是猜的**, 导入前应看一眼。
11. **STORES 的自有域名** (例如 internetangel.shop) 不走 curl, 直接读网页, 通常被拒绝, 提示粘贴源代码。
12. **浏览器翻译过的网页** 价格会变成「日元」, 认不出来, 提示里会请用户关掉翻译再复制。

---

## 12. 文件与测试

```text
backend/app/scrapers/preview.py     # 引擎: scrape_url / scrape_html_document / Shopify / 通用商品页规则
backend/app/scrapers/page.py        # 读网页: 分清商品页和列表页, 各店商品页解析的登记表 _PARSERS
backend/app/scrapers/listing.py     # 列表页
backend/app/scrapers/styles.py      # 在同一页里选的款式: 从哪里读, 品名怎么写 (商品页和订单页共用)
backend/app/scrapers/product_links.py  # 各店商品链接的写法, 去掉链接的尾巴
backend/app/scrapers/page_status.py # 抓不到时的原因和下一步, 还原网站自己的翻译
backend/app/scrapers/curl_fetch.py  # 用系统 curl 打开 1999 和 STORES 的商品页
backend/app/scrapers/release_text.py # 从文字里读发售和发货时间
backend/app/scrapers/jan.py         # JAN 校验与提取
backend/app/scrapers/{站点}.py      # 各站 is_* / parse_*
backend/app/scrapers/templates/     # 站点 DOM 样例 (不是调度文档)
backend/app/release_date.py
backend/app/ip_normalizer.py
backend/app/models.py               # ScrapeRequest / ScrapeProduct / ScrapeResult
backend/app/main.py                 # /api/scrape, /api/public/scrape, /api/orders
backend/app/services/items.py       # create_items_batch (备用)
backend/app/services/product_catalog.py  # 商品库: 记住并补条码、图片
frontend/src/App.tsx                 # 抓取 Tab
frontend/src/scrapePaste.ts
frontend/src/scrapeDelay.ts
```

测试 (均应使用临时 sqlite, 不要写共享影子库 / 生产库):

| 文件 | 覆盖 |
|------|------|
| `backend/tests/test_scrape_product_pages.py` | 各店商品页: 价格、款式、条码、图片、IP |
| `backend/tests/test_scrape_refusing_shops.py` | 拒绝自动访问的 9 家店: 商品页、列表页、已下架 |
| `backend/tests/test_scrape_new_{a,b,c,d,e}.py` | 0.21.0 新加的 19 家店 (8.25): a ecbeing, b MakeShop 和维护公告, c Shopify、BASE、STORES 和放假通知, d セブンネット、メロンブックス、ドルフィー, e VICTOR、official-goods-store、ティームストア、DOLK |
| `backend/tests/test_scrape_curl.py` | curl 带回的状态码和最后到达的网址 |
| `backend/tests/test_scrape_shopify.py` | Shopify 单品、款式、系列、全店、粘贴 |
| `backend/tests/test_scrape_lists.py` | 列表页 |
| `backend/tests/test_scrape_links.py` | 商品链接的写法、去尾巴 |
| `backend/tests/test_scrape_messages.py` | 抓不到时的提示; 商品页不当成订单页 |
| `backend/tests/test_scrape_release_text.py` | 发售和发货时间 |
| `backend/tests/test_product_catalog.py` | 商品库补条码 |
| `frontend/tests/scrapePaste.test.mjs` | 粘贴识别、挑网址、同一款合并 |
| `backend/test_retailer_scrapers.py` | 通用 / 零售 |
| `backend/test_zozo_order.py` | ZOZO 注文 |
| `backend/test_andmall_order.py` | &mall |
| `backend/test_vvstore_order.py` | vvstore |
| `backend/test_sofmap_product.py` / `test_sofmap_order.py` | sofmap |
| `backend/test_cystore_order.py` | CyStore |
| `backend/test_animate_order.py` | アニメイト |
| `backend/test_eeo_order.py` | eeo |
| `backend/test_lafary_order.py` | LAFARY |
| `backend/test_medicos_order.py` | MEDICOS |
| `backend/test_yostar_order.py` | Yostar |
| `backend/test_storesjp_order.py` | STORES |

`backend/tests/fake_web.py` 用一张「网址 → 网页」的表代替网络, 新测试直接调 `scrape(url, pages)` 或 `paste(html)`。

加新站时:

1. 商品页: 先直接抓一次。读得对就只在 `product_links.py` 登记域名; 读错了再写 `parse(html, page_url)`, 加进 `page._PARSERS`
2. 订单页: 新建 `scrapers/{shop}.py`, 在 `scrape_html_document` **按优先级插入**。识别条件用订单页独有的标记, 并用这家店的商品页确认不会误认
3. 前端: `SCRAPE_SITE_GUIDE` 加说明; 商品链接是新写法时扩 `PRODUCT_ID_PATHS`
4. fixture 与 unittest → 更新本文与 CODE_INDEX
