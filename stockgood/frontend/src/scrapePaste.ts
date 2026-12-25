/** Shared helpers for scrape import: tell a URL list from an HTML/JSON paste, merge scraped rows. */

import type { ScrapeProduct } from "./api";

/** Strip accidental `https://` before raw HTML (causes Invalid IPv6 URL). */
export function normalizeHtmlPaste(raw: string): string {
  let text = raw.trim();
  if (/^https?:\/\/\s*</i.test(text)) {
    text = text.replace(/^https?:\/\//i, "").trim();
  }
  return text;
}

/** True when paste should go to scrape-html path (not URL fetch). */
export function looksLikeHtmlOrJsonPaste(raw: string): boolean {
  const text = normalizeHtmlPaste(raw);
  if (text.length < 80) return false;
  const head = text.slice(0, 12000);
  const lower = head.toLowerCase();
  const trimmed = text.trimStart();

  // Network JSON: &mall, Yostar, STORES
  if (/^(?:\{|\[\s*\{)/.test(trimmed)) return true;

  if (
    lower.startsWith("<!doctype html") ||
    lower.startsWith("<html") ||
    (lower.includes("<html") && lower.includes("</html")) ||
    (lower.includes("<head") && lower.includes("<body") && lower.includes("og:title"))
  ) {
    return true;
  }

  // Elements outerHTML (&mall 注文履歴 after もっと見る)
  if (
    lower.includes("order-history-list") ||
    lower.includes("order-history-product") ||
    (lower.includes("mallskuid=") && (lower.includes("数量") || lower.includes("quantity")))
  ) {
    return true;
  }

  // Generic HTML fragment
  if (
    trimmed.startsWith("<") &&
    (lower.includes("</") || lower.includes("/>")) &&
    /<[a-z][\s\S]{40,}/i.test(head)
  ) {
    return true;
  }

  // Copied from the middle of the source: does not start with a tag, but is full of them.
  return (head.match(/<\/[a-z][\w-]*>/gi) ?? []).length >= 5;
}

// 两个链接之间漏了换行时，在下一个 https:// 处断开
const URL_IN_LINE_RE = /https?:\/\/(?:(?![,;]*https?:\/\/)[^\s<>"'，；、（）【】「」])+/gi;
const BARE_URL_RE = /^(?:[a-z0-9-]+\.)+[a-z]{2,6}(?:\/\S*)?$/i;
const MARKUP_RE = /<\/?[a-z!]|\/>|="|mallskuid=/i;

/** 一行里的链接。前后带了序号、品名也能认出来；省略 https:// 时整行都得是网址。 */
function linksInLine(line: string): string[] {
  if (MARKUP_RE.test(line)) return [];
  const full = line.match(URL_IN_LINE_RE);
  if (full) return full.map((link) => link.replace(/[,;.)]+$/, ""));
  const words = line.replace(/^(?:\d+[.)、]|[-*•])\s*/, "").split(/[,;\s]+/).filter(Boolean);
  return words.every((word) => BARE_URL_RE.test(word)) ? words.map((word) => `https://${word}`) : [];
}

/** 没有链接的行放进 `notLinks`，不当成网址去抓。Never treats HTML/JSON paste as URLs. */
export function splitScrapeLines(raw: string): { urls: string[]; notLinks: string[] } {
  const urls = new Map<string, string>();
  const notLinks: string[] = [];
  if (looksLikeHtmlOrJsonPaste(raw)) return { urls: [], notLinks };
  for (const line of raw.split(/[\n\r]+/).map((text) => text.trim()).filter(Boolean)) {
    const links = linksInLine(line);
    if (!links.length) notLinks.push(line);
    for (const url of links) {
      const key = url.toLowerCase();
      if (!urls.has(key)) urls.set(key, url);
    }
  }
  return { urls: [...urls.values()], notLinks };
}

export function parseScrapeUrls(raw: string): string[] {
  return splitScrapeLines(raw).urls;
}

/** 混在链接里的其他文字没有抓取，要告诉用户是哪几行。都是链接时返回空字符串。 */
export function notLinksText(notLinks: string[]): string {
  if (!notLinks.length) return "";
  const shown = notLinks.slice(0, 3).map((line) => `「${line.slice(0, 40)}」`);
  const more = notLinks.length > shown.length ? ` 等 ${notLinks.length} 行` : "";
  return `${shown.join("")}${more}不是链接，没有抓取。`;
}

// 同一家店的另一个域名
const SAME_SHOP: Record<string, string> = {
  "a.sofmap.com": "sofmap.com",
  "medicos-e.net": "medicos-e-shop.net",
  "shop.starfolio.co.jp": "shop.yostar.co.jp",
};
// 商品链接里的商品编号。同一商品从分类页、推荐栏点进去，链接后面会多出不同的尾巴
const PRODUCT_ID_PATHS = [
  /\/products\/detail\/([\w-]+)/i, // EC-CUBE: amnibus, vvstore, eeo, MEDICOS, Yostar
  /\/(?:shopdetail|view\/item)\/(\d+)/i, // MakeShop: GK Store, THEキャラ, ツインクル, プリンセスカフェ
  /\/shop\/g\/g([^/]+)/i, // ecbeing: movic, KADOKAWA, JUMP CS
  /\/pd\/(\d+)/i, // animate, gamers
  /\/goods(?:-sale)?\/(\d+)/i, // ZOZO
  /\/items\/([0-9a-f]{6,})/i, // STORES, BASE
  /\/products\/([^/]+)/i, // Shopify, EDITH
  /^\/(.+)\.html$/i, // Yahoo!, Aniplex, フェリシモ
];
// 写法太普通，别的店的 /item/、/product/ 后面可能不是商品编号，只对这几家用
const SHOP_PRODUCT_ID_PATHS: Record<string, RegExp> = {
  "victor-store.jp": /^\/item\/(\d+)/i,
  "team-ec.jp": /^\/product\/(\d+)/i, // 编号后面的品名可有可无
  "official-goods-store.jp": /\/product\/detail\/([\w-]+)/i,
  "zutomayomart.net": /\/product\/detail\/([\w-]+)/i,
};
const PRODUCT_ID_PARAMS = ["sku", "pid", "product_id", "scode", "gcode", "ItmID"];
// 链接里指定款式的参数：Shopify, ZOZO
const STYLE_PARAMS = ["variant", "did"];
const TRACKING_PARAM_RE = /^(?:utm_|_|fbclid|gclid|yclid|srsltid|ref$|category_page_id$)/i;

function parseProductUrl(raw: string | null | undefined): URL | null {
  const text = (raw || "").trim();
  if (!text) return null;
  try {
    return new URL(/^https?:\/\//i.test(text) ? text : `https://${text}`);
  } catch {
    return null;
  }
}

/**
 * Match key for scrape-collection merge (dedupe / JAN backfill): which product page a row is from.
 * Several styles can share one page, so rows with the same key still need `isSameStyle`.
 */
export function scrapeProductMatchKey(product: {
  source_url?: string | null;
  name?: string | null;
}): string {
  const url = parseProductUrl(product.source_url);
  if (!url) return (product.source_url || product.name || "").trim().toLowerCase();
  let host = url.hostname.replace(/^www\./i, "").toLowerCase();
  host = host.endsWith(".stores.jp") ? "stores.jp" : SAME_SHOP[host] ?? host;
  const id =
    PRODUCT_ID_PARAMS.map((key) => url.searchParams.get(key)).find(Boolean) ??
    [SHOP_PRODUCT_ID_PATHS[host], ...PRODUCT_ID_PATHS]
      .map((pattern) => pattern && url.pathname.match(pattern)?.[1])
      .find(Boolean);
  if (id) return `${host}#${id}`.toLowerCase();
  const query = [...url.searchParams]
    .filter(([key]) => !TRACKING_PARAM_RE.test(key))
    .map(([key, value]) => `${key}=${value}`)
    .sort()
    .join("&");
  return `${host}${url.pathname.replace(/\/+$/, "")}?${query}`.toLowerCase();
}

function styleInLink(product: ScrapeProduct): string {
  const url = parseProductUrl(product.source_url);
  return STYLE_PARAMS.map((key) => url?.searchParams.get(key)).find(Boolean) ?? "";
}

/** 订单页写「品名 (白 / M)」，商品页写「品名 - 白 / M」，去掉这些符号再比。 */
function styleName(product: ScrapeProduct): string {
  return product.name.normalize("NFKC").toLowerCase().replace(/[\s()/-]+/g, "");
}

function isSameStyle(a: ScrapeProduct, b: ScrapeProduct, onlyOnEachSide: boolean): boolean {
  const styleA = styleInLink(a);
  const styleB = styleInLink(b);
  if (styleA && styleB) return styleA === styleB;
  if (styleName(a) === styleName(b)) return true;
  // 同一件商品，订单页和商品页的品名可能不同。两行都来自订单页时是两个款式，不能合并
  return onlyOnEachSide && !styleA && !styleB && !(a.qty && b.qty);
}

/** 抓取结果并进清单：同一款不重复加；已有的行缺条码时补上。 */
export function mergeScrapeProducts(
  existing: ScrapeProduct[],
  incoming: ScrapeProduct[],
  typedBarcodes: Record<number, string> = {},
): { next: ScrapeProduct[]; added: number[]; janFilled: { index: number; barcode: string }[] } {
  const next = existing.map((product) => ({ ...product }));
  const added: number[] = [];
  const janFilled: { index: number; barcode: string }[] = [];
  const rowsByKey = new Map<string, number[]>();
  next.forEach((product, index) => {
    const key = scrapeProductMatchKey(product);
    rowsByKey.set(key, [...(rowsByKey.get(key) ?? []), index]);
  });
  const incomingCount = new Map<string, number>();
  for (const product of incoming) {
    const key = scrapeProductMatchKey(product);
    incomingCount.set(key, (incomingCount.get(key) ?? 0) + 1);
  }

  for (const product of incoming) {
    const key = scrapeProductMatchKey(product);
    const rows = rowsByKey.get(key) ?? [];
    const onlyOnEachSide = rows.length === 1 && incomingCount.get(key) === 1;
    const same = rows.find((index) => isSameStyle(next[index], product, onlyOnEachSide));
    if (same === undefined) {
      rowsByKey.set(key, [...rows, next.length]);
      added.push(next.length);
      next.push(product);
      continue;
    }
    const barcode = (product.barcode || "").trim();
    if (barcode && !next[same].barcode.trim() && !(typedBarcodes[same] || "").trim()) {
      next[same].barcode = barcode;
      janFilled.push({ index: same, barcode });
    }
  }
  return { next, added, janFilled };
}

/** Scrape-tab help: one row per site, listing accepted paste types. */
export type ScrapeSiteGuide = {
  id: string;
  name: string;
  supports: string[];
  note: string;
};

export const SCRAPE_SITE_GUIDE: ScrapeSiteGuide[] = [
  {
    id: "shopify",
    name: "Shopify 商品",
    supports: ["商品 URL", "系列 URL", "店铺 URL", "商品页源代码"],
    note: "链接可批量。同一商品有几个款式时每款一行，请勾选要的。bushiroad-store 单价按税抜再乘 1.1。",
  },
  {
    id: "listing",
    name: "其他店的列表页",
    supports: ["分类、作品、搜索结果 URL", "整页源代码"],
    note: "只读这一页，最多 300 件，请勾选要的。会拒绝自动抓取的店，粘贴列表页的整页源代码也能读。靠脚本加载的列表读不到（&mall、EDITH、ufotable、Yostar），请贴单个商品的链接。",
  },
  {
    id: "shopify-order",
    name: "Shopify 新版顾客订单",
    supports: ["已渲染订单 HTML"],
    note: "检查元素复制「注文アイテム」。查看源代码是空壳。单价为税込。",
  },
  {
    id: "lafary",
    name: "lafary.shop",
    supports: ["订单页源代码"],
    note: "旧版「注文 #」整页源代码。含单价、数量、运费、注文番号。通常无 JAN。",
  },
  {
    id: "the-chara",
    name: "the-chara.com",
    supports: ["商品 URL", "订单页源代码"],
    note: "THEキャラ「注文履歴」整页源代码。单价按税抜再乘 1.1。一页多笔时只勾选同一注文番号。",
  },
  {
    id: "twincre",
    name: "shop.twincre.com",
    supports: ["商品 URL", "订单页源代码"],
    note: "ツインクル「注文履歴」整页源代码。小计标税込，单价不再乘 1.1。不读取送付先。",
  },
  {
    id: "storegk",
    name: "store-gk.com",
    supports: ["商品 URL", "订单页源代码"],
    note: "注文履歴整页源代码。单价按税抜再乘 1.1。一页多笔时只勾选同一注文番号。",
  },
  {
    id: "pricafe",
    name: "pricafe.shop",
    supports: ["商品 URL", "订单页源代码"],
    note: "プリンセスカフェ「注文履歴」整页源代码。单价按税抜再乘 1.1。每件商品的发货时间从品名里读。",
  },
  {
    id: "zozo",
    name: "zozo.jp",
    supports: ["商品页源代码", "订单详情源代码"],
    note: "用「注文内容の詳細」。订单列表页不行。商品链接常被拦，改贴源代码，颜色和尺码各一行。",
  },
  {
    id: "mall",
    name: "&mall",
    supports: ["商品 URL", "Elements HTML", "订单 JSON"],
    note: "订单不要用查看源代码。点完もっと見る后复制列表，或贴 shop-order-skus JSON。",
  },
  {
    id: "vvstore",
    name: "vvstore.jp",
    supports: ["订单页源代码", "商品 URL"],
    note: "「ご注文履歴詳細」整页源代码。导入后可贴商品页回填 JAN。",
  },
  {
    id: "sofmap",
    name: "sofmap.com",
    supports: ["商品 URL", "商品页源代码", "订单页源代码"],
    note: "商品页含 JAN。订单用「お取引の詳細」整页源代码。",
  },
  {
    id: "cystore",
    name: "cystore.com",
    supports: ["商品页源代码", "订单页源代码"],
    note: "「購入履歴詳細」整页源代码。含单价、数量、运费、注文番号。通常无 JAN。商品链接会被网站拒绝，改贴源代码。",
  },
  {
    id: "amnibus",
    name: "amnibus.com",
    supports: ["商品 URL", "订单卡片 HTML"],
    note: "商品页的単品和 BOX 各一行。订单粘贴一笔注文的 historyCard。价格是税込单价。无标价的景品按 0。没有条形码。多笔卡片请分开贴。",
  },
  {
    id: "aniplex",
    name: "online.aniplex.co.jp",
    supports: ["商品 URL", "订单详情源代码"],
    note: "商品页的 Blu-ray / DVD 各一行。订单在「購入履歴」里打开一笔注文后，粘贴整页源代码。単価（税込）是单价。商品代码不是条形码。",
  },
  {
    id: "movic",
    name: "movic.jp",
    supports: ["商品 URL", "订单详情源代码"],
    note: "「購入履歴詳細」整页源代码。行内合计除以数量得到税込单价。購入履歴列表没有数量和单价。订单页无条形码。会再打开商品页，取主图。",
  },
  {
    id: "yahoo-shopping",
    name: "Yahoo!购物",
    supports: ["商品 URL", "订单页源代码"],
    note: "「注文履歴詳細」整页源代码。单价为税込。同链接不同规格分开。订单页无条形码。",
  },
  {
    id: "animate",
    name: "animate-onlineshop.jp",
    supports: ["商品页源代码", "订单页源代码"],
    note: "「注文履歴」整页源代码。行内金额是小计，单价=小计除以数量。特典行跳过。商品图文件名校验通过时填入条形码。商品链接常要排队，改贴源代码。",
  },
  {
    id: "gamers",
    name: "gamers.co.jp",
    supports: ["商品 URL", "订单页源代码"],
    note: "「注文履歴」里展开一笔注文后粘贴。N点旁边的金额是小计。会再打开商品页，取店舗予約用バーコード作为条形码。",
  },
  {
    id: "eeo",
    name: "eeo.today",
    supports: ["商品 URL", "订单页源代码"],
    note: "「ご注文履歴詳細」整页源代码。邮件里的商品コード可回填 JAN。",
  },
  {
    id: "medicos",
    name: "medicos-e-shop.net",
    supports: ["商品 URL", "订单页源代码"],
    note: "「購入履歴詳細」整页源代码。邮件 BOXJAN 可回填 JAN。",
  },
  {
    id: "yostar",
    name: "shop.yostar.co.jp",
    supports: ["商品 URL", "订单页已渲染 HTML", "订单 JSON", "商品 JSON"],
    note: "现名 StarFolio SHOP，新旧网址的商品链接都能直接抓。查看源代码是空壳。已打开的订单详情可整页复制。也可贴 Network 的 order/detail JSON。单价是单价行，小计不是单价。",
  },
  {
    id: "base",
    name: "BASE",
    supports: ["商品 URL", "收据页源代码"],
    note: "商品链接含 shop.chara-pic.com。收据是 c.thebase.in 的「ご注文情報照会」整页源代码。单价为税込。同链接不同规格分开。不读取购买者和运单号。",
  },
  {
    id: "stores",
    name: "*.stores.jp",
    supports: ["商品 URL", "商品页源代码", "已渲染订单 HTML", "订单 JSON"],
    note: "注文用已渲染「購入詳細」，或 Network 的订单 JSON。行金额是小计。商品链接常被拦，改贴源代码。",
  },
  {
    id: "futureshop",
    name: "KADOKAWA / JUMP CS",
    supports: ["商品 URL"],
    note: "商品页直接抓取，单价税込。購入履歴詳細可粘贴源代码，行合计除以数量。13位商品代码校验通过时填入条形码。",
  },
  {
    id: "miraithings",
    name: "miraithings.com",
    supports: ["商品 URL", "订单页源代码"],
    note: "「注文履歴」整页源代码。",
  },
  {
    id: "asobi",
    name: "asobi store",
    supports: ["商品 URL"],
    note: "商品页直接抓取。订单页尚未接入。",
  },
  {
    id: "hobbysearch",
    name: "1999.co.jp",
    supports: ["商品 URL", "商品页源代码"],
    note: "含 JAN。商品链接常被拦，改贴源代码。",
  },
  {
    id: "hmv",
    name: "HMV / Bic Camera",
    supports: ["商品 URL", "商品页源代码"],
    note: "走通用商品页解析。访问过频时稍后重试。",
  },
  {
    id: "edith",
    name: "edith-online.com",
    supports: ["商品 URL", "订单页源代码"],
    note: "条形码取自商品链接。订单页没有商品链接，先抓过商品页的会自动补上链接和条形码。",
  },
  {
    id: "ufotable",
    name: "webshop.ufotable.co.jp",
    supports: ["商品 URL"],
    note: "Blu-ray / DVD 等不同版本各一行。订单页尚未接入。",
  },
  {
    id: "other-orders",
    name: "还支持订单页的店",
    supports: ["订单页源代码"],
    note: "canime.jp（ポニーキャニオン）、camos-store.com、hmv.co.jp、hobbystock.jp、wego.jp、p-bandai.jp、felissimo.co.jp、tohoentertainmentonline.com，以及 bushiroad-store 等旧版 Shopify。粘贴单笔订单详情页的整页源代码。",
  },
  {
    id: "goods-shops",
    name: "周边、书店和人偶店",
    supports: ["商品 URL", "列表页 URL", "商品页源代码"],
    note: "online.parco.jp、store.toei-anim.co.jp、lifetunes-mall.jp、ichijin-shop.jp、kyoanishop.com、pochimart.com、fumo-collection.com、jumpshop-benelic.com、market.algernonproduct.co.jp、7net.omni7.jp、melonbooks.co.jp、dollfie.ec.volks.co.jp、dolk.jp、victor-store.jp、official-goods-store.jp、team-ec.jp。颜色、尺码等款式各一行，请勾选要的。メロンブックス 的 R18 作品要先在浏览器里确认年龄，再粘贴源代码。订单页尚未接入。",
  },
  {
    id: "other-products",
    name: "其他可直接抓的店",
    supports: ["商品 URL"],
    note: "canime.jp、hobbystock.jp、felissimo.co.jp、goods.hakusensha-shop.jp、karaokemanekineko-onlineshop.com。",
  },
  {
    id: "source-only",
    name: "会拒绝自动抓取的店",
    supports: ["商品页源代码", "列表页源代码"],
    note: "tohoentertainmentonline.com、p-bandai.jp、amiami.jp。用浏览器打开网页，查看网页源代码，全选复制后粘贴。用浏览器翻译过的网页，请先关掉翻译。",
  },
];
