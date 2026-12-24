// ============================================================
// FEATURE: ORDER_REQUEST
//
// [功能] 顾客订单申请页（路由 /apply）
// [用途] 登录后按步骤选商品、确认清单、提交；待付定金在「进度」确认
//
// [页面]
// frontend/src/ApplyPage.tsx
//
// [前端 API]
// frontend/src/api.ts → publicScrapeUrl / createOrderRequests /
//   fetchPublicOrderRequests / confirmDeposit
//
// [后端接口]
// POST /api/public/scrape
// POST /api/public/order-requests
// GET  /api/public/order-requests
// POST /api/me/order-requests/{code}/confirm-deposit
//
// [后端] backend/app/services/order_requests.py
// [数据库] order_requests
// [代码索引] docs/CODE_INDEX.md#feature-order_request
// ============================================================
import { useEffect, useRef, useState } from "react";

import {
  looksLikeHtmlOrJsonPaste,
  mergeScrapeProducts,
  normalizeHtmlPaste,
  notLinksText,
  parseScrapeUrls,
  splitScrapeLines,
} from "./scrapePaste";
import {
  AuthUser,
  OrderRequestPublic,
  ScrapeProduct,
  confirmDeposit,
  createOrderRequests,
  fetchMe,
  fetchMeta,
  fetchMyOrderRequests,
  fetchPublicOrderRequests,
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

function errorText(error: unknown) {
  return error instanceof Error ? error.message : String(error);
}

function formatYen(value: number | null | undefined) {
  if (value == null || Number.isNaN(value)) return "—";
  return `¥${value.toLocaleString("ja-JP")}`;
}

function orderNo(req: OrderRequestPublic) {
  return (req.account_order_no || req.request_code || "").trim() || "—";
}

function amountOf(req: OrderRequestPublic) {
  if (req.amount != null) return req.amount;
  if (req.unit_cost == null) return null;
  return req.unit_cost * req.qty;
}

export default function ApplyPage() {
  const [scrapeUrlValue, setScrapeUrlValue] = useState("");
  const [scrapeBusy, setScrapeBusy] = useState(false);
  const [collection, setCollection] = useState<ScrapeProduct[]>([]);
  const [collectionPick, setCollectionPick] = useState<number[]>([]);
  const [collectionQty, setCollectionQty] = useState<Record<number, string>>({});
  const [collectionBarcode, setCollectionBarcode] = useState<
    Record<number, string>
  >({});
  const [collectionPrice, setCollectionPrice] = useState<Record<number, string>>(
    {},
  );
  const [contact, setContact] = useState("");
  const [note, setNote] = useState("");
  const [error, setError] = useState("");
  const [message, setMessage] = useState("");
  const [authUser, setAuthUser] = useState<AuthUser | null>(null);
  const [depositRate, setDepositRate] = useState(0.3);
  const [pendingMine, setPendingMine] = useState<OrderRequestPublic[]>([]);
  const [depositBusy, setDepositBusy] = useState("");
  const [accountMenuOpen, setAccountMenuOpen] = useState(false);
  const accountMenuRef = useRef<HTMLDivElement | null>(null);
  const errorRef = useRef<HTMLParagraphElement>(null);
  const [applyView, setApplyView] = useState<"order" | "progress">("order");
  const [applyStep, setApplyStep] = useState<"pick" | "review" | "submit">(
    "pick",
  );

  const [requests, setRequests] = useState<OrderRequestPublic[]>([]);
  const [statusFilter, setStatusFilter] = useState("");
  const [listError, setListError] = useState("");
  const [listLoading, setListLoading] = useState(false);

  async function loadRequests(filter = statusFilter) {
    setListLoading(true);
    setListError("");
    try {
      setRequests(await fetchPublicOrderRequests(filter || undefined));
    } catch (err) {
      setListError(errorText(err));
    } finally {
      setListLoading(false);
    }
  }

  /** 提示在页面上方，清单长的时候按钮在最下面，不滚上去就看不到 */
  function showError(text: string) {
    setError(text);
    window.requestAnimationFrame(() => errorRef.current?.scrollIntoView({ block: "center" }));
  }

  async function loadPendingMine(user = authUser) {
    if (!user) {
      setPendingMine([]);
      return;
    }
    try {
      setPendingMine(await fetchMyOrderRequests("pending_payment"));
    } catch {
      setPendingMine([]);
    }
  }

  useEffect(() => {
    void (async () => {
      try {
        const meta = await fetchMeta();
        setAuthUser(meta.user ?? null);
        if (typeof meta.deposit_rate === "number" && meta.deposit_rate > 0) {
          setDepositRate(meta.deposit_rate);
        }
        await loadPendingMine(meta.user ?? null);
      } catch {
        try {
          setAuthUser(await fetchMe());
        } catch {
          setAuthUser(null);
        }
      }
    })();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  useEffect(() => {
    void loadRequests();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [statusFilter]);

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

  async function onAccountLogout() {
    setAccountMenuOpen(false);
    try {
      await logout();
    } catch {
      /* still clear local session UI */
    }
    setAuthUser(null);
    setPendingMine([]);
  }

  function unitAt(index: number): number | null {
    const product = collection[index];
    if (!product) return null;
    const priceText = (collectionPrice[index] || "").trim();
    const unit =
      priceText === ""
        ? product.unit_cost
        : Number.isFinite(Number(priceText))
          ? Number(priceText)
          : product.unit_cost;
    if (unit == null || !Number.isFinite(unit)) return null;
    return unit;
  }

  function qtyAt(index: number) {
    return Math.max(1, Number(collectionQty[index]) || 1);
  }

  const selectedDepositTotal = (() => {
    let goods = 0;
    let missing = 0;
    for (const index of collectionPick) {
      const product = collection[index];
      if (!product) continue;
      const unit = unitAt(index);
      const qty = qtyAt(index);
      if (unit == null) {
        missing += 1;
        continue;
      }
      goods += unit * qty;
    }
    return {
      goods,
      deposit: Math.round(goods * depositRate * 100) / 100,
      missing,
      ratePct: Math.round(depositRate * 100),
    };
  })();

  function appendScrapeProducts(
    products: ScrapeProduct[],
    existing: ScrapeProduct[],
  ) {
    const { next, added: newIndexes } = mergeScrapeProducts(existing, products);
    if (!newIndexes.length) return { next: existing, added: 0, unpicked: 0 };
    // 列表页和多款式商品由顾客自己挑，不自动勾选
    const toPick = newIndexes.filter((index) => !next[index].needs_choice);
    setCollection(next);
    setCollectionPick((pick) => [...pick, ...toPick]);
    setCollectionQty((qtyMap) => {
      const copy = { ...qtyMap };
      for (const index of newIndexes) copy[index] = copy[index] || "1";
      return copy;
    });
    setCollectionPrice((priceMap) => {
      const copy = { ...priceMap };
      for (const index of newIndexes) {
        const product = next[index];
        copy[index] =
          copy[index] ||
          (product.unit_cost != null ? String(product.unit_cost) : "");
      }
      return copy;
    });
    setCollectionBarcode((barcodeMap) => {
      const copy = { ...barcodeMap };
      for (const index of newIndexes) {
        const product = next[index];
        copy[index] = copy[index] || (product.barcode || "").trim();
      }
      return copy;
    });
    return {
      next,
      added: newIndexes.length,
      unpicked: newIndexes.length - toPick.length,
    };
  }

  async function onScrape() {
    const raw = scrapeUrlValue;
    if (looksLikeHtmlOrJsonPaste(raw)) {
      const html = normalizeHtmlPaste(raw);
      setScrapeBusy(true);
      setError("");
      setMessage("正在解析粘贴的页面 HTML / JSON…");
      try {
        const result = await publicScrapeUrl("", html);
        const { added } = appendScrapeProducts(result.products || [], collection);
        setMessage(
          result.message ||
            `已从 HTML 解析，新增 ${added} 条商品`,
        );
        if (added) setScrapeUrlValue("");
      } catch (err) {
        setError(errorText(err));
      } finally {
        setScrapeBusy(false);
      }
      return;
    }

    const { urls, notLinks } = splitScrapeLines(raw);
    const skipped = notLinksText(notLinks);
    if (!urls.length) {
      setError(
        skipped +
          "请粘贴网址（每行一个），或粘贴 F12→Elements 的列表 outerHTML / Network JSON（&mall）",
      );
      return;
    }
    setScrapeBusy(true);
    setError("");
    setMessage("");
    let addedTotal = 0;
    let unpickedTotal = 0;
    let ok = 0;
    let onlyMessage = "";
    let working = collection;
    const failures: string[] = [];
    let previousFailed = false;
    try {
      for (let i = 0; i < urls.length; i += 1) {
        const url = urls[i];
        if (i > 0) {
          const delayMs = batchScrapeDelayMs(
            urls[i - 1],
            url,
            previousFailed,
          );
          setMessage(`等待 ${Math.ceil(delayMs / 1000)} 秒后继续抓取 ${i + 1}/${urls.length}…`);
          await waitForBatchScrape(delayMs);
        }
        setMessage(`正在抓取 ${i + 1}/${urls.length}…`);
        previousFailed = false;
        try {
          const result = await retryWhenRateLimited(
            () => publicScrapeUrl(url),
            (seconds) =>
              setMessage(`抓得太快，等 ${seconds} 秒后继续 ${i + 1}/${urls.length}…`),
          );
          ok += 1;
          const { next, added, unpicked } = appendScrapeProducts(
            result.products || [],
            working,
          );
          working = next;
          addedTotal += added;
          unpickedTotal += unpicked;
          if (urls.length === 1) onlyMessage = result.message;
          if (!result.products?.length) {
            failures.push(`${url} → ${result.message || "无商品"}`);
            previousFailed = true;
          }
        } catch (err) {
          failures.push(`${url} → ${errorText(err)}`);
          previousFailed = true;
        }
      }
      const failText = failures.length
        ? `；失败 ${failures.length}：${failures.slice(0, 3).join("；")}`
        : "";
      const pickText = unpickedTotal
        ? `，其中 ${unpickedTotal} 条是列表页或多款式的商品，请自己勾选要的`
        : "";
      setMessage(
        onlyMessage
          ? `${onlyMessage}${addedTotal ? "" : "（清单里已经有了）"}`
          : `抓取完成：成功 ${ok}/${urls.length} 个链接，新增 ${addedTotal} 条商品${pickText}${failText}`,
      );
      if (failures.length || skipped) {
        setError([...failures.slice(0, 5), skipped].filter(Boolean).join("\n"));
      }
    } finally {
      setScrapeBusy(false);
    }
  }

  function clearCollection() {
    setCollection([]);
    setCollectionPick([]);
    setCollectionQty({});
    setCollectionPrice({});
    setCollectionBarcode({});
  }

  async function onSubmitRequests() {
    if (!authUser) {
      showError("请先登录后再提交订单");
      return;
    }
    if (!collectionPick.length) {
      showError("请至少勾选一件");
      return;
    }
    if (selectedDepositTotal.missing > 0) {
      showError("所选商品须填写单价，才能计算 30% 定金");
      return;
    }
    const items = collectionPick.flatMap((index) => {
      const product = collection[index];
      if (!product) return [];
      return [{
        name: product.name,
        shop: product.shop,
        unit_cost: unitAt(index),
        image_url: product.image_url,
        source_url: product.source_url,
        ip: product.ip,
        barcode: (collectionBarcode[index] || product.barcode || "").trim(),
        qty: qtyAt(index),
        contact: contact.trim(),
        note: note.trim(),
      }];
    });
    // 整张清单一起成败，所以先说清楚哪几款不合格
    const problems = items.flatMap((item) => {
      let reason = "";
      if (!item.name.trim()) reason = "没有商品名";
      else if (!item.source_url.trim()) reason = "没有商品链接";
      else if (!Number.isInteger(item.qty)) reason = "数量要填整数";
      else if ((item.unit_cost ?? 0) < 0) reason = "单价不能是负数";
      return reason ? [`${item.name || "未命名商品"}：${reason}`] : [];
    });
    if (problems.length) {
      showError(["这几款需要改好或取消勾选，再提交：", ...problems].join("\n"));
      return;
    }
    if (items.length > MAX_ITEMS_PER_SUBMIT) {
      showError(`一次最多提交 ${MAX_ITEMS_PER_SUBMIT} 款，请分几次提交。`);
      return;
    }
    setScrapeBusy(true);
    setError("");
    setMessage("");
    try {
      const created = await createOrderRequests(items);
      setMessage(
        `已创建 ${created.length} 条待付定金申请（需付定金合计约 ${formatYen(selectedDepositTotal.deposit)}）。确认付款后才会正式提交。`,
      );
      clearCollection();
      setScrapeUrlValue("");
      setApplyStep("pick");
      setApplyView("progress");
      await loadPendingMine();
      await loadRequests();
    } catch (err) {
      showError(`没有提交成功，清单还在，可以再试一次。\n${errorText(err)}`);
    } finally {
      setScrapeBusy(false);
    }
  }

  async function onConfirmDeposit(code: string) {
    setDepositBusy(code);
    setError("");
    try {
      await confirmDeposit(code);
      setMessage(`定金已确认，${code} 已正式提交`);
      await loadPendingMine();
      await loadRequests();
    } catch (err) {
      setError(errorText(err));
    } finally {
      setDepositBusy("");
    }
  }

  function openStep(next: "pick" | "review" | "submit") {
    if (next !== "pick" && !collectionPick.length) {
      showError("请至少勾选一件");
      setApplyStep("pick");
      return;
    }
    if (next === "submit" && selectedDepositTotal.missing > 0) {
      showError("所选商品须填写单价，才能计算 30% 定金");
      setApplyStep("review");
      return;
    }
    setError("");
    setApplyStep(next);
  }

  function goNext() {
    if (applyStep === "pick") openStep("review");
    else if (applyStep === "review") openStep("submit");
  }

  function goBack() {
    setError("");
    if (applyStep === "submit") setApplyStep("review");
    else setApplyStep("pick");
  }

  async function onConfirmAllDeposits() {
    if (!pendingMine.length) return;
    setScrapeBusy(true);
    setError("");
    let ok = 0;
    try {
      for (const req of pendingMine) {
        try {
          await confirmDeposit(req.request_code);
          ok += 1;
        } catch (err) {
          showError(`${req.request_code} → ${errorText(err)}`);
          break;
        }
      }
      if (ok) setMessage(`已确认 ${ok} 笔定金并正式提交`);
      await loadPendingMine();
      await loadRequests();
    } finally {
      setScrapeBusy(false);
    }
  }

  const depositSummary = (
    <dl className="apply-sum">
      <div>
        <dt>已选</dt>
        <dd>{collectionPick.length} 款</dd>
      </div>
      <div>
        <dt>商品合计</dt>
        <dd>{formatYen(selectedDepositTotal.goods)}</dd>
      </div>
      <div className="is-main">
        <dt>定金 {selectedDepositTotal.ratePct}%</dt>
        <dd>{formatYen(selectedDepositTotal.deposit)}</dd>
      </div>
      {selectedDepositTotal.missing > 0 ? (
        <p className="error">{selectedDepositTotal.missing} 款没填单价，填好才能提交。</p>
      ) : null}
    </dl>
  );

  return (
    <div className="apply-page apply-page-wide">
      <header className="apply-hero">
        <div className="apply-hero-main">
          <p className="apply-brand">Stockgood</p>
          <h1>订单申请</h1>
          <p className="apply-lead">
            下单分三步完成。进度和待付定金单独查看。
          </p>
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
                    个人主页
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
              登录查看我的申请
            </a>
          )}
        </div>
      </header>

      <nav className="app-nav" aria-label="申请">
        <div className="nav-sections">
          <button
            type="button"
            className={applyView === "order" ? "active" : ""}
            onClick={() => setApplyView("order")}
          >
            下单
          </button>
          <button
            type="button"
            className={applyView === "progress" ? "active" : ""}
            onClick={() => setApplyView("progress")}
          >
            进度
          </button>
        </div>
        <p className="nav-hint">
          {applyView === "progress"
            ? "查看待付定金，并按状态浏览已申请订单。"
            : applyStep === "pick"
              ? "粘贴链接或页面内容，抓取后勾选要买的商品。"
              : applyStep === "review"
                ? "核对单价、数量和备注。定金按所选商品金额计算。"
                : "创建待付定金申请。确认付款后才会正式提交。"}
        </p>
        {applyView === "order" ? (
          <div className="nav-steps">
            {(
              [
                ["pick", "选商品"],
                ["review", "确认清单"],
                ["submit", "提交"],
              ] as const
            ).map(([id, label], index) => (
              <span className="nav-step" key={id}>
                {index > 0 ? (
                  <span className="nav-arrow" aria-hidden>
                    →
                  </span>
                ) : null}
                <button
                  type="button"
                  className={applyStep === id ? "active" : ""}
                  aria-current={applyStep === id ? "step" : undefined}
                  onClick={() => openStep(id)}
                >
                  {index + 1} {label}
                </button>
              </span>
            ))}
          </div>
        ) : null}
      </nav>

      {error ? (
        <p className="error" ref={errorRef} style={{ whiteSpace: "pre-wrap" }}>
          {error}
        </p>
      ) : null}
      {message ? <p className="ok-msg">{message}</p> : null}

      {applyView === "order" && applyStep === "pick" ? (
      <section className="apply-panel">
        <h2>选商品</h2>
        <div className="scrape-bar scrape-bar-batch">
          <label className="grow">
            URL 列表 / HTML 片段 / JSON
            <textarea
              rows={5}
              value={scrapeUrlValue}
              onChange={(e) => setScrapeUrlValue(e.target.value)}
              placeholder={
                "每行一个链接，或粘贴 Elements outerHTML / Network JSON（&mall）\nhttps://jumpcs.shueisha.co.jp/shop/g/g4530430540549/\nhttps://animegood.shop/products/xxx"
              }
            />
          </label>
          <div className="scrape-actions">
            <button
              type="button"
              className="btn btn-primary"
              disabled={scrapeBusy}
              onClick={() => void onScrape()}
            >
              {scrapeBusy
                ? "抓取中…"
                : looksLikeHtmlOrJsonPaste(scrapeUrlValue)
                  ? "解析 HTML"
                  : `批量抓取（${parseScrapeUrls(scrapeUrlValue).length || 0}）`}
            </button>
            {collection.length > 0 && (
              <button type="button" className="btn" onClick={clearCollection}>
                清空清单
              </button>
            )}
          </div>
        </div>

        {collection.length > 0 ? (
          <div className="collection-box">
            <div className="toolbar">
              <span className="muted">
                清单 {collection.length} 条，已选 {collectionPick.length}
              </span>
              <button
                type="button"
                className="btn"
                onClick={() =>
                  setCollectionPick(collection.map((_, index) => index))
                }
              >
                全选
              </button>
              <button
                type="button"
                className="btn"
                onClick={() => setCollectionPick([])}
              >
                取消勾选
              </button>
            </div>
            <div className="collection-list">
              {collection.map((product, index) => (
                <div
                  className="collection-row"
                  key={`${product.source_url}-${index}`}
                >
                  <label className="collection-main">
                    <input
                      type="checkbox"
                      checked={collectionPick.includes(index)}
                      onChange={() =>
                        setCollectionPick((current) =>
                          current.includes(index)
                            ? current.filter((value) => value !== index)
                            : [...current, index],
                        )
                      }
                    />
                    {product.image_url ? (
                      <img
                        className="thumb"
                        src={product.image_url}
                        alt=""
                        referrerPolicy="no-referrer"
                      />
                    ) : (
                      <span className="thumb placeholder" />
                    )}
                    <span>
                      <strong>{product.name}</strong>
                      <span className="muted">
                        {[product.shop, product.unit_cost != null ? formatYen(product.unit_cost) : "没标价"]
                          .filter(Boolean)
                          .join("，")}
                      </span>
                    </span>
                  </label>
                </div>
              ))}
            </div>
          </div>
        ) : (
          <p className="muted">抓取完成后在这里勾选。</p>
        )}
        {collection.length > 0 ? (
          <div className="apply-step-actions">
            <button
              type="button"
              className="btn btn-primary"
              disabled={scrapeBusy}
              onClick={goNext}
            >
              下一步
            </button>
          </div>
        ) : null}
      </section>
      ) : null}

      {applyView === "order" && applyStep === "review" ? (
      <section className="apply-panel">
        <h2>确认清单</h2>
        {collectionPick.length === 0 ? (
          <p className="muted">还没有勾选商品。</p>
        ) : (
          <div className="collection-box">
            <div className="form-grid">
              <label>
                ID编号（可选）
                <input
                  value={contact}
                  onChange={(e) => setContact(e.target.value)}
                  placeholder="你的 ID"
                />
              </label>
              <label>
                备注（可选）
                <input
                  value={note}
                  onChange={(e) => setNote(e.target.value)}
                  placeholder="规格、颜色等"
                />
              </label>
            </div>
            {depositSummary}
            <div className="collection-list">
              {collection.map((product, index) =>
                collectionPick.includes(index) ? (
                  <div
                    className="collection-row"
                    key={`${product.source_url}-${index}`}
                  >
                    <span className="collection-main">
                      {product.image_url ? (
                        <img
                          className="thumb"
                          src={product.image_url}
                          alt=""
                          referrerPolicy="no-referrer"
                        />
                      ) : (
                        <span className="thumb placeholder" />
                      )}
                      <span>
                        <strong>{product.name}</strong>
                        <span className="muted">
                          {[product.shop, product.unit_cost != null ? formatYen(product.unit_cost) : "没标价"]
                            .filter(Boolean)
                            .join("，")}
                        </span>
                      </span>
                    </span>
                    <label className="collection-qty">
                      单价
                      <input
                        type="number"
                        step="0.01"
                        min={0}
                        value={collectionPrice[index] ?? ""}
                        placeholder="JPY"
                        onChange={(e) =>
                          setCollectionPrice({
                            ...collectionPrice,
                            [index]: e.target.value,
                          })
                        }
                      />
                    </label>
                    <label className="collection-qty">
                      JAN
                      <input
                        className="collection-jan"
                        type="text"
                        inputMode="numeric"
                        pattern="[0-9]{8}|[0-9]{13}"
                        maxLength={13}
                        value={collectionBarcode[index] ?? ""}
                        placeholder="8/13位"
                        title="仅接受校验通过的 JAN/EAN（8 或 13 位）"
                        onChange={(e) =>
                          setCollectionBarcode({
                            ...collectionBarcode,
                            [index]: e.target.value
                              .replace(/\D/g, "")
                              .slice(0, 13),
                          })
                        }
                      />
                    </label>
                    <label className="collection-qty">
                      数量
                      <input
                        type="number"
                        min={1}
                        value={collectionQty[index] || "1"}
                        onChange={(e) =>
                          setCollectionQty({
                            ...collectionQty,
                            [index]: e.target.value,
                          })
                        }
                      />
                    </label>
                  </div>
                ) : null,
              )}
            </div>
          </div>
        )}
        <div className="apply-step-actions">
          <button type="button" className="btn" onClick={goBack}>
            上一步
          </button>
          <button
            type="button"
            className="btn btn-primary"
            disabled={scrapeBusy}
            onClick={goNext}
          >
            下一步
          </button>
        </div>
      </section>
      ) : null}

      {applyView === "order" && applyStep === "submit" ? (
      <section className="apply-panel">
        <h2>提交</h2>
        <p className="muted">
          须登录后提交。创建后为「待付定金」，支付商品金额{" "}
          {Math.round(depositRate * 100)}%
          定金并确认后才会正式提交（后续对接财务系统自动确认）。
        </p>
        {!authUser ? (
          <p className="error">
            未登录不可提交。请先 <a href="/me">登录 / 注册</a>。
          </p>
        ) : null}
        {collectionPick.length === 0 ? (
          <p className="muted">还没有勾选商品。</p>
        ) : (
          <>
            {depositSummary}
            <p className="muted">
              ID编号：{contact.trim() || "没填"}　备注：{note.trim() || "没填"}
            </p>
            <div className="collection-list">
              {collection.map((product, index) => {
                if (!collectionPick.includes(index)) return null;
                const unit = unitAt(index);
                const qty = qtyAt(index);
                const barcode = (
                  collectionBarcode[index] ||
                  product.barcode ||
                  ""
                ).trim();
                return (
                  <div
                    className="collection-row"
                    key={`${product.source_url}-${index}`}
                  >
                    <span className="collection-main">
                      {product.image_url ? (
                        <img
                          className="thumb"
                          src={product.image_url}
                          alt=""
                          referrerPolicy="no-referrer"
                        />
                      ) : (
                        <span className="thumb placeholder" />
                      )}
                      <span>
                        <strong>{product.name}</strong>
                        <span className="muted">{product.shop}</span>
                      </span>
                    </span>
                    <span className="apply-line-meta">
                      <b>{qty} 件</b>
                      <span>{formatYen(unit)}</span>
                      {barcode ? <span>JAN {barcode}</span> : null}
                    </span>
                  </div>
                );
              })}
            </div>
          </>
        )}
        <div className="apply-step-actions">
          <button type="button" className="btn" onClick={goBack}>
            上一步
          </button>
          <button
            type="button"
            className="btn btn-primary"
            disabled={scrapeBusy || !authUser}
            onClick={() => void onSubmitRequests()}
            title={!authUser ? "请先登录" : undefined}
          >
            {scrapeBusy ? "提交中…" : "创建待付定金申请"}
          </button>
        </div>
      </section>
      ) : null}

      {applyView === "progress" && authUser && pendingMine.length > 0 ? (
        <section className="apply-panel">
          <div className="apply-list-head">
            <h2>待付定金</h2>
            <button
              type="button"
              className="btn btn-primary"
              disabled={scrapeBusy}
              onClick={() => void onConfirmAllDeposits()}
            >
              全部确认已付并提交
            </button>
          </div>
          <p className="muted">
            财务系统对接前，可手动确认定金（{Math.round(depositRate * 100)}%）。确认后订单才会进入「已提交」。
          </p>
          <div className="order-table apply-order-table">
            <div className="order-table-head apply-order-head apply-order-head-deposit">
              <span>订单号</span>
              <span>定金</span>
              <span />
            </div>
            {pendingMine.map((req) => (
              <div className="apply-order-row apply-order-row-deposit" key={req.request_code}>
                <span className="apply-order-ref" title={req.name}>
                  {orderNo(req)}
                  <small>{req.name}</small>
                </span>
                <span>{formatYen(req.deposit_amount)}</span>
                <button
                  type="button"
                  className="btn btn-primary"
                  disabled={depositBusy === req.request_code || scrapeBusy}
                  onClick={() => void onConfirmDeposit(req.request_code)}
                >
                  {depositBusy === req.request_code ? "确认中…" : "确认已付定金"}
                </button>
              </div>
            ))}
          </div>
        </section>
      ) : null}

      {applyView === "progress" ? (
      <section className="apply-panel">
        <div className="apply-list-head">
          <h2>已申请订单</h2>
          <div className="toolbar apply-list-toolbar">
            <select
              value={statusFilter}
              onChange={(e) => setStatusFilter(e.target.value)}
            >
              <option value="">全部状态</option>
              <option value="submitted">已提交</option>
              <option value="ordered">已下单</option>
              <option value="rejected">已拒绝</option>
            </select>
            <button
              type="button"
              className="btn"
              onClick={() => void loadRequests()}
            >
              刷新
            </button>
          </div>
        </div>
        <p className="muted">
          {listLoading ? "加载中…" : `${requests.length} 个订单`}
        </p>
        {listError ? <p className="error">{listError}</p> : null}
        <div className="order-table apply-order-table">
          <div className="order-table-head apply-order-head">
            <span>订单号</span>
            <span>状态</span>
            <span>金额</span>
          </div>
          {requests.length === 0 && !listLoading ? (
            <div className="empty">暂无申请</div>
          ) : (
            requests.map((req) => (
              <div className="apply-order-row" key={req.request_code}>
                <span
                  className="apply-order-ref"
                  title={
                    req.shop_order_ref
                      ? `${req.name} · 店铺注文 ${req.shop_order_ref}`
                      : req.name
                  }
                >
                  {orderNo(req)}
                </span>
                <span className={`pill status-${req.status}`}>
                  {req.status_label || req.status}
                </span>
                <span>{formatYen(amountOf(req))}</span>
              </div>
            ))
          )}
        </div>
      </section>
      ) : null}
    </div>
  );
}
