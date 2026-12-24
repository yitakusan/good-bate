// ============================================================
// FEATURE: HOME
//
// [用途] 员工主页: 货在哪一步, 现在要处理什么, 哪个月会到什么, 本月账目, 最近操作
// [页面] /  (App.tsx tab === "home")
// [数据] 只读. App.tsx loadHome() 用现有列表接口取数, 本文件只做汇总和跳转
// [代码索引] docs/CODE_INDEX.md#feature-home
// ============================================================
import { useState, type ReactNode } from "react";

import type {
  ActionLog,
  FinanceSummary,
  ItemStatus,
  Line,
  Order,
  OrderRequest,
  OutboundBatch,
  Shipment,
} from "./api";
import Icon from "./icons";

/** null = 当前角色看不到, 或这次没有读到. */
export type HomeData = {
  orders: Order[];
  shipments: Shipment[] | null;
  batches: OutboundBatch[] | null;
  requests: OrderRequest[] | null;
  finance: FinanceSummary | null;
  logs: ActionLog[] | null;
};

export type HomePacking = {
  waitingUnits: number;
  waitingOrders: number;
  missingBarcode: number;
  draftBoxes: number;
  draftUnits: number;
};

export type OrderFilter = { status?: ItemStatus; month?: string; q?: string };

type Task = {
  key: string;
  count: number;
  unit: string;
  title: string;
  detail?: string;
  refs?: Order[];
  action: string;
  run: () => void;
  urgent?: boolean;
};

const STAGES: { status: ItemStatus; label: string }[] = [
  { status: "ordered", label: "已下单" },
  { status: "inbound_shipped", label: "已发往仓库" },
  { status: "in_stock", label: "在库" },
  { status: "outbound_shipped", label: "已发往用户" },
  { status: "delivered", label: "已签收" },
];

const PERIODS = [
  ["early", "上旬"],
  ["mid", "中旬"],
  ["late", "下旬"],
  ["", "整月"],
] as const;

/** 主页最多读多少个最近的出库批次 (后端上限 200). */
export const HOME_BATCH_LIMIT = 200;

/** 预计发货先列几个月, 其余点开再看. */
const MONTH_ROWS = 6;

const number = new Intl.NumberFormat("zh-CN", { maximumFractionDigits: 0 });

function sum(values: number[]) {
  return values.reduce((total, value) => total + value, 0);
}

function orderLabel(order: Order) {
  return order.order_ref || `#${order.id}`;
}

function orderMonth(order: Order) {
  const month = (order.expected_ship_at || "").slice(0, 7);
  if (/^\d{4}-\d{2}$/.test(month)) return month;
  return order.lines
    .map((line) => (line.expected_ship_at || "").slice(0, 7))
    .filter((value) => /^\d{4}-\d{2}$/.test(value))
    .sort()[0] || "";
}

function orderedUnits(orders: Order[]) {
  return sum(orders.flatMap((order) =>
    order.lines.filter((line) => line.status === "ordered").map((line) => line.qty)));
}

/** 预计发货时间已经整段过去, 例如 12 月上旬在 12 月 11 日算过期. */
export function isPastDue(order: Order, today: Date) {
  const month = orderMonth(order);
  if (!month) return false;
  const [year, monthNo] = month.split("-").map(Number);
  const end =
    order.expected_ship_period === "early"
      ? new Date(year, monthNo - 1, 11)
      : order.expected_ship_period === "mid"
        ? new Date(year, monthNo - 1, 21)
        : new Date(year, monthNo, 1);
  return end <= today;
}

function logTime(value: string, today: Date) {
  const at = new Date(value);
  const sameDay = at.toDateString() === today.toDateString();
  return sameDay
    ? at.toLocaleTimeString("zh-CN", { hour: "2-digit", minute: "2-digit", hour12: false })
    : `${at.getMonth() + 1}/${at.getDate()}`;
}

function Thumb({ line }: { line: Pick<Line, "image_url" | "name" | "ip"> }) {
  const [failed, setFailed] = useState(false);
  const src = (line.image_url || "").trim();
  if (!src || failed) {
    return (
      <span className="home-thumb is-text" title={line.name}>
        {(line.ip || line.name || "?").trim().slice(0, 1)}
      </span>
    );
  }
  return (
    <img
      className="home-thumb"
      src={src}
      alt=""
      title={line.name}
      loading="lazy"
      decoding="async"
      referrerPolicy="no-referrer"
      onError={() => setFailed(true)}
    />
  );
}

/** 每种商品图只放一次, 最多 max 张, 其余写成 +N. */
function Thumbs({ lines, max }: { lines: Line[]; max: number }) {
  const seen = new Set<string>();
  const unique = lines.filter((line) => {
    const key = (line.image_url || "").trim() || line.name;
    if (seen.has(key)) return false;
    seen.add(key);
    return true;
  });
  if (!unique.length) return <span className="home-thumbs" aria-hidden="true" />;
  return (
    <span className="home-thumbs" aria-hidden="true">
      {unique.slice(0, max).map((line) => <Thumb key={line.id} line={line} />)}
      {unique.length > max && <span className="home-thumbs-more">+{unique.length - max}</span>}
    </span>
  );
}

/** 先列 4 个订单号, 其余点开再看. */
function OrderRefs({ orders, onOrders }: { orders: Order[]; onOrders: (filter: OrderFilter) => void }) {
  const [open, setOpen] = useState(false);
  return (
    <p className="home-refs">
      {(open ? orders : orders.slice(0, 4)).map((order) => (
        <button
          type="button"
          key={order.id}
          title={order.shop || undefined}
          onClick={() => onOrders({ q: order.order_ref || undefined })}
        >
          {orderLabel(order)}
        </button>
      ))}
      {!open && orders.length > 4 && (
        <button type="button" className="home-refs-more" onClick={() => setOpen(true)}>
          还有 {orders.length - 4} 单
        </button>
      )}
    </p>
  );
}

function Section({ title, aside, className, children }: {
  title: string;
  aside?: ReactNode;
  className: string;
  children: ReactNode;
}) {
  return (
    <section className={`home-block ${className}`} aria-label={title}>
      <header className="home-block-head">
        <h2>{title}</h2>
        {aside}
      </header>
      {children}
    </section>
  );
}

export default function HomeDesk({
  data,
  packing,
  undoableId,
  undoBusy,
  canOpen,
  onUndo,
  onOrders,
  onRequests,
  onInbound,
  onInventory,
  onPacking,
  onOutbound,
  onFinance,
  onLogs,
}: {
  data: HomeData | null;
  packing: HomePacking | null;
  undoableId: number | null;
  undoBusy: boolean;
  canOpen: { finance: boolean };
  onUndo: (id: number) => void;
  onOrders: (filter: OrderFilter) => void;
  onRequests: () => void;
  onInbound: () => void;
  onInventory: () => void;
  onPacking: () => void;
  onOutbound: (view: "review" | "history") => void;
  onFinance: () => void;
  onLogs: () => void;
}) {
  const [allMonths, setAllMonths] = useState(false);
  const now = new Date();
  const today = new Date(now.getFullYear(), now.getMonth(), now.getDate());
  const thisMonth = `${today.getFullYear()}-${String(today.getMonth() + 1).padStart(2, "0")}`;

  const orders = (data?.orders || [])
    .slice()
    .sort((a, b) => Date.parse(b.ordered_at) - Date.parse(a.ordered_at));

  // 批次没有读全时返回 null, 改用明细行的件数.
  const boxUnits = (status: "shipped" | "delivered") =>
    data?.batches && data.batches.length < HOME_BATCH_LIMIT
      ? sum(data.batches.flatMap((batch) =>
          batch.boxes
            .filter((box) => box.status === status)
            .flatMap((box) => box.items.map((item) => item.qty))))
      : null;

  const stages = STAGES.map(({ status, label }) => {
    const lines = orders.flatMap((order) => order.lines.filter((line) => line.status === status));
    // 一条明细可以分批发出, 所以也看出库箱里的件数; 没有批次记录的旧明细只能看明细行. 取较大的一个.
    const shipped =
      status === "outbound_shipped"
        ? boxUnits("shipped")
        : status === "delivered"
          ? boxUnits("delivered")
          : null;
    return {
      status,
      label,
      lines,
      orderCount: orders.filter((order) => order.status === status).length,
      units: Math.max(shipped ?? 0, sum(lines.map((line) =>
        status === "in_stock" ? line.stock_qty ?? line.qty : line.qty))),
    };
  });

  const waiting = orders.filter((order) => order.status === "ordered");
  const pastDue = waiting
    .filter((order) => isPastDue(order, today))
    .sort((a, b) => orderMonth(a).localeCompare(orderMonth(b)));

  const tasks: Task[] = [];
  if (data) {
    const submitted = (data.requests || []).filter((request) => request.status === "submitted");
    const unpaidDeposit = (data.requests || []).filter(
      (request) => request.status === "pending_payment",
    ).length;
    if (submitted.length) {
      tasks.push({
        key: "requests",
        count: submitted.length,
        unit: "单",
        title: "顾客已付定金，等你下单",
        detail: unpaidDeposit ? `另有 ${unpaidDeposit} 单在等顾客付定金` : undefined,
        action: "处理申请",
        run: onRequests,
        urgent: true,
      });
    }
    if (pastDue.length) {
      tasks.push({
        key: "past-due",
        count: pastDue.length,
        unit: "单",
        title: "过了预计发货时间，还没到货",
        refs: pastDue,
        action: "查看订单",
        run: () => onOrders({ status: "ordered" }),
        urgent: true,
      });
    }
    if (data.shipments?.length) {
      tasks.push({
        key: "shipments",
        count: data.shipments.length,
        unit: "包",
        title: "已发往仓库，等确认到仓",
        detail: data.shipments.map((item) => item.tracking_no).filter(Boolean).slice(0, 3).join("、") || undefined,
        action: "确认到仓",
        run: onInbound,
      });
    }
    if (packing?.draftBoxes) {
      tasks.push({
        key: "drafts",
        count: packing.draftBoxes,
        unit: "包",
        title: "小包草稿还没出库",
        detail: `已装 ${number.format(packing.draftUnits)} 件`,
        action: "核对出库",
        run: () => onOutbound("review"),
      });
    }
    if (packing?.waitingUnits) {
      tasks.push({
        key: "stock",
        count: packing.waitingUnits,
        unit: "件",
        title: "在库商品还没装进小包",
        detail: `来自 ${packing.waitingOrders} 个订单`,
        action: "去分包",
        run: onPacking,
      });
    }
    if (packing?.missingBarcode) {
      tasks.push({
        key: "barcode",
        count: packing.missingBarcode,
        unit: "款",
        title: "在库商品缺条形码",
        detail: "出库前要补上，或写明原因",
        action: "补条形码",
        run: onInventory,
      });
    }
    const unpaid = (data.batches || []).filter(
      (batch) => batch.payment_status !== "paid" && (batch.amount_unreceived_cny ?? 0) > 0,
    );
    if (unpaid.length) {
      tasks.push({
        key: "unpaid",
        count: unpaid.length,
        unit: "批",
        title: "出库批次的款还没收齐",
        detail: `还差 ${number.format(sum(unpaid.map((batch) => batch.amount_unreceived_cny ?? 0)))} 元`,
        action: "登记收款",
        run: () => onOutbound("history"),
      });
    }
    const noRate = orders.filter(
      (order) =>
        order.exchange_rate == null && order.status !== "cancelled" && order.status !== "delivered",
    );
    if (noRate.length) {
      tasks.push({
        key: "rate",
        count: noRate.length,
        unit: "单",
        title: "没填下单汇率，没算进人民币合计",
        refs: noRate,
        action: "查看订单",
        run: () => onOrders({}),
      });
    }
  }

  const months = new Map<string, Order[]>();
  for (const order of waiting) {
    const month = orderMonth(order);
    months.set(month, [...(months.get(month) || []), order]);
  }
  const schedule = [...months.entries()].sort(([a], [b]) =>
    (a || "9999").localeCompare(b || "9999"));
  // 已过的月份超过一个时收成一行, 不让它们把本月和下个月挤下去.
  const pastMonths = schedule.filter(([month]) => month && month < thisMonth);
  const mergePast = !allMonths && pastMonths.length > 1;
  const listed = mergePast ? schedule.slice(pastMonths.length) : schedule;
  const shownMonths = allMonths ? listed : listed.slice(0, MONTH_ROWS);
  const pastOrders = pastMonths.flatMap(([, list]) => list);

  const money = data?.finance;
  const receivable = money?.outbound.amount_receivable_cny ?? null;
  const received = money?.outbound.amount_received_cny ?? 0;

  return (
    <div className="home" aria-busy={!data}>
      <section className="home-flow" aria-label="货在哪一步">
        <ol>
          {stages.map((stage) => (
            <li key={stage.status} className={`stage-${stage.status}${stage.orderCount ? "" : " is-empty"}`}>
              <button type="button" onClick={() => onOrders({ status: stage.status })}>
                <span className="home-flow-label">{stage.label}</span>
                <span className="home-flow-count">
                  <b className="num">{data ? stage.orderCount : "–"}</b> 单
                  <small>{data ? `${number.format(stage.units)} 件` : ""}</small>
                </span>
                <Thumbs lines={stage.lines} max={4} />
              </button>
            </li>
          ))}
        </ol>
      </section>

      <div className="home-columns">
        <Section title="要处理的事" className="home-tasks">
          {!data ? (
            <p className="home-quiet">正在读取…</p>
          ) : tasks.length === 0 ? (
            <p className="home-quiet">现在没有要处理的事。新的申请、到货和未收款会出现在这里。</p>
          ) : (
            <ul>
              {tasks.map((task) => (
                <li key={task.key} className={task.urgent ? "is-urgent" : ""}>
                  <span className="home-task-count">
                    <b className="num">{number.format(task.count)}</b>
                    <small>{task.unit}</small>
                  </span>
                  <div className="home-task-text">
                    <strong>{task.title}</strong>
                    {task.detail && <p>{task.detail}</p>}
                    {task.refs && <OrderRefs orders={task.refs} onOrders={onOrders} />}
                  </div>
                  <button type="button" className="btn home-task-go" onClick={task.run}>
                    {task.action}
                  </button>
                </li>
              ))}
            </ul>
          )}
        </Section>

        <Section
          title="预计发货"
          className="home-schedule"
          aside={data ? <span className="home-aside">{waiting.length} 单在等</span> : null}
        >
          {!data ? (
            <p className="home-quiet">正在读取…</p>
          ) : schedule.length === 0 ? (
            <p className="home-quiet">没有在等发货的订单。</p>
          ) : (
            <ul>
              {mergePast && (
                <li className="is-past">
                  <button type="button" aria-expanded={false} onClick={() => setAllMonths(true)}>
                    <span className="home-month">
                      <b className="num">{pastMonths.length}</b> 个月
                      <small>已过</small>
                    </span>
                    <span className="home-month-text">
                      <strong>{pastOrders.length} 单 · {number.format(orderedUnits(pastOrders))} 件</strong>
                      <small>点开按月看</small>
                    </span>
                    <Thumbs lines={pastOrders.flatMap((order) => order.lines)} max={3} />
                  </button>
                </li>
              )}
              {shownMonths.map(([month, list]) => {
                const [year, monthNo] = month.split("-").map(Number);
                const parts = PERIODS
                  .map(([period, label]) => [
                    label,
                    list.filter((order) => (order.expected_ship_period || "") === period).length,
                  ] as const)
                  .filter(([, count]) => count > 0);
                const state = !month ? "" : month < thisMonth ? "is-past" : month === thisMonth ? "is-now" : "";
                return (
                  <li key={month || "none"} className={state}>
                    <button
                      type="button"
                      onClick={() => onOrders({ status: "ordered", month: month || undefined })}
                    >
                      <span className="home-month">
                        {month ? <><b className="num">{monthNo}</b> 月</> : "未定"}
                        {month && year !== today.getFullYear() && <small>{year} 年</small>}
                        {state === "is-past" && <small>已过</small>}
                        {state === "is-now" && <small>本月</small>}
                      </span>
                      <span className="home-month-text">
                        <strong>{list.length} 单 · {number.format(orderedUnits(list))} 件</strong>
                        <small>
                          {month
                            ? parts.map(([label, count]) => <span key={label}>{label} {count}</span>)
                            : "没填预计发货月"}
                        </small>
                      </span>
                      <Thumbs lines={list.flatMap((order) => order.lines)} max={3} />
                    </button>
                  </li>
                );
              })}
            </ul>
          )}
          {listed.length > shownMonths.length && (
            <button type="button" className="home-link home-more" onClick={() => setAllMonths(true)}>
              再看 {listed.length - shownMonths.length} 个月
            </button>
          )}
        </Section>

        <Section
          title="最近操作"
          className="home-logs"
          aside={<button type="button" className="home-link" onClick={onLogs}>全部日志</button>}
        >
          {!data?.logs?.length ? (
            <p className="home-quiet">{data ? "还没有操作记录。" : "正在读取…"}</p>
          ) : (
            <ul>
              {data.logs.map((log) => (
                <li key={log.id} className={log.undone_at ? "is-undone" : ""}>
                  <time dateTime={log.created_at}>{logTime(log.created_at, today)}</time>
                  <span>{log.summary}</span>
                  {log.undone_at ? (
                    <small>已撤回</small>
                  ) : undoableId === log.id ? (
                    <button type="button" className="btn" disabled={undoBusy} onClick={() => onUndo(log.id)}>
                      <Icon name="undo" size={15} />
                      {undoBusy ? "撤回中…" : "撤回"}
                    </button>
                  ) : null}
                </li>
              ))}
            </ul>
          )}
        </Section>

        {canOpen.finance && (
          <Section
            title={`${today.getMonth() + 1} 月账目`}
            className="home-money"
            aside={<button type="button" className="home-link" onClick={onFinance}>看财务</button>}
          >
            {!money ? (
              <p className="home-quiet">{data ? "这次没有读到账目，刷新页面再试。" : "正在读取…"}</p>
            ) : (
              <dl>
                <div>
                  <dt>下单</dt>
                  <dd>
                    <b className="num">{number.format(money.ordered.total_jpy)}</b> 日元
                    <small>
                      {money.ordered.total_cny != null
                        ? `约 ${number.format(money.ordered.total_cny)} 元`
                        : "没有可折算的汇率"}
                      {money.ordered.missing_rate_count > 0
                        ? `，${money.ordered.missing_rate_count} 单没填汇率未计入`
                        : ""}
                    </small>
                  </dd>
                </div>
                <div>
                  <dt>出库应收</dt>
                  <dd>
                    {receivable == null ? (
                      <small>{money.outbound.batch_count ? "批次还没有应收金额" : "本月还没有出库批次"}</small>
                    ) : (
                      <>
                        <b className="num">{number.format(receivable)}</b> 元
                        <span
                          className="home-meter"
                          role="img"
                          aria-label={`已收 ${number.format(received)} 元，应收 ${number.format(receivable)} 元`}
                        >
                          <i style={{ width: `${receivable > 0 ? Math.min(100, (received / receivable) * 100) : 0}%` }} />
                        </span>
                        <small>
                          已收 {number.format(received)}，还差{" "}
                          {number.format(money.outbound.amount_unreceived_cny ?? Math.max(0, receivable - received))}
                        </small>
                      </>
                    )}
                  </dd>
                </div>
              </dl>
            )}
          </Section>
        )}
      </div>
    </div>
  );
}
