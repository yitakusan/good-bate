import assert from "node:assert/strict";
import test from "node:test";
import { retryWhenRateLimited } from "../src/scrapeDelay.ts";
import {
  looksLikeHtmlOrJsonPaste,
  mergeScrapeProducts,
  notLinksText,
  scrapeProductMatchKey,
  splitScrapeLines,
} from "../src/scrapePaste.ts";

function row(name, source_url = "", extra = {}) {
  return { name, source_url, barcode: "", qty: null, needs_choice: false, ...extra };
}

test("links are found with numbering, names, commas or a missing line break around them", () => {
  const { urls, notLinks } = splitScrapeLines(
    [
      "1. https://wego.jp/products/a",
      "缶バッジ https://www.pricafe.shop/view/item/000000020353?category_page_id=ct1665",
      "https://a.jp/products/1,https://a.jp/products/2",
      "https://a.jp/products/3https://a.jp/products/4",
      "mono-mo.com/products/トレーディング缶バッジ",
      "https://WEGO.jp/products/a",
    ].join("\n"),
  );
  assert.deepEqual(urls, [
    "https://wego.jp/products/a",
    "https://www.pricafe.shop/view/item/000000020353?category_page_id=ct1665",
    "https://a.jp/products/1",
    "https://a.jp/products/2",
    "https://a.jp/products/3",
    "https://a.jp/products/4",
    "https://mono-mo.com/products/トレーディング缶バッジ",
  ]);
  assert.deepEqual(notLinks, []);
});

test("product names and cut-off markup are reported, not fetched", () => {
  const lines = [
    "S.H.Figuarts 孫悟空 Ver.2.0 - 4573102661234",
    'data-src="https://img.jp/a.jpg" alt="x"',
    "location:location.pathname",
    "缶バッジ",
  ];
  assert.deepEqual(splitScrapeLines(lines.join("\n")), { urls: [], notLinks: lines });
  assert.match(notLinksText(lines), /等 4 行不是链接/);
  assert.equal(notLinksText([]), "");
});

test("source copied from the middle of a page still counts as HTML", () => {
  const fragment = 'uct"><span>数量</span>'.concat("<li><p>a</p></li>".repeat(6));
  assert.equal(looksLikeHtmlOrJsonPaste(fragment), true);
});

test("one product has one key whichever link leads to it", () => {
  const same = [
    ["https://www.the-chara.com/shopdetail/000000090718/ct7/page1/", "https://www.the-chara.com/view/item/000000090718"],
    ["https://shop.starfolio.co.jp/products/detail/5923", "https://shop.yostar.co.jp/products/detail/5923"],
    ["https://a.sofmap.com/product_detail.aspx?sku=123&gid=1", "https://www.sofmap.com/product_detail.aspx?sku=123"],
    ["https://x.jp/collections/new/products/t?variant=1", "https://x.jp/products/t"],
    ["https://store.shopping.yahoo.co.jp/s/item1.html?sc_i=shp", "https://store.shopping.yahoo.co.jp/s/item1.html"],
    ["https://victor-store.jp/item/112397?unselected=1", "https://victor-store.jp/item/112397"],
    ["https://team-ec.jp/product/80868/%E3%80%902027%E5%B9%B4%E3%80%91", "https://team-ec.jp/product/80868"],
    ["https://official-goods-store.jp/tgs/product/detail/TGS001", "https://official-goods-store.jp/tgs/v2/product/detail/TGS001"],
    ["https://dolk.jp/portal/itemDetail/?ItmID=253105&breadcrumb=no", "https://dolk.jp/portal/itemDetail/?ItmID=253105"],
  ];
  for (const [a, b] of same) {
    assert.equal(scrapeProductMatchKey(row("", a)), scrapeProductMatchKey(row("", b)));
  }
  const different = [
    ["https://www.amiami.jp/top/detail/detail?scode=FIG-1", "https://www.amiami.jp/top/detail/detail?scode=FIG-2"],
    ["https://x.jp/item.php?id=1", "https://x.jp/item.php?id=2"],
    ["https://a.jp/products/t", "https://b.jp/products/t"],
    ["https://x.jp/product/2026/a", "https://x.jp/product/2026/b"],
  ];
  for (const [a, b] of different) {
    assert.notEqual(scrapeProductMatchKey(row("", a)), scrapeProductMatchKey(row("", b)));
  }
});

test("styles that share one link stay separate rows", () => {
  const link = "https://amnibus.com/products/detail/138665";
  const order = [row("缶バッジ (単品)", link, { qty: 2 }), row("缶バッジ (BOX)", link, { qty: 1 })];
  assert.deepEqual(mergeScrapeProducts([], order).added, [0, 1]);
  // 再贴另一张订单，里面是同一链接的另一款
  const { next, added } = mergeScrapeProducts([order[0]], [order[1]]);
  assert.deepEqual(added, [1]);
  assert.equal(next.length, 2);
});

test("a product page fills the JAN of the matching style only", () => {
  const link = "https://cocollabo.net/products/4570140164796";
  const order = [row("ロンT (L)", link, { qty: 1 })];
  const page = [
    row("ロンT - M", `${link}?variant=1`, { barcode: "4570140164796", needs_choice: true }),
    row("ロンT - L", `${link}?variant=2`, { barcode: "4570140164802", needs_choice: true }),
  ];
  const { next, added, janFilled } = mergeScrapeProducts(order, page);
  assert.deepEqual(janFilled, [{ index: 0, barcode: "4570140164802" }]);
  assert.deepEqual(added, [1]);
  assert.equal(next[1].name, "ロンT - M");
  assert.equal(order[0].barcode, "");
  assert.deepEqual(mergeScrapeProducts(next, page).added, []);
});

test("a lone product page row fills its order row even when the names differ", () => {
  const link = "https://www.vvstore.jp/products/detail/77";
  const order = [row("【特典付き】フィギュア", link, { qty: 1 })];
  const page = [row("フィギュア", link, { barcode: "4573102661234" })];
  assert.deepEqual(mergeScrapeProducts(order, page).janFilled, [{ index: 0, barcode: "4573102661234" }]);
  assert.deepEqual(mergeScrapeProducts(order, page, { 0: "4900000000000" }).janFilled, []);
  // 链接已指明是另一款时不能补
  const styled = [row("フィギュア - 赤", `${link}?variant=9`, { barcode: "4573102661234" })];
  assert.deepEqual(mergeScrapeProducts(order, styled).janFilled, []);
});

test("rate-limited scrapes wait as long as the server says, then go on", async () => {
  const waits = [];
  let calls = 0;
  const scrape = async () => {
    calls += 1;
    if (calls < 3) throw Object.assign(new Error("429"), { retryAfter: 7 });
    return "ok";
  };
  const result = await retryWhenRateLimited(scrape, () => {}, async (ms) => void waits.push(ms));
  assert.equal(result, "ok");
  assert.deepEqual(waits, [7000, 7000]);
  await assert.rejects(
    retryWhenRateLimited(async () => { throw new Error("404"); }, () => {}, async () => {}),
    /404/,
  );
});
