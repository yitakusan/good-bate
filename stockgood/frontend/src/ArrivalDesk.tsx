// ============================================================
// FEATURE: ARRIVAL DESK（到货扫码台）
// 扫快递单号 / 订单号找到订单 → 逐件扫条码对数（多、少、认不出标红）
// → 确认后进库（少到的行自动拆出剩余件数，保持已下单）→ 放进库存箱
// [后端] GET /api/orders?q=  PATCH /api/items/{id}  POST /api/items/{id}/split
//        POST /api/orders/{id}/inbound  POST /api/stock-boxes(/{id}/orders)
// ============================================================
import { FormEvent, useEffect, useMemo, useRef, useState } from "react";
import {
  addStockBoxOrders,
  confirmShipment,
  createOrderInbound,
  createStockBox,
  fetchOrders,
  fetchStockBoxes,
  splitItem,
  updateItem,
  type Line,
  type Order,
  type StockBox,
} from "./api";

type Unknown = { code: string; count: number; hint: string };

function errText(err: unknown): string {
  const raw = err instanceof Error ? err.message : String(err);
  try {
    const parsed = JSON.parse(raw);
    if (typeof parsed === "string") return parsed;
    if (parsed && typeof parsed.message === "string") return parsed.message;
  } catch {
    /* plain text */
  }
  return raw;
}

function normCode(code: string): string {
  return code.replace(/\s+/g, "").trim();
}

export default function ArrivalDesk({ onDone }: { onDone?: () => void }) {
  const [query, setQuery] = useState("");
  const [searching, setSearching] = useState(false);
  const [results, setResults] = useState<Order[] | null>(null);
  const [order, setOrder] = useState<Order | null>(null);
  const [tracking, setTracking] = useState("");
  const [counts, setCounts] = useState<Record<number, number>>({});
  const [assigned, setAssigned] = useState<Record<number, string>>({});
  const [unknowns, setUnknowns] = useState<Unknown[]>([]);
  const [scan, setScan] = useState("");
  const [lastScan, setLastScan] = useState<{ text: string; bad: boolean } | null>(null);
  const [boxes, setBoxes] = useState<StockBox[]>([]);
  const [boxChoice, setBoxChoice] = useState<string>("new");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [done, setDone] = useState("");
  const scanRef = useRef<HTMLInputElement>(null);
  const queryRef = useRef<HTMLInputElement>(null);

  useEffect(() => {
    queryRef.current?.focus();
  }, []);

  const lines: Line[] = useMemo(
    () => (order?.lines ?? []).filter((line) => line.status === "ordered"),
    [order],
  );
  const doneLines: Line[] = useMemo(
    () => (order?.lines ?? []).filter((line) => line.status !== "ordered" && line.status !== "cancelled"),
    [order],
  );

  function barcodeOf(line: Line): string {
    return normCode(assigned[line.id] ?? line.barcode ?? "");
  }

  const currentBox = useMemo(
    () => (order ? boxes.find((box) => box.order_ids.includes(order.id)) : undefined),
    [boxes, order],
  );

  async function runSearch(event?: FormEvent) {
    event?.preventDefault();
    const q = query.trim();
    if (!q) return;
    setSearching(true);
    setError("");
    setDone("");
    try {
      const found = await fetchOrders({ q });
      const open = found.filter((o) =>
        (o.lines ?? []).some((line) => line.status === "ordered"),
      );
      setResults(open.length ? open : found);
      if (open.length === 1) pickOrder(open[0], q);
    } catch (err) {
      setError(errText(err));
    } finally {
      setSearching(false);
    }
  }

  function pickOrder(next: Order, q = query.trim()) {
    setOrder(next);
    setCounts({});
    setAssigned({});
    setUnknowns([]);
    setLastScan(null);
    setDone("");
    setError("");
    // 搜索词不是订单号也不是条码时，多半是快递单号，预填进来。
    const looksLikeOrder = q && next.order_ref.includes(q);
    const looksLikeBarcode = (next.lines ?? []).some((line) => normCode(line.barcode) === normCode(q));
    setTracking(q && !looksLikeOrder && !looksLikeBarcode ? q : "");
    fetchStockBoxes()
      .then((list) => {
        setBoxes(list);
        const existing = list.find((box) => box.order_ids.includes(next.id));
        setBoxChoice(existing ? String(existing.id) : "new");
      })
      .catch(() => setBoxes([]));
    window.setTimeout(() => scanRef.current?.focus(), 50);
  }

  function addCount(lineId: number, delta: number) {
    setCounts((prev) => ({ ...prev, [lineId]: Math.max(0, (prev[lineId] ?? 0) + delta) }));
  }

  async function onScan(event: FormEvent) {
    event.preventDefault();
    const code = normCode(scan);
    setScan("");
    if (!code || !order) return;
    const matches = lines.filter((line) => barcodeOf(line) === code);
    if (matches.length) {
      const target = matches.find((line) => (counts[line.id] ?? 0) < line.qty) ?? matches[0];
      const after = (counts[target.id] ?? 0) + 1;
      addCount(target.id, 1);
      setLastScan({
        text: `${target.name}：${after} / ${target.qty}${after > target.qty ? "（多了）" : ""}`,
        bad: after > target.qty,
      });
      return;
    }
    if (doneLines.some((line) => normCode(line.barcode) === code)) {
      setLastScan({ text: `${code} 属于本订单已进库的明细，可能重复扫了`, bad: true });
      return;
    }
    setLastScan({ text: `认不出条码 ${code}`, bad: true });
    let hint = "";
    try {
      const others = (await fetchOrders({ q: code })).filter((o) => o.id !== order.id);
      if (others.length) hint = `属于订单 ${others.map((o) => o.order_ref || `#${o.id}`).join("、")}`;
    } catch {
      /* hint only */
    }
    setUnknowns((prev) => {
      const found = prev.find((item) => item.code === code);
      if (found) return prev.map((item) => (item.code === code ? { ...item, count: item.count + 1 } : item));
      return [...prev, { code, count: 1, hint }];
    });
  }

  function assignUnknown(code: string, lineId: number) {
    const item = unknowns.find((u) => u.code === code);
    setAssigned((prev) => ({ ...prev, [lineId]: code }));
    addCount(lineId, item?.count ?? 1);
    setUnknowns((prev) => prev.filter((u) => u.code !== code));
    scanRef.current?.focus();
  }

  const over = lines.filter((line) => (counts[line.id] ?? 0) > line.qty);
  const received = lines.filter((line) => (counts[line.id] ?? 0) > 0);
  const short = lines.filter((line) => (counts[line.id] ?? 0) < line.qty);
  const scannedTotal = lines.reduce((sum, line) => sum + (counts[line.id] ?? 0), 0);
  const expectedTotal = lines.reduce((sum, line) => sum + line.qty, 0);
  const unassignedNoBarcode = lines.filter((line) => !barcodeOf(line));

  async function confirm() {
    if (!order || busy) return;
    if (over.length) {
      setError("有明细扫多了，先把件数改对再确认");
      return;
    }
    if (!received.length) {
      setError("还没有扫到任何件数");
      return;
    }
    const partial = received.filter((line) => (counts[line.id] ?? 0) < line.qty);
    if (
      partial.length &&
      !window.confirm(
        `${partial.length} 行没到齐，确认后只把实收件数进库，剩下的保持「已下单」等下次到货。继续吗？`,
      )
    ) {
      return;
    }
    setBusy(true);
    setError("");
    const steps: string[] = [];
    try {
      for (const line of received) {
        const code = assigned[line.id];
        if (code && code !== normCode(line.barcode ?? "")) {
          await updateItem(line.id, { barcode: code });
        }
      }
      if (Object.keys(assigned).length) steps.push(`补了 ${Object.keys(assigned).length} 个条码`);
      const itemIds: number[] = [];
      for (const line of received) {
        const got = counts[line.id] ?? 0;
        if (got < line.qty) await splitItem(line.id, got);
        itemIds.push(line.id);
      }
      if (partial.length) steps.push(`${partial.length} 行少到，剩余件数留在「已下单」`);
      const no = tracking.trim();
      let shipment;
      try {
        shipment = await createOrderInbound(order.id, { tracking_no: no, carrier: "other", item_ids: itemIds });
      } catch (err) {
        if (!no || !/tracking_no already exists/.test(errText(err))) throw err;
        shipment = await createOrderInbound(order.id, { tracking_no: "", carrier: "other", item_ids: itemIds });
        steps.push(`快递单号 ${no} 已用在别的进库记录上，这次没写单号`);
      }
      await confirmShipment(shipment.id);
      steps.unshift(`${scannedTotal} 件已进库`);
      if (currentBox) {
        steps.push(`订单已在库存箱 ${currentBox.box_no}`);
      } else if (boxChoice === "new") {
        const box = await createStockBox({ order_ids: [order.id] });
        steps.push(`放进新库存箱 ${box.box_no}`);
      } else if (boxChoice !== "none") {
        const box = await addStockBoxOrders(Number(boxChoice), [order.id]);
        steps.push(`放进库存箱 ${box.box_no}`);
      }
      setDone(`订单 ${order.order_ref || `#${order.id}`}：${steps.join("；")}。`);
      setOrder(null);
      setResults(null);
      setQuery("");
      setCounts({});
      setAssigned({});
      setUnknowns([]);
      setLastScan(null);
      onDone?.();
      window.setTimeout(() => queryRef.current?.focus(), 50);
    } catch (err) {
      setError(`${steps.length ? `已完成：${steps.join("；")}。` : ""}出错：${errText(err)}`);
    } finally {
      setBusy(false);
    }
  }

  return (
    <section className="panel arrival-desk">
      <p className="muted">
        扫快递单号、订单号或任意一件商品条码找到订单，再逐件扫条码。多了、少了、认不出的都会标红；确认后实收件数进库，少到的部分留在「已下单」。
      </p>
      <form className="toolbar arrival-search" onSubmit={runSearch}>
        <input
          ref={queryRef}
          value={query}
          onChange={(e) => setQuery(e.target.value)}
          placeholder="快递单号 / 订单号 / 商品条码"
        />
        <button type="submit" className="btn primary" disabled={searching}>
          {searching ? "查找中…" : "查找订单"}
        </button>
      </form>
      {error && <p className="arrival-error">{error}</p>}
      {done && <p className="arrival-done">{done}</p>}

      {results && !order && (
        <div className="arrival-results">
          {results.length === 0 && <p className="muted">没找到订单。快递单号没记在订单里时，可以改扫订单号或一件商品的条码。</p>}
          {results.map((o) => {
            const waiting = (o.lines ?? []).filter((l) => l.status === "ordered");
            return (
              <button key={o.id} type="button" className="arrival-result" onClick={() => pickOrder(o)}>
                <strong>{o.order_ref || `#${o.id}`}</strong>
                <span>{o.shop}</span>
                <span>
                  待到 {waiting.reduce((s, l) => s + l.qty, 0)} 件 / {waiting.length} 行
                </span>
              </button>
            );
          })}
        </div>
      )}

      {order && (
        <>
          <div className="arrival-head">
            <h2>
              {order.order_ref || `#${order.id}`} <span className="muted">{order.shop}</span>
            </h2>
            <button type="button" className="btn" onClick={() => setOrder(null)}>
              换订单
            </button>
          </div>
          {order.note && <p className="muted">{order.note}</p>}
          {lines.length === 0 ? (
            <p className="muted">这个订单没有待进库的明细。</p>
          ) : (
            <>
              <form className="toolbar arrival-scan" onSubmit={onScan}>
                <input
                  ref={scanRef}
                  value={scan}
                  onChange={(e) => setScan(e.target.value)}
                  placeholder="扫商品条码，回车计 1 件"
                />
                <span className={scannedTotal === expectedTotal && !over.length ? "arrival-ok" : "arrival-warn"}>
                  已扫 {scannedTotal} / {expectedTotal}
                </span>
              </form>
              {lastScan && (
                <p className={lastScan.bad ? "arrival-error" : "arrival-ok"}>{lastScan.text}</p>
              )}
              {unknowns.length > 0 && (
                <div className="arrival-unknowns">
                  <h3>认不出的条码</h3>
                  {unknowns.map((u) => (
                    <div key={u.code} className="arrival-unknown">
                      <code>{u.code}</code> × {u.count}
                      {u.hint && <span className="muted"> · {u.hint}</span>}
                      {unassignedNoBarcode.length > 0 && (
                        <select
                          value=""
                          onChange={(e) => e.target.value && assignUnknown(u.code, Number(e.target.value))}
                        >
                          <option value="">设为这一行的条码…</option>
                          {unassignedNoBarcode.map((line) => (
                            <option key={line.id} value={line.id}>
                              {line.name}
                            </option>
                          ))}
                        </select>
                      )}
                      <button
                        type="button"
                        className="btn"
                        onClick={() => setUnknowns((prev) => prev.filter((x) => x.code !== u.code))}
                      >
                        忽略
                      </button>
                    </div>
                  ))}
                </div>
              )}
              <table className="arrival-table">
                <thead>
                  <tr>
                    <th>商品</th>
                    <th>条码</th>
                    <th>应到</th>
                    <th>实扫</th>
                    <th>状态</th>
                  </tr>
                </thead>
                <tbody>
                  {lines.map((line) => {
                    const got = counts[line.id] ?? 0;
                    const state =
                      got > line.qty ? "多了 " + (got - line.qty) : got === line.qty ? "齐" : got ? "少 " + (line.qty - got) : "未扫";
                    const cls = got > line.qty ? "is-over" : got === line.qty ? "is-ok" : got ? "is-short" : "";
                    return (
                      <tr key={line.id} className={cls}>
                        <td>{line.name}</td>
                        <td>
                          {barcodeOf(line) ? <code>{barcodeOf(line)}</code> : <span className="arrival-warn">无条码</span>}
                        </td>
                        <td>{line.qty}</td>
                        <td className="arrival-count">
                          <button type="button" className="btn" onClick={() => addCount(line.id, -1)}>
                            −
                          </button>
                          <span>{got}</span>
                          <button type="button" className="btn" onClick={() => addCount(line.id, 1)}>
                            ＋
                          </button>
                          <button
                            type="button"
                            className="btn"
                            onClick={() => setCounts((prev) => ({ ...prev, [line.id]: line.qty }))}
                          >
                            齐
                          </button>
                        </td>
                        <td>{state}</td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
              <div className="toolbar arrival-confirm">
                <label>
                  快递单号
                  <input value={tracking} onChange={(e) => setTracking(e.target.value)} placeholder="可留空" />
                </label>
                {currentBox ? (
                  <span className="muted">订单已在库存箱 {currentBox.box_no}</span>
                ) : (
                  <label>
                    放进
                    <select value={boxChoice} onChange={(e) => setBoxChoice(e.target.value)}>
                      <option value="new">新库存箱</option>
                      <option value="none">先不放箱</option>
                      {boxes
                        .filter((box) => !box.parent_id)
                        .map((box) => (
                          <option key={box.id} value={box.id}>
                            库存箱 {box.box_no}
                            {box.note ? ` · ${box.note}` : ""}
                          </option>
                        ))}
                    </select>
                  </label>
                )}
                <button
                  type="button"
                  className="btn primary"
                  disabled={busy || !received.length || over.length > 0}
                  onClick={confirm}
                >
                  {busy ? "进库中…" : `确认进库 ${scannedTotal} 件`}
                </button>
                {short.length > 0 && received.length > 0 && (
                  <span className="arrival-warn">{short.length} 行没到齐</span>
                )}
              </div>
            </>
          )}
        </>
      )}
    </section>
  );
}
