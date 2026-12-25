// ============================================================
// FEATURE: ORDER_REQUEST
//
// [功能] 顾客下单页（路由 /apply）
// [用途] 一页完成：贴链接 → 获取商品 → 填数量 → 确认提交，直接进员工的「申请单」
//
// [页面]
// frontend/src/ApplyPage.tsx
//
// [前端 API]
// frontend/src/api.ts → fetchMe / logout / publicScrapeUrl / createOrderRequests
//
// [后端接口]
// POST /api/public/scrape
// POST /api/public/order-requests/batch
//
// [后端] backend/app/services/order_requests.py
// [数据库] order_requests
// [代码索引] docs/CODE_INDEX.md#feature-order_request
// ============================================================
import { useEffect, useRef, useState } from "react";

import AuthPanel from "./AuthPanel";
import {
  looksLikeHtmlOrJsonPaste,
  mergeScrapeProducts,
  normalizeHtmlPaste,
  notLinksText,
  splitScrapeLines,
} from "./scrapePaste";
import {
  AuthUser,
  ScrapeProduct,
  createOrderRequests,
  fetchMe,
  logout,
  publicScrapeUrl,
} from "./api";
import {
  batchScrapeDelayMs,
  retryWhenRateLimited,
  waitForBatchScrape,
} from "./scrapeDelay";

/** 和后端 OrderRequestBatchCreate 的上限一致 */
const MAX_ITEMS_PER_SUBMIT = 200;

type CartRow = { product: ScrapeProduct; picked: boolean; qty: string };

function errorText(error: unknown) {
  const text = error instanceof Error ? error.message : String(error);
  return text.replace(/^"|"$/g, "");
}

function formatYen(value: number) {
  return `¥${value.toLocaleString("ja-JP")}`;
}

function qtyOf(row: CartRow) {
  return Math.max(1, Math.floor(Number(row.qty)) || 1);
}

/** 抓到的商品并进清单。列表页和多款式商品由顾客自己挑，不自动勾选。 */
function addProducts(rows: CartRow[], products: ScrapeProduct[]) {
  const { next, added } = mergeScrapeProducts(rows.map((row) => row.product), products);
  return {
    rows: next.map((product, index) =>
      rows[index]
        ? { ...rows[index], product }
        : { product, picked: !product.needs_choice, qty: "1" }),
    added: added.length,
    unpicked: added.filter((index) => next[index].needs_choice).length,
  };
}

export default function ApplyPage() {
  const [links, setLinks] = useState("");
  const [rows, setRows] = useState<CartRow[]>([]);
  const [busy, setBusy] = useState<"" | "scrape" | "submit">("");
  const [error, setError] = useState("");
  const [message, setMessage] = useState("");
  const [submitted, setSubmitted] = useState(0);
  const [authUser, setAuthUser] = useState<AuthUser | null>(null);
  const [accountMenuOpen, setAccountMenuOpen] = useState(false);
  const accountMenuRef = useRef<HTMLDivElement | null>(null);
  const noticeRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    fetchMe().then(setAuthUser, () => setAuthUser(null));
  }, []);

  useEffect(() => {
    if (!accountMenuOpen) return;
    function onDocClick(ev: MouseEvent) {
      const root = accountMenuRef.current;
      if (root && !root.contains(ev.target as Node)) {
        setAccountMenuOpen(false);
      }
    }
    function onKey(ev: KeyboardEvent) {
      if (ev.key === "Escape") setAccountMenuOpen(false);
    }
    document.addEventListener("mousedown", onDocClick);
    document.addEventListener("keydown", onKey);
    return () => {
      document.removeEventListener("mousedown", onDocClick);
      document.removeEventListener("keydown", onKey);
    };
  }, [accountMenuOpen]);

  /** 提示在页面上方，清单长的时候提交按钮在最下面，不滚上去就看不到 */
  function showNotice() {
    window.requestAnimationFrame(() => noticeRef.current?.scrollIntoView({ block: "center" }));
  }

  async function onAccountLogout() {
    setAccountMenuOpen(false);
    try {
      await logout();
    } catch {
      /* still clear local session UI */
    }
    setAuthUser(null);
  }

  async function onScrape() {
    setError("");
    setMessage("");
    setSubmitted(0);

    // 拒绝自动抓取的店，提示会请顾客改贴网页源代码
    if (looksLikeHtmlOrJsonPaste(links)) {
      setBusy("scrape");
      try {
        const result = await publicScrapeUrl("", normalizeHtmlPaste(links));
        const merged = addProducts(rows, result.products || []);
        setRows(merged.rows);
        setMessage(result.message || `加了 ${merged.added} 款商品。`);
        if (merged.added) setLinks("");
      } catch (err) {
        setError(errorText(err));
      } finally {
        setBusy("");
      }
      return;
    }

    const { urls, notLinks } = splitScrapeLines(links);
    const skipped = notLinksText(notLinks);
    if (!urls.length) {
      setError(skipped || "请先贴上商品链接，每行一个。");
      return;
    }
    setBusy("scrape");
    let working = rows;
    let addedTotal = 0;
    let unpickedTotal = 0;
    let onlyMessage = "";
    const failed: { url: string; reason: string }[] = [];
    for (let i = 0; i < urls.length; i += 1) {
      const url = urls[i];
      const progress = urls.length > 1 ? ` ${i + 1}/${urls.length}` : "";
      if (i > 0) {
        await waitForBatchScrape(
          batchScrapeDelayMs(urls[i - 1], url, failed[failed.length - 1]?.url === urls[i - 1]),
        );
      }
      setMessage(`正在获取商品${progress}…`);
      try {
        const result = await retryWhenRateLimited(
          () => publicScrapeUrl(url),
          (seconds) => setMessage(`链接有点多，等 ${seconds} 秒后继续${progress}…`),
        );
        const merged = addProducts(working, result.products || []);
        working = merged.rows;
        setRows(working);
        addedTotal += merged.added;
        unpickedTotal += merged.unpicked;
        if (urls.length === 1) onlyMessage = result.message;
        if (!result.products?.length) {
          failed.push({ url, reason: result.message || "没有找到商品" });
        }
      } catch (err) {
        failed.push({ url, reason: errorText(err) });
      }
    }
    // 没抓到的留在输入框里，抓到的清掉
    setLinks([...failed.map((item) => item.url), ...notLinks].join("\n"));
    if (addedTotal) {
      setMessage(
        onlyMessage ||
          `加了 ${addedTotal} 款商品${unpickedTotal ? `，其中 ${unpickedTotal} 款有多个款式或来自列表页，请勾选要的` : ""}。`,
      );
    } else {
      setMessage(failed.length < urls.length ? "这些商品清单里已经有了。" : "");
    }
    setError(
      [...failed.map((item) => `${item.url}\n${item.reason}`), skipped]
        .filter(Boolean)
        .join("\n"),
    );
    setBusy("");
  }

  function updateRow(index: number, change: Partial<CartRow>) {
    setRows((current) => current.map((row, i) => (i === index ? { ...row, ...change } : row)));
  }

  const picked = rows.filter((row) => row.picked);
  const pieces = picked.reduce((sum, row) => sum + qtyOf(row), 0);
  const total = picked.reduce((sum, row) => sum + (row.product.unit_cost ?? 0) * qtyOf(row), 0);
  const unpriced = picked.filter((row) => row.product.unit_cost == null).length;

  async function onSubmit() {
    if (picked.length > MAX_ITEMS_PER_SUBMIT) {
      setError(`一次最多提交 ${MAX_ITEMS_PER_SUBMIT} 款，请分几次提交。`);
      showNotice();
      return;
    }
    setBusy("submit");
    setError("");
    setMessage("");
    try {
      const created = await createOrderRequests(
        picked.map((row) => ({
          name: row.product.name,
          shop: row.product.shop,
          unit_cost: row.product.unit_cost,
          image_url: row.product.image_url,
          source_url: row.product.source_url,
          ip: row.product.ip,
          barcode: row.product.barcode.trim(),
          qty: qtyOf(row),
          contact: "",
          note: "",
        })),
      );
      setRows([]);
      setSubmitted(created.length);
    } catch (err) {
      const reason = errorText(err);
      if (reason.includes("login required")) {
        setAuthUser(null);
        setError("登录过期了，请在下面重新登录再提交，清单还在。");
      } else {
        setError(`没有提交成功，清单还在，可以再试一次。\n${reason}`);
      }
    } finally {
      setBusy("");
      showNotice();
    }
  }

  return (
    <div className="apply-page">
      <header className="apply-hero">
        <div className="apply-hero-main">
          <p className="apply-brand">Stockgood</p>
          <h1>下单</h1>
          <p className="apply-lead">贴上商品链接，填好数量，提交就行。</p>
        </div>
        <div className="apply-account" ref={accountMenuRef}>
          {authUser ? (
            <div className={`apply-account-menu${accountMenuOpen ? " open" : ""}`}>
              <button
                type="button"
                className="apply-account-name"
                title={authUser.email}
                aria-expanded={accountMenuOpen}
                aria-haspopup="menu"
                onClick={() => setAccountMenuOpen((open) => !open)}
              >
                {authUser.display_name || authUser.email}
              </button>
              {accountMenuOpen ? (
                <div className="apply-account-dropdown" role="menu">
                  <a
                    role="menuitem"
                    className="apply-account-dropdown-item"
                    href="/me"
                    onClick={() => setAccountMenuOpen(false)}
                  >
                    我的订单
                  </a>
                  <button
                    type="button"
                    role="menuitem"
                    className="apply-account-dropdown-item"
                    onClick={() => void onAccountLogout()}
                  >
                    退出
                  </button>
                </div>
              ) : null}
            </div>
          ) : (
            <a className="apply-account-link" href="/me">
              登录
            </a>
          )}
        </div>
      </header>

      <div ref={noticeRef} aria-live="polite">
        {error ? <p className="error">{error}</p> : null}
        {message ? <p className="ok-msg">{message}</p> : null}
        {submitted ? (
          <p className="ok-msg">
            已提交 {submitted} 款，我们会尽快处理。<a href="/me">看我的订单</a>
          </p>
        ) : null}
      </div>

      <section className="apply-panel">
        <label className="apply-links">
          商品链接
          <textarea
            rows={3}
            value={links}
            readOnly={busy === "scrape"}
            onChange={(e) => setLinks(e.target.value)}
            placeholder="每行贴一个链接"
          />
        </label>
        <button
          type="button"
          className={`btn apply-fetch${rows.length ? "" : " btn-primary"}`}
          disabled={Boolean(busy) || !links.trim()}
          onClick={() => void onScrape()}
        >
          {busy === "scrape" ? "获取中…" : "获取商品"}
        </button>

        {rows.length ? (
          <>
            <ul className="apply-cart">
              {rows.map((row, index) => (
                <li key={`${row.product.source_url}-${index}`} className={row.picked ? "" : "is-off"}>
                  <label className="apply-cart-main">
                    <input
                      type="checkbox"
                      checked={row.picked}
                      onChange={(e) => updateRow(index, { picked: e.target.checked })}
                    />
                    {row.product.image_url ? (
                      <img
                        className="thumb"
                        src={row.product.image_url}
                        alt=""
                        referrerPolicy="no-referrer"
                      />
                    ) : (
                      <span className="thumb placeholder" />
                    )}
                    <span>
                      <strong>{row.product.name}</strong>
                      <span className="muted">
                        {[
                          row.product.unit_cost != null ? formatYen(row.product.unit_cost) : "没标价",
                          row.product.shop,
                        ].filter(Boolean).join("，")}
                      </span>
                    </span>
                  </label>
                  {row.picked ? (
                    <div className="apply-qty">
                      <button
                        type="button"
                        aria-label={`${row.product.name} 减一件`}
                        disabled={qtyOf(row) <= 1}
                        onClick={() => updateRow(index, { qty: String(qtyOf(row) - 1) })}
                      >
                        −
                      </button>
                      <input
                        type="number"
                        inputMode="numeric"
                        min={1}
                        aria-label={`${row.product.name} 数量`}
                        value={row.qty}
                        onFocus={(e) => e.target.select()}
                        onChange={(e) => updateRow(index, { qty: e.target.value })}
                        onBlur={() => updateRow(index, { qty: String(qtyOf(row)) })}
                      />
                      <button
                        type="button"
                        aria-label={`${row.product.name} 加一件`}
                        onClick={() => updateRow(index, { qty: String(qtyOf(row) + 1) })}
                      >
                        +
                      </button>
                    </div>
                  ) : null}
                </li>
              ))}
            </ul>
            <div className="apply-submit">
              <p>
                <b>{picked.length} 款 {pieces} 件</b>
                <strong>{formatYen(total)}</strong>
                {unpriced ? <span className="muted">另有 {unpriced} 款没标价</span> : null}
              </p>
              {authUser ? (
                <button
                  type="button"
                  className="btn btn-primary"
                  disabled={Boolean(busy) || !picked.length}
                  onClick={() => void onSubmit()}
                >
                  {busy === "submit" ? "提交中…" : "确认提交"}
                </button>
              ) : null}
            </div>
          </>
        ) : null}
      </section>

      {rows.length && !authUser ? (
        <AuthPanel title="登录后就能提交" allowRegister onSuccess={setAuthUser} />
      ) : null}
    </div>
  );
}
