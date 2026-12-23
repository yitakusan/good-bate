// ============================================================
// SHARED MODULE（员工主界面）
//
// [用途] 主页 + 分区导航：进货（抓取导入/模板加购/订单）/ 仓库（到货扫码/进库/库存）/ 发货（分包/出库）/ 顾客 / 账目 / 系统
// [页面] frontend/src/App.tsx（无独立 *Page.tsx 出库页）
// [前端 API] frontend/src/api.ts
// [后端] backend/app/main.py
// [代码索引] docs/CODE_INDEX.md
//
// 各 Tab 用 FEATURE: 注释跳转（搜索 FEATURE: OUTBOUND_BATCH 等）
// ============================================================
import { FormEvent, type PointerEvent as ReactPointerEvent, useEffect, useLayoutEffect, useMemo, useRef, useState } from "react";

import AuthPanel from "./AuthPanel";
import {
  looksLikeHtmlOrJsonPaste,
  normalizeHtmlPaste,
  parseScrapeUrls,
  SCRAPE_SITE_GUIDE,
  scrapeProductMatchKey,
} from "./scrapePaste";
import {
  ActionLog,
  AppMeta,
  ApplyReport,
  AuthUser,
  Carrier,
  ExpectedShipPeriod,
  FinanceSummary,
  ItemStatus,
  Line,
  Order,
  OrderCreate,
  OrderRequest,
  OrderRequestStatus,
  OutboundBatch,
  RetailerCartLine,
  RetailerCartParseResult,
  RetailerCartShopCart,
  ScrapeProduct,
  Shipment,
  Stats,
  StockBox,
  TunnelStatus,
  UserRole,
  type Warehouse,
  combineStockBox,
  confirmOrderRequest,
  confirmOutboundBatch,
  confirmShipment,
  createOrder,
  createOrderInbound,
  createOutboundBatch,
  createUser,
  deleteStockBox,
  detachStockBoxChild,
  downloadOutboundFeeDetail,
  downloadOutboundInv,
  downloadOutboundPacking,
  downloadDraftPacking,
  downloadOutboundGrocery,
  downloadDraftGrocery,
  fetchRecipients,
  importRecipients,
  type Recipient,
  downloadOutboundInvPreview,
  downloadOutboundSf,
  downloadOutboundSfPreview,
  downloadRetailerCartTemplate,
  addRetailerCart,
  parseRetailerCartTemplate,
  addStockBoxOrders,
  fetchActionLogs,
  fetchApplyReport,
  fetchFinanceSummary,
  fetchItems,
  fetchLatestActionLog,
  fetchMeta,
  fetchOrderRequests,
  fetchOrders,
  fetchOutboundBatches,
  fetchProductKinds,
  fetchShipments,
  fetchShops,
  fetchStats,
  fetchStockBoxes,
  fetchTunnelStatus,
  fetchUsers,
  fetchWarehouses,
  createWarehouse,
  startTunnel,
  stopTunnel,
  getAdminToken,
  getWarehouseId,
  fetchOutboundDraftRemote,
  saveOutboundDraftRemote,
  OUTBOUND_DRAFT_CONFLICT,
  setWarehouseId,
  logout,
  mergeStockBoxChild,
  rejectOrderRequest,
  removeStockBoxOrders,
  scrapeUrl,
  setAdminToken,
  setUserActive,
  staffConfirmDeposit,
  undoActionLog,
  updateItem,
  updateOrder,
  updateOutboundBatch,
  updateOutboundBatchFinance,
  updateStockBox,
} from "./api";
import { DEFAULT_PARCEL_LIMIT_JPY, planParcelRepack, type ParcelRepackPlan } from "./parcelRepack";
import {
  moveParcelOrigins, takeParcelLots, transferParcelItems, validateParcelOrigins,
  type ParcelOrigin, type ParcelOrigins,
} from "./parcelTransfer";
import { batchScrapeDelayMs, waitForBatchScrape } from "./scrapeDelay";
import ArrivalDesk from "./ArrivalDesk";
import ForwarderImport from "./ForwarderImport";
import HomeDesk, { HOME_BATCH_LIMIT, type HomeData, type OrderFilter } from "./HomeDesk";
import Icon from "./icons";

type Tab =
  | "home"
  | "orders"
  | "finance"
  | "reports"
  | "requests"
  | "scrape"
  | "retailer-cart"
  | "inbound"
  | "arrival"
  | "inventory"
  | "packing"
  | "outbound"
  | "logs"
  | "users";

const STAFF_PAGE_PATHS: Record<Tab, string> = {
  home: "/",
  scrape: "/import",
  "retailer-cart": "/cart",
  orders: "/orders",
  arrival: "/arrival",
  inbound: "/inbound",
  inventory: "/inventory",
  packing: "/packing",
  outbound: "/outbound",
  requests: "/requests",
  finance: "/finance",
  reports: "/reports",
  logs: "/logs",
  users: "/users",
};

function staffTabFromLocation(): Tab {
  const path = window.location.pathname.replace(/\/+$/, "") || "/";
  const page = (Object.keys(STAFF_PAGE_PATHS) as Tab[]).find((key) => STAFF_PAGE_PATHS[key] === path);
  return page ?? "home";
}

/** 侧栏按货走的方向分组. 每项: 页面, 名称, 页头说明. */
const NAV_SECTIONS: {
  id: string;
  label: string;
  items: [Tab, string, string][];
}[] = [
  { id: "home", label: "", items: [["home", "主页", ""]] },
  {
    id: "buy",
    label: "进货",
    items: [
      ["scrape", "抓取导入", "粘贴店铺链接或订单页，整批生成订单。"],
      ["retailer-cart", "模板加购", "把模板里的商品放进对方购物车，付款后再生成订单。"],
      ["orders", "订单", "所有进货订单，以及它们走到了哪一步。"],
    ],
  },
  {
    id: "warehouse",
    label: "仓库",
    items: [
      ["arrival", "到货扫码", "拿到快递后扫单号和条码，对好件数再进库。"],
      ["inbound", "进库", "不扫码时，在这里勾选到货的商品进库。"],
      ["inventory", "库存", "已经在仓库里的商品和库存箱。"],
    ],
  },
  {
    id: "ship",
    label: "发货",
    items: [
      ["packing", "分包工作台", ""],
      ["outbound", "出库", ""],
    ],
  },
  {
    id: "customer",
    label: "顾客",
    items: [["requests", "申请单", "处理顾客在申请页提交的单子。"]],
  },
  {
    id: "money",
    label: "账目",
    items: [
      ["finance", "财务", "按月查看下单、出库和收款金额。"],
      ["reports", "统计", "顾客申请的数量、热门链接和 IP。"],
    ],
  },
  {
    id: "system",
    label: "系统",
    items: [
      ["logs", "操作日志", "每一步操作的记录，最近一步可以撤回。"],
      ["users", "用户", "添加和停用账号。"],
    ],
  },
];

const NAV_ITEMS = NAV_SECTIONS.flatMap((section) => section.items);

/** 手机底栏: 仓库里常用的几页, 其余在菜单里. */
const MOBILE_TABS: [Tab, string][] = [
  ["home", "主页"],
  ["orders", "订单"],
  ["arrival", "扫码"],
  ["packing", "分包"],
  ["outbound", "出库"],
];

function tabAllowed(key: Tab, role: string | undefined): boolean {
  if (key === "users") return role === "admin";
  if (key === "finance" || key === "reports") {
    return !role || role === "admin" || role === "finance" || role === "warehouse";
  }
  if (
    role === "finance" &&
    (key === "scrape" ||
      key === "retailer-cart" ||
      key === "inbound" ||
      key === "arrival" ||
      key === "inventory" ||
      key === "packing" ||
      key === "outbound")
  ) {
    return false;
  }
  return true;
}
const REQUEST_STATUS_LABEL: Record<OrderRequestStatus, string> = {
  pending_payment: "待付定金",
  submitted: "已提交",
  ordered: "已下单",
  rejected: "已拒绝",
};
const CART_SKIP_LABEL: Record<string, string> = {
  empty_url: "空链接",
  invalid_url: "链接无效",
  host_not_allowed: "不在白名单站点",
  not_product_page: "不是该店商品页",
  qty_invalid: "数量无效",
};

function CompactCopyLinkButton({
  url,
  label = "复制链接",
}: {
  url: string;
  label?: string;
}) {
  const [copied, setCopied] = useState(false);
  const text = (url || "").trim();
  if (!text) return null;
  return (
    <button
      type="button"
      className="btn"
      onClick={() => {
        void navigator.clipboard.writeText(text).then(() => {
          setCopied(true);
          window.setTimeout(() => setCopied(false), 1500);
        });
      }}
    >
      {copied ? "已复制" : label}
    </button>
  );
}

function groupRetailerCartLines(lines: RetailerCartLine[]): [string, RetailerCartLine[]][] {
  const map = new Map<string, RetailerCartLine[]>();
  for (const row of lines) {
    const shop = row.shop || "unknown";
    const list = map.get(shop) || [];
    list.push(row);
    map.set(shop, list);
  }
  return Array.from(map.entries());
}

function retailerShopMeta(
  shop: string,
  shops?: { host: string; label: string; kind?: string; tax?: string }[],
) {
  const hit = shops?.find((s) => s.host === shop);
  const tax = hit?.tax === "exclusive" ? "exclusive" : "inclusive";
  return {
    label: hit?.label || shop,
    kind: hit?.kind || "shopify",
    tax,
    taxHint: tax === "exclusive" ? "税抜×1.1" : "税込",
    kindLabel:
      hit?.kind === "futureshop"
        ? "FutureShop"
        : hit?.kind === "makeshop"
          ? "MakeShop"
          : hit?.kind === "asobi"
            ? "asobi"
            : hit?.kind === "hmv"
              ? "HMV"
              : "Shopify",
  };
}

function retailerCartToOrderCreate(
  rows: RetailerCartLine[],
  orderRef: string,
  totalJpy: number,
): OrderCreate {
  const shop = (rows[0]?.shop || "").trim() || "bushiroad-store.com";
  const lines = rows.map((row) => ({
    name: (row.name || row.product_id || "").trim() || "未命名商品",
    shop: row.shop || shop,
    qty: Math.max(1, Number(row.qty) || 1),
    unit_cost:
      row.unit_cost != null && !Number.isNaN(Number(row.unit_cost))
        ? Number(row.unit_cost)
        : null,
    image_url: row.image_url || "",
    source_url: row.source_url || "",
  }));
  const qtySum = lines.reduce((sum, line) => sum + line.qty, 0);
  let goods = 0;
  let priced = false;
  for (const line of lines) {
    if (line.unit_cost != null) {
      goods += line.unit_cost * line.qty;
      priced = true;
    }
  }
  const shipping = priced
    ? Math.max(0, Math.round((totalJpy - goods) * 100) / 100)
    : Math.round(totalJpy * 100) / 100;
  return {
    order_ref: orderRef.trim(),
    shop,
    order_qty: qtySum,
    shipping_fee: shipping,
    note: `对方总价 JPY ${totalJpy}`,
    lines,
  };
}

type DraftBox = {
  uid: string;
  box_no: number;
  carrier: Carrier;
  tracking_no: string;
  freight_jpy: string;
  note: string;
  item_ids: number[];
  quantities?: Record<number, number>;
  origins?: ParcelOrigins;
  packed?: boolean;
  net_weight: string;
  gross_weight: string;
  length_cm: string;
  width_cm: string;
  height_cm: string;
};

type GroceryExport = {
  batchId: number | null;
  boxes: { boxNo: number; units: number }[];
};

type GroceryDrag = {
  pointerId: number;
  start: number;
  end: number;
  checked: boolean;
  before: Set<number>;
};

type BatchEditItem = {
  item_id: number;
  name: string;
  order_ref: string;
  qty: number;
};

type BatchEditBox = {
  box_no: number;
  carrier: Carrier;
  tracking_no: string;
  freight_jpy: string;
  note: string;
  items: BatchEditItem[];
  net_weight: string;
  gross_weight: string;
  length_cm: string;
  width_cm: string;
  height_cm: string;
};

function AutoGrowTextarea({
  value,
  onChange,
  placeholder,
  className,
}: {
  value: string;
  onChange: (value: string) => void;
  placeholder?: string;
  className?: string;
}) {
  const ref = useRef<HTMLTextAreaElement>(null);
  useLayoutEffect(() => {
    const el = ref.current;
    if (!el) return;
    el.style.height = "auto";
    el.style.height = `${Math.max(el.scrollHeight, 40)}px`;
  }, [value]);
  return (
    <textarea
      ref={ref}
      className={className}
      rows={1}
      value={value}
      placeholder={placeholder}
      onChange={(e) => onChange(e.target.value)}
    />
  );
}

function newDraftBoxUid() {
  return `draft-${Date.now()}-${Math.random().toString(36).slice(2, 8)}`;
}

const OUTBOUND_DRAFT_KEY = "stockgood.outboundDraft.v1";
const PACKING_PARCEL_SOURCE = "parcel:";
const PACKING_LOG_KEY = "stockgood.packingLog.v1:";

type PackingLog = {
  id: string;
  created_at: string;
  summary: string;
  flow_from: string;
  flow_to: string;
};

function readPackingLogs(warehouseId: string): PackingLog[] {
  try {
    const logs = JSON.parse(localStorage.getItem(PACKING_LOG_KEY + warehouseId) || "[]");
    return Array.isArray(logs) ? logs : [];
  } catch {
    return [];
  }
}

type ParcelRepackBackup = {
  warehouseId: string;
  originalBoxes: DraftBox[];
  originalActiveUid: string;
  appliedBoxesKey: string;
  moveSourceUid?: string;
};

type OutboundDraftPersisted = {
  draftBoxes: DraftBox[];
  batchNote: string;
  freightExchangeRate: string;
  freightUnitPrice: string;
  chargeableWeight: string;
  invoiceShipDate: string;
  outboundAllowMissingBarcode: boolean;
  outboundMissingBarcodeNote: string;
  showAssignedOutboundPick: boolean;
  activeParcelUid?: string;
  repackBackup?: ParcelRepackBackup;
};

function draftBoxesKey(boxes: readonly DraftBox[]) {
  return JSON.stringify(boxes.map((box) => [
    box.uid, box.box_no, box.carrier, box.tracking_no, box.freight_jpy, box.note,
    box.item_ids.map((id) => [id, box.quantities?.[id] ?? null]), box.packed === true,
    box.net_weight, box.gross_weight, box.length_cm, box.width_cm, box.height_cm,
    ...(box.origins && Object.keys(box.origins).length ? [box.origins] : []),
  ]));
}

function draftHeaderKey(draft: OutboundDraftPersisted) {
  return JSON.stringify([
    draft.batchNote, draft.freightExchangeRate, draft.freightUnitPrice, draft.chargeableWeight,
    draft.invoiceShipDate, draft.outboundAllowMissingBarcode, draft.outboundMissingBarcodeNote,
    draft.showAssignedOutboundPick,
  ]);
}

function repackYen(cents: number) {
  return "¥" + (cents / 100).toLocaleString("ja-JP", { maximumFractionDigits: 2 });
}

type ParcelPlan = {
  format: "stockgood-parcels-v1";
  warehouseId: string;
  draft: OutboundDraftPersisted;
  lines: Array<Pick<Line, "id" | "order_id" | "order_ref" | "name" | "barcode">>;
};

function lineIdentity(line: ParcelPlan["lines"][number]) {
  return { id: line.id, order_id: line.order_id, order_ref: line.order_ref, name: line.name, barcode: line.barcode };
}

function emptyPackingFields() {
  return {
    net_weight: "",
    gross_weight: "",
    length_cm: "",
    width_cm: "",
    height_cm: "",
  };
}

function repackedContents(box: DraftBox, items: readonly { item_id: number; qty: number }[]): DraftBox {
  return {
    ...box,
    item_ids: items.map((item) => item.item_id),
    quantities: Object.fromEntries(items.map((item) => [item.item_id, item.qty])),
    packed: false,
    tracking_no: "",
    freight_jpy: "",
    ...emptyPackingFields(),
  };
}

function parseOptionalNonNeg(raw: string): number | null {
  const text = raw.trim();
  if (!text) return null;
  const n = Number(text);
  if (Number.isNaN(n) || n < 0) return null;
  return n;
}

function packingPayloadFromStrings(box: {
  net_weight: string;
  gross_weight: string;
  length_cm: string;
  width_cm: string;
  height_cm: string;
}) {
  return {
    net_weight: parseOptionalNonNeg(box.net_weight),
    gross_weight: parseOptionalNonNeg(box.gross_weight),
    length_cm: parseOptionalNonNeg(box.length_cm),
    width_cm: parseOptionalNonNeg(box.width_cm),
    height_cm: parseOptionalNonNeg(box.height_cm),
  };
}

function packingFieldsComplete(box: {
  net_weight: string;
  gross_weight: string;
  length_cm: string;
  width_cm: string;
  height_cm: string;
}) {
  return (
    parseOptionalNonNeg(box.net_weight) != null &&
    parseOptionalNonNeg(box.gross_weight) != null &&
    parseOptionalNonNeg(box.length_cm) != null &&
    parseOptionalNonNeg(box.width_cm) != null &&
    parseOptionalNonNeg(box.height_cm) != null
  );
}

function todayIsoDate() {
  const d = new Date();
  const y = d.getFullYear();
  const m = String(d.getMonth() + 1).padStart(2, "0");
  const day = String(d.getDate()).padStart(2, "0");
  return `${y}-${m}-${day}`;
}

function numOrEmpty(v: number | null | undefined) {
  return v == null || Number.isNaN(Number(v)) ? "" : String(v);
}

function loadOutboundDraft(): OutboundDraftPersisted | null {
  try {
    const raw = localStorage.getItem(OUTBOUND_DRAFT_KEY);
    if (!raw) return null;
    return parseOutboundDraft(JSON.parse(raw));
  } catch {
    return null;
  }
}

function parseOutboundDraft(input: unknown): OutboundDraftPersisted | null {
  try {
    if (!input || typeof input !== "object") return null;
    const data = input as Partial<OutboundDraftPersisted>;
    if (!Array.isArray(data.draftBoxes)) return null;
    const readBoxes = (boxes: DraftBox[]): DraftBox[] =>
      boxes.map((box) => ({
        uid: String(box?.uid || newDraftBoxUid()),
        box_no: Number(box?.box_no) || 1,
        carrier:
          box?.carrier === "yamato" || box?.carrier === "sagawa"
            ? box.carrier
            : ("other" as Carrier),
        tracking_no: String(box?.tracking_no || ""),
        freight_jpy: String(box?.freight_jpy || ""),
        note: String(box?.note || ""),
        item_ids: Array.isArray(box?.item_ids)
          ? box.item_ids.map((id) => Number(id)).filter((id) => id > 0)
          : [],
        quantities: box?.quantities,
        origins: box?.origins,
        packed: box?.packed === true,
        net_weight: String(box?.net_weight || ""),
        gross_weight: String(box?.gross_weight || ""),
        length_cm: String(box?.length_cm || ""),
        width_cm: String(box?.width_cm || ""),
        height_cm: String(box?.height_cm || ""),
      }));
    const backup = data.repackBackup;
    return {
      draftBoxes: readBoxes(data.draftBoxes),
      batchNote: String(data.batchNote || ""),
      freightExchangeRate: String(data.freightExchangeRate || ""),
      freightUnitPrice: String(data.freightUnitPrice || ""),
      chargeableWeight: String(data.chargeableWeight || ""),
      invoiceShipDate: String(data.invoiceShipDate || ""),
      outboundAllowMissingBarcode: !!data.outboundAllowMissingBarcode,
      outboundMissingBarcodeNote: String(data.outboundMissingBarcodeNote || ""),
      showAssignedOutboundPick: !!data.showAssignedOutboundPick,
      activeParcelUid: String(data.activeParcelUid || ""),
      repackBackup: backup && Array.isArray(backup.originalBoxes) &&
        typeof backup.warehouseId === "string" && typeof backup.originalActiveUid === "string" &&
        typeof backup.appliedBoxesKey === "string" ? {
          ...backup,
          originalBoxes: readBoxes(backup.originalBoxes),
        } : undefined,
    };
  } catch {
    return null;
  }
}

function writeLocalOutboundDraft(draft: OutboundDraftPersisted) {
  try {
    localStorage.setItem(OUTBOUND_DRAFT_KEY, JSON.stringify(draft));
    return true;
  } catch {
    return false;
  }
}

function saveOutboundDraft(draft: OutboundDraftPersisted) {
  const ok = writeLocalOutboundDraft(draft);
  scheduleServerDraftPush(draft);
  return ok;
}

function clearOutboundDraft() {
  try {
    localStorage.removeItem(OUTBOUND_DRAFT_KEY);
  } catch {
    /* ignore */
  }
  scheduleServerDraftPush(null);
}

function outboundDraftHasContent(draft: OutboundDraftPersisted | null) {
  return !!draft && draft.draftBoxes.length > 0;
}

// ---- 分包草稿同步到服务器 ----
// 浏览器 localStorage 仍是本页的即时缓存；数据库里的那份是各浏览器共享的正本。
// 本页打开时先拉库里的草稿；库里没有而本浏览器有旧草稿时，把旧草稿传上去。
const serverDraft = {
  ready: false,
  rev: 0,
  syncedJson: "",
  pending: undefined as OutboundDraftPersisted | null | undefined,
  timer: undefined as number | undefined,
  inFlight: null as Promise<void> | null,
  onConflict: null as (() => void) | null,
  onError: null as ((message: string) => void) | null,
};

function outboundDraftJson(draft: OutboundDraftPersisted | null) {
  return draft ? JSON.stringify(draft) : "";
}

function scheduleServerDraftPush(draft: OutboundDraftPersisted | null) {
  serverDraft.pending = draft;
  if (!serverDraft.ready) return;
  window.clearTimeout(serverDraft.timer);
  serverDraft.timer = window.setTimeout(() => void flushServerDraft(), 500);
}

async function flushServerDraft(): Promise<void> {
  if (serverDraft.inFlight) {
    await serverDraft.inFlight;
  }
  if (serverDraft.pending === undefined) return;
  const draft = serverDraft.pending;
  serverDraft.pending = undefined;
  const json = outboundDraftJson(draft);
  if (json === serverDraft.syncedJson) return;
  let succeeded = false;
  const run = (async () => {
    try {
      const saved = await saveOutboundDraftRemote(draft, serverDraft.rev);
      serverDraft.rev = saved.rev;
      serverDraft.syncedJson = json;
      succeeded = true;
    } catch (err) {
      const text = err instanceof Error ? err.message : String(err);
      if (text.includes(OUTBOUND_DRAFT_CONFLICT)) {
        serverDraft.onConflict?.();
      } else {
        if (serverDraft.pending === undefined) serverDraft.pending = draft;
        serverDraft.onError?.("分包草稿没能存到服务器（本浏览器里还在）：" + text);
        window.clearTimeout(serverDraft.timer);
        serverDraft.timer = window.setTimeout(() => void flushServerDraft(), 5000);
      }
    }
  })();
  serverDraft.inFlight = run;
  try {
    await run;
  } finally {
    serverDraft.inFlight = null;
  }
  if (succeeded && serverDraft.pending !== undefined) await flushServerDraft();
}
const STATUS_LABEL: Record<ItemStatus, string> = {
  ordered: "已下单",
  inbound_shipped: "已发往仓库",
  in_stock: "在库",
  outbound_shipped: "已发往用户",
  delivered: "已签收",
  cancelled: "已取消",
};
const CARRIER_LABEL: Record<Carrier, string> = {
  yamato: "Yamato",
  sagawa: "佐川急便",
  other: "其他",
};
const PERIOD_LABEL: Record<ExpectedShipPeriod, string> = {
  early: "上旬",
  mid: "中旬",
  late: "下旬",
};
type DraftLine = {
  name: string;
  qty: string;
  unit_cost: string;
  ip: string;
  image_url: string;
  source_url: string;
};

const EMPTY_LINE = (): DraftLine => ({
  name: "",
  qty: "1",
  unit_cost: "",
  ip: "",
  image_url: "",
  source_url: "",
});

const EMPTY_FORM = {
  order_ref: "",
  shop: "",
  order_qty: "",
  shipping_fee: "0",
  exchange_rate: "",
  order_image_url: "",
  note: "",
  expected_ship_at: "",
  expected_ship_period: "" as "" | ExpectedShipPeriod,
  lines: [EMPTY_LINE()] as DraftLine[],
};

const PAYMENT_LABEL: Record<string, string> = {
  unpaid: "未收款",
  partial: "部分收款",
  paid: "已收款",
};

function parsePositiveRate(raw: string): number | null {
  const text = raw.trim();
  if (!text) return null;
  const n = Number(text);
  if (Number.isNaN(n) || n <= 0) return null;
  return n;
}

function moneyText(value: number | null | undefined, empty = "—") {
  if (value == null || Number.isNaN(Number(value))) return empty;
  return String(value);
}

function currentYearMonth() {
  const d = new Date();
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}`;
}

function formatDate(value: string | null) {
  if (!value) return "—";
  return new Date(value).toLocaleString("zh-CN", { hour12: false });
}

function formatExpectedShip(
  value: string | null,
  period?: ExpectedShipPeriod | null,
) {
  if (!value) return "—";
  const match = value.match(/^(\d{4})-(\d{2})/);
  const month = match ? `${match[1]}年${Number(match[2])}月` : value;
  return period ? `${month}${PERIOD_LABEL[period]}` : `${month}発送予定`;
}

function errorText(error: unknown) {
  return error instanceof Error ? error.message : String(error);
}

/** Public apply page URL to share via tunnel (falls back to local /apply). */
function applyShareUrl(tunnelUrl?: string | null) {
  const base = (tunnelUrl || "").replace(/\/+$/, "");
  if (base) return `${base}/apply`;
  if (typeof window !== "undefined") {
    return `${window.location.origin}/apply`;
  }
  return "/apply";
}

function groupLines(lines: Line[]) {
  const groups = new Map<number, { orderRef: string; lines: Line[] }>();
  for (const line of lines) {
    const current = groups.get(line.order_id);
    if (current) current.lines.push(line);
    else {
      groups.set(line.order_id, {
        orderRef: line.order_ref || `订单 #${line.order_id}`,
        lines: [line],
      });
    }
  }
  return [...groups.entries()];
}

export default function App() {
  const [tab, setTab] = useState<Tab>(staffTabFromLocation);
  const [meta, setMeta] = useState<AppMeta | null>(null);
  const [authUser, setAuthUser] = useState<AuthUser | null>(null);
  const [users, setUsers] = useState<AuthUser[]>([]);
  const [newUserEmail, setNewUserEmail] = useState("");
  const [newUserPassword, setNewUserPassword] = useState("");
  const [newUserRole, setNewUserRole] = useState<UserRole>("warehouse");
  const [newUserName, setNewUserName] = useState("");
  const [tunnel, setTunnel] = useState<TunnelStatus | null>(null);
  const [warehouses, setWarehouses] = useState<Warehouse[]>([]);
  const [warehouseId, setWarehouseIdState] = useState(() => getWarehouseId());
  const [warehouseNaming, setWarehouseNaming] = useState(false);
  const [warehouseNameDraft, setWarehouseNameDraft] = useState("");
  const [tunnelCopied, setTunnelCopied] = useState(false);
  const [tunnelBusy, setTunnelBusy] = useState(false);
  const [navOpen, setNavOpen] = useState(false);
  const [globalQ, setGlobalQ] = useState("");
  const [homeData, setHomeData] = useState<HomeData | null>(null);
  const [submittedRequests, setSubmittedRequests] = useState(0);
  const [stats, setStats] = useState<Stats | null>(null);
  const [orders, setOrders] = useState<Order[]>([]);
  const [shops, setShops] = useState<string[]>([]);
  const [productKinds, setProductKinds] = useState<string[]>([]);
  const [shipments, setShipments] = useState<Shipment[]>([]);
  const [stockLines, setStockLines] = useState<Line[]>([]);
  const [batches, setBatches] = useState<OutboundBatch[]>([]);
  const [logs, setLogs] = useState<ActionLog[]>([]);
  const [latestLog, setLatestLog] = useState<ActionLog | null>(null);
  const [orderRequests, setOrderRequests] = useState<OrderRequest[]>([]);
  const [requestStatusFilter, setRequestStatusFilter] = useState("");
  const [confirmDraft, setConfirmDraft] = useState<
    Record<
      number,
      {
        shop_order_ref: string;
        staff_note: string;
        create_stock: boolean;
        exchange_rate: string;
      }
    >
  >({});
  const [rejectDraft, setRejectDraft] = useState<Record<number, string>>({});
  const [adminTokenInput, setAdminTokenInput] = useState(() => getAdminToken());
  const [loading, setLoading] = useState(false);
  const [undoBusy, setUndoBusy] = useState(false);
  const [error, setError] = useState("");
  const [message, setMessage] = useState("");

  const [statusFilter, setStatusFilter] = useState("");
  const [shopFilter, setShopFilter] = useState("");
  const [shipMonthFilter, setShipMonthFilter] = useState("");
  const [q, setQ] = useState("");
  const [showCreate, setShowCreate] = useState(false);
  const [orderSearchOpen, setOrderSearchOpen] = useState(false);
  const [form, setForm] = useState(EMPTY_FORM);
  const [selectedOrderIds, setSelectedOrderIds] = useState<number[]>([]);
  const [expandedOrderIds, setExpandedOrderIds] = useState<number[]>([]);

  const [scrapeUrlValue, setScrapeUrlValue] = useState("");
  const [scrapeOrderRef, setScrapeOrderRef] = useState("");
  const [scrapeOrderQty, setScrapeOrderQty] = useState("");
  const [scrapeShippingFee, setScrapeShippingFee] = useState("0");
  const [scrapeExchangeRate, setScrapeExchangeRate] = useState("");
  const [financeMonth, setFinanceMonth] = useState(currentYearMonth);
  const [financeSummary, setFinanceSummary] = useState<FinanceSummary | null>(
    null,
  );
  const [reportPeriod, setReportPeriod] = useState<"day" | "month">("month");
  const [reportDay, setReportDay] = useState(() =>
    new Date().toISOString().slice(0, 10),
  );
  const [reportMonth, setReportMonth] = useState(currentYearMonth);
  const [applyReport, setApplyReport] = useState<ApplyReport | null>(null);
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
  const [retailerCartBusy, setRetailerCartBusy] = useState(false);
  const [retailerCartPreview, setRetailerCartPreview] =
    useState<RetailerCartParseResult | null>(null);
  const [retailerCartPermalink, setRetailerCartPermalink] = useState("");
  const [retailerCartPermalinks, setRetailerCartPermalinks] = useState<
    Record<string, string>
  >({});
  const [retailerCartOrderDrafts, setRetailerCartOrderDrafts] = useState<
    Record<string, { ref: string; total: string }>
  >({});
  const [batchExpectedShip, setBatchExpectedShip] = useState("");
  const [batchExpectedPeriod, setBatchExpectedPeriod] = useState<
    "" | ExpectedShipPeriod
  >("");

  const [selectedInboundIds, setSelectedInboundIds] = useState<number[]>([]);
  const [expandedInboundOrderIds, setExpandedInboundOrderIds] = useState<
    number[]
  >([]);
  const [inboundCarrier, setInboundCarrier] = useState<Carrier>("other");
  const [inboundTrackingNo, setInboundTrackingNo] = useState("");
  const [preferredInboundOrderIds, setPreferredInboundOrderIds] = useState<
    number[]
  >([]);

  const [selectedStockIds, setSelectedStockIds] = useState<number[]>([]);
  const [expandedOutboundOrderIds, setExpandedOutboundOrderIds] = useState<
    number[]
  >([]);
  const [expandedOutboundStockBoxIds, setExpandedOutboundStockBoxIds] = useState<
    number[]
  >([]);
  const [stockBoxes, setStockBoxes] = useState<StockBox[]>([]);
  const [inventoryBoxFilter, setInventoryBoxFilter] = useState<string>("all");
  const [inventoryQ, setInventoryQ] = useState("");
  const [mergeParentBoxId, setMergeParentBoxId] = useState("");
  const [addToBoxId, setAddToBoxId] = useState("");
  const [stockBoxNoteDraft, setStockBoxNoteDraft] = useState("");
  const [selectedInventoryOrderIds, setSelectedInventoryOrderIds] = useState<
    number[]
  >([]);
  const [expandedInventoryOrderIds, setExpandedInventoryOrderIds] = useState<
    number[]
  >([]);
  const [outboundDraftBoot] = useState(() => loadOutboundDraft());
  const [draftBoxes, setDraftBoxes] = useState<DraftBox[]>(
    () => outboundDraftBoot?.draftBoxes || [],
  );
  const [batchNote, setBatchNote] = useState(
    () => outboundDraftBoot?.batchNote || "",
  );
  const [freightExchangeRate, setFreightExchangeRate] = useState(
    () => outboundDraftBoot?.freightExchangeRate || "",
  );
  const [freightUnitPrice, setFreightUnitPrice] = useState(
    () => outboundDraftBoot?.freightUnitPrice || "",
  );
  const [chargeableWeight, setChargeableWeight] = useState(
    () => outboundDraftBoot?.chargeableWeight || "",
  );
  const [invoiceShipDate, setInvoiceShipDate] = useState(
    () => outboundDraftBoot?.invoiceShipDate || "",
  );
  const [batchReceivedDraft, setBatchReceivedDraft] = useState<
    Record<number, string>
  >({});
  const [outboundAllowMissingBarcode, setOutboundAllowMissingBarcode] =
    useState(() => outboundDraftBoot?.outboundAllowMissingBarcode || false);
  const [outboundMissingBarcodeNote, setOutboundMissingBarcodeNote] = useState(
    () => outboundDraftBoot?.outboundMissingBarcodeNote || "",
  );
  const [showAssignedOutboundPick, setShowAssignedOutboundPick] = useState(
    () => outboundDraftBoot?.showAssignedOutboundPick || false,
  );
  const [editingBatchId, setEditingBatchId] = useState<number | null>(null);
  const [batchEditNote, setBatchEditNote] = useState("");
  const [batchEditInvoiceShipDate, setBatchEditInvoiceShipDate] = useState("");
  const [batchEditBoxes, setBatchEditBoxes] = useState<BatchEditBox[]>([]);
  const [batchEditBusy, setBatchEditBusy] = useState(false);

  const inboundLines = useMemo(
    () =>
      orders.flatMap((order) =>
        order.lines.filter((line) => line.status === "ordered"),
      ),
    [orders],
  );
  const [packingQuery, setPackingQuery] = useState("");
  const [packingSourceBox, setPackingSourceBox] = useState("");
  const [packingItemId, setPackingItemId] = useState("");
  const [packingQty, setPackingQty] = useState("");
  const [packingBoxUid, setPackingBoxUid] = useState(() => outboundDraftBoot?.activeParcelUid || "");
  const [outboundView, setOutboundView] = useState<"review" | "history">(
    () => outboundDraftBoot?.draftBoxes.length ? "review" : "history",
  );
  const [packingListView, setPackingListView] = useState<"products" | "orders">("products");
  const [packingPageSize, setPackingPageSize] = useState(24);
  const [packFeedback, setPackFeedback] = useState("");
  const [lastPack, setLastPack] = useState<{ boxUid: string; lineId: number; qty: number; previous: number } | null>(null);
  const [repackScope, setRepackScope] = useState<"all" | "current" | "source">("all");
  const [repackLimit, setRepackLimit] = useState(String(DEFAULT_PARCEL_LIMIT_JPY));
  const [repackExcludePlush, setRepackExcludePlush] = useState(true);
  const [repackPreview, setRepackPreview] = useState<ParcelRepackPlan | null>(null);
  const [repackError, setRepackError] = useState("");
  const [repackBusy, setRepackBusy] = useState(false);
  const [repackBackup, setRepackBackup] = useState(() => outboundDraftBoot?.repackBackup);
  const repackDialog = useRef<HTMLDialogElement>(null);
  const repackRequest = useRef(0);
  const groceryDialog = useRef<HTMLDialogElement>(null);
  const groceryDrag = useRef<GroceryDrag | null>(null);
  const [groceryExport, setGroceryExport] = useState<GroceryExport | null>(null);
  const [grocerySelection, setGrocerySelection] = useState<Set<number>>(() => new Set());
  const [groceryRoute, setGroceryRoute] = useState("");
  const [groceryError, setGroceryError] = useState("");
  const [recipients, setRecipients] = useState<Recipient[]>([]);
  const [groceryRecipients, setGroceryRecipients] = useState<Record<number, number>>(() => {
    try { return JSON.parse(localStorage.getItem("stockgood.groceryRecipients.v1") || "{}"); } catch { return {}; }
  });
  const [groceryShipMethod, setGroceryShipMethod] = useState(() => localStorage.getItem("stockgood.groceryShipMethod") ?? "1");
  const [groceryValueAdded, setGroceryValueAdded] = useState(() => localStorage.getItem("stockgood.groceryValueAdded") ?? "包月");
  const recipientImportRef = useRef<HTMLInputElement>(null);
  const [groceryBusy, setGroceryBusy] = useState(false);
  const orderedDraftBoxes = useMemo(
    () => draftBoxes.map((box, index) => ({ box, index })).sort((a, b) => a.box.box_no - b.box.box_no),
    [draftBoxes],
  );
  const currentBoxesKey = useMemo(() => draftBoxesKey(draftBoxes), [draftBoxes]);
  const savedRepackBackup = repackBackup?.appliedBoxesKey === currentBoxesKey ? repackBackup : undefined;
  const canUndoRepack = savedRepackBackup?.warehouseId === warehouseId;
  const [outboundSubmitting, setOutboundSubmitting] = useState(false);
  const packingSearchRef = useRef<HTMLInputElement>(null);
  const parcelImportRef = useRef<HTMLInputElement>(null);
  const [productPreview, setProductPreview] = useState<{ src: string; name: string } | null>(null);
  const productPreviewDialog = useRef<HTMLDialogElement>(null);
  useEffect(() => {
    const dialog = productPreviewDialog.current;
    if (dialog && productPreview && !dialog.open) dialog.showModal();
  }, [productPreview]);

  function showProductImage(line: Pick<Line, "image_url" | "name">) {
    if (line.image_url) setProductPreview({ src: line.image_url, name: line.name });
  }
  const stockById = useMemo(() => new Map(stockLines.map((line) => [line.id, line])), [stockLines]);
  function draftLineQty(box: DraftBox, id: number) {
    const line = stockById.get(id);
    return box.quantities?.[id] ?? line?.stock_qty ?? line?.qty ?? 0;
  }
  const assignedQuantities = useMemo(() => {
    const quantities = new Map<number, number>();
    for (const box of draftBoxes) {
      for (const id of box.item_ids) {
        quantities.set(id, (quantities.get(id) ?? 0) + draftLineQty(box, id));
      }
    }
    return quantities;
  }, [stockById, draftBoxes]);
  function remaining(line: Line) {
    return (line.stock_qty ?? line.qty) - (assignedQuantities.get(line.id) ?? 0);
  }
  const assignedIds = useMemo(
    () => new Set(stockLines.filter((line) => remaining(line) <= 0).map((line) => line.id)),
    [stockLines, assignedQuantities],
  );
  const stockBoxByOrderId = useMemo(() => {
    const map = new Map<number, StockBox>();
    for (const box of stockBoxes) {
      for (const oid of box.order_ids) map.set(oid, box);
    }
    return map;
  }, [stockBoxes]);

  /** Outbound pick list: merged stock boxes first, then unboxed orders. */
  const outboundPickSections = useMemo(() => {
    const orderFullyAssigned = (lines: Line[]) =>
      lines.length > 0 && lines.every((line) => assignedIds.has(line.id));

    let orderGroups = groupLines(stockLines);
    if (!showAssignedOutboundPick) {
      orderGroups = orderGroups.filter(
        ([, group]) => !orderFullyAssigned(group.lines),
      );
    }

    const byBoxId = new Map<number, typeof orderGroups>();
    const unboxed: typeof orderGroups = [];
    for (const entry of orderGroups) {
      const box = stockBoxByOrderId.get(entry[0]);
      if (!box) {
        unboxed.push(entry);
        continue;
      }
      const list = byBoxId.get(box.id) || [];
      list.push(entry);
      byBoxId.set(box.id, list);
    }
    const boxed = stockBoxes
      .filter((box) => byBoxId.has(box.id))
      .slice()
      .sort((a, b) => a.box_no - b.box_no || a.id - b.id)
      .map((box) => ({
        box,
        orderGroups: byBoxId.get(box.id) || [],
      }));
    return { boxed, unboxed };
  }, [
    stockLines,
    stockBoxes,
    stockBoxByOrderId,
    assignedIds,
    showAssignedOutboundPick,
    packingBoxUid,
  ]);

  async function loadChrome() {
    const nextMeta = await fetchMeta();
    setMeta(nextMeta);
    setAuthUser(nextMeta.user ?? null);
    const staffOk =
      !nextMeta.auth_required ||
      (nextMeta.user &&
        (nextMeta.user.role === "admin" ||
          nextMeta.user.role === "warehouse" ||
          nextMeta.user.role === "finance")) ||
      !!getAdminToken();
    if (!staffOk) {
      setStats(null);
      setLatestLog(null);
      return;
    }
    const list = await fetchWarehouses().catch(() => [] as Warehouse[]);
    setWarehouses(list);
    const stored = getWarehouseId();
    const picked =
      list.find((item) => String(item.id) === stored)?.id ?? list[0]?.id ?? null;
    if (picked != null) {
      setWarehouseId(picked);
      setWarehouseIdState(String(picked));
    }
    const [nextStats, nextLog, kinds, submitted] = await Promise.all([
      fetchStats(),
      fetchLatestActionLog(),
      fetchProductKinds().catch(() => ({ labels: [] as string[], aliases: {} })),
      fetchOrderRequests("submitted").catch(() => [] as OrderRequest[]),
    ]);
    setSubmittedRequests(submitted.length);
    setStats(nextStats);
    setLatestLog(nextLog);
    setProductKinds(kinds.labels || []);
    return nextMeta;
  }

  // FEATURE: HOME — 主页只读汇总。单项读取失败不影响其他部分，失败的名称写进错误提示。
  async function loadHome(role: string | undefined) {
    const failed: string[] = [];
    const part = async <T,>(tabKey: Tab, label: string, load: () => Promise<T>) => {
      if (!tabAllowed(tabKey, role)) return null;
      try {
        return await load();
      } catch {
        failed.push(label);
        return null;
      }
    };
    const [list, pending, existing, requests, finance, recent] = await Promise.all([
      fetchOrders({}),
      part("inbound", "在途包裹", () => fetchShipments({ direction: "inbound", status: "shipped" })),
      part("outbound", "出库批次", () => fetchOutboundBatches(HOME_BATCH_LIMIT)),
      part("requests", "申请单", () => fetchOrderRequests()),
      part("finance", "账目", () => fetchFinanceSummary(currentYearMonth())),
      part("logs", "操作日志", () => fetchActionLogs(6)),
      part("inventory", "库存", () => loadInventory()),
    ]);
    setHomeData({ orders: list, shipments: pending, batches: existing, requests, finance, logs: recent });
    if (failed.length) setError(`这些数据没有读到：${failed.join("、")}。刷新页面可以重试。`);
  }

  async function loadOrders(filter?: { status: string; shop: string; month: string; q: string }) {
    const active = filter ?? { status: statusFilter, shop: shopFilter, month: shipMonthFilter, q };
    const [list, shopList] = await Promise.all([
      fetchOrders({
        status: active.status || undefined,
        shop: active.shop || undefined,
        q: active.q.trim() || undefined,
        expected_ship_month: active.month || undefined,
      }),
      fetchShops(),
    ]);
    setOrders(list);
    setShops(shopList);
  }

  async function loadInbound() {
    const [list, pending] = await Promise.all([
      fetchOrders({ status: "ordered" }),
      fetchShipments({ direction: "inbound", status: "shipped" }),
    ]);
    const available = list.filter((order) =>
      order.lines.some((line) => line.status === "ordered"),
    );
    setOrders(available);
    setShipments(pending);
  }

  async function loadInventory() {
    const [lines, boxes] = await Promise.all([
      fetchItems({ status: "in_stock" }),
      fetchStockBoxes(),
    ]);
    setStockLines(lines);
    setStockBoxes(boxes);
  }

  async function loadOutbound() {
    const [lines, existing, boxes] = await Promise.all([
      fetchItems({ status: "in_stock" }),
      fetchOutboundBatches(),
      fetchStockBoxes(),
    ]);
    setStockLines(lines);
    setBatches(existing);
    setStockBoxes(boxes);
    const drafts: Record<number, string> = {};
    for (const batch of existing) {
      drafts[batch.id] = String(batch.amount_received_cny ?? 0);
    }
    setBatchReceivedDraft(drafts);
  }

  async function loadOrderRequests() {
    const list = await fetchOrderRequests(requestStatusFilter || undefined);
    setOrderRequests(list);
  }

  async function loadFinance() {
    setFinanceSummary(await fetchFinanceSummary(financeMonth));
  }

  async function loadApplyReport() {
    setApplyReport(
      await fetchApplyReport({
        period: reportPeriod,
        day: reportPeriod === "day" ? reportDay : undefined,
        month: reportPeriod === "month" ? reportMonth : undefined,
        limit: 10,
      }),
    );
  }

  function goToTab(next: Tab) {
    setNavOpen(false);
    if (next === tab) return;
    const path = STAFF_PAGE_PATHS[next];
    if (path !== window.location.pathname) window.history.pushState(null, "", path);
    setTab(next);
    setError("");
    setMessage("");
    window.scrollTo(0, 0);
  }

  /** 从主页、状态条或搜索框打开订单页：先换掉全部筛选条件，再载入。 */
  function openOrders(filter: OrderFilter) {
    const next = { status: filter.status || "", shop: "", month: filter.month || "", q: filter.q || "" };
    const reloads =
      tab !== "orders" ||
      next.status !== statusFilter || next.shop !== shopFilter || next.month !== shipMonthFilter;
    setStatusFilter(next.status);
    setShopFilter(next.shop);
    setShipMonthFilter(next.month);
    setQ(next.q);
    if (next.month || next.q) setOrderSearchOpen(true);
    goToTab("orders");
    // 只换了关键词时，筛选的 effect 不会触发，这里直接载入。
    if (!reloads) void loadOrders(next).catch((err) => setError(errorText(err)));
  }

  function goToOutboundReview() {
    setOutboundView("review");
    goToTab("outbound");
  }

  useEffect(() => {
    const onPopState = () => {
      const next = staffTabFromLocation();
      if (next === tab) return;
      setTab(next);
      setError("");
      setMessage("");
    };
    window.addEventListener("popstate", onPopState);
    return () => window.removeEventListener("popstate", onPopState);
  }, [tab]);

  useEffect(() => {
    if (!navOpen) return;
    const onKey = (event: KeyboardEvent) => {
      if (event.key === "Escape") setNavOpen(false);
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [navOpen]);

  async function refresh() {
    setLoading(true);
    setError("");
    try {
      const chrome = await loadChrome();
      if (chrome && !tabAllowed(tab, chrome.user?.role)) {
        goToTab("home");
        return;
      }
      if (tab === "home") await loadHome(chrome?.user?.role);
      if (tab === "orders") await loadOrders();
      if (tab === "finance") await loadFinance();
      if (tab === "reports") await loadApplyReport();
      if (tab === "requests") await loadOrderRequests();
      if (tab === "inbound") await loadInbound();
      if (tab === "inventory" || tab === "packing") await loadInventory();
      if (tab === "outbound") await loadOutbound();
      if (tab === "logs") setLogs(await fetchActionLogs(80));
      if (tab === "users" && authUser?.role === "admin") {
        setUsers(await fetchUsers());
      }
    } catch (err) {
      setError(errorText(err));
    } finally {
      setLoading(false);
    }
  }

  useEffect(() => {
    void refresh();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [
    tab,
    statusFilter,
    shopFilter,
    shipMonthFilter,
    requestStatusFilter,
    financeMonth,
    reportPeriod,
    reportDay,
    reportMonth,
  ]);

  useEffect(() => {
    let cancelled = false;
    async function pollTunnel() {
      try {
        const status = await fetchTunnelStatus();
        if (!cancelled) setTunnel(status);
      } catch {
        if (!cancelled) {
          setTunnel({ running: false, url: "", stale: false });
        }
      }
    }
    void pollTunnel();
    const timer = window.setInterval(() => void pollTunnel(), 8000);
    return () => {
      cancelled = true;
      window.clearInterval(timer);
    };
  }, []);

  useEffect(() => {
    if (tab !== "inbound" || !preferredInboundOrderIds.length) return;
    const preferred = new Set(preferredInboundOrderIds);
    const ids = inboundLines
      .filter((line) => preferred.has(line.order_id))
      .map((line) => line.id);
    if (ids.length) setSelectedInboundIds(ids);
    setPreferredInboundOrderIds([]);
  }, [tab, preferredInboundOrderIds, inboundLines]);

  function currentOutboundDraft(): OutboundDraftPersisted {
    return {
      draftBoxes,
      batchNote,
      freightExchangeRate,
      freightUnitPrice,
      chargeableWeight,
      invoiceShipDate,
      outboundAllowMissingBarcode,
      outboundMissingBarcodeNote,
      showAssignedOutboundPick,
      activeParcelUid: packingBoxUid,
      repackBackup: savedRepackBackup,
    };
  }

  useEffect(() => {
    saveOutboundDraft(currentOutboundDraft());
  }, [
    draftBoxes,
    batchNote,
    freightExchangeRate,
    freightUnitPrice,
    chargeableWeight,
    invoiceShipDate,
    outboundAllowMissingBarcode,
    outboundMissingBarcodeNote,
    showAssignedOutboundPick,
    savedRepackBackup,
  ]);

  function applyOutboundDraft(draft: OutboundDraftPersisted | null) {
    if (draft) writeLocalOutboundDraft(draft);
    else {
      try {
        localStorage.removeItem(OUTBOUND_DRAFT_KEY);
      } catch {
        /* ignore */
      }
    }
    setDraftBoxes(draft?.draftBoxes || []);
    setBatchNote(draft?.batchNote || "");
    setFreightExchangeRate(draft?.freightExchangeRate || "");
    setFreightUnitPrice(draft?.freightUnitPrice || "");
    setChargeableWeight(draft?.chargeableWeight || "");
    setInvoiceShipDate(draft?.invoiceShipDate || "");
    setOutboundAllowMissingBarcode(draft?.outboundAllowMissingBarcode || false);
    setOutboundMissingBarcodeNote(draft?.outboundMissingBarcodeNote || "");
    setShowAssignedOutboundPick(draft?.showAssignedOutboundPick || false);
    setPackingBoxUid(draft?.activeParcelUid || "");
    setRepackBackup(draft?.repackBackup);
    if (outboundDraftHasContent(draft)) setOutboundView("review");
  }

  // 分包草稿：打开页面、切回本页时从服务器拉取；其他浏览器改过就载入最新的。
  useEffect(() => {
    let alive = true;
    async function pull(force: boolean) {
      if (!force && serverDraft.ready && (serverDraft.pending !== undefined || serverDraft.inFlight)) return;
      let remote;
      try {
        remote = await fetchOutboundDraftRemote();
      } catch {
        return; // 拉不到时先只用本浏览器里的草稿，下次切回页面再试
      }
      if (!alive) return;
      const firstPull = !serverDraft.ready;
      const changed = remote.rev !== serverDraft.rev;
      serverDraft.rev = remote.rev;
      serverDraft.ready = true;
      const parsed = parseOutboundDraft(remote.data);
      serverDraft.syncedJson = remote.data ? JSON.stringify(remote.data) : "";
      if (firstPull && !parsed) {
        const local = loadOutboundDraft();
        serverDraft.pending = outboundDraftHasContent(local) ? local : undefined;
        if (serverDraft.pending !== undefined) await flushServerDraft();
        return;
      }
      if (firstPull || changed || force) {
        // 本浏览器里有和库里不同的草稿时，先另存一份再载入库里的，避免被覆盖后找不回。
        const local = loadOutboundDraft();
        if (outboundDraftHasContent(local) && outboundDraftJson(local) !== outboundDraftJson(parsed)) {
          try {
            localStorage.setItem(OUTBOUND_DRAFT_KEY + ".backup." + new Date().toISOString(), JSON.stringify(local));
          } catch {
            /* ignore */
          }
        }
        serverDraft.pending = undefined;
        window.clearTimeout(serverDraft.timer);
        applyOutboundDraft(parsed);
      }
    }
    serverDraft.onConflict = () => {
      serverDraft.pending = undefined;
      setError("分包草稿已在别的页面或浏览器改过，已载入最新的草稿，请再确认一遍。");
      void pull(true);
    };
    serverDraft.onError = (text) => setError(text);
    const onVisible = () => {
      if (document.visibilityState === "visible") void pull(false);
    };
    void pull(false);
    document.addEventListener("visibilitychange", onVisible);
    window.addEventListener("focus", onVisible);
    return () => {
      alive = false;
      serverDraft.onConflict = null;
      serverDraft.onError = null;
      document.removeEventListener("visibilitychange", onVisible);
      window.removeEventListener("focus", onVisible);
    };
  }, []);

  async function onSearch(event: FormEvent) {
    event.preventDefault();
    setLoading(true);
    setError("");
    try {
      await loadOrders();
    } catch (err) {
      setError(errorText(err));
    } finally {
      setLoading(false);
    }
  }

  function updateDraftLine(index: number, patch: Partial<DraftLine>) {
    setForm((current) => ({
      ...current,
      lines: current.lines.map((line, i) =>
        i === index ? { ...line, ...patch } : line,
      ),
    }));
  }

  async function onCreateOrder(event: FormEvent) {
    event.preventDefault();
    setError("");
    setMessage("");
    const lines = form.lines
      .map((line) => ({
        name: line.name.trim(),
        shop: form.shop.trim(),
        qty: Math.max(1, Number(line.qty) || 1),
        unit_cost: line.unit_cost ? Number(line.unit_cost) : null,
        ip: line.ip.trim(),
        image_url: line.image_url.trim(),
        source_url: line.source_url.trim(),
      }))
      .filter((line) => line.name);
    if (!lines.length) {
      setError("请至少填写一行货品名称");
      return;
    }
    const lineQtySum = lines.reduce((sum, line) => sum + line.qty, 0);
    try {
      const shippingRaw = form.shipping_fee.trim();
      const shippingFee = shippingRaw === "" ? 0 : Number(shippingRaw);
      const rate = parsePositiveRate(form.exchange_rate);
      if (form.exchange_rate.trim() && rate == null) {
        setError("下单汇率须为大于 0 的数字");
        return;
      }
      await createOrder({
        order_ref: form.order_ref.trim(),
        shop: form.shop.trim(),
        order_qty: form.order_qty
          ? Math.max(1, Number(form.order_qty) || 1)
          : lineQtySum,
        shipping_fee: Number.isNaN(shippingFee) ? 0 : Math.max(0, shippingFee),
        exchange_rate: rate,
        order_image_url: form.order_image_url.trim(),
        note: form.note.trim(),
        expected_ship_at: form.expected_ship_at || null,
        expected_ship_period: form.expected_ship_at
          ? form.expected_ship_period || null
          : null,
        lines,
      });
      setForm({ ...EMPTY_FORM, lines: [EMPTY_LINE()] });
      setShowCreate(false);
      setMessage(`已登记订单（${lines.length} 行）`);
      await refresh();
    } catch (err) {
      setError(errorText(err));
    }
  }

  function toggleOrderSelected(orderId: number) {
    setSelectedOrderIds((ids) =>
      ids.includes(orderId) ? ids.filter((id) => id !== orderId) : [...ids, orderId],
    );
  }

  function toggleOrderExpanded(orderId: number) {
    setExpandedOrderIds((ids) =>
      ids.includes(orderId) ? ids.filter((id) => id !== orderId) : [...ids, orderId],
    );
  }

  async function onCancelSelectedOrders() {
    const targets = orders.filter(
      (order) =>
        selectedOrderIds.includes(order.id) &&
        order.status !== "cancelled" &&
        order.status !== "delivered",
    );
    if (!targets.length) {
      setError("没有可取消的已选订单");
      return;
    }
    const refs = targets
      .map((order) => order.order_ref || `#${order.id}`)
      .slice(0, 8)
      .join("、");
    const more =
      targets.length > 8 ? ` 等 ${targets.length} 笔` : `（共 ${targets.length} 笔）`;
    if (!confirm(`确认取消已选订单？\n${refs}${more}`)) return;
    if (
      !confirm(
        `再次确认：将取消 ${targets.length} 笔订单及其未完结明细，此操作请谨慎。\n确定继续？`,
      )
    ) {
      return;
    }
    try {
      for (const order of targets) {
        await updateOrder(order.id, { status: "cancelled" });
      }
      setSelectedOrderIds([]);
      setMessage(`已取消 ${targets.length} 笔订单`);
      await refresh();
    } catch (err) {
      setError(errorText(err));
    }
  }

  function sendSelectedToInbound() {
    const targets = orders.filter(
      (order) =>
        selectedOrderIds.includes(order.id) &&
        order.status !== "cancelled" &&
        order.status !== "delivered" &&
        order.lines.some((line) => line.status === "ordered"),
    );
    if (!targets.length) {
      setError("请勾选至少 1 笔仍有「已下单」行的订单");
      return;
    }
    setPreferredInboundOrderIds(targets.map((order) => order.id));
    goToTab("inbound");
    setMessage(
      targets.length === 1
        ? `已带入订单 ${targets[0].order_ref || `#${targets[0].id}`} 到进库`
        : `已带入 ${targets.length} 笔订单到进库（可一次登记多个包裹）`,
    );
  }

  async function onUpdateLine(
    id: number,
    patch: { barcode?: string; status?: ItemStatus; qty?: number; product_kind?: string },
  ) {
    try {
      await updateItem(id, patch);
      await refresh();
    } catch (err) {
      setError(errorText(err));
    }
  }

  function appendScrapeProducts(
    products: ScrapeProduct[],
    existing: ScrapeProduct[],
  ) {
    if (!products.length) {
      return { next: existing, added: [] as ScrapeProduct[], janFilled: 0 };
    }

    const next = existing.map((p) => ({ ...p }));
    const keyToIndex = new Map<string, number>();
    for (let i = 0; i < next.length; i += 1) {
      const k = scrapeProductMatchKey(next[i]);
      if (k && !keyToIndex.has(k)) keyToIndex.set(k, i);
    }

    const added: ScrapeProduct[] = [];
    const newIndexes: number[] = [];
    const janUpdates: { index: number; barcode: string }[] = [];

    for (const product of products) {
      const key = scrapeProductMatchKey(product);
      const incomingBarcode = (product.barcode || "").trim();

      if (key && keyToIndex.has(key)) {
        const idx = keyToIndex.get(key)!;
        const cur = next[idx];
        const existingBarcode =
          (cur.barcode || "").trim() || (collectionBarcode[idx] || "").trim();
        if (incomingBarcode && !existingBarcode) {
          next[idx] = { ...cur, barcode: incomingBarcode };
          janUpdates.push({ index: idx, barcode: incomingBarcode });
        }
        continue;
      }

      const index = next.length;
      next.push(product);
      added.push(product);
      newIndexes.push(index);
      if (key) keyToIndex.set(key, index);
    }

    const janFilled = janUpdates.length;
    if (!added.length && !janFilled) {
      return { next: existing, added, janFilled: 0 };
    }

    setCollection(next);

    if (newIndexes.length) {
      setCollectionPick((pick) => [...pick, ...newIndexes]);
      setCollectionQty((qtyMap) => {
        const copy = { ...qtyMap };
        for (const index of newIndexes) {
          const product = next[index];
          const fromProduct =
            product.qty != null && product.qty >= 1 ? String(product.qty) : "";
          copy[index] = copy[index] || fromProduct || "1";
        }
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
    }

    if (newIndexes.length || janUpdates.length) {
      setCollectionBarcode((barcodeMap) => {
        const copy = { ...barcodeMap };
        for (const { index, barcode } of janUpdates) {
          if (!(copy[index] || "").trim()) {
            copy[index] = barcode;
          }
        }
        for (const index of newIndexes) {
          const product = next[index];
          copy[index] = copy[index] || (product.barcode || "").trim();
        }
        return copy;
      });
    }

    const withShip = products.find((product) => product.expected_ship_at);
    if (withShip?.expected_ship_at && !batchExpectedShip) {
      setBatchExpectedShip(withShip.expected_ship_at);
      setBatchExpectedPeriod(withShip.expected_ship_period || "");
    }
    return { next, added, janFilled };
  }

  async function onScrape() {
    const raw = scrapeUrlValue;
    if (looksLikeHtmlOrJsonPaste(raw)) {
      const html = normalizeHtmlPaste(raw);
      setScrapeBusy(true);
      setError("");
      setMessage("正在解析粘贴的页面 HTML / JSON…");
      try {
        const result = await scrapeUrl("", html);
        const { added, janFilled } = appendScrapeProducts(
          result.products || [],
          collection,
        );
        if (result.order_ref?.trim()) {
          setScrapeOrderRef(result.order_ref.trim());
        }
        if (result.shipping_fee != null && !Number.isNaN(Number(result.shipping_fee))) {
          setScrapeShippingFee(String(result.shipping_fee));
        }
        const janText = janFilled > 0 ? `，回填 JAN ${janFilled} 条` : "";
        setMessage(
          result.message
            ? `${result.message}${janText}`
            : `已从 HTML 解析，新增 ${added.length} 条商品${janText}`,
        );
        if (added.length || janFilled) setScrapeUrlValue("");
      } catch (err) {
        setError(errorText(err));
      } finally {
        setScrapeBusy(false);
      }
      return;
    }

    const urls = parseScrapeUrls(raw);
    if (!urls.length) {
      setError(
        "请粘贴网址（每行一个），或粘贴 F12→Elements 的列表 outerHTML / Network JSON（&mall），或整页源代码（zozo.jp 等）",
      );
      return;
    }
    setScrapeBusy(true);
    setError("");
    setMessage("");
    let addedTotal = 0;
    let janFilledTotal = 0;
    let ok = 0;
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
          const result = await scrapeUrl(url);
          ok += 1;
          const { next, added, janFilled } = appendScrapeProducts(
            result.products || [],
            working,
          );
          working = next;
          addedTotal += added.length;
          janFilledTotal += janFilled;
        } catch (err) {
          failures.push(`${url} → ${errorText(err)}`);
          previousFailed = true;
        }
      }
      const failText = failures.length
        ? `；失败 ${failures.length} 条`
        : "";
      const janText =
        janFilledTotal > 0 ? `，回填 JAN ${janFilledTotal} 条` : "";
      setMessage(
        `抓取完成：成功 ${ok}/${urls.length} 个链接，新增 ${addedTotal} 条商品${janText}${failText}`,
      );
      if (failures.length) {
        setError(failures.slice(0, 5).join("\n"));
      }
      if (ok > 0) {
        setScrapeUrlValue("");
      }
    } finally {
      setScrapeBusy(false);
    }
  }

  async function onBatchCreate() {
    if (!collectionPick.length) {
      setError("请至少勾选一件");
      return;
    }
    const sharedRef =
      scrapeOrderRef.trim() || `SCRAPE-${new Date().toISOString().slice(0, 10)}`;
    try {
      const picked = collectionPick
        .slice()
        .sort((a, b) => a - b)
        .map((index) => {
          const product = collection[index];
          const shipAt =
            product.expected_ship_at || batchExpectedShip.trim() || null;
          const priceText = (collectionPrice[index] || "").trim();
          const unitCost = priceText
            ? Number(priceText)
            : product.unit_cost;
          return {
            name: product.name,
            shop: product.shop,
            qty: Math.max(1, Number(collectionQty[index]) || 1),
            unit_cost:
              unitCost != null && !Number.isNaN(Number(unitCost))
                ? Number(unitCost)
                : null,
            ip: product.ip,
            image_url: product.image_url,
            source_url: product.source_url,
            barcode: (collectionBarcode[index] || product.barcode || "").trim(),
            expected_ship_at: shipAt,
            expected_ship_period: product.expected_ship_at
              ? product.expected_ship_period || null
              : shipAt
                ? batchExpectedPeriod || null
                : null,
          };
        });
      const shop =
        picked.find((line) => line.shop)?.shop ||
        collection[collectionPick[0]]?.shop ||
        "";
      const lineQtySum = picked.reduce((sum, line) => sum + line.qty, 0);
      const shippingRaw = scrapeShippingFee.trim();
      const shippingFee = shippingRaw === "" ? 0 : Number(shippingRaw);
      const rate = parsePositiveRate(scrapeExchangeRate);
      if (scrapeExchangeRate.trim() && rate == null) {
        setError("下单汇率须为大于 0 的数字");
        return;
      }
      await createOrder({
        order_ref: sharedRef,
        shop,
        order_qty: scrapeOrderQty
          ? Math.max(1, Number(scrapeOrderQty) || 1)
          : lineQtySum,
        shipping_fee: Number.isNaN(shippingFee) ? 0 : Math.max(0, shippingFee),
        exchange_rate: rate,
        expected_ship_at: batchExpectedShip.trim() || null,
        expected_ship_period: batchExpectedShip.trim()
          ? batchExpectedPeriod || null
          : null,
        lines: picked,
      });
      setCollection([]);
      setCollectionPick([]);
      setCollectionQty({});
      setCollectionPrice({});
      setCollectionBarcode({});
      setScrapeUrlValue("");
      setScrapeOrderRef("");
      setScrapeOrderQty("");
      setScrapeShippingFee("0");
      setScrapeExchangeRate("");
      setBatchExpectedShip("");
      setBatchExpectedPeriod("");
      setMessage(`已导入 1 笔订单「${sharedRef}」，含 ${picked.length} 行明细`);
      goToTab("orders");
      await refresh();
    } catch (err) {
      setError(errorText(err));
    }
  }

  async function onParseRetailerCart(file: File | undefined) {
    if (!file) {
      setError("请选择 CSV 或 xlsx 模板");
      return;
    }
    setRetailerCartBusy(true);
    setError("");
    setMessage("正在解析加购模板…");
    try {
      const parsed = await parseRetailerCartTemplate(file);
      setRetailerCartPreview(parsed);
      setRetailerCartPermalink("");
      setRetailerCartPermalinks({});
      setRetailerCartOrderDrafts({});
      setMessage(parsed.message);
    } catch (err) {
      setError(errorText(err));
    } finally {
      setRetailerCartBusy(false);
    }
  }

function retailerCartWindowName(shop: string) {
  return `stockgood-cart-${shop.replace(/[^a-z0-9]+/gi, "-")}`;
}

function submitRetailerCartPost(
  action: string,
  fields: Record<string, string>,
  target: string,
) {
  const form = document.createElement("form");
  form.method = "post";
  form.action = action;
  form.target = target;
  form.acceptCharset = "UTF-8";
  for (const [name, value] of Object.entries(fields)) {
    const input = document.createElement("input");
    input.type = "hidden";
    input.name = name;
    input.value = value;
    form.appendChild(input);
  }
  document.body.appendChild(form);
  form.submit();
  form.remove();
}

function openRetailerShopCart(cart: RetailerCartShopCart): boolean {
  const target = retailerCartWindowName(cart.shop || "shop");
  if (cart.method === "post" && cart.posts && cart.posts.length) {
    const posts = cart.posts;
    submitRetailerCartPost(posts[0].action, posts[0].fields, target);
    posts.slice(1).forEach((post, index) => {
      window.setTimeout(() => {
        submitRetailerCartPost(post.action, post.fields, target);
      }, (index + 1) * 1200);
    });
    return true;
  }
  const urls = (
    cart.cart_urls && cart.cart_urls.length ? cart.cart_urls : [cart.cart_url]
  ).filter((url) => (url || "").trim());
  if (!urls.length) return false;
  const opened = window.open(urls[0], target);
  if (!opened) return false;
  let delay = 1200;
  let previous = urls[0];
  urls.slice(1).forEach((url) => {
    if (url === previous) {
      const blankAt = delay;
      window.setTimeout(() => {
        opened.location.href = "about:blank";
      }, blankAt);
      delay += 400;
    }
    const openAt = delay;
    window.setTimeout(() => {
      opened.location.href = url;
    }, openAt);
    delay += 1200;
    previous = url;
  });
  return true;
}

function retailerCartCopyText(cart: RetailerCartShopCart): string {
  if (cart.method === "post") return "";
  const urls = (
    cart.cart_urls && cart.cart_urls.length ? cart.cart_urls : [cart.cart_url]
  )
    .map((url) => (url || "").trim())
    .filter(Boolean);
  return urls.join("\n");
}

  async function onAddRetailerCart(shop?: string) {
    const all = retailerCartPreview?.eligible || [];
    const items = shop ? all.filter((row) => row.shop === shop) : all;
    if (!items.length) {
      setError("没有白名单可加购行。请先上传模板并解析。");
      return;
    }
    setRetailerCartBusy(true);
    setError("");
    try {
      const result = await addRetailerCart(items);
      const carts =
        result.carts && result.carts.length
          ? result.carts
          : result.cart_url
            ? [
                {
                  shop: items[0]?.shop || "",
                  label: items[0]?.shop || "",
                  cart_url: result.cart_url,
                  items: result.items || items,
                },
              ]
            : [];
      const nextLinks: Record<string, string> = {};
      let openedAny = false;
      for (const cart of carts) {
        const copyText = retailerCartCopyText(cart);
        if (cart.shop && copyText) nextLinks[cart.shop] = copyText;
        if (openRetailerShopCart(cart)) openedAny = true;
      }
      setRetailerCartPermalinks((current) => ({ ...current, ...nextLinks }));
      const firstUrl = (Object.values(nextLinks)[0] || "").split("\n")[0];
      setRetailerCartPermalink(firstUrl);
      if (!carts.length) {
        setMessage(result.message || "已处理加购请求");
      } else {
        setMessage(
          openedAny
            ? result.message || "已按店铺打开对方购物车，请核对。"
            : `${result.message || "已生成购物车链接。"}浏览器拦截了新标签，请用复制按钮打开。`,
        );
      }
    } catch (err) {
      setError(errorText(err));
    } finally {
      setRetailerCartBusy(false);
    }
  }

  async function onCreateRetailerCartOrder(shop: string) {
    const items = (retailerCartPreview?.eligible || []).filter(
      (row) => row.shop === shop,
    );
    if (!items.length) {
      setError("该店铺没有可加购行。");
      return;
    }
    const draft = retailerCartOrderDrafts[shop] || { ref: "", total: "" };
    const orderRef = draft.ref.trim();
    const totalRaw = draft.total.trim().replace(/,/g, "");
    if (!orderRef || !totalRaw) {
      setError("请填写该店订单号和总价后再生成库存订单");
      return;
    }
    const totalJpy = Number(totalRaw);
    if (!Number.isFinite(totalJpy) || totalJpy < 0) {
      setError("总价须为不小于 0 的数字");
      return;
    }
    setRetailerCartBusy(true);
    setError("");
    try {
      const created = await createOrder(
        retailerCartToOrderCreate(items, orderRef, totalJpy),
      );
      const remain = (retailerCartPreview?.eligible || []).filter(
        (row) => row.shop !== shop,
      );
      if (remain.length) {
        setRetailerCartPreview({
          ...retailerCartPreview!,
          eligible: remain,
        });
        setRetailerCartOrderDrafts((current) => {
          const next = { ...current };
          delete next[shop];
          return next;
        });
        setRetailerCartPermalinks((current) => {
          const next = { ...current };
          delete next[shop];
          return next;
        });
      } else {
        setRetailerCartPreview(null);
        setRetailerCartPermalink("");
        setRetailerCartPermalinks({});
        setRetailerCartOrderDrafts({});
      }
      setMessage(
        `已生成库存订单「${created.order_ref || orderRef}」#${created.id}（${created.shop || shop}），含 ${created.line_count || items.length} 行明细`,
      );
      if (!remain.length) {
        goToTab("orders");
      }
      await refresh();
    } catch (err) {
      setError(errorText(err));
    } finally {
      setRetailerCartBusy(false);
    }
  }

  function toggleInboundLine(lineId: number) {
    setSelectedInboundIds((current) =>
      current.includes(lineId)
        ? current.filter((id) => id !== lineId)
        : [...current, lineId],
    );
  }

  function toggleInboundOrderAll(orderId: number) {
    const ids = inboundLines
      .filter((line) => line.order_id === orderId)
      .map((line) => line.id);
    setSelectedInboundIds((current) => {
      const allSelected = ids.length > 0 && ids.every((id) => current.includes(id));
      return allSelected
        ? current.filter((id) => !ids.includes(id))
        : [...new Set([...current, ...ids])];
    });
  }

  function toggleInboundOrderExpanded(orderId: number) {
    setExpandedInboundOrderIds((ids) =>
      ids.includes(orderId) ? ids.filter((id) => id !== orderId) : [...ids, orderId],
    );
  }

  async function onConfirmInboundToStock() {
    const selected = inboundLines.filter((line) =>
      selectedInboundIds.includes(line.id),
    );
    if (!selected.length) {
      setError("请先勾选要进库的行");
      return;
    }
    const byOrder = new Map<number, Line[]>();
    for (const line of selected) {
      const list = byOrder.get(line.order_id) || [];
      list.push(line);
      byOrder.set(line.order_id, list);
    }
    const tracking = inboundTrackingNo.trim();
    if (tracking && byOrder.size > 1) {
      setError("填写快递单号时请只勾选一笔订单；多笔订单请留空单号或分开进库");
      return;
    }
    if (
      !confirm(
        `确认进库？将把已选 ${selected.length} 行直接变为在库（${byOrder.size} 笔订单）。`,
      )
    ) {
      return;
    }
    try {
      for (const [orderId, lines] of byOrder) {
        const shipment = await createOrderInbound(orderId, {
          tracking_no: tracking,
          carrier: inboundCarrier,
          item_ids: lines.map((line) => line.id),
        });
        await confirmShipment(shipment.id);
      }
      setSelectedInboundIds([]);
      setInboundTrackingNo("");
      setInboundCarrier("other");
      setMessage(`已进库 ${selected.length} 行，现为在库`);
      await refresh();
    } catch (err) {
      setError(errorText(err));
      await refresh();
    }
  }

  function selectableLineIdsForOrder(orderId: number): number[] {
    return stockLines
      .filter((line) => line.order_id === orderId)
      .map((line) => line.id)
      .filter((id) => !assignedIds.has(id));
  }

  function selectableLineIdsForStockBox(box: StockBox): number[] {
    const orderIds = new Set(box.order_ids);
    return stockLines
      .filter((line) => orderIds.has(line.order_id))
      .map((line) => line.id)
      .filter((id) => !assignedIds.has(id));
  }

  function toggleStockLine(id: number) {
    if (assignedIds.has(id)) return;
    setSelectedStockIds((current) =>
      current.includes(id) ? current.filter((value) => value !== id) : [...current, id],
    );
  }

  function toggleStockOrder(line: Line) {
    const ids = selectableLineIdsForOrder(line.order_id);
    setSelectedStockIds((current) => {
      const allSelected = ids.length > 0 && ids.every((id) => current.includes(id));
      return allSelected
        ? current.filter((id) => !ids.includes(id))
        : [...new Set([...current, ...ids])];
    });
  }

  function toggleStockBox(box: StockBox) {
    const ids = selectableLineIdsForStockBox(box);
    if (!ids.length) return;
    setSelectedStockIds((current) => {
      const allSelected = ids.every((id) => current.includes(id));
      return allSelected
        ? current.filter((id) => !ids.includes(id))
        : [...new Set([...current, ...ids])];
    });
  }

  function toggleOutboundOrderExpanded(orderId: number) {
    setExpandedOutboundOrderIds((ids) =>
      ids.includes(orderId) ? ids.filter((id) => id !== orderId) : [...ids, orderId],
    );
  }

  function toggleOutboundStockBoxExpanded(boxId: number) {
    setExpandedOutboundStockBoxIds((ids) =>
      ids.includes(boxId) ? ids.filter((id) => id !== boxId) : [...ids, boxId],
    );
  }

  function toggleInventoryOrderExpanded(orderId: number) {
    setExpandedInventoryOrderIds((ids) =>
      ids.includes(orderId) ? ids.filter((id) => id !== orderId) : [...ids, orderId],
    );
  }

  function toggleInventoryOrderSelected(orderId: number) {
    setSelectedInventoryOrderIds((ids) =>
      ids.includes(orderId) ? ids.filter((id) => id !== orderId) : [...ids, orderId],
    );
  }

  async function onCombineInventoryOrders() {
    const note = stockBoxNoteDraft.trim();
    const viewingBoxId = Number(inventoryBoxFilter);
    const viewingBox =
      inventoryBoxFilter !== "all" &&
      inventoryBoxFilter !== "unboxed" &&
      Number.isFinite(viewingBoxId) &&
      viewingBoxId > 0
        ? viewingBoxId
        : null;
    const targetBoxId = Number(addToBoxId);
    const hasTarget =
      Number.isFinite(targetBoxId) && targetBoxId > 0 && Boolean(addToBoxId);

    // No new orders: if viewing a box, just save its note
    if (selectedInventoryOrderIds.length < 1) {
      if (viewingBox != null) {
        try {
          const box = await updateStockBox(viewingBox, { note });
          setMessage(`已更新库存箱 #${box.box_no} 备注`);
          setStockBoxes(await fetchStockBoxes());
          setStockBoxNoteDraft(box.note || "");
        } catch (err) {
          setError(errorText(err));
        }
        return;
      }
      setError("请先勾选要合箱的在库订单");
      return;
    }

    try {
      // Target box selected → add free orders into that box
      if (hasTarget) {
        const freeIds = selectedInventoryOrderIds.filter(
          (oid) => !stockBoxByOrderId.has(oid),
        );
        if (freeIds.length < 1) {
          setError("所选订单均已合箱；请勾选未合箱订单，或先移出后再加入");
          return;
        }
        let box = await addStockBoxOrders(targetBoxId, freeIds);
        if (note) {
          box = await updateStockBox(box.id, { note });
        }
        const skipped = selectedInventoryOrderIds.length - freeIds.length;
        setSelectedInventoryOrderIds([]);
        setAddToBoxId("");
        setStockBoxNoteDraft("");
        setMessage(
          `已合入库存箱 #${box.box_no}：${freeIds.length} 单`
            + (skipped > 0 ? `（跳过 ${skipped} 单已合箱）` : "")
            + ` · 现 ${box.order_count} 单 / ${box.item_count} 行`
            + (note ? " · 备注已保存" : ""),
        );
        setStockBoxes(await fetchStockBoxes());
        return;
      }

      // No target → create / combine into a new shared box
      const box = await combineStockBox({
        order_ids: selectedInventoryOrderIds,
        note,
      });
      setSelectedInventoryOrderIds([]);
      setAddToBoxId("");
      setStockBoxNoteDraft("");
      setMessage(
        `已合箱：库存箱 #${box.box_no}（${box.order_count} 单 / ${box.item_count} 行）`
          + (note ? ` · 备注已保存` : ""),
      );
      setStockBoxes(await fetchStockBoxes());
    } catch (err) {
      setError(errorText(err));
    }
  }

  async function onRemoveInventoryOrder(boxId: number, orderId: number) {
    try {
      await removeStockBoxOrders(boxId, [orderId]);
      setMessage("已从库存箱移出订单");
      setStockBoxes(await fetchStockBoxes());
    } catch (err) {
      setError(errorText(err));
    }
  }

  async function onDissolveStockBox(boxId: number) {
    if (!confirm("解散该库存合箱？订单仍保持在库，仅取消合箱关系。")) return;
    try {
      await deleteStockBox(boxId);
      setMessage("已解散库存合箱");
      setStockBoxes(await fetchStockBoxes());
      if (inventoryBoxFilter === String(boxId)) {
        setInventoryBoxFilter("all");
        setStockBoxNoteDraft("");
      }
    } catch (err) {
      setError(errorText(err));
    }
  }

  function onInventoryBoxFilterChange(value: string) {
    setInventoryBoxFilter(value);
    setMergeParentBoxId("");
    if (value === "all" || value === "unboxed") {
      setStockBoxNoteDraft("");
      return;
    }
    const box = stockBoxes.find((b) => String(b.id) === value);
    setStockBoxNoteDraft(box?.note || "");
  }

  async function onMergeChildIntoMain() {
    if (!selectedInventoryBox) {
      setError("请先在箱号筛选中选中要作为子箱的 B 箱");
      return;
    }
    if (selectedInventoryBox.parent_id != null) {
      setError("当前箱已是子箱，请先拆出后再并入其他主箱");
      return;
    }
    if ((selectedInventoryBox.child_boxes?.length ?? 0) > 0) {
      setError("当前箱下还有子箱，不能再作为子箱并入主箱");
      return;
    }
    const parentId = Number(mergeParentBoxId);
    if (!Number.isFinite(parentId) || parentId < 1) {
      setError("请选择要并入的主箱 A");
      return;
    }
    try {
      const childId = selectedInventoryBox.id;
      const childNo = selectedInventoryBox.box_no;
      const parent = await mergeStockBoxChild(parentId, childId);
      setMessage(`已将箱 #${childNo} 作为子箱并入主箱 #${parent.box_no}`);
      setMergeParentBoxId("");
      const refreshed = await fetchStockBoxes();
      setStockBoxes(refreshed);
      const current = refreshed.find((b) => b.id === childId);
      if (inventoryBoxFilter === String(childId)) {
        setStockBoxNoteDraft(current?.note || "");
      }
    } catch (err) {
      setError(errorText(err));
    }
  }

  async function onDetachChildBox(childId: number) {
    try {
      const box = await detachStockBoxChild(childId);
      setMessage(`已拆出子箱 #${box.box_no}，现为独立箱`);
      setStockBoxes(await fetchStockBoxes());
    } catch (err) {
      setError(errorText(err));
    }
  }

  function applyStockBoxSuggestions() {
    const unassigned = stockLines.filter((line) => !assignedIds.has(line.id));
    if (!unassigned.length) {
      setError("没有可分配的在库行");
      return;
    }
    const groups = new Map<string, number[]>();
    const orderKeys: string[] = [];
    for (const line of unassigned) {
      const box = stockBoxByOrderId.get(line.order_id);
      const key = box ? `box:${box.id}` : `order:${line.order_id}`;
      if (!groups.has(key)) {
        groups.set(key, []);
        orderKeys.push(key);
      }
      groups.get(key)!.push(line.id);
    }
    const startNo = highestDraftBoxNumber() + 1;
    const suggested: DraftBox[] = orderKeys.map((key, index) => ({
      uid: newDraftBoxUid(),
      box_no: startNo + index,
      carrier: "other" as Carrier,
      tracking_no: "",
      freight_jpy: "",
      note: "",
      item_ids: groups.get(key) || [],
      quantities: Object.fromEntries((groups.get(key) || []).map((id) => [id, remaining(stockById.get(id)!)])),
      ...emptyPackingFields(),
    }));
    setDraftBoxes((current) => [...current, ...suggested]);
    setPackingBoxUid(suggested[0].uid);
    setLastPack(null);
    setSelectedStockIds([]);
    setMessage(
      `已按库存合箱建议生成 ${suggested.length} 箱（可再改分箱/运单号）`,
    );
    setError("");
  }

  function highestDraftBoxNumber() {
    let highest = 0;
    for (const box of draftBoxes) {
      highest = Math.max(highest, box.box_no);
      for (const lots of Object.values(box.origins ?? {})) {
        for (const lot of lots) {
          for (const origin of lot.trail) highest = Math.max(highest, origin.boxNo);
        }
      }
    }
    return highest;
  }

  function newParcel(): DraftBox {
    return {
      uid: newDraftBoxUid(),
      box_no: highestDraftBoxNumber() + 1,
      carrier: "other",
      tracking_no: "",
      freight_jpy: "",
      note: "",
      item_ids: [],
      quantities: {},
      ...emptyPackingFields(),
    };
  }

  function putIntoBox(box: DraftBox, additions: Array<[number, number]>) {
    const quantities = Object.fromEntries(box.item_ids.map((id) => [id, draftLineQty(box, id)]));
    for (const [id, qty] of additions) {
      quantities[id] = (quantities[id] ?? 0) + qty;
    }
    return { ...box, item_ids: Object.keys(quantities).map(Number), quantities };
  }

  function selectedAdditions(): Array<[number, number]> {
    return stockLines.filter((line) => selectedStockIds.includes(line.id) && remaining(line) > 0)
      .map((line) => [line.id, remaining(line)]);
  }

  function addDraftBox() {
    const additions = selectedAdditions();
    if (!additions.length) {
      setError("请先勾选有待装数量的商品");
      return;
    }
    const box = putIntoBox(newParcel(), additions);
    setDraftBoxes([...draftBoxes, box]);
    setPackingBoxUid(box.uid);
    setLastPack(null);
    setSelectedStockIds([]);
    setError("");
  }

  function addSelectedToDraftBox(targetIndex: number) {
    const additions = selectedAdditions();
    if (!additions.length) {
      setError("请先勾选有待装数量的商品");
      return;
    }
    const box = draftBoxes[targetIndex];
    if (box.packed) {
      setError("请先重新打开这个小包");
      return;
    }
    updateDraftBox(targetIndex, putIntoBox(box, additions));
    setLastPack(null);
    setSelectedStockIds([]);
    setError("");
  }


  const activeParcelIndex = Math.max(0, draftBoxes.findIndex((box) => box.uid === packingBoxUid));
  const packingBox = draftBoxes[activeParcelIndex];
  const packingTerm = packingQuery.trim().toLowerCase();
  const isParcelSource = packingSourceBox.startsWith(PACKING_PARCEL_SOURCE);
  const parcelSourceOptions = orderedDraftBoxes.map(({ box }) => box)
    .filter((box) => box.item_ids.some((id) => stockById.has(id)));
  const sourceParcel = isParcelSource
    ? parcelSourceOptions.find((box) => PACKING_PARCEL_SOURCE + box.uid === packingSourceBox)
    : undefined;
  const sourceQuantities = new Map(sourceParcel
    ? draftItems(sourceParcel).map(({ item_id, qty }) => [item_id, qty])
    : []);
  const transferTarget = packingBox && !packingBox.packed && packingBox.uid !== sourceParcel?.uid ? packingBox : undefined;
  const packingAction = isParcelSource
    ? "移入" + (transferTarget ? "小包 " + transferTarget.box_no : "新小包")
    : "加入当前小包";
  const canPack = isParcelSource ? !!sourceParcel && !loading : !packingBox?.packed;
  const sourceLines = stockLines.filter((line) => {
    if (isParcelSource) return sourceQuantities.has(line.id);
    const source = stockBoxByOrderId.get(line.order_id);
    if (packingSourceBox === "") return true;
    if (packingSourceBox === "unboxed") return !source;
    return String(source?.id) === packingSourceBox || String(source?.parent_id) === packingSourceBox;
  });
  function availableFromPackingSource(line: Line) {
    return isParcelSource ? sourceQuantities.get(line.id) ?? 0 : remaining(line);
  }

  const openStockLines = sourceLines.filter((line) => availableFromPackingSource(line) > 0);
  const packingMatches = openStockLines.filter((line) =>
    !packingTerm || [line.name, line.barcode, line.order_ref, line.shop, line.ip, line.product_kind]
      .some((value) => value?.toLowerCase().includes(packingTerm)),
  );
  const exactBarcode = packingTerm
    ? packingMatches.filter((line) => line.barcode?.trim().toLowerCase() === packingTerm)
    : [];
  const packingLine = openStockLines.find((line) => String(line.id) === packingItemId)
    ?? (exactBarcode.length === 1 ? exactBarcode[0] : packingTerm && packingMatches.length === 1 ? packingMatches[0] : undefined);
  const packedBoxes = draftBoxes.filter((box) => box.packed).length;
  const draftUnits = Array.from(assignedQuantities.values()).reduce((sum, qty) => sum + qty, 0);
  const sourceRemaining = openStockLines.reduce((sum, line) => sum + availableFromPackingSource(line), 0);
  const scanMatches = exactBarcode.length > 0 && !packingItemId ? exactBarcode : packingMatches;
  const visibleMatches = packingLine && !scanMatches.slice(0, packingPageSize).includes(packingLine)
    ? [packingLine, ...scanMatches.slice(0, packingPageSize)]
    : scanMatches.slice(0, packingPageSize);
  const matchingOrderIds = new Set(sourceLines.filter((line) =>
    !packingTerm || [line.order_ref, line.name, line.barcode, line.shop, line.ip, line.product_kind]
      .some((field) => field?.toLowerCase().includes(packingTerm)),
  ).map((line) => line.order_id));
  const packingOrderGroups = groupLines(sourceLines.filter((line) => matchingOrderIds.has(line.order_id)));

  function draftParcelCents(box: DraftBox): number | null {
    let total = 0;
    for (const { item_id, qty } of draftItems(box)) {
      const price = stockById.get(item_id)?.unit_cost;
      if (price == null || !Number.isFinite(price) || price < 0) return null;
      total += price * qty;
    }
    const cents = Math.round(total * 100);
    return Number.isSafeInteger(cents) ? cents : null;
  }

  function draftParcelAmount(box: DraftBox) {
    const cents = draftParcelCents(box);
    return cents == null ? "金额待核对" : repackYen(cents);
  }

  // 装入前预估：目标小包现有商品金额 + 选中商品单价 × 填写件数。
  function packingEstimate() {
    if (!packingLine) return null;
    const qty = effectivePackingQty(packingLine);
    if (!Number.isInteger(qty) || qty < 1) return null;
    const target = isParcelSource ? transferTarget : packingBox;
    const before = target ? draftParcelCents(target) : 0;
    const price = packingLine.unit_cost;
    if (before == null || price == null || !Number.isFinite(price) || price < 0) {
      return { text: "预估金额待核对（有商品缺单价）", over: false, limitText: "", recommend: null, recommendAfter: "", freshRecommend: 0 };
    }
    const after = before + Math.round(price * qty * 100);
    const limit = Number(repackLimit) > 0 ? Number(repackLimit) : DEFAULT_PARCEL_LIMIT_JPY;
    const label = target ? "小包 " + target.box_no : "新小包";
    const over = after > limit * 100;
    // 推荐件数：不超过上限的最多件数，且不超过可装件数。
    const priceCents = Math.round(price * 100);
    const available = Math.max(0, availableFromPackingSource(packingLine));
    const room = limit * 100 - before;
    const recommend = priceCents > 0 ? Math.max(0, Math.min(available, Math.floor(room / priceCents))) : available;
    return {
      text: `${isParcelSource ? "移入" : "装入"}后 ${label}：${repackYen(before)} + ${repackYen(priceCents)} × ${qty} = ${repackYen(after)}`,
      over,
      limitText: repackYen(limit * 100),
      recommend: over || recommend !== qty ? recommend : null,
      recommendAfter: repackYen(before + priceCents * recommend),
      freshRecommend: priceCents > 0 ? Math.min(available, Math.floor((limit * 100) / priceCents)) : available,
    };
  }

  function renderPackingPickRow(line: Line, orderDetail = false) {
    const source = stockBoxByOrderId.get(line.order_id);
    const stockQty = line.stock_qty ?? line.qty;
    const available = Math.max(0, availableFromPackingSource(line));
    const boxes = orderDetail && !isParcelSource ? draftBoxes.filter((box) => box.item_ids.includes(line.id)) : [];
    return (
      <div className="parcel-pick-row" key={line.id}>
        <ProductThumb src={line.image_url} name={line.name} onPreview={() => showProductImage(line)} />
        <button className="parcel-choice" type="button" aria-pressed={packingLine?.id === line.id}
          disabled={!available}
          onClick={() => { setPackingItemId(String(line.id)); setError(""); }}>
          <span className="parcel-product">
            <strong>{line.name}{orderDetail && !isParcelSource && <span className="item-quantity"> × {stockQty} 件</span>}</strong>
            {!orderDetail && <small>{line.order_ref || "订单 #" + line.order_id} · {sourceParcel
              ? "小包 " + sourceParcel.box_no : source ? "箱 #" + source.box_no : "未合箱"}</small>}
            {orderDetail && !isParcelSource && stockQty !== line.qty && <small>下单 {line.qty} 件 · 在库 {stockQty} 件</small>}
            <small className="mono">{line.barcode || "未录条码"}</small>
            {boxes.length > 0 && <small className="parcel-line-allocation">
              {boxes.map((box) => "小包 " + box.box_no + " × " + draftLineQty(box, line.id)).join(" · ")}
            </small>}
          </span>
          <span className="parcel-qty-tag">{orderDetail ? (isParcelSource ? "可移 " : "待装 ") : ""}{available} 件</span>
        </button>
        <button className="btn parcel-add-one" type="button" disabled={!available || !canPack}
          aria-label={(isParcelSource ? "移入 1 件 " : "装入 1 件 ") + line.name}
          title={isParcelSource ? packingAction : "装入 1 件"} onClick={() => packQuantity(line, 1)}>＋1</button>
      </div>
    );
  }

  function openNewParcel() {
    const box = newParcel();
    setDraftBoxes([...draftBoxes, box]);
    setPackingBoxUid(box.uid);
    setPackFeedback("小包 " + box.box_no + " 可以装箱");
    setError("");
    packingSearchRef.current?.focus();
  }

  function packQuantity(line: Line, qty: number) {
    if (isParcelSource) {
      moveFromParcelSource([{ item_id: line.id, qty }]);
      return;
    }
    if (packingBox?.packed) {
      setError("当前小包已完成，请切换到待装小包或重新打开");
      return;
    }
    const available = remaining(line);
    if (!Number.isSafeInteger(qty) || qty < 1 || qty > available) {
      setError(available > 0 ? "装入数量须为 1 到 " + available + " 的整数" : "这条明细已全部装入");
      return;
    }
    const target = packingBox ?? newParcel();
    const previous = target.item_ids.includes(line.id) ? draftLineQty(target, line.id) : 0;
    const next = putIntoBox(target, [[line.id, qty]]);
    setDraftBoxes(packingBox ? draftBoxes.map((box) => box.uid === next.uid ? next : box) : [...draftBoxes, next]);
    setPackingBoxUid(next.uid);
    setLastPack({ boxUid: next.uid, lineId: line.id, qty, previous });
    setPackFeedback(line.name + " ×" + qty + " 已装入小包 " + next.box_no + "，还可装 " + (available - qty) + " 件");
    setError("");
    resetPackingScan();
    packingSearchRef.current?.focus();
    recordPackingQuantity(target, line.id, qty, "装入小包");
  }

  // FEATURE: ACTION_LOG (this browser's packing draft)
  function recordPackingFlow(summary: string, flow_from: string, flow_to: string) {
    const entry = {
      id: newDraftBoxUid(),
      created_at: new Date().toISOString(),
      summary,
      flow_from,
      flow_to,
    };
    try {
      const id = getWarehouseId();
      const recent = [entry, ...readPackingLogs(id)].slice(0, 80);
      localStorage.setItem(PACKING_LOG_KEY + id, JSON.stringify(recent));
    } catch {
      setError("小包已调整，浏览器无法保存这条操作日志。");
    }
  }

  function recordPackingQuantity(box: DraftBox, itemId: number, change: number, action: string) {
    if (!change) return;
    const line = stockById.get(itemId);
    const stockBox = line ? stockBoxByOrderId.get(line.order_id) : undefined;
    const stock = stockBox ? "待装库存（库存箱 #" + stockBox.box_no + "）" : "待装库存";
    const parcel = "小包 " + box.box_no;
    recordPackingFlow(
      action + " · " + (line?.name || "明细 #" + itemId) + " × " + Math.abs(change) + " 件",
      change > 0 ? stock : parcel,
      change > 0 ? parcel : stock,
    );
  }

  function resetPackingScan() {
    setPackingQty("");
    setPackingQuery("");
    setPackingItemId("");
    setPackingPageSize(24);
  }

  function choosePackingSource(value: string) {
    setPackingSourceBox(value);
    resetPackingScan();
    setError("");
  }

  function moveFromParcelSource(items: { item_id: number; qty: number }[]) {
    if (!sourceParcel || loading) return;
    try {
      requireCurrentPackingDraft();
      for (const { item_id } of items) {
        const line = stockById.get(item_id);
        if (!line || remaining(line) < 0) throw new Error("商品在库数量已变化, 请先核对。");
      }
      const target = transferTarget ?? newParcel();
      const moved = transferParcelItems(
        { uid: sourceParcel.uid, items: draftItems(sourceParcel) },
        { uid: target.uid, packed: target.packed, items: draftItems(target) },
        items,
      );
      const sourceOrigins = { ...sourceParcel.origins };
      const targetOrigins = { ...target.origins };
      moveParcelOrigins(sourceOrigins, targetOrigins, items, { uid: sourceParcel.uid, boxNo: sourceParcel.box_no });
      const nextTarget = { ...repackedContents(target, moved.target), origins: targetOrigins };
      const nextBoxes = draftBoxes.flatMap((box) => {
        if (box.uid === sourceParcel.uid) return moved.source.length
          ? [{ ...repackedContents(box, moved.source), origins: sourceOrigins }] : [];
        return [box.uid === target.uid ? nextTarget : box];
      });
      if (!transferTarget) nextBoxes.push(nextTarget);
      saveRepackedBoxes(nextBoxes, nextTarget.uid, {
        warehouseId,
        originalBoxes: draftBoxes,
        originalActiveUid: packingBox?.uid ?? "",
        appliedBoxesKey: draftBoxesKey(nextBoxes),
        moveSourceUid: sourceParcel.uid,
      });
      const qty = items.reduce((sum, item) => sum + item.qty, 0);
      setMessage("");
      setPackFeedback("已从小包 " + sourceParcel.box_no + " 移入小包 " + nextTarget.box_no + " 共 " + qty + " 件" +
        (moved.source.length ? "。" : ", 原包已分完。"));
      const goods = items.length === 1 ? stockById.get(items[0].item_id)?.name : undefined;
      recordPackingFlow(
        "移入小包 · " + (goods ? goods + " × " : items.length + " 条明细 / ") + qty + " 件",
        "小包 " + sourceParcel.box_no,
        "小包 " + nextTarget.box_no,
      );
      resetPackingScan();
      packingSearchRef.current?.focus();
    } catch (err) {
      setError(errorText(err));
    }
  }

  // 件数留空 = 这条明细当前可装（可移）的全部件数。
  function effectivePackingQty(line: Line) {
    return packingQty.trim() === "" ? availableFromPackingSource(line) : Number(packingQty);
  }

  function submitPacking(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!packingLine) {
      setError(exactBarcode.length > 1 ? "此条码对应多条订单明细，请先选中其中一条" : "请扫码或从待装清单选择商品");
      return;
    }
    packQuantity(packingLine, effectivePackingQty(packingLine));
  }

  function undoPackedQuantity() {
    if (!lastPack) return;
    const index = draftBoxes.findIndex((box) => box.uid === lastPack.boxUid);
    const box = draftBoxes[index];
    const line = stockById.get(lastPack.lineId);
    if (!line || !box || box.packed || draftLineQty(box, line.id) !== lastPack.previous + lastPack.qty) {
      setLastPack(null);
      setError("该小包或明细已经调整，请在本包明细里核对数量");
      return;
    }
    if (lastPack.previous) updateDraftQuantity(index, line, lastPack.previous, "撤销装入", false);
    else removeDraftLine(index, line.id, "撤销装入", false);
    setLastPack(null);
    setPackingBoxUid(box.uid);
    setPackFeedback("已撤销小包 " + box.box_no + " 上一次装入的 " + lastPack.qty + " 件");
    packingSearchRef.current?.focus();
  }

  function updateDraftQuantity(index: number, line: Line, qty: number, action = "调整小包数量", returnToOrigin = true) {
    const box = draftBoxes[index];
    if (box.packed) return false;
    if (!Number.isSafeInteger(qty) || qty < 1) {
      setError("装入数量须为正整数");
      return false;
    }
    const current = draftLineQty(box, line.id);
    if (returnToOrigin && qty < current && box.origins?.[line.id]?.length) {
      return returnParcelItems(box, [{ item_id: line.id, qty: current - qty }], false, action);
    }
    if (qty > current && qty - current > remaining(line)) {
      setError("「" + line.name + "」可再装 " + Math.max(0, remaining(line)) + " 件");
      return false;
    }
    const quantities = Object.fromEntries(box.item_ids.map((id) => [id, draftLineQty(box, id)]));
    updateDraftBox(index, { quantities: { ...quantities, [line.id]: qty } });
    setLastPack(null);
    setError("");
    recordPackingQuantity(box, line.id, qty - current, action);
    return true;
  }

  function draftItems(box: DraftBox) {
    return box.item_ids.map((item_id) => ({ item_id, qty: draftLineQty(box, item_id) }));
  }

  // FEATURE: OUTBOUND_BATCH (repack draft parcels by merchandise value)
  function resetRepackPreview() {
    setRepackPreview(null);
    setRepackError("");
  }

  function resetRepackDialog() {
    repackRequest.current += 1;
    setRepackBusy(false);
    resetRepackPreview();
  }

  function openParcelRepack() {
    resetRepackDialog();
    if (sourceParcel) setRepackScope("source");
    else if (repackScope === "source" || !packingBox?.item_ids.length) setRepackScope("all");
    repackDialog.current?.showModal();
  }

  function requireCurrentPackingDraft() {
    const stored = loadOutboundDraft();
    if (getWarehouseId() !== warehouseId || !stored || draftBoxesKey(stored.draftBoxes) !== currentBoxesKey ||
        draftHeaderKey(stored) !== draftHeaderKey(currentOutboundDraft())) {
      throw new Error("仓库或浏览器草稿已变化, 请刷新后再操作。");
    }
  }

  function saveRepackedBoxes(nextBoxes: DraftBox[], activeUid: string, backup?: ParcelRepackBackup) {
    const saved = saveOutboundDraft({
      ...currentOutboundDraft(),
      draftBoxes: nextBoxes,
      activeParcelUid: activeUid,
      repackBackup: backup,
    });
    if (!saved) throw new Error("浏览器无法保存分包草稿, 请检查浏览器存储后重试。");
    setDraftBoxes(nextBoxes);
    setPackingBoxUid(activeUid);
    setRepackBackup(backup);
    setLastPack(null);
    setPackFeedback("");
    setError("");
  }

  async function runRepack(apply: boolean) {
    const dialog = repackDialog.current;
    if (!dialog?.open || repackBusy || (apply && !repackPreview?.groups.length)) return;
    const request = ++repackRequest.current;
    const stillOpen = () => request === repackRequest.current && dialog.isConnected && dialog.open;
    setRepackBusy(true);
    setRepackError("");
    if (!apply) setRepackPreview(null);
    try {
      const sourceUid = repackScope === "source" ? sourceParcel?.uid : packingBox?.uid;
      if (repackScope !== "all" && !sourceUid) throw new Error("请选择一个有商品的小包。");
      requireCurrentPackingDraft();
      const latestLines = await fetchItems({ status: "in_stock" });
      if (!stillOpen()) return;
      requireCurrentPackingDraft();
      const nextPlan = planParcelRepack(draftBoxes, new Map(latestLines.map((line) => [line.id, line])), {
        limitJpy: Number(repackLimit),
        excludePlush: repackExcludePlush,
        sourceUid: repackScope === "all" ? undefined : sourceUid,
        reservedBoxNo: highestDraftBoxNumber(),
      });
      setRepackPreview(nextPlan);
      if (!apply) return;
      if (JSON.stringify(nextPlan) !== JSON.stringify(repackPreview)) {
        setRepackError("在库商品或金额有变化, 已更新预览, 请再次核对。");
        return;
      }
      const groups = new Map(nextPlan.groups.map((group) => [group.sourceUid, group]));
      const nextBoxes = draftBoxes.flatMap((box) => {
        const group = groups.get(box.uid);
        if (!group) return [box];
        const sourceOrigins = { ...box.origins };
        return group.parcels.map((parcel, index) => {
          const items = parcel.items.map((item) => ({ item_id: item.id, qty: item.qty }));
          const origins: ParcelOrigins = {};
          moveParcelOrigins(sourceOrigins, origins, items, index ? { uid: box.uid, boxNo: box.box_no } : undefined);
          return repackedContents({
            ...box,
            uid: index === 0 ? box.uid : newDraftBoxUid(),
            box_no: parcel.boxNo,
            note: index === 0 ? box.note : "拆自小包 " + box.box_no,
            origins,
          }, items);
        });
      });
      const activeUid = nextBoxes.find((box) => box.uid === packingBox?.uid)?.uid ?? nextBoxes[0]?.uid ?? "";
      saveRepackedBoxes(nextBoxes, activeUid, {
        warehouseId,
        originalBoxes: draftBoxes,
        originalActiveUid: packingBox?.uid ?? "",
        appliedBoxesKey: draftBoxesKey(nextBoxes),
      });
      setStockLines(latestLines);
      setMessage(
        "已应用重新拆分, 草稿现有 " + nextPlan.afterCount + " 包" +
        (nextPlan.returnedPieces ? ", " + nextPlan.returnedPieces + " 件毛绒已退回待装。" : "。"),
      );
      dialog.close();
    } catch (err) {
      if (stillOpen()) {
        setRepackPreview(null);
        setRepackError(errorText(err));
      }
    } finally {
      if (request === repackRequest.current) setRepackBusy(false);
    }
  }

  function undoParcelRepack() {
    if (!canUndoRepack || !savedRepackBackup) return;
    try {
      requireCurrentPackingDraft();
      saveRepackedBoxes(savedRepackBackup.originalBoxes, savedRepackBackup.originalActiveUid);
      const originalSourceUid = savedRepackBackup.moveSourceUid;
      if (originalSourceUid) {
        choosePackingSource(PACKING_PARCEL_SOURCE + originalSourceUid);
        setMessage("已撤销上次移入, 恢复原包和目标包。");
        const original = new Map(savedRepackBackup.originalBoxes.map((box) => [box.uid, box]));
        const source = original.get(originalSourceUid);
        const units = (box?: DraftBox) => box ? draftItems(box).reduce((sum, item) => sum + item.qty, 0) : 0;
        const target = draftBoxes.find((box) => box.uid !== originalSourceUid && units(box) > units(original.get(box.uid)));
        if (source && target) {
          const qty = units(target) - units(original.get(target.uid));
          recordPackingFlow("撤销小包移入 · " + qty + " 件", "小包 " + target.box_no, "小包 " + source.box_no);
        }
      } else {
        setMessage("已恢复重新拆分前的草稿。");
      }
    } catch (err) {
      setError(errorText(err));
    }
  }

  function validateDraft() {
    if (!draftBoxes.length || draftBoxes.some((box) => !box.item_ids.length)) {
      setError("请至少装好一个小包，并移除空包");
      return false;
    }
    if (new Set(draftBoxes.map((box) => box.box_no)).size !== draftBoxes.length) {
      setError("小包编号重复，请先调整");
      return false;
    }
    for (const [id, qty] of assignedQuantities) {
      const line = stockById.get(id);
      const invalid = draftBoxes.some((box) => box.item_ids.includes(id) &&
        (!Number.isSafeInteger(draftLineQty(box, id)) || draftLineQty(box, id) < 1));
      if (!line || invalid || qty < 1 || remaining(line) < 0) {
        setError("在库数量已变化，请核对明细 " + (line?.name ?? "#" + id));
        return false;
      }
    }
    return true;
  }

  function updateDraftBox(index: number, patch: Partial<DraftBox>) {
    setDraftBoxes((current) =>
      current.map((box, boxIndex) =>
        boxIndex === index ? { ...box, ...patch } : box,
      ),
    );
  }

  function renderParcelFields(box: DraftBox, index: number, includeGross: boolean) {
    const measurements: Array<[keyof ReturnType<typeof emptyPackingFields>, string, string]> = [
      ["net_weight", "净重 (kg)", "0.001"],
      ["length_cm", "长 (cm)", "0.1"],
      ["width_cm", "宽 (cm)", "0.1"],
      ["height_cm", "高 (cm)", "0.1"],
    ];
    if (includeGross) measurements.unshift(["gross_weight", "毛重 (kg)", "0.001"]);
    return (
      <div className="form-grid parcel-fields">
        <label>小包编号
          <input type="number" min={1} step={1} value={box.box_no}
            onChange={(e) => {
              const value = Number(e.target.value);
              if (Number.isSafeInteger(value) && value > 0) updateDraftBox(index, { box_no: value });
            }} />
        </label>
        <CarrierSelect value={box.carrier} onChange={(carrier) => updateDraftBox(index, { carrier })} />
        <label>快递单号
          <input value={box.tracking_no} onChange={(e) => updateDraftBox(index, { tracking_no: e.target.value })} />
        </label>
        <label>运费 (JPY)
          <input type="number" min={0} step={1} value={box.freight_jpy}
            onChange={(e) => updateDraftBox(index, { freight_jpy: e.target.value })} />
        </label>
        {measurements.map(([key, label, step]) => (
          <label key={key}>{label}
            <input type="number" min={0} step={step} value={box[key]}
              onChange={(e) => updateDraftBox(index, { [key]: e.target.value })} />
          </label>
        ))}
        <label className="full">本包备注
          <textarea rows={2} value={box.note} onChange={(e) => updateDraftBox(index, { note: e.target.value })} />
        </label>
      </div>
    );
  }

  function removeDraftLine(boxIndex: number, id: number, action = "移出小包", returnToOrigin = true) {
    const box = draftBoxes[boxIndex];
    if (box.packed) return;
    if (returnToOrigin && box.origins?.[id]?.length) {
      returnParcelItems(box, [{ item_id: id, qty: draftLineQty(box, id) }], false, action);
      return;
    }
    const quantities = { ...box.quantities };
    delete quantities[id];
    updateDraftBox(boxIndex, { item_ids: box.item_ids.filter((itemId) => itemId !== id), quantities });
    setLastPack(null);
    setError("");
    recordPackingQuantity(box, id, -draftLineQty(box, id), action);
  }

  function returnParcelItems(
    box: DraftBox,
    removals: { item_id: number; qty: number }[],
    removeBox: boolean,
    action: string,
  ) {
    try {
      requireCurrentPackingDraft();
      const origins = { ...box.origins };
      const quantities = Object.fromEntries(draftItems(box).map(({ item_id, qty }) => [item_id, qty]));
      const returns = new Map<string, {
        origin: ParcelOrigin;
        units: number;
        counts: Map<number, number>;
        origins: ParcelOrigins;
      }>();
      const pending: typeof removals = [];
      for (const { item_id, qty } of removals) {
        if (!Number.isSafeInteger(qty) || qty < 0 || !(qty <= quantities[item_id])) throw new Error("小包件数已变化，请核对。");
        quantities[item_id] -= qty;
        if (!quantities[item_id]) delete quantities[item_id];
        for (const lot of takeParcelLots(origins, item_id, qty)) {
          const origin = lot.trail[lot.trail.length - 1];
          if (!origin) {
            pending.push({ item_id, qty: lot.qty });
            continue;
          }
          if (origin.uid === box.uid) throw new Error("小包来源与当前箱重复，请核对分箱方案。");
          let destination = returns.get(origin.uid);
          if (!destination) {
            destination = { origin, units: 0, counts: new Map(), origins: {} };
            returns.set(origin.uid, destination);
          }
          destination.units += lot.qty;
          destination.counts.set(item_id, (destination.counts.get(item_id) ?? 0) + lot.qty);
          const trail = lot.trail.slice(0, -1);
          if (trail.length) {
            (destination.origins[item_id] ??= []).push({ qty: lot.qty, trail });
          }
        }
      }
      const nextBoxes = draftBoxes.flatMap((candidate) => candidate.uid !== box.uid ? [candidate] : removeBox ? [] : [
        { ...box, origins, quantities, item_ids: box.item_ids.filter((id) => quantities[id] > 0) },
      ]);
      const notes: { boxNo: number; units: number }[] = [];
      for (const { origin, units, counts, origins: returnedOrigins } of returns.values()) {
        const index = nextBoxes.findIndex((candidate) => candidate.uid === origin.uid);
        const original = nextBoxes[index];
        const used = nextBoxes.some((candidate) => candidate.box_no === origin.boxNo);
        const restoredNo = used ? Math.max(highestDraftBoxNumber(), ...nextBoxes.map((candidate) => candidate.box_no)) + 1 : origin.boxNo;
        const destination = original ?? {
          ...newParcel(),
          uid: origin.uid,
          box_no: restoredNo,
          note: used ? "恢复原小包 " + origin.boxNo : "",
        };
        const next = putIntoBox(destination, Array.from(counts));
        const merged = { ...destination.origins };
        for (const id of counts.keys()) {
          if (returnedOrigins[id]?.length) merged[id] = [...(merged[id] ?? []), ...returnedOrigins[id]];
        }
        const restored = { ...repackedContents(next, draftItems(next)), origins: merged };
        if (original) nextBoxes[index] = restored;
        else nextBoxes.push(restored);
        notes.push({ boxNo: restored.box_no, units });
      }
      const active = removeBox ? nextBoxes.find((candidate) => candidate.uid === packingBoxUid)?.uid ?? nextBoxes[0]?.uid ?? "" : box.uid;
      saveRepackedBoxes(nextBoxes, active);
      for (const { boxNo, units } of notes) {
        recordPackingFlow(action + " · 退回 " + units + " 件", "小包 " + box.box_no, "小包 " + boxNo);
      }
      for (const { item_id, qty } of pending) recordPackingQuantity(box, item_id, -qty, action);
      setPackFeedback([
        ...(removeBox ? ["已移除小包 " + box.box_no] : []),
        ...notes.map(({ boxNo, units }) => units + " 件退回小包 " + boxNo),
        ...(pending.length ? [pending.reduce((sum, item) => sum + item.qty, 0) + " 件退回待装"] : []),
      ].join("，"));
      return true;
    } catch (err) {
      setError(errorText(err));
      return false;
    }
  }

  async function onCreateOutbound() {
    if (outboundSubmitting || !validateDraft()) return;
    const included = new Set(draftBoxes.flatMap((box) => box.item_ids));
    if (draftBoxes.some((box) => !box.tracking_no.trim())) {
      setError("请为每一箱填写运单号");
      return;
    }
    const noBarcode = stockLines.filter(
      (line) => included.has(line.id) && !(line.barcode || "").trim(),
    );
    if (noBarcode.length && !outboundAllowMissingBarcode) {
      setError(
        `出库必须登记条形码：还有 ${noBarcode.length} 行未填写。请补条码，或勾选特殊情况并备注。`,
      );
      return;
    }
    if (
      noBarcode.length &&
      outboundAllowMissingBarcode &&
      !outboundMissingBarcodeNote.trim()
    ) {
      setError("勾选特殊情况时必须填写无条形码备注");
      return;
    }
    const freightRate = parsePositiveRate(freightExchangeRate);
    if (freightExchangeRate.trim() && freightRate == null) {
      setError("运费汇率须为大于 0 的数字");
      return;
    }
    const unitRaw = freightUnitPrice.trim();
    const weightRaw = chargeableWeight.trim();
    const unitPrice = unitRaw === "" ? null : Number(unitRaw);
    const weight = weightRaw === "" ? null : Number(weightRaw);
    if (unitRaw && (unitPrice == null || Number.isNaN(unitPrice) || unitPrice < 0)) {
      setError("运费单价无效");
      return;
    }
    if (weightRaw && (weight == null || Number.isNaN(weight) || weight < 0)) {
      setError("计费重量无效");
      return;
    }
    setOutboundSubmitting(true);
    setError("");
    try {
      await createOutboundBatch({
        note: batchNote.trim(),
        boxes: draftBoxes.map((box) => ({
          box_no: box.box_no,
          carrier: box.carrier,
          tracking_no: box.tracking_no.trim(),
          freight_jpy: parseOptionalNonNeg(box.freight_jpy),
          note: box.note.trim(),
          items: draftItems(box),
          ...packingPayloadFromStrings(box),
        })),
        allow_missing_barcode: outboundAllowMissingBarcode && noBarcode.length > 0,
        missing_barcode_note:
          outboundAllowMissingBarcode && noBarcode.length > 0
            ? outboundMissingBarcodeNote.trim()
            : "",
        freight_exchange_rate: freightRate,
        freight_unit_price_jpy: unitPrice,
        chargeable_weight: weight,
        invoice_ship_date: invoiceShipDate.trim() || null,
      });
      setDraftBoxes([]);
      setPackingBoxUid("");
      setLastPack(null);
      setPackFeedback("");
      setOutboundView("history");
      setSelectedStockIds([]);
      setBatchNote("");
      setFreightExchangeRate("");
      setFreightUnitPrice("");
      setChargeableWeight("");
      setInvoiceShipDate("");
      setOutboundAllowMissingBarcode(false);
      setOutboundMissingBarcodeNote("");
      clearOutboundDraft();
      setMessage("出库批次已创建（货款应收已锁定）");
      await refresh();
    } catch (err) {
      setError(errorText(err));
    } finally {
      setOutboundSubmitting(false);
    }
  }

  async function onSaveBatchReceived(batch: OutboundBatch) {
    const raw = (batchReceivedDraft[batch.id] ?? "").trim();
    const amount = raw === "" ? 0 : Number(raw);
    if (Number.isNaN(amount) || amount < 0) {
      setError("已收款金额无效");
      return;
    }
    try {
      await updateOutboundBatchFinance(batch.id, {
        amount_received_cny: amount,
      });
      setMessage(`批次 #${batch.id} 已更新收款`);
      await loadOutbound();
    } catch (err) {
      setError(errorText(err));
    }
  }

  async function onSaveBatchFreight(batch: OutboundBatch, formEl: HTMLFormElement) {
    const fd = new FormData(formEl);
    const rateRaw = String(fd.get("freight_rate") || "").trim();
    const unitRaw = String(fd.get("freight_unit") || "").trim();
    const weightRaw = String(fd.get("freight_weight") || "").trim();
    const rate = parsePositiveRate(rateRaw);
    if (rateRaw && rate == null) {
      setError("运费汇率须为大于 0 的数字");
      return;
    }
    const unit = unitRaw === "" ? null : Number(unitRaw);
    const weight = weightRaw === "" ? null : Number(weightRaw);
    if (unitRaw && (unit == null || Number.isNaN(unit) || unit < 0)) {
      setError("运费单价无效");
      return;
    }
    if (weightRaw && (weight == null || Number.isNaN(weight) || weight < 0)) {
      setError("计费重量无效");
      return;
    }
    try {
      await updateOutboundBatchFinance(batch.id, {
        freight_exchange_rate: rate,
        freight_unit_price_jpy: unit,
        chargeable_weight: weight,
      });
      setMessage(`批次 #${batch.id} 国际运费已更新`);
      await loadOutbound();
    } catch (err) {
      setError(errorText(err));
    }
  }

  async function onConfirmInbound(id: number) {
    if (!confirm("确认整包到仓？包裹内全部货品将变为在库。")) return;
    try {
      await confirmShipment(id);
      setMessage("已确认到仓");
      await refresh();
    } catch (err) {
      setError(errorText(err));
    }
  }

  async function onConfirmAllInbound() {
    if (!shipments.length) {
      setError("没有待确认的进库包裹");
      return;
    }
    if (
      !confirm(
        `确认一键到仓？将确认全部 ${shipments.length} 个包裹，货品将变为在库。`,
      )
    ) {
      return;
    }
    try {
      for (const shipment of shipments) {
        await confirmShipment(shipment.id);
      }
      setMessage(`已确认 ${shipments.length} 个包裹到仓`);
      await refresh();
    } catch (err) {
      setError(errorText(err));
      await refresh();
    }
  }

  async function onConfirmBatch(id: number) {
    if (!confirm("确认整个批次签收？批次内全部箱子将被确认。")) return;
    try {
      await confirmOutboundBatch(id);
      setMessage("已确认批次签收");
      if (editingBatchId === id) {
        setEditingBatchId(null);
        setBatchEditBoxes([]);
      }
      await refresh();
    } catch (err) {
      setError(errorText(err));
    }
  }

  function startEditBatch(batch: OutboundBatch) {
    if (batch.boxes.some((box) => box.status === "delivered")) {
      setError("已有箱子签收，不能再编辑该批次");
      return;
    }
    setEditingBatchId(batch.id);
    setBatchEditNote(batch.note || "");
    setBatchEditInvoiceShipDate(batch.invoice_ship_date || "");
    setBatchEditBoxes(
      batch.boxes.map((box) => ({
        box_no: box.box_no,
        carrier: box.carrier,
        tracking_no: box.tracking_no,
        freight_jpy: numOrEmpty(box.freight_jpy),
        note: box.note || "",
        items: box.items.map((item) => ({
          item_id: item.id,
          name: item.name,
          order_ref: item.order_ref || `订单 #${item.order_id}`,
          qty: item.qty,
        })),
        net_weight: numOrEmpty(box.net_weight),
        gross_weight: numOrEmpty(box.gross_weight),
        length_cm: numOrEmpty(box.length_cm),
        width_cm: numOrEmpty(box.width_cm),
        height_cm: numOrEmpty(box.height_cm),
      })),
    );
    setError("");
  }

  function cancelEditBatch() {
    setEditingBatchId(null);
    setBatchEditBoxes([]);
    setBatchEditNote("");
    setBatchEditInvoiceShipDate("");
  }

  function updateBatchEditBox(index: number, patch: Partial<BatchEditBox>) {
    setBatchEditBoxes((current) =>
      current.map((box, i) => (i === index ? { ...box, ...patch } : box)),
    );
  }

  function updateBatchEditItemQty(
    boxIndex: number,
    itemId: number,
    qtyRaw: string,
  ) {
    const qty = Number(qtyRaw);
    setBatchEditBoxes((current) =>
      current.map((box, i) =>
        i !== boxIndex
          ? box
          : {
              ...box,
              items: box.items.map((item) =>
                item.item_id === itemId
                  ? {
                      ...item,
                      qty: Number.isFinite(qty) && qty >= 1 ? qty : item.qty,
                    }
                  : item,
              ),
            },
      ),
    );
  }

  function removeBatchEditItem(boxIndex: number, itemId: number) {
    setBatchEditBoxes((current) =>
      current
        .map((box, i) =>
          i !== boxIndex
            ? box
            : {
                ...box,
                items: box.items.filter((item) => item.item_id !== itemId),
              },
        )
        .filter((box) => box.items.length > 0),
    );
  }

  async function onSaveEditBatch() {
    if (editingBatchId == null) return;
    if (!batchEditBoxes.length) {
      setError("编辑后至少保留一箱");
      return;
    }
    if (batchEditBoxes.some((box) => !box.tracking_no.trim())) {
      setError("请为每一箱填写运单号");
      return;
    }
    if (batchEditBoxes.some((box) => !box.items.length)) {
      setError("每箱至少保留一行商品");
      return;
    }
    setBatchEditBusy(true);
    setError("");
    try {
      const barcodeException = batchEditNote.match(/(?:^| \| )【无条码特批】([^|]+)/);
      await updateOutboundBatch(editingBatchId, {
        note: batchEditNote.replace(/(?:^| \| )【无条码特批】[^|]+/, "").trim(),
        allow_missing_barcode: Boolean(barcodeException?.[1].trim()),
        missing_barcode_note: barcodeException?.[1].trim(),
        invoice_ship_date: batchEditInvoiceShipDate.trim() || null,
        boxes: batchEditBoxes.map((box) => ({
          box_no: box.box_no,
          carrier: box.carrier,
          tracking_no: box.tracking_no.trim(),
          freight_jpy: parseOptionalNonNeg(box.freight_jpy),
          note: box.note.trim(),
          items: box.items.map((item) => ({
            item_id: item.item_id,
            qty: item.qty,
          })),
          ...packingPayloadFromStrings(box),
        })),
      });
      setMessage(`批次 #${editingBatchId} 已保存`);
      cancelEditBatch();
      await loadOutbound();
    } catch (err) {
      setError(errorText(err));
    } finally {
      setBatchEditBusy(false);
    }
  }

  function exportParcelPlan(batch?: OutboundBatch) {
    if (!batch && !validateDraft()) return;
    const barcodeException = batch?.note.match(/(?:^| \| )【无条码特批】([^|]+)/);
    const draft: OutboundDraftPersisted = {
      draftBoxes: batch ? batch.boxes.map((box) => ({
        uid: newDraftBoxUid(),
        box_no: box.box_no,
        carrier: box.carrier,
        tracking_no: box.tracking_no,
        freight_jpy: numOrEmpty(box.freight_jpy),
        note: box.note || "",
        item_ids: box.items.map((item) => item.id),
        quantities: Object.fromEntries(box.items.map((item) => [item.id, item.qty])),
        packed: true,
        net_weight: numOrEmpty(box.net_weight),
        gross_weight: numOrEmpty(box.gross_weight),
        length_cm: numOrEmpty(box.length_cm),
        width_cm: numOrEmpty(box.width_cm),
        height_cm: numOrEmpty(box.height_cm),
      })) : draftBoxes.map((box) => ({
        ...box,
        quantities: Object.fromEntries(draftItems(box).map((item) => [item.item_id, item.qty])),
      })),
      batchNote: batch ? batch.note.replace(/(?:^| \| )【无条码特批】[^|]+/, "").trim() : batchNote,
      freightExchangeRate: batch ? numOrEmpty(batch.freight_exchange_rate) : freightExchangeRate,
      freightUnitPrice: batch ? numOrEmpty(batch.freight_unit_price_jpy) : freightUnitPrice,
      chargeableWeight: batch ? numOrEmpty(batch.chargeable_weight) : chargeableWeight,
      invoiceShipDate: batch ? batch.invoice_ship_date || "" : invoiceShipDate,
      outboundAllowMissingBarcode: batch ? Boolean(barcodeException) : outboundAllowMissingBarcode,
      outboundMissingBarcodeNote: batch ? barcodeException?.[1].trim() || "" : outboundMissingBarcodeNote,
      showAssignedOutboundPick: false,
    };
    const ids = new Set(draft.draftBoxes.flatMap((box) => box.item_ids));
    const lines = batch ? batch.boxes.flatMap((box) => box.items) : stockLines.filter((line) => ids.has(line.id));
    const plan: ParcelPlan = {
      format: "stockgood-parcels-v1",
      warehouseId,
      draft,
      lines: Array.from(new Map(lines.map((line) => [
        line.id, lineIdentity({ ...line, order_id: line.order_id ?? 0, barcode: line.barcode || "" }),
      ])).values()),
    };
    const url = URL.createObjectURL(new Blob([JSON.stringify(plan, null, 2)], { type: "application/json" }));
    const link = document.createElement("a");
    link.href = url;
    link.download = batch ? "stockgood-parcels-" + batch.id + ".json" : "stockgood-parcels-draft.json";
    link.click();
    setTimeout(() => URL.revokeObjectURL(url), 1000);
  }

  async function importParcelPlan(file: File) {
    try {
      const plan = JSON.parse(await file.text()) as ParcelPlan;
      if (!plan || plan.format !== "stockgood-parcels-v1" || !Array.isArray(plan.lines) ||
          !Array.isArray(plan.draft?.draftBoxes) || !plan.draft.draftBoxes.length) {
        throw new Error("请选择 Stockgood 导出的分箱方案");
      }
      if (plan.warehouseId !== warehouseId) throw new Error("请先切换到分箱方案所属仓库");
      const latest = new Map((await fetchItems({ status: "in_stock" })).map((line) => [line.id, line]));
      const identities = new Map(plan.lines.map((line) => [line.id, line]));
      const totals = new Map<number, number>();
      const boxNumbers = new Set<number>();
      const boxUids = new Set<string>();
      const imported = plan.draft.draftBoxes.map((box) => {
        if (!Number.isSafeInteger(box.box_no) || box.box_no < 1 || boxNumbers.has(box.box_no) ||
            !Array.isArray(box.item_ids) || !box.item_ids.length || new Set(box.item_ids).size !== box.item_ids.length ||
            !(box.carrier in CARRIER_LABEL)) {
          throw new Error("方案含无效或重复箱号或明细");
        }
        boxNumbers.add(box.box_no);
        for (const id of box.item_ids) {
          const qty = box.quantities?.[id];
          const line = latest.get(id);
          const identity = identities.get(id);
          if (!line || !identity || line.order_id !== identity.order_id || line.name !== identity.name ||
              line.order_ref !== identity.order_ref ||
              (line.barcode && identity.barcode && line.barcode !== identity.barcode)) {
            throw new Error("明细 #" + id + " 已不在库或与方案不符，请核对");
          }
          if (qty == null || !Number.isSafeInteger(qty) || qty < 1) throw new Error("分箱数量无效");
          const total = (totals.get(id) ?? 0) + qty;
          if (total > (line.stock_qty ?? line.qty)) throw new Error("库存不足：" + line.name);
          totals.set(id, total);
        }
        const text = (value: unknown) => typeof value === "string" ? value : "";
        const uid = text(box.uid) || newDraftBoxUid();
        if (boxUids.has(uid)) throw new Error("方案含重复的小包标识");
        boxUids.add(uid);
        if (box.origins != null) {
          if (typeof box.origins !== "object" || Array.isArray(box.origins)) throw new Error("方案的小包来源格式无效");
          validateParcelOrigins(box.origins, uid, box.item_ids.map((id) => ({ item_id: id, qty: box.quantities![id] })));
        }
        return {
          uid, box_no: box.box_no, carrier: box.carrier,
          item_ids: box.item_ids, quantities: box.quantities, origins: box.origins, packed: box.packed === true,
          tracking_no: text(box.tracking_no), note: text(box.note), freight_jpy: text(box.freight_jpy),
          net_weight: text(box.net_weight), gross_weight: text(box.gross_weight),
          length_cm: text(box.length_cm), width_cm: text(box.width_cm), height_cm: text(box.height_cm),
        };
      });
      if (getWarehouseId() !== plan.warehouseId) throw new Error("导入时仓库已切换，请重试");
      if (draftBoxes.length && !confirm("导入会替换当前分箱草稿，继续吗？")) return;
      setStockLines(Array.from(latest.values()));
      setDraftBoxes(imported);
      setRepackBackup(undefined);
      setBatchNote(String(plan.draft.batchNote || ""));
      setFreightExchangeRate(String(plan.draft.freightExchangeRate || ""));
      setFreightUnitPrice(String(plan.draft.freightUnitPrice || ""));
      setChargeableWeight(String(plan.draft.chargeableWeight || ""));
      setInvoiceShipDate(String(plan.draft.invoiceShipDate || ""));
      setOutboundAllowMissingBarcode(plan.draft.outboundAllowMissingBarcode === true);
      setOutboundMissingBarcodeNote(String(plan.draft.outboundMissingBarcodeNote || ""));
      setSelectedStockIds([]);
      setPackingBoxUid(imported[0].uid);
      setLastPack(null);
      setPackFeedback("");
      goToTab("packing");
      setError("");
      setMessage("已导入 " + imported.length + " 个小包。核对后点「创建出库批次」。");
    } catch (err) {
      setError(errorText(err));
    }
  }

  async function onExportDraftPacking() {
    if (!validateDraft()) return;
    try {
      await downloadDraftPacking({
        boxes: draftBoxes.map((box) => ({
          box_no: box.box_no,
          carrier: box.carrier,
          tracking_no: box.tracking_no.trim(),
          note: box.note,
          items: draftItems(box),
          ...packingPayloadFromStrings(box),
        })),
      });
      setError("");
    } catch (err) {
      setError(errorText(err));
    }
  }

  // FEATURE: GROCERY_EXPORT
  function openGroceryExport(batch?: OutboundBatch) {
    const boxes = batch
      ? batch.boxes.map((box) => ({ boxNo: box.box_no, units: box.items.reduce((sum, item) => sum + item.qty, 0) }))
      : draftBoxes.map((box) => ({ boxNo: box.box_no, units: draftItems(box).reduce((sum, item) => sum + item.qty, 0) }));
    const options = boxes.filter((box) => box.units > 0).sort((a, b) => a.boxNo - b.boxNo);
    if (!options.length || new Set(options.map((box) => box.boxNo)).size !== options.length) {
      setError("请确认至少有一个装货小包，且箱号各不相同");
      return;
    }
    setGroceryExport({ batchId: batch?.id ?? null, boxes: options });
    setGrocerySelection(new Set(options.map((box) => box.boxNo)));
    setGroceryRoute(localStorage.getItem("stockgood.groceryRoute") ?? "");
    setGroceryError("");
    fetchRecipients().then(setRecipients).catch(() => setRecipients([]));
    groceryDialog.current?.showModal();
  }

  function toggleGroceryBox(boxNo: number) {
    setGrocerySelection((current) => {
      const next = new Set(current);
      if (next.has(boxNo)) next.delete(boxNo);
      else next.add(boxNo);
      return next;
    });
  }

  function selectGroceryBoxRange(end: number) {
    const drag = groceryDrag.current;
    if (!groceryExport || !drag || drag.end === end) return;
    drag.end = end;
    const next = new Set(drag.before);
    for (let index = Math.min(drag.start, end); index <= Math.max(drag.start, end); index++) {
      const boxNo = groceryExport.boxes[index].boxNo;
      if (drag.checked) next.add(boxNo);
      else next.delete(boxNo);
    }
    setGrocerySelection(next);
  }

  function startGroceryDrag(event: ReactPointerEvent<HTMLDivElement>) {
    if (event.pointerType !== "mouse" || event.button !== 0 || !groceryExport || groceryBusy) return;
    const button = (event.target as HTMLElement).closest<HTMLButtonElement>("button[data-grocery-index]");
    if (!button) return;
    event.preventDefault();
    button.focus({ preventScroll: true });
    const index = Number(button.dataset.groceryIndex);
    groceryDrag.current = {
      pointerId: event.pointerId, start: index, end: -1, before: grocerySelection,
      checked: !grocerySelection.has(groceryExport.boxes[index].boxNo),
    };
    event.currentTarget.setPointerCapture(event.pointerId);
    selectGroceryBoxRange(index);
  }

  function moveGroceryDrag(event: ReactPointerEvent<HTMLDivElement>) {
    if (groceryDrag.current?.pointerId !== event.pointerId) return;
    const button = document.elementFromPoint(event.clientX, event.clientY)
      ?.closest<HTMLButtonElement>("button[data-grocery-index]");
    if (button && event.currentTarget.contains(button)) selectGroceryBoxRange(Number(button.dataset.groceryIndex));
  }

  function assignGroceryRecipient(boxNo: number, recipientId: number | null) {
    setGroceryRecipients((current) => {
      const next = { ...current };
      if (recipientId) next[boxNo] = recipientId;
      else delete next[boxNo];
      localStorage.setItem("stockgood.groceryRecipients.v1", JSON.stringify(next));
      return next;
    });
  }

  async function onImportGroceryRecipients(file: File) {
    if (!groceryExport) return;
    setGroceryBusy(true);
    setGroceryError("");
    try {
      const people = await importRecipients(file);
      setRecipients(await fetchRecipients());
      // 按表里收件人的顺序，依次分给已选小包（箱号从小到大）
      const boxes = groceryExport.boxes.map((box) => box.boxNo).filter((no) => grocerySelection.has(no));
      setGroceryRecipients((current) => {
        const next = { ...current };
        boxes.forEach((boxNo, index) => { if (people[index]) next[boxNo] = people[index].id; });
        localStorage.setItem("stockgood.groceryRecipients.v1", JSON.stringify(next));
        return next;
      });
      if (people.length !== boxes.length) {
        setGroceryError(`表里有 ${people.length} 位收件人，已选 ${boxes.length} 个小包，已按顺序分配前 ${Math.min(people.length, boxes.length)} 个，请核对`);
      }
    } catch (err) {
      setGroceryError(errorText(err));
    } finally {
      setGroceryBusy(false);
    }
  }

  async function onExportGrocery() {
    if (!groceryExport || !grocerySelection.size || groceryBusy) return;
    setGroceryBusy(true);
    setGroceryError("");
    try {
      const shippingRoute = groceryRoute.trim();
      localStorage.setItem("stockgood.groceryRoute", shippingRoute);
      localStorage.setItem("stockgood.groceryShipMethod", groceryShipMethod.trim());
      localStorage.setItem("stockgood.groceryValueAdded", groceryValueAdded.trim());
      const known = new Set(recipients.map((person) => person.id));
      const extras = {
        recipients: Object.fromEntries(
          [...grocerySelection].filter((no) => known.has(groceryRecipients[no])).map((no) => [no, groceryRecipients[no]]),
        ),
        shipMethod: groceryShipMethod.trim(),
        valueAdded: groceryValueAdded.trim(),
      };
      if (groceryExport.batchId === null) {
        const boxes = draftBoxes.filter((box) => grocerySelection.has(box.box_no) && box.item_ids.length)
          .map((box) => ({
            box_no: box.box_no,
            carrier: box.carrier,
            tracking_no: "",
            items: draftItems(box),
            ...packingPayloadFromStrings(box),
          }));
        if (boxes.length !== grocerySelection.size) throw new Error("所选小包已变化，请重新打开导出窗口");
        await downloadDraftGrocery({ boxes }, shippingRoute, extras);
      } else {
        await downloadOutboundGrocery(groceryExport.batchId, [...grocerySelection], shippingRoute, extras);
      }
      groceryDialog.current?.close();
      setError("");
      setMessage("已导出 " + grocerySelection.size + " 个小包的杂货模板");
    } catch (err) {
      setGroceryError(errorText(err));
    } finally {
      setGroceryBusy(false);
    }
  }

  async function onExportDraftInv() {
    if (!draftBoxes.length) {
      setError("请先完成分箱后再导出 INV");
      return;
    }
    if (draftBoxes.some((box) => !box.tracking_no.trim())) {
      setError("导出 INV 前请为每一箱填写运单号");
      return;
    }
    if (draftBoxes.some((box) => !packingFieldsComplete(box))) {
      setError("导出 INV 前请填写各箱净重、毛重与长宽高（cm）");
      return;
    }
    const rateRaw = freightExchangeRate.trim();
    const unitRaw = freightUnitPrice.trim();
    const weightRaw = chargeableWeight.trim();
    const freightRate = rateRaw === "" ? null : Number(rateRaw);
    const unitPrice = unitRaw === "" ? null : Number(unitRaw);
    const weight = weightRaw === "" ? null : Number(weightRaw);
    try {
      await downloadOutboundInvPreview({
        note: batchNote.trim(),
        boxes: draftBoxes.map((box) => ({
          box_no: box.box_no,
          carrier: box.carrier,
          tracking_no: box.tracking_no.trim(),
          freight_jpy: parseOptionalNonNeg(box.freight_jpy),
          note: box.note.trim(),
          items: draftItems(box),
          ...packingPayloadFromStrings(box),
        })),
        freight_exchange_rate: freightRate,
        freight_unit_price_jpy: unitPrice,
        chargeable_weight: weight,
        invoice_ship_date: invoiceShipDate.trim() || todayIsoDate(),
      });
      setMessage("已导出 INV 预览（创建出库批次前）");
      setError("");
    } catch (err) {
      setError(errorText(err));
    }
  }

  async function onExportDraftSf() {
    if (!draftBoxes.length) {
      setError("请先完成分箱后再导出 SF");
      return;
    }
    try {
      await downloadOutboundSfPreview({
        note: batchNote.trim(),
        boxes: draftBoxes.map((box) => ({
          box_no: box.box_no,
          carrier: box.carrier,
          tracking_no: box.tracking_no.trim() || "-",
          note: box.note.trim(),
          items: draftItems(box),
          ...packingPayloadFromStrings(box),
        })),
        invoice_ship_date: invoiceShipDate.trim() || todayIsoDate(),
      });
      setMessage("已导出 SF 预览（创建出库批次前）");
      setError("");
    } catch (err) {
      setError(errorText(err));
    }
  }

  async function onUndo(id: number) {
    if (!confirm("撤回该操作？仅可撤回最近一步。")) return;
    setUndoBusy(true);
    try {
      await undoActionLog(id);
      setMessage("已撤回");
      await refresh();
    } catch (err) {
      setError(errorText(err));
    } finally {
      setUndoBusy(false);
    }
  }

  async function onTunnelStart() {
    setTunnelBusy(true);
    setError("");
    try {
      const status = await startTunnel();
      setTunnel({
        running: !!status.running,
        url: status.url || "",
        stale: !!status.stale,
      });
      setMessage(status.message || "隧道已启动");
      for (let i = 0; i < 8; i += 1) {
        await new Promise((r) => window.setTimeout(r, 800));
        const next = await fetchTunnelStatus();
        setTunnel(next);
        if (next.url) break;
      }
    } catch (err) {
      setError(errorText(err));
    } finally {
      setTunnelBusy(false);
    }
  }

  async function onTunnelStop() {
    setTunnelBusy(true);
    setError("");
    try {
      const status = await stopTunnel();
      setTunnel({
        running: !!status.running,
        url: status.url || "",
        stale: !!status.stale,
      });
      setMessage(status.message || "隧道已关闭");
    } catch (err) {
      setError(errorText(err));
    } finally {
      setTunnelBusy(false);
    }
  }

  async function onConfirmRequest(req: OrderRequest) {
    const draft = confirmDraft[req.id] || {
      shop_order_ref: "",
      staff_note: "",
      create_stock: true,
      exchange_rate: "",
    };
    if (!draft.shop_order_ref.trim()) {
      setError("请填写店铺注文番号");
      return;
    }
    const rate = parsePositiveRate(draft.exchange_rate || "");
    if ((draft.exchange_rate || "").trim() && rate == null) {
      setError("下单汇率须为大于 0 的数字");
      return;
    }
    setLoading(true);
    setError("");
    try {
      await confirmOrderRequest(req.id, {
        shop_order_ref: draft.shop_order_ref.trim(),
        staff_note: draft.staff_note.trim(),
        create_stock_order: draft.create_stock,
        shipping_fee: 0,
        exchange_rate: rate,
      });
      setMessage(
        draft.create_stock
          ? `申请 ${req.request_code} 已确认下单，并已生成库存订单`
          : `申请 ${req.request_code} 已确认下单`,
      );
      await loadOrderRequests();
      if (draft.create_stock) await loadOrders();
    } catch (err) {
      setError(errorText(err));
    } finally {
      setLoading(false);
    }
  }

  async function onRejectRequest(req: OrderRequest) {
    const reason = (rejectDraft[req.id] || "").trim();
    if (!reason) {
      setError("请填写拒绝原因");
      return;
    }
    if (!confirm(`拒绝申请 ${req.request_code}？`)) return;
    setLoading(true);
    setError("");
    try {
      await rejectOrderRequest(req.id, reason);
      setMessage(`申请 ${req.request_code} 已拒绝`);
      await loadOrderRequests();
    } catch (err) {
      setError(errorText(err));
    } finally {
      setLoading(false);
    }
  }

  const filteredInventoryGroups = useMemo(() => {
    let groups = groupLines(stockLines);
    if (inventoryBoxFilter === "unboxed") {
      groups = groups.filter(([orderId]) => !stockBoxByOrderId.has(orderId));
    } else if (inventoryBoxFilter !== "all") {
      const boxId = Number(inventoryBoxFilter);
      const selectedBox = stockBoxes.find((b) => b.id === boxId);
      const childIds = new Set(
        (selectedBox?.child_boxes || []).map((c) => c.id),
      );
      groups = groups.filter(([orderId]) => {
        const box = stockBoxByOrderId.get(orderId);
        if (!box) return false;
        return box.id === boxId || childIds.has(box.id);
      });
    }
    const q = inventoryQ.trim().toLowerCase();
    if (!q) return groups;
    return groups.filter(([orderId, group]) => {
      const box = stockBoxByOrderId.get(orderId);
      const boxHay = box
        ? [
            box.box_no,
            box.note || "",
            `#${box.id}`,
            box.parent_box_no != null ? `主箱 ${box.parent_box_no}` : "",
            box.parent_id == null && (box.child_boxes?.length ?? 0) > 0
              ? "主箱"
              : "",
            ...(box.child_boxes || []).map((c) => `#${c.box_no} ${c.note}`),
          ].join(" ")
        : "未合箱";
      if (boxHay.toLowerCase().includes(q)) return true;
      if (group.orderRef.toLowerCase().includes(q)) return true;
      return group.lines.some((line) => {
        const hay = [
          line.shop,
          line.ip,
          line.product_kind,
          line.name,
          line.order_ref,
          line.barcode,
          line.note,
          line.source_url,
        ]
          .filter(Boolean)
          .join(" ")
          .toLowerCase();
        return hay.includes(q);
      });
    });
  }, [stockLines, inventoryBoxFilter, stockBoxByOrderId, inventoryQ, stockBoxes]);

  const selectedInventoryBox = useMemo(() => {
    if (inventoryBoxFilter === "all" || inventoryBoxFilter === "unboxed") {
      return null;
    }
    return stockBoxes.find((b) => String(b.id) === inventoryBoxFilter) || null;
  }, [inventoryBoxFilter, stockBoxes]);

  /** Main boxes first; each child listed indented under its parent. */
  const inventoryBoxSelectOptions = useMemo(() => {
    const mains = stockBoxes
      .filter((b) => b.parent_id == null)
      .slice()
      .sort((a, b) => a.box_no - b.box_no || a.id - b.id);
    const byParent = new Map<number, typeof stockBoxes>();
    for (const box of stockBoxes) {
      if (box.parent_id == null) continue;
      const list = byParent.get(box.parent_id) || [];
      list.push(box);
      byParent.set(box.parent_id, list);
    }
    for (const list of byParent.values()) {
      list.sort((a, b) => a.box_no - b.box_no || a.id - b.id);
    }
    const rows: { box: (typeof stockBoxes)[number]; kind: "main" | "child" }[] =
      [];
    const seen = new Set<number>();
    for (const main of mains) {
      rows.push({ box: main, kind: "main" });
      seen.add(main.id);
      for (const child of byParent.get(main.id) || []) {
        rows.push({ box: child, kind: "child" });
        seen.add(child.id);
      }
    }
    // Orphan children (parent missing) — still show, indented
    for (const box of stockBoxes) {
      if (seen.has(box.id)) continue;
      rows.push({
        box,
        kind: box.parent_id != null ? "child" : "main",
      });
    }
    return rows;
  }, [stockBoxes]);

  const missingBarcodeLines = useMemo(
    () => stockLines.filter((line) => !(line.barcode || "").trim()),
    [stockLines],
  );

  const draftMissingBarcodeLines = useMemo(() => {
    const included = new Set(draftBoxes.flatMap((box) => box.item_ids));
    return stockLines.filter(
      (line) => included.has(line.id) && !(line.barcode || "").trim(),
    );
  }, [draftBoxes, stockLines]);

  const visibleLogs = tab === "logs" ? [
    ...logs.map((log) => ({ ...log, draft: false as const })),
    ...(tabAllowed("packing", authUser?.role) ? readPackingLogs(warehouseId) : [])
      .map((log) => ({ ...log, draft: true as const })),
  ].sort((a, b) => Date.parse(b.created_at) - Date.parse(a.created_at)).slice(0, 80) : [];

  const navCounts: Partial<Record<Tab, number>> = {
    requests: submittedRequests,
    inbound: stats?.inbound_shipments_shipped,
    outbound: draftBoxes.length,
  };

  function switchTab(key: Tab) {
    const doc = document as Document & { startViewTransition?: (cb: () => void) => void };
    if (typeof doc.startViewTransition === "function") doc.startViewTransition(() => goToTab(key));
    else goToTab(key);
  }

  return (
    <div className={tab === "packing" ? "app parcel-mode" : "app"} data-tab={tab}>
      <dialog ref={groceryDialog} className="grocery-dialog" aria-labelledby="grocery-export-title"
        onClose={() => { groceryDrag.current = null; setGroceryExport(null); }}
        onCancel={(event) => { if (groceryBusy) event.preventDefault(); }}>
        {groceryExport && (
          <form onSubmit={(event) => { event.preventDefault(); void onExportGrocery(); }}>
            <div className="parcel-card-heading">
              <h2 id="grocery-export-title">导出杂货模板</h2>
              <button className="btn" type="button" disabled={groceryBusy} onClick={() => groceryDialog.current?.close()}>关闭</button>
            </div>
            <div className="parcel-card-heading grocery-selection-head">
              <strong>小包 <span className="muted" aria-live="polite">已选 {grocerySelection.size} / {groceryExport.boxes.length}</span></strong>
              <div className="toolbar">
                <button className="btn" type="button" disabled={groceryBusy || grocerySelection.size === groceryExport.boxes.length}
                  onClick={() => setGrocerySelection(new Set(groceryExport.boxes.map((box) => box.boxNo)))}>全选</button>
                <button className="btn" type="button" disabled={groceryBusy || !grocerySelection.size}
                  onClick={() => setGrocerySelection(new Set())}>清空</button>
              </div>
            </div>
            <p id="grocery-drag-help" className="muted">单点切换，或按住鼠标拖过箱号来勾选或取消一段小包。</p>
            <div className="grocery-box-picker" role="group" aria-label="选择导出的小包" aria-describedby="grocery-drag-help"
              onPointerDown={startGroceryDrag} onPointerMove={moveGroceryDrag} onPointerUp={moveGroceryDrag}
              onLostPointerCapture={() => { groceryDrag.current = null; }}>
              {groceryExport.boxes.map(({ boxNo, units }, index) => (
                <button className="grocery-box" key={boxNo} type="button" role="checkbox" aria-checked={grocerySelection.has(boxNo)}
                  data-grocery-index={index} disabled={groceryBusy} onClick={(event) => {
                    if (event.detail === 0 || (event.nativeEvent instanceof PointerEvent && event.nativeEvent.pointerType !== "mouse")) {
                      toggleGroceryBox(boxNo);
                    }
                  }}>
                  <span className="grocery-box-check" aria-hidden="true">{grocerySelection.has(boxNo) ? "✓" : ""}</span>
                  <strong>小包 {String(boxNo).padStart(2, "0")}</strong>
                  <small>{units} 件</small>
                </button>
              ))}
            </div>
            <label className="grocery-route">发货线路（选填）
              <input list="grocery-route-options" value={groceryRoute} maxLength={120} placeholder="选填或输入线路" disabled={groceryBusy}
                onChange={(event) => setGroceryRoute(event.target.value)} />
            </label>
            <datalist id="grocery-route-options"><option value="顺丰光速线" /></datalist>
            <div className="grocery-recipients">
              <div className="parcel-card-heading">
                <strong>收件人</strong>
                <div className="toolbar">
                  <input ref={recipientImportRef} type="file" hidden accept=".xlsx" onChange={(event) => {
                    const file = event.currentTarget.files?.[0];
                    event.currentTarget.value = "";
                    if (file) void onImportGroceryRecipients(file);
                  }} />
                  <button className="btn" type="button" disabled={groceryBusy || !grocerySelection.size}
                    onClick={() => recipientImportRef.current?.click()}>从发货表导入并按顺序分配</button>
                </div>
              </div>
              {groceryExport.boxes.filter(({ boxNo }) => grocerySelection.has(boxNo)).map(({ boxNo }) => {
                const assigned = recipients.some((person) => person.id === groceryRecipients[boxNo]) ? groceryRecipients[boxNo] : 0;
                return (
                  <label key={boxNo} className="grocery-recipient-row">
                    <span>小包 {String(boxNo).padStart(2, "0")}</span>
                    <select value={assigned} disabled={groceryBusy}
                      onChange={(event) => assignGroceryRecipient(boxNo, Number(event.target.value) || null)}>
                      <option value={0}>（不填收件人）</option>
                      {recipients.map((person) => (
                        <option key={person.id} value={person.id}>
                          {person.name} · {person.phone.slice(-4)} · {person.province}{person.city !== person.province ? person.city : ""}{person.district} {person.address.slice(0, 12)}
                        </option>
                      ))}
                    </select>
                  </label>
                );
              })}
              <div className="grocery-recipient-extra">
                <label>寄件方式<input value={groceryShipMethod} maxLength={40} disabled={groceryBusy} onChange={(event) => setGroceryShipMethod(event.target.value)} /></label>
                <label>增值服务<input value={groceryValueAdded} maxLength={120} disabled={groceryBusy} onChange={(event) => setGroceryValueAdded(event.target.value)} /></label>
              </div>
            </div>
            <p className="muted">未录毛重填 1 kg。收件人会保存在系统里，下次可直接选。</p>
            {groceryError && <div className="error" role="alert">{groceryError}</div>}
            <div className="grocery-export-actions">
              <button className="btn btn-primary" type="submit" disabled={groceryBusy || !grocerySelection.size}>
                {groceryBusy ? "正在导出…" : "下载 Excel"}
              </button>
            </div>
          </form>
        )}
      </dialog>
      {productPreview && (
        <dialog ref={productPreviewDialog} className="product-preview" aria-labelledby="product-preview-title"
          onClose={() => setProductPreview(null)}
          onClick={(event) => { if (event.target === event.currentTarget) event.currentTarget.close(); }}>
          <header>
            <strong id="product-preview-title">{productPreview.name}</strong>
            <button className="btn" type="button" onClick={() => productPreviewDialog.current?.close()}>关闭</button>
          </header>
          <img src={productPreview.src} alt={productPreview.name} referrerPolicy="no-referrer" />
        </dialog>
      )}
      {meta?.is_shadow && (
        <div className="shadow-banner">
          测试影子库 · 不参与实际库存
          <span className="muted"> · {meta.database}</span>
        </div>
      )}
      <header className="topbar">
        <button type="button" className="topbar-menu" aria-label="打开菜单" aria-expanded={navOpen}
          aria-controls="staff-nav" onClick={() => setNavOpen(true)}>
          <Icon name="menu" size={20} />
        </button>
        <div className="topbar-title">
          <h1>{NAV_ITEMS.find(([key]) => key === tab)?.[1]}</h1>
          <p>
            {tab === "home"
              ? new Date().toLocaleDateString("zh-CN", { month: "long", day: "numeric", weekday: "long" })
              : NAV_ITEMS.find(([key]) => key === tab)?.[2]}
          </p>
        </div>
        <form className="topbar-search" role="search" onSubmit={(event) => {
          event.preventDefault();
          openOrders({ q: globalQ.trim() });
        }}>
          <Icon name="search" size={17} />
          <input type="search" value={globalQ} aria-label="搜索订单"
            placeholder="搜订单号、商品、IP、条形码" onChange={(event) => setGlobalQ(event.target.value)} />
        </form>
        <div className="topbar-actions">
          {tabAllowed("arrival", authUser?.role) && tab !== "arrival" && (
            <button type="button" className="btn" onClick={() => goToTab("arrival")}>
              <Icon name="arrival" size={17} />到货扫码
            </button>
          )}
          {tabAllowed("scrape", authUser?.role) && tab !== "scrape" && (
            <button type="button" className="btn btn-primary" onClick={() => goToTab("scrape")}>
              <Icon name="scrape" size={17} />导入订单
            </button>
          )}
        </div>
      </header>

      {/* TEMP: 员工登录先关掉。恢复时改回 meta?.auth_required && */}
      {false &&
      meta?.auth_required &&
      !(
        authUser?.role === "admin" ||
        authUser?.role === "warehouse" ||
        authUser?.role === "finance"
      ) &&
      !getAdminToken() ? (
        // FEATURE: AUTH — 员工主界面登录（AuthPanel）
        <AuthPanel
          title="员工登录"
          onSuccess={(u) => {
            setAuthUser(u);
            setMessage(`已登录 ${u.email}`);
            void refresh();
          }}
        />
      ) : null}

      {false && meta?.auth_required ? (
        <div className="admin-token-bar panel">
          <label>
            管理口令（兼容）
            <input
              type="password"
              value={adminTokenInput}
              onChange={(e) => setAdminTokenInput(e.target.value)}
              placeholder="X-Admin-Token"
              autoComplete="off"
            />
          </label>
          <button
            type="button"
            className="btn"
            onClick={() => {
              setAdminToken(adminTokenInput.trim());
              setMessage(adminTokenInput.trim() ? "管理口令已保存" : "已清除管理口令");
              void refresh();
            }}
          >
            保存口令
          </button>
        </div>
      ) : null}

      {navOpen && <div className="nav-backdrop" onClick={() => setNavOpen(false)} />}
      <nav id="staff-nav" className={navOpen ? "app-nav is-open" : "app-nav"} aria-label="功能分区">
        <div className="staff-nav-brand">
          <span className="staff-nav-mark" aria-hidden="true">S</span>
          <span>
            <strong>Stockgood{meta?.is_shadow ? " · 测试" : ""}</strong>
            {meta?.version && <small>v{meta.version}</small>}
          </span>
          <button type="button" className="nav-icon-btn nav-close" aria-label="关闭菜单" onClick={() => setNavOpen(false)}>
            <Icon name="close" size={18} />
          </button>
        </div>
        {warehouses.length > 0 && (
          <div className="warehouse-switch">
            <label>
              <span>当前仓库</span>
              <select
                value={warehouseId}
                onChange={(e) => {
                  const next = e.target.value;
                  setWarehouseId(Number(next));
                  setWarehouseIdState(next);
                  void refresh();
                }}
              >
                {warehouses.map((item) => (
                  <option key={item.id} value={item.id}>
                    {item.name}
                  </option>
                ))}
              </select>
            </label>
            {warehouseNaming ? (
              <form
                className="warehouse-create"
                onSubmit={(e) => {
                  e.preventDefault();
                  const name = warehouseNameDraft.trim();
                  if (!name) return;
                  void (async () => {
                    try {
                      const created = await createWarehouse(name);
                      setWarehouseId(created.id);
                      setWarehouseIdState(String(created.id));
                      setWarehouseNaming(false);
                      setWarehouseNameDraft("");
                      setMessage(`已切换到仓库 ${created.name}。这个仓库目前是空的。`);
                      await refresh();
                    } catch (err) {
                      setError(errorText(err));
                    }
                  })();
                }}
              >
                <input
                  autoFocus
                  value={warehouseNameDraft}
                  placeholder="仓库名称"
                  onChange={(e) => setWarehouseNameDraft(e.target.value)}
                  onKeyDown={(e) => {
                    if (e.key === "Escape") {
                      setWarehouseNaming(false);
                      setWarehouseNameDraft("");
                    }
                  }}
                />
                <button type="submit" className="btn">
                  确定
                </button>
              </form>
            ) : (
              <button
                type="button"
                className="nav-icon-btn"
                aria-label="新建仓库"
                title="新建仓库"
                onClick={() => setWarehouseNaming(true)}
              >
                <Icon name="plus" size={16} />
              </button>
            )}
          </div>
        )}
        <div className="nav-sections">
          {NAV_SECTIONS.map((section) => ({
            ...section,
            items: section.items.filter(([key]) => tabAllowed(key, authUser?.role)),
          })).filter((section) => section.items.length > 0).map((section) => (
            <div className="staff-nav-group" key={section.id} role="group" aria-label={section.label || undefined}>
              {section.label && <p className="staff-nav-label">{section.label}</p>}
              {section.items.map(([key, label]) => {
                const count = navCounts[key] ?? 0;
                return (
                  <button
                    key={key}
                    type="button"
                    className={tab === key ? "active" : ""}
                    aria-current={tab === key ? "page" : undefined}
                    onClick={() => switchTab(key)}
                  >
                    <Icon name={key} />
                    <span>{label}</span>
                    {count > 0 && <b className="num" title={`${count} 项待处理`}>{count}</b>}
                  </button>
                );
              })}
            </div>
          ))}
        </div>
        <div className="nav-foot">
          {meta && !meta.is_shadow && (
            // FEATURE: TUNNEL — Cloudflare 临时隧道开关和顾客申请页链接；docs/CODE_INDEX.md#feature-tunnel
            <div className={`nav-tunnel${tunnel?.running ? " on" : ""}${tunnel?.stale ? " stale" : ""}`}>
              <div className="nav-tunnel-row">
                <span className="tunnel-dot" aria-hidden />
                <span>
                  {tunnel == null
                    ? "隧道检测中…"
                    : tunnel.running
                      ? "隧道已开启"
                      : tunnel.stale
                        ? "隧道已断开"
                        : "隧道未开启"}
                </span>
                {!tunnel?.running && (
                  <button type="button" disabled={tunnelBusy} title="开启 Cloudflare 临时隧道"
                    onClick={() => void onTunnelStart()}>
                    {tunnelBusy ? "开启中…" : "开启"}
                  </button>
                )}
                {(tunnel?.running || tunnel?.stale || tunnel?.url) && (
                  <button type="button" disabled={tunnelBusy} title="关闭隧道" onClick={() => void onTunnelStop()}>
                    {tunnelBusy && tunnel?.running ? "关闭中…" : "关闭"}
                  </button>
                )}
              </div>
              <div className="nav-tunnel-row">
                <a href={applyShareUrl(tunnel?.url)} target="_blank" rel="noreferrer" title={applyShareUrl(tunnel?.url)}>
                  顾客申请页
                </a>
                {tunnel?.url ? (
                  <>
                    <a href={tunnel.url} target="_blank" rel="noreferrer" title={tunnel.url}>隧道入口</a>
                    <button type="button" onClick={() => {
                      void navigator.clipboard.writeText(applyShareUrl(tunnel.url)).then(() => {
                        setTunnelCopied(true);
                        window.setTimeout(() => setTunnelCopied(false), 1500);
                      });
                    }}>
                      {tunnelCopied ? "已复制" : "复制申请链接"}
                    </button>
                  </>
                ) : null}
              </div>
            </div>
          )}
          {authUser && (authUser.role === "admin" || authUser.role === "warehouse" || authUser.role === "finance") && (
            <div className="nav-tunnel-row">
              <span title={authUser.role}>{authUser.display_name || authUser.email}</span>
              <a href="/me">客户门户</a>
              <button type="button" onClick={() => {
                void logout().then(() => {
                  setAuthUser(null);
                  setAdminToken("");
                  setMessage("已退出");
                  void refresh();
                });
              }}>退出</button>
            </div>
          )}
        </div>
      </nav>
      <nav className="mobile-tabs" aria-label="常用页面">
        {MOBILE_TABS.filter(([key]) => tabAllowed(key, authUser?.role)).map(([key, label]) => (
          <button key={key} type="button" className={tab === key ? "active" : ""}
            aria-current={tab === key ? "page" : undefined} onClick={() => switchTab(key)}>
            <Icon name={key} size={21} />
            {label}
          </button>
        ))}
      </nav>

      {latestLog?.undoable && tab !== "home" && tab !== "packing" && (tab !== "outbound" || outboundView === "history") && (
        <div className="undo-banner">
          <span>
            最近操作：{latestLog.summary}
            <span className="muted"> · {formatDate(latestLog.created_at)}</span>
          </span>
          <button
            type="button"
            className="btn"
            disabled={undoBusy}
            onClick={() => void onUndo(latestLog.id)}
          >
            {undoBusy ? "撤回中…" : "撤回"}
          </button>
        </div>
      )}
      {error && <div className="error">{error}</div>}
      {message && <div className="ok-msg">{message}</div>}
      {loading && <div className="loading-note" role="status">加载中…</div>}

      {/* ============================================================
          FEATURE: HOME
          [功能] 主页：货在哪一步 / 要处理的事 / 预计发货 / 本月账目 / 最近操作（只读，点击跳到对应页面）
          [组件] HomeDesk.tsx；取数在 loadHome()
          [代码索引] docs/CODE_INDEX.md#feature-home
          ============================================================ */}
      {tab === "home" && (
        <HomeDesk
          data={homeData}
          packing={tabAllowed("packing", authUser?.role) ? {
            waitingUnits: stockLines.reduce((total, line) => total + Math.max(0, remaining(line)), 0),
            waitingOrders: new Set(stockLines.filter((line) => remaining(line) > 0).map((line) => line.order_id)).size,
            missingBarcode: missingBarcodeLines.length,
            draftBoxes: draftBoxes.length,
            draftUnits,
          } : null}
          undoableId={latestLog?.undoable ? latestLog.id : null}
          undoBusy={undoBusy}
          canOpen={{ finance: tabAllowed("finance", authUser?.role) }}
          onUndo={(id) => void onUndo(id)}
          onOrders={openOrders}
          onRequests={() => { setRequestStatusFilter("submitted"); goToTab("requests"); }}
          onInbound={() => goToTab("inbound")}
          onInventory={() => goToTab("inventory")}
          onPacking={() => goToTab("packing")}
          onOutbound={(view) => { setOutboundView(view); goToTab("outbound"); }}
          onFinance={() => goToTab("finance")}
          onLogs={() => goToTab("logs")}
        />
      )}

      {/* ============================================================
          FEATURE: ORDER
          [功能] 库存订单列表 / 搜索 / 新建 / 编辑
          [前端 API] fetchOrders / createOrder / updateOrder / fetchItems / updateItem
          [后端] GET|POST /api/orders  PATCH /api/orders/{id}
          [代码索引] docs/CODE_INDEX.md#feature-order
          ============================================================ */}
      {tab === "orders" && stats && (
        <div className="stage-strip" role="group" aria-label="按状态筛选订单">
          {([
            ["", "全部", stats.orders_total],
            ...(Object.keys(STATUS_LABEL) as ItemStatus[]).map((status) => [status, STATUS_LABEL[status], stats[status]] as const),
          ] as const).map(([status, label, count]) => (
            <button key={status || "all"} type="button" className={status ? `stage-${status}` : ""}
              aria-pressed={statusFilter === status} onClick={() => setStatusFilter(status)}>
              {label}<b className="num">{count}</b>
            </button>
          ))}
        </div>
      )}
      {tab === "orders" && (
        <section className="panel">
          <form className="toolbar" onSubmit={onSearch}>
            <button
              type="button"
              className="btn"
              onClick={() => setOrderSearchOpen((open) => !open)}
            >
              {orderSearchOpen ? "收起筛选" : "筛选"}
            </button>
            {orderSearchOpen ? (
              <>
            <select value={statusFilter} onChange={(e) => setStatusFilter(e.target.value)}>
              <option value="">全部状态</option>
              {Object.entries(STATUS_LABEL).map(([value, label]) => (
                <option key={value} value={value}>{label}</option>
              ))}
            </select>
            <select value={shopFilter} onChange={(e) => setShopFilter(e.target.value)}>
              <option value="">全部店铺</option>
              {shops.map((shop) => <option key={shop}>{shop}</option>)}
            </select>
            <label className="inline-filter">
              预计发货
              <input
                type="month"
                value={shipMonthFilter}
                onChange={(e) => setShipMonthFilter(e.target.value)}
              />
            </label>
            <button
              type="button"
              className={`btn${shipMonthFilter === currentYearMonth() ? " btn-primary" : ""}`}
              onClick={() => setShipMonthFilter(currentYearMonth())}
            >
              本月
            </button>
            {shipMonthFilter && (
              <button type="button" className="btn" onClick={() => setShipMonthFilter("")}>
                清除月份
              </button>
            )}
            <input
              type="search"
              placeholder="搜索订单号 / 名称 / 店铺 / IP / 条形码"
              value={q}
              onChange={(e) => setQ(e.target.value)}
            />
            <button className="btn" type="submit">搜索</button>
              </>
            ) : null}
            <button
              className="btn btn-primary"
              type="button"
              onClick={() => setShowCreate((value) => !value)}
            >
              {showCreate ? "收起" : "登记订单"}
            </button>
          </form>
          <p className="muted">{orders.length} 个订单</p>
          {showCreate && (
            <form className="create-box" onSubmit={onCreateOrder}>
              <div className="form-grid">
                <label>订单号<input value={form.order_ref} onChange={(e) => setForm({ ...form, order_ref: e.target.value })} /></label>
                <label>店铺<input value={form.shop} onChange={(e) => setForm({ ...form, shop: e.target.value })} /></label>
                <label>
                  下单数量
                  <input
                    type="number"
                    min={1}
                    value={form.order_qty}
                    placeholder="可留空=数量合计"
                    onChange={(e) => setForm({ ...form, order_qty: e.target.value })}
                  />
                </label>
                <label>
                  运费（JPY）
                  <input
                    type="number"
                    min={0}
                    step="1"
                    value={form.shipping_fee}
                    placeholder="整单运费"
                    onChange={(e) => setForm({ ...form, shipping_fee: e.target.value })}
                  />
                </label>
                <label>
                  下单汇率
                  <input
                    type="number"
                    min={0}
                    step="0.0001"
                    value={form.exchange_rate}
                    placeholder="如 0.048"
                    onChange={(e) =>
                      setForm({ ...form, exchange_rate: e.target.value })
                    }
                  />
                </label>
                <label>订单截图 URL<input value={form.order_image_url} onChange={(e) => setForm({ ...form, order_image_url: e.target.value })} /></label>
                <label>预计发货月<input type="month" value={form.expected_ship_at} onChange={(e) => setForm({ ...form, expected_ship_at: e.target.value })} /></label>
                <label>上中下旬<select value={form.expected_ship_period} disabled={!form.expected_ship_at} onChange={(e) => setForm({ ...form, expected_ship_period: e.target.value as "" | ExpectedShipPeriod })}><option value="">整月</option><option value="early">上旬</option><option value="mid">中旬</option><option value="late">下旬</option></select></label>
                <label className="full">备注<textarea value={form.note} onChange={(e) => setForm({ ...form, note: e.target.value })} /></label>
              </div>
              <div className="draft-lines">
                <div className="toolbar">
                  <strong>明细行（一单可多品）</strong>
                  <button
                    type="button"
                    className="btn"
                    onClick={() =>
                      setForm((current) => ({
                        ...current,
                        lines: [...current.lines, EMPTY_LINE()],
                      }))
                    }
                  >
                    添加一行
                  </button>
                </div>
                {form.lines.map((line, index) => (
                  <div className="draft-line" key={index}>
                    <div className="draft-line-head">
                      <span>第 {index + 1} 行</span>
                      {form.lines.length > 1 && (
                        <button
                          type="button"
                          className="btn btn-danger"
                          onClick={() =>
                            setForm((current) => ({
                              ...current,
                              lines: current.lines.filter((_, i) => i !== index),
                            }))
                          }
                        >
                          删除
                        </button>
                      )}
                    </div>
                    <div className="form-grid">
                      <label className="full">
                        货品名称 *
                        <input
                          required
                          value={line.name}
                          onChange={(e) => updateDraftLine(index, { name: e.target.value })}
                        />
                      </label>
                      <label>
                        数量
                        <input
                          type="number"
                          min={1}
                          value={line.qty}
                          onChange={(e) => updateDraftLine(index, { qty: e.target.value })}
                        />
                      </label>
                      <label>
                        单价
                        <input
                          type="number"
                          step="0.01"
                          value={line.unit_cost}
                          onChange={(e) => updateDraftLine(index, { unit_cost: e.target.value })}
                        />
                      </label>
                      <label>
                        IP / 作品
                        <input
                          value={line.ip}
                          onChange={(e) => updateDraftLine(index, { ip: e.target.value })}
                        />
                      </label>
                      <label>
                        货品图片 URL
                        <input
                          value={line.image_url}
                          onChange={(e) => updateDraftLine(index, { image_url: e.target.value })}
                        />
                      </label>
                      <label className="full">
                        原链接
                        <input
                          value={line.source_url}
                          onChange={(e) => updateDraftLine(index, { source_url: e.target.value })}
                        />
                      </label>
                    </div>
                  </div>
                ))}
              </div>
              <button className="btn btn-primary">保存订单（{form.lines.length} 行）</button>
            </form>
          )}
          {orders.length > 0 && (
            <div className="toolbar order-select-bar">
              <label className="check-inline">
                <input
                  type="checkbox"
                  checked={
                    orders.length > 0 &&
                    orders.every((order) => selectedOrderIds.includes(order.id))
                  }
                  onChange={(e) =>
                    setSelectedOrderIds(
                      e.target.checked ? orders.map((order) => order.id) : [],
                    )
                  }
                />
                全选
              </label>
              <span className="muted">已选 {selectedOrderIds.length} / {orders.length}</span>
              <button type="button" className="btn" onClick={() => setSelectedOrderIds([])}>
                清空勾选
              </button>
              <button type="button" className="btn" onClick={sendSelectedToInbound}>
                进库所选
              </button>
              <button type="button" className="btn btn-danger" onClick={() => void onCancelSelectedOrders()}>
                取消所选
              </button>
            </div>
          )}
          <div className="order-table">
            <div className="order-table-head">
              <span />
              <span>订单号</span>
              <span>状态</span>
              <span>店铺</span>
              <span>IP</span>
              <span>汇率</span>
              <span>商品¥</span>
              <span>运费¥</span>
              <span>合计¥/CNY</span>
              <span>预计发货</span>
              <span />
            </div>
            {orders.length === 0 ? (
              <div className="empty">暂无订单</div>
            ) : (
              orders.map((order) => (
                <OrderCard
                  key={order.id}
                  order={order}
                  selected={selectedOrderIds.includes(order.id)}
                  expanded={expandedOrderIds.includes(order.id)}
                  onToggleSelect={() => toggleOrderSelected(order.id)}
                  onToggleExpand={() => toggleOrderExpanded(order.id)}
                  onEnsureExpanded={() => {
                    if (!expandedOrderIds.includes(order.id)) {
                      toggleOrderExpanded(order.id);
                    }
                  }}
                  onBarcode={(id, barcode) => void onUpdateLine(id, { barcode })}
                  onQty={(id, qty) => void onUpdateLine(id, { qty })}
                  onProductKind={(id, product_kind) =>
                    void onUpdateLine(id, { product_kind })
                  }
                  onCancelLine={(id) => void onUpdateLine(id, { status: "cancelled" })}
                  productKinds={productKinds}
                  onShippingFee={(fee) =>
                    void updateOrder(order.id, { shipping_fee: fee })
                      .then(() => refresh())
                      .catch((err) => setError(errorText(err)))
                  }
                  onExchangeRate={(rate) =>
                    void updateOrder(order.id, { exchange_rate: rate })
                      .then(() => refresh())
                      .catch((err) => setError(errorText(err)))
                  }
                  onOrderRef={(orderRef) =>
                    void updateOrder(order.id, { order_ref: orderRef })
                      .then(() => refresh())
                      .catch((err) => setError(errorText(err)))
                  }
                />
              ))
            )}
          </div>
        </section>
      )}

      {/* ============================================================
          FEATURE: FINANCE
          [功能] 财务月汇总（本月下单 / 本月出库）
          [前端 API] fetchFinanceSummary
          [后端] GET /api/finance/summary
          [代码索引] docs/CODE_INDEX.md#feature-finance
          ============================================================ */}
      {tab === "finance" && (
        <section className="panel">
          <p className="muted">
            本月下单按 ordered_at；本月出库按出库批次创建时间。货款 CNY =
            日元 × 下单汇率；国际运费单独汇率。
          </p>
          <div className="toolbar">
            <label>
              月份
              <input
                type="month"
                value={financeMonth}
                onChange={(e) => setFinanceMonth(e.target.value)}
              />
            </label>
            <button type="button" className="btn" onClick={() => void loadFinance()}>
              刷新
            </button>
          </div>
          {!financeSummary ? (
            <div className="empty">暂无财务数据</div>
          ) : (
            <div className="finance-grid">
              <article className="finance-card">
                <h3>本月下单（{financeSummary.month}）</h3>
                <p>
                  订单数 <strong>{financeSummary.ordered.order_count}</strong>
                  {financeSummary.ordered.missing_rate_count > 0 && (
                    <span className="muted">
                      {" "}
                      · {financeSummary.ordered.missing_rate_count} 单无汇率
                    </span>
                  )}
                </p>
                <ul>
                  <li>商品 JPY：{moneyText(financeSummary.ordered.goods_jpy, "0")}</li>
                  <li>运费 JPY：{moneyText(financeSummary.ordered.shipping_jpy, "0")}</li>
                  <li>合计 JPY：{moneyText(financeSummary.ordered.total_jpy, "0")}</li>
                  <li>商品 CNY：{moneyText(financeSummary.ordered.goods_cny)}</li>
                  <li>运费 CNY：{moneyText(financeSummary.ordered.shipping_cny)}</li>
                  <li>
                    合计 CNY：
                    <strong>{moneyText(financeSummary.ordered.total_cny)}</strong>
                  </li>
                </ul>
              </article>
              <article className="finance-card">
                <h3>本月出库（{financeSummary.month}）</h3>
                <p>
                  批次数 <strong>{financeSummary.outbound.batch_count}</strong>
                </p>
                <ul>
                  <li>货款 JPY：{moneyText(financeSummary.outbound.goods_jpy, "0")}</li>
                  <li>
                    货款应收 CNY：
                    {moneyText(financeSummary.outbound.goods_receivable_cny)}
                  </li>
                  <li>
                    国际运费 CNY：{moneyText(financeSummary.outbound.freight_cny)}
                  </li>
                  <li>
                    应收合计 CNY：
                    <strong>
                      {moneyText(financeSummary.outbound.amount_receivable_cny)}
                    </strong>
                  </li>
                  <li>
                    已收 CNY：
                    {moneyText(financeSummary.outbound.amount_received_cny, "0")}
                  </li>
                  <li>
                    未收 CNY：
                    <strong>
                      {moneyText(financeSummary.outbound.amount_unreceived_cny)}
                    </strong>
                  </li>
                </ul>
              </article>
            </div>
          )}
        </section>
      )}

      {/* ============================================================
          FEATURE: APPLY_STATS
          [功能] 申请单日/月统计
          [前端 API] fetchApplyReport
          [后端] GET /api/reports/apply
          [代码索引] docs/CODE_INDEX.md#feature-apply_stats
          ============================================================ */}
      {tab === "reports" && (
        <section className="panel">
          <p className="muted">
            按申请创建时间统计：日/月单量、热门链接、花费用户、商品 IP。全站流水 SG-0001…；用户端仅显示账户流水 SGuid-0001…。
          </p>
          <div className="toolbar">
            <label>
              周期
              <select
                value={reportPeriod}
                onChange={(e) =>
                  setReportPeriod(e.target.value as "day" | "month")
                }
              >
                <option value="day">按日</option>
                <option value="month">按月</option>
              </select>
            </label>
            {reportPeriod === "day" ? (
              <label>
                日期
                <input
                  type="date"
                  value={reportDay}
                  onChange={(e) => setReportDay(e.target.value)}
                />
              </label>
            ) : (
              <label>
                月份
                <input
                  type="month"
                  value={reportMonth}
                  onChange={(e) => setReportMonth(e.target.value)}
                />
              </label>
            )}
            <button
              type="button"
              className="btn"
              onClick={() => void loadApplyReport()}
            >
              刷新
            </button>
          </div>
          {!applyReport ? (
            <div className="empty">加载中…</div>
          ) : (
            <>
              <div className="finance-grid">
                <article>
                  <h3>
                    {applyReport.period === "day" ? "日" : "月"}报（
                    {applyReport.label}）
                  </h3>
                  <p>
                    申请单数 <strong>{applyReport.order_count}</strong>
                  </p>
                  <ul>
                    <li>商品合计 JPY：{moneyText(applyReport.goods_jpy, "0")}</li>
                    <li>定金合计 JPY：{moneyText(applyReport.deposit_jpy, "0")}</li>
                    {Object.entries(applyReport.by_status).map(([k, v]) => (
                      <li key={k}>
                        {REQUEST_STATUS_LABEL[k as OrderRequestStatus] || k}：{v}
                      </li>
                    ))}
                  </ul>
                </article>
              </div>
              <div className="finance-grid" style={{ marginTop: "1rem" }}>
                <article>
                  <h3>下单最多链接</h3>
                  {applyReport.top_links.length === 0 ? (
                    <div className="empty">暂无</div>
                  ) : (
                    <ul>
                      {applyReport.top_links.map((row) => (
                        <li key={row.source_url}>
                          <strong>{row.count}</strong> 次 ·{" "}
                          {moneyText(row.goods_jpy, "0")} ·{" "}
                          <a href={row.source_url} target="_blank" rel="noreferrer">
                            {(row.name || row.source_url).slice(0, 48)}
                          </a>
                        </li>
                      ))}
                    </ul>
                  )}
                </article>
                <article>
                  <h3>花费最多用户</h3>
                  {applyReport.top_users.length === 0 ? (
                    <div className="empty">暂无</div>
                  ) : (
                    <ul>
                      {applyReport.top_users.map((row) => (
                        <li key={String(row.user_id ?? row.email)}>
                          <strong>{moneyText(row.goods_jpy, "0")}</strong> ·{" "}
                          {row.display_name || row.email || `用户#${row.user_id}`} ·{" "}
                          {row.count} 单
                        </li>
                      ))}
                    </ul>
                  )}
                </article>
                <article>
                  <h3>商品 IP</h3>
                  {applyReport.top_ips.length === 0 ? (
                    <div className="empty">暂无</div>
                  ) : (
                    <ul>
                      {applyReport.top_ips.map((row) => (
                        <li key={row.ip}>
                          <strong>{row.ip}</strong> · {row.count} 单 ·{" "}
                          {moneyText(row.goods_jpy, "0")}
                        </li>
                      ))}
                    </ul>
                  )}
                </article>
              </div>
            </>
          )}
        </section>
      )}

      {/* ============================================================
          FEATURE: ORDER_REQUEST
          [功能] 员工确认 / 拒绝顾客申请
          [前端 API] fetchOrderRequests / confirmOrderRequest / rejectOrderRequest / staffConfirmDeposit
          [后端] /api/order-requests*
          [代码索引] docs/CODE_INDEX.md#feature-order_request
          ============================================================ */}
      {tab === "requests" && (
        <section className="panel">
          <p className="muted">
            顾客通过 /apply 提交的申请。确认下单后可回填店铺注文番号，并可选生成库存订单。
          </p>
          <div className="toolbar">
            <label>
              状态
              <select
                value={requestStatusFilter}
                onChange={(e) => setRequestStatusFilter(e.target.value)}
              >
                <option value="">全部</option>
                <option value="pending_payment">待付定金</option>
                <option value="submitted">已提交</option>
                <option value="ordered">已下单</option>
                <option value="rejected">已拒绝</option>
              </select>
            </label>
            <button type="button" className="btn" onClick={() => void loadOrderRequests()}>
              刷新
            </button>
          </div>
          {orderRequests.length === 0 ? (
            <div className="empty">暂无申请单</div>
          ) : (
            <div className="request-list">
              {orderRequests.map((req) => {
                const draft = confirmDraft[req.id] || {
                  shop_order_ref: req.shop_order_ref || "",
                  staff_note: req.staff_note || "",
                  create_stock: true,
                  exchange_rate: "",
                };
                return (
                  <article className="request-card" key={req.id}>
                    <header>
                      <div className="request-main">
                        {req.image_url ? (
                          <img
                            className="thumb zoomable" title="点击放大" onClick={() => showProductImage({ image_url: req.image_url, name: String(req.name ?? "") })}
                            src={req.image_url}
                            alt=""
                            referrerPolicy="no-referrer"
                          />
                        ) : (
                          <span className="thumb placeholder" />
                        )}
                        <div>
                          <strong>{req.name}</strong>
                          <p className="muted">
                            账户 {req.account_order_no || req.request_code}
                            <span className="muted">
                              {" "}
                              · 全站 {req.request_code} · ×{req.qty}
                            </span>
                            {req.shop ? ` · ${req.shop}` : ""}
                            {req.unit_cost != null ? ` · ¥${req.unit_cost}` : ""}
                          </p>
                          {req.source_url ? (
                            <a href={req.source_url} target="_blank" rel="noreferrer">
                              原链接
                            </a>
                          ) : null}
                        </div>
                      </div>
                      <span className={`pill status-${req.status}`}>
                        {REQUEST_STATUS_LABEL[req.status]}
                      </span>
                    </header>
                    <div className="request-meta muted">
                      {req.contact ? <span>ID：{req.contact}</span> : null}
                      {req.note ? <span>顾客备注：{req.note}</span> : null}
                      <span>提交：{formatDate(req.created_at)}</span>
                      {req.stock_order_id ? (
                        <span>库存订单 #{req.stock_order_id}</span>
                      ) : null}
                      {req.shop_order_ref ? (
                        <span>注文：{req.shop_order_ref}</span>
                      ) : null}
                      {req.reject_reason ? (
                        <span className="error">拒绝：{req.reject_reason}</span>
                      ) : null}
                    </div>
                    {req.status === "pending_payment" ? (
                      <div className="request-actions">
                        <span className="muted">
                          定金 {req.deposit_amount != null ? `¥${req.deposit_amount}` : "—"}
                          （{(req.deposit_rate ?? 0.3) * 100}%）
                        </span>
                        <button
                          type="button"
                          className="btn btn-primary"
                          onClick={() => {
                            void staffConfirmDeposit(req.id)
                              .then(() => {
                                setMessage(`已确认定金 ${req.request_code}`);
                                return loadOrderRequests();
                              })
                              .catch((err) => setError(errorText(err)));
                          }}
                        >
                          确认定金已付
                        </button>
                      </div>
                    ) : null}
                    {req.status === "submitted" ? (
                      <div className="request-actions">
                        <label>
                          店铺注文番号
                          <input
                            value={draft.shop_order_ref}
                            onChange={(e) =>
                              setConfirmDraft((cur) => ({
                                ...cur,
                                [req.id]: { ...draft, shop_order_ref: e.target.value },
                              }))
                            }
                            placeholder="日本站订单号"
                          />
                        </label>
                        <label>
                          备注（顾客可见）
                          <input
                            value={draft.staff_note}
                            onChange={(e) =>
                              setConfirmDraft((cur) => ({
                                ...cur,
                                [req.id]: { ...draft, staff_note: e.target.value },
                              }))
                            }
                          />
                        </label>
                        <label>
                          下单汇率
                          <input
                            type="number"
                            min={0}
                            step="0.0001"
                            value={draft.exchange_rate}
                            placeholder="生成库存订单时写入"
                            onChange={(e) =>
                              setConfirmDraft((cur) => ({
                                ...cur,
                                [req.id]: {
                                  ...draft,
                                  exchange_rate: e.target.value,
                                },
                              }))
                            }
                          />
                        </label>
                        <label className="check">
                          <input
                            type="checkbox"
                            checked={draft.create_stock}
                            onChange={(e) =>
                              setConfirmDraft((cur) => ({
                                ...cur,
                                [req.id]: {
                                  ...draft,
                                  create_stock: e.target.checked,
                                },
                              }))
                            }
                          />
                          同时生成库存订单
                        </label>
                        <button
                          type="button"
                          className="btn btn-primary"
                          onClick={() => void onConfirmRequest(req)}
                        >
                          确认已下单
                        </button>
                        <label>
                          拒绝原因
                          <input
                            value={rejectDraft[req.id] || ""}
                            onChange={(e) =>
                              setRejectDraft((cur) => ({
                                ...cur,
                                [req.id]: e.target.value,
                              }))
                            }
                            placeholder="缺货 / 链接无效…"
                          />
                        </label>
                        <button
                          type="button"
                          className="btn btn-danger"
                          onClick={() => void onRejectRequest(req)}
                        >
                          拒绝
                        </button>
                      </div>
                    ) : null}
                  </article>
                );
              })}
            </div>
          )}
        </section>
      )}

      {/* ============================================================
          FEATURE: ORDER_IMPORT
          [功能] 粘贴 URL 抓取预览后批量导入货品
          [前端 API] scrapeUrl / createOrder
          [后端] POST /api/scrape  POST /api/orders
          [代码索引] docs/CODE_INDEX.md#feature-order_import
          ============================================================ */}
      {tab === "scrape" && (
        <section className="panel">
          <p className="muted">
            链接每行一个，也可用逗号分隔。本页只导入 Stockgood 订单；加入对方网站购物车请用 Tab「模板加购」。结果累加到同一清单，勾选后点「导入为一笔订单」。
          </p>
          <details className="scrape-guide">
            <summary>各站支持方式</summary>
            <ul>
              {SCRAPE_SITE_GUIDE.map((site) => (
                <li key={site.id}>
                  <strong>{site.name}</strong>
                  <span className="scrape-guide-tags">{site.supports.join(" / ")}</span>
                  <span className="muted">{site.note}</span>
                </li>
              ))}
            </ul>
          </details>
          <div className="scrape-bar scrape-bar-batch">
            <label className="grow">
              URL 列表 / HTML 片段 / JSON
              <textarea
                rows={5}
                value={scrapeUrlValue}
                onChange={(e) => setScrapeUrlValue(e.target.value)}
                placeholder={"每行一个链接，或粘贴 Elements outerHTML / Network JSON\nhttps://jumpcs.shueisha.co.jp/shop/g/g4530430540549/\nhttps://animegood.shop/products/xxx"}
              />
            </label>
            <div className="scrape-actions">
              <button type="button" className="btn btn-primary" disabled={scrapeBusy} onClick={() => void onScrape()}>
                {scrapeBusy
                  ? "抓取中…"
                  : looksLikeHtmlOrJsonPaste(scrapeUrlValue)
                    ? "解析 HTML"
                    : `批量抓取（${parseScrapeUrls(scrapeUrlValue).length || 0}）`}
              </button>
              {collection.length > 0 && (
                <button
                  type="button"
                  className="btn"
                  onClick={() => {
                    setCollection([]);
                    setCollectionPick([]);
                    setCollectionQty({});
                    setCollectionPrice({});
                    setCollectionBarcode({});
                  }}
                >
                  清空清单
                </button>
              )}
            </div>
          </div>
          {collection.length > 0 && (
            <div className="collection-box">
              <div className="form-grid">
                <label>订单号（共用）<input value={scrapeOrderRef} onChange={(e) => setScrapeOrderRef(e.target.value)} placeholder="留空则自动生成" /></label>
                <label>下单数量（整单）<input type="number" min={1} value={scrapeOrderQty} onChange={(e) => setScrapeOrderQty(e.target.value)} placeholder="可留空=数量合计" /></label>
                <label>运费（JPY）<input type="number" min={0} step="1" value={scrapeShippingFee} onChange={(e) => setScrapeShippingFee(e.target.value)} placeholder="整单运费" /></label>
                <label>下单汇率<input type="number" min={0} step="0.0001" value={scrapeExchangeRate} onChange={(e) => setScrapeExchangeRate(e.target.value)} placeholder="如 0.048" /></label>
                <label>共用预计发货月<input type="month" value={batchExpectedShip} onChange={(e) => setBatchExpectedShip(e.target.value)} /></label>
                <label>共用上中下旬<select value={batchExpectedPeriod} disabled={!batchExpectedShip} onChange={(e) => setBatchExpectedPeriod(e.target.value as "" | ExpectedShipPeriod)}><option value="">整月</option><option value="early">上旬</option><option value="mid">中旬</option><option value="late">下旬</option></select></label>
              </div>
              <div className="toolbar">
                <span className="muted">清单 {collection.length} 条，已选 {collectionPick.length} → 将导入为 1 笔订单</span>
                <button type="button" className="btn" onClick={() => setCollectionPick(collection.map((_, index) => index))}>全选</button>
                <button type="button" className="btn" onClick={() => setCollectionPick([])}>取消勾选</button>
                <button type="button" className="btn btn-primary" onClick={() => void onBatchCreate()}>导入为一笔订单</button>
              </div>
              <div className="collection-list">
                {collection.map((product, index) => (
                  <div className="collection-row" key={`${product.source_url}-${index}`}>
                    <label className="collection-main">
                      <input type="checkbox" checked={collectionPick.includes(index)} onChange={() => setCollectionPick((current) => current.includes(index) ? current.filter((value) => value !== index) : [...current, index])} />
                      {product.image_url ? <img className="thumb zoomable" src={product.image_url} alt="" referrerPolicy="no-referrer" title="点击放大" onClick={(event) => { event.preventDefault(); event.stopPropagation(); showProductImage({ image_url: product.image_url, name: product.name }); }} /> : <span className="thumb placeholder" />}
                      <span>
                        <strong>{product.name}</strong>
                        <span className="muted">
                          {" "}
                          · {product.shop}
                          {product.unit_cost != null
                            ? ` · ¥${product.unit_cost}`
                            : " · 无标价"}
                          {product.expected_ship_at
                            ? ` · ${formatExpectedShip(product.expected_ship_at, product.expected_ship_period)}`
                            : ""}
                        </span>
                      </span>
                    </label>
                    <label className="collection-qty">
                      单价
                      <input
                        type="number"
                        step="0.01"
                        min={0}
                        value={collectionPrice[index] ?? ""}
                        disabled={!collectionPick.includes(index)}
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
                        disabled={!collectionPick.includes(index)}
                        placeholder="8/13位"
                        title="仅接受校验通过的 JAN/EAN（8 或 13 位）"
                        onChange={(e) =>
                          setCollectionBarcode({
                            ...collectionBarcode,
                            [index]: e.target.value.replace(/\D/g, "").slice(0, 13),
                          })
                        }
                      />
                    </label>
                    <label className="collection-qty">数量<input type="number" min={1} value={collectionQty[index] || "1"} disabled={!collectionPick.includes(index)} onChange={(e) => setCollectionQty({ ...collectionQty, [index]: e.target.value })} /></label>
                  </div>
                ))}
              </div>
            </div>
          )}
        </section>
      )}

      {/* ============================================================
          FEATURE: RETAILER_CART
          [功能] 导入模板预览后，可选加入对方网站购物车（不结算）；付款后填订单号+总价生成库存订单
          [前端 API] parseRetailerCartTemplate / addRetailerCart / createOrder
          [后端] POST /api/retailer-cart/parse  POST /api/retailer-cart/add  POST /api/orders
          [代码索引] docs/CODE_INDEX.md#feature-retailer_cart
          ============================================================ */}
      {tab === "retailer-cart" && (
        <section className="panel">
          <p className="muted">
            与「抓取导入」分开：本页按模板筛选白名单商品链接，再自行决定是否加入对方购物车。
            不登录代付、不结算。按店铺分类，不能混进同一个购物车。
            Shopify 链接：bushiroad-store.com（税抜×1.1），以及 lafary.shop、animeshi.jp、cocollabo.net、qinocop.com、mono-mo.com、cho-kaguyahime-officialstore.bookstores.jp（税込）。
            FutureShop 链接：jumpcs.shueisha.co.jp、store.kadokawa.co.jp。
            MakeShop 表单：miraithings.com、pricafe.shop、store-gk.com。
            asobi store 表单：shop.asobistore.jp。
            HMV 链接：hmv.co.jp（商品页末尾的编号，每次打开加 1 件）。Lawson / Loppi / HMV 限定不能和普通 HMV 商品放进同一个购物车。
            点「按模板加入对方购物车」会按店打开对方购物车页，请在已能访问该站的浏览器里核对。
          </p>
          <div className="scrape-bar">
            <label className="grow">
              导入模板（csv / xlsx）
              <input
                type="file"
                accept=".csv,.xlsx,.xlsm,text/csv,application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
                disabled={retailerCartBusy}
                onChange={(e) => {
                  const file = e.target.files?.[0];
                  e.target.value = "";
                  void onParseRetailerCart(file);
                }}
              />
            </label>
            <div className="scrape-actions">
              <button
                type="button"
                className="btn"
                disabled={retailerCartBusy}
                onClick={() => void downloadRetailerCartTemplate().catch((err) => setError(errorText(err)))}
              >
                下载空白模板
              </button>
              {retailerCartPreview ? (
                <button
                  type="button"
                  className="btn"
                  onClick={() => {
                    setRetailerCartPreview(null);
                    setRetailerCartPermalink("");
                    setRetailerCartPermalinks({});
                    setRetailerCartOrderDrafts({});
                  }}
                >
                  清空预览
                </button>
              ) : null}
            </div>
          </div>
          {retailerCartPreview ? (
            <div className="collection-box">
              <div className="toolbar">
                <span className="muted">
                  可加购 {retailerCartPreview.eligible.length} 种，跳过{" "}
                  {retailerCartPreview.skipped.length} 行
                </span>
                <button
                  type="button"
                  className="btn btn-primary"
                  disabled={retailerCartBusy || retailerCartPreview.eligible.length === 0}
                  onClick={() => void onAddRetailerCart()}
                >
                  {retailerCartBusy ? "处理中…" : "按模板加入对方购物车"}
                </button>
                {retailerCartPermalink ? (
                  <CompactCopyLinkButton
                    url={retailerCartPermalink}
                    label="复制购物车链接"
                  />
                ) : null}
              </div>
              {retailerCartPreview.eligible.length ? (
                groupRetailerCartLines(retailerCartPreview.eligible).map(
                  ([shop, rows]) => {
                    const meta = retailerShopMeta(shop, retailerCartPreview.shops);
                    const draft = retailerCartOrderDrafts[shop] || {
                      ref: "",
                      total: "",
                    };
                    const cartUrl =
                      retailerCartPermalinks[shop] ||
                      (rows.length === retailerCartPreview.eligible.length
                        ? retailerCartPermalink
                        : "");
                    return (
                      <div key={shop}>
                        <h2>
                          {meta.label}
                          <span className="muted">
                            {" "}
                            · {meta.kindLabel}
                            {meta.kind === "shopify" ? ` · ${meta.taxHint}` : ""} · {shop} · {rows.length}种
                          </span>
                        </h2>
                        <div className="collection-list">
                          {rows.map((row, index) => (
                            <div
                              className="collection-row"
                              key={`ok-${shop}-${index}-${row.product_id}`}
                            >
                              <div className="collection-main">
                                {row.image_url ? (
                                  <img
                                    className="thumb zoomable" title="点击放大" onClick={() => showProductImage({ image_url: row.image_url ?? "", name: String(row.name || row.product_id) })}
                                    src={row.image_url}
                                    alt=""
                                    referrerPolicy="no-referrer"
                                  />
                                ) : (
                                  <span className="thumb placeholder" />
                                )}
                                <span>
                                  <strong>{row.name || row.product_id}</strong>
                                  <span className="muted">
                                    {row.unit_cost != null
                                      ? ` · ¥${row.unit_cost}`
                                      : " · 无标价"}
                                  </span>
                                </span>
                              </div>
                              <span className="collection-qty">×{row.qty}</span>
                              <CompactCopyLinkButton url={row.source_url} />
                            </div>
                          ))}
                        </div>
                        <div className="toolbar">
                          <button
                            type="button"
                            className="btn"
                            disabled={retailerCartBusy}
                            onClick={() => void onAddRetailerCart(shop)}
                          >
                            {retailerCartBusy ? "处理中…" : "加入该店购物车"}
                          </button>
                          {cartUrl ? (
                            <CompactCopyLinkButton
                              url={cartUrl}
                              label="复制该店购物车链接"
                            />
                          ) : null}
                        </div>
                        <div className="form-grid">
                          <label>
                            订单号
                            <input
                              value={draft.ref}
                              disabled={retailerCartBusy}
                              onChange={(e) =>
                                setRetailerCartOrderDrafts((current) => ({
                                  ...current,
                                  [shop]: { ...draft, ref: e.target.value },
                                }))
                              }
                              placeholder={`${meta.label} 订单号`}
                            />
                          </label>
                          <label>
                            总价
                            <input
                              type="number"
                              min={0}
                              step="1"
                              value={draft.total}
                              disabled={retailerCartBusy}
                              onChange={(e) =>
                                setRetailerCartOrderDrafts((current) => ({
                                  ...current,
                                  [shop]: { ...draft, total: e.target.value },
                                }))
                              }
                              placeholder="JPY"
                            />
                          </label>
                        </div>
                        <div className="toolbar">
                          <span className="muted">
                            在该店付款后填订单号和总价，再生成该店库存订单。不会从对方网站回传。
                          </span>
                          <button
                            type="button"
                            className="btn btn-primary"
                            disabled={retailerCartBusy}
                            onClick={() => void onCreateRetailerCartOrder(shop)}
                          >
                            {retailerCartBusy ? "处理中…" : "生成该店库存订单"}
                          </button>
                        </div>
                      </div>
                    );
                  },
                )
              ) : (
                <div className="empty">没有可加购的白名单行</div>
              )}
              {retailerCartPreview.skipped.length ? (
                <>
                  <h2>已跳过</h2>
                  <div className="collection-list">
                    {retailerCartPreview.skipped.map((row, index) => (
                      <div
                        className="collection-row"
                        key={`skip-${index}-${row.product_id || row.skip_reason}`}
                      >
                        <div className="collection-main">
                          <span>
                            <strong>
                              {CART_SKIP_LABEL[row.skip_reason] || row.skip_reason}
                            </strong>
                            <span className="muted"> · ×{row.qty}</span>
                          </span>
                        </div>
                        {row.source_url ? (
                          <CompactCopyLinkButton url={row.source_url} />
                        ) : (
                          <span className="muted">（无链接）</span>
                        )}
                      </div>
                    ))}
                  </div>
                </>
              ) : null}
            </div>
          ) : null}
        </section>
      )}

      {/* ============================================================
          FEATURE: INBOUND
          [功能] 按订单进库、确认到仓
          [前端 API] createOrderInbound / fetchShipments / confirmShipment
          [后端] POST /api/orders/{id}/inbound  POST /api/shipments/{id}/confirm
          [代码索引] docs/CODE_INDEX.md#feature-inbound
          ============================================================ */}
      {tab === "arrival" && <ArrivalDesk onDone={() => void loadChrome()} />}
      {tab === "inbound" && (
        <section className="panel">
          <p className="muted">
            勾选待进库行后点「确认进库」，直接变为在库。快递单号可选；多笔订单同时进库时请留空单号。
          </p>
          <h2>待进库</h2>
          {inboundLines.length > 0 && (
            <div className="toolbar order-select-bar">
              <label className="check-inline">
                <input
                  type="checkbox"
                  checked={inboundLines.every((line) =>
                    selectedInboundIds.includes(line.id),
                  )}
                  onChange={(e) =>
                    setSelectedInboundIds(
                      e.target.checked ? inboundLines.map((line) => line.id) : [],
                    )
                  }
                />
                全部勾选
              </label>
            </div>
          )}
          <div className="item-pick">
            {inboundLines.length === 0 ? (
              <div className="empty">没有可进库的订单行</div>
            ) : (
              groupLines(inboundLines).map(([orderId, group]) => {
                const ids = group.lines.map((line) => line.id);
                const orderChecked =
                  ids.length > 0 &&
                  ids.every((id) => selectedInboundIds.includes(id));
                const expanded = expandedInboundOrderIds.includes(orderId);
                return (
                  <div className="order-sub" key={orderId}>
                    <div className="order-sub-head">
                      <div className="order-sub-check">
                        <label className="order-check">
                          <input
                            type="checkbox"
                            checked={orderChecked}
                            onChange={() => toggleInboundOrderAll(orderId)}
                          />
                        </label>
                        <button
                          type="button"
                          className="order-ref-btn mono"
                          onClick={() => toggleInboundOrderExpanded(orderId)}
                        >
                          {group.orderRef}
                        </button>
                        <span className="muted"> · {group.lines.length} 行</span>
                      </div>
                      <button
                        type="button"
                        className="btn"
                        onClick={() => toggleInboundOrderExpanded(orderId)}
                      >
                        {expanded ? "收起" : "明细"}
                      </button>
                    </div>
                    {expanded &&
                      group.lines.map((line) => (
                        <label key={line.id}>
                          <input
                            type="checkbox"
                            checked={selectedInboundIds.includes(line.id)}
                            onChange={() => toggleInboundLine(line.id)}
                          />
                          {line.image_url ? (
                            <img
                              className="thumb"
                              src={line.image_url}
                              alt=""
                              referrerPolicy="no-referrer"
                            />
                          ) : (
                            <span className="thumb placeholder" />
                          )}
                          <span>
                            {line.name}
                            <span className="muted"> · x{line.qty}</span>
                          </span>
                        </label>
                      ))}
                  </div>
                );
              })
            )}
          </div>
          <div className="form-grid">
            <CarrierSelect
              value={inboundCarrier}
              onChange={setInboundCarrier}
            />
            <label>
              快递单号
              <input
                value={inboundTrackingNo}
                placeholder="可选"
                onChange={(e) => setInboundTrackingNo(e.target.value)}
              />
            </label>
          </div>
          <div className="toolbar">
            <button
              type="button"
              className="btn btn-primary"
              onClick={() => void onConfirmInboundToStock()}
            >
              确认进库（已选 {selectedInboundIds.length}）
            </button>
          </div>

          {shipments.length > 0 && (
            <>
              <div className="toolbar">
                <h2>历史待确认</h2>
                <button
                  type="button"
                  className="btn btn-primary"
                  onClick={() => void onConfirmAllInbound()}
                >
                  一键确认全部（{shipments.length}）
                </button>
              </div>
              <p className="muted">旧流程遗留的「已发往仓库」包裹，确认后变为在库。</p>
              {shipments.map((shipment) => (
                <article className="ship-card" key={shipment.id}>
                  <header>
                    <div>
                      <strong className="mono">
                        {shipment.tracking_no || "无单号"}
                      </strong>{" "}
                      · {CARRIER_LABEL[shipment.carrier]}
                      <div className="muted">发货 {formatDate(shipment.shipped_at)}</div>
                    </div>
                    <button
                      type="button"
                      className="btn btn-primary"
                      onClick={() => void onConfirmInbound(shipment.id)}
                    >
                      确认到仓
                    </button>
                  </header>
                  <OrderGroups
                    groups={shipment.order_groups}
                    fallback={shipment.items}
                    barcode={(id, value) => void onUpdateLine(id, { barcode: value })}
                  />
                </article>
              ))}
            </>
          )}
        </section>
      )}

      {/* ============================================================
          FEATURE: INVENTORY
          [功能] 在库合箱（不改货品状态）
          [前端 API] fetchStockBoxes / createStockBox / combineStockBox / ...
          [后端] /api/stock-boxes*
          [代码索引] docs/CODE_INDEX.md#feature-inventory
          ============================================================ */}
      {tab === "inventory" && (
        <section className="panel">
          <p className="muted">
            仅显示当前在库订单。合箱只做仓库编组，不改变货品状态，也不等于出库装箱。可将 B 箱作为子箱并入主箱 A（订单仍留在 B）。出库前请补齐条形码。
          </p>
          {missingBarcodeLines.length > 0 && (
            <div className="warn-banner">
              有 {missingBarcodeLines.length} 件在库商品尚未添加条形码
              （涉及{" "}
              {
                new Set(missingBarcodeLines.map((line) => line.order_id)).size
              }{" "}
              笔订单）。展开明细可补录；出库时必须登记条码。
            </div>
          )}
          <div className="form-grid inventory-filter-row">
            <label>
              搜索
              <input
                type="search"
                value={inventoryQ}
                placeholder="店铺 / IP / 种类 / 订单号 / 品名 / 条码 / 箱号备注"
                onChange={(e) => setInventoryQ(e.target.value)}
              />
            </label>
            <label>
              箱号筛选
              <select
                value={inventoryBoxFilter}
                onChange={(e) => onInventoryBoxFilterChange(e.target.value)}
              >
                <option value="all">全部在库</option>
                <option value="unboxed">未合箱</option>
                {inventoryBoxSelectOptions.map(({ box, kind }) => {
                  const note = box.note ? ` · ${box.note}` : " · 无备注";
                  const counts = `（${box.order_count} 单）`;
                  if (kind === "child") {
                    return (
                      <option key={box.id} value={String(box.id)}>
                        {`　└ 子箱 #${box.box_no}${note}${counts}`}
                      </option>
                    );
                  }
                  const childCount = box.child_boxes?.length ?? 0;
                  const mainTag =
                    childCount > 0
                      ? `（主箱 · ${childCount} 子箱）`
                      : "";
                  return (
                    <option key={box.id} value={String(box.id)}>
                      {`#${box.box_no}${mainTag}${note}${counts}`}
                    </option>
                  );
                })}
              </select>
            </label>
          </div>
          <div className="toolbar">
            <button
              type="button"
              className="btn btn-primary"
              onClick={() => void onCombineInventoryOrders()}
            >
              {selectedInventoryOrderIds.length > 0
                ? addToBoxId
                  ? `将订单添加到 #${
                      stockBoxes.find((b) => String(b.id) === addToBoxId)
                        ?.box_no ?? addToBoxId
                    }（已选 ${selectedInventoryOrderIds.length} 单）`
                  : `合箱（已选 ${selectedInventoryOrderIds.length} 单）`
                : selectedInventoryBox
                  ? "保存备注"
                  : "合箱"}
            </button>
            <label className="inline-filter">
              目标箱
              <select
                value={addToBoxId}
                onChange={(e) => setAddToBoxId(e.target.value)}
              >
                <option value="">选择目标箱…</option>
                {inventoryBoxSelectOptions.map(({ box, kind }) => (
                  <option key={box.id} value={String(box.id)}>
                    {kind === "child" ? "　└ " : ""}#{box.box_no}
                    {box.note ? ` · ${box.note}` : ""}
                    {`（${box.order_count} 单）`}
                  </option>
                ))}
              </select>
            </label>
            <label className="inline-filter">
              箱子备注
              <input
                value={stockBoxNoteDraft}
                placeholder="点合箱时一并保存"
                onChange={(e) => setStockBoxNoteDraft(e.target.value)}
              />
            </label>
            {selectedInventoryBox && (
              <button
                type="button"
                className="btn btn-danger"
                onClick={() => void onDissolveStockBox(selectedInventoryBox.id)}
              >
                解散当前箱
              </button>
            )}
            <button type="button" className="btn" onClick={() => {
              setPackingSourceBox(inventoryBoxFilter === "all" ? "" : inventoryBoxFilter);
              setPackingQuery("");
              setPackingItemId("");
              setPackingPageSize(24);
              goToTab("packing");
            }}>去分包</button>
            <span className="muted">
              显示 {filteredInventoryGroups.length} 单
              {inventoryQ.trim() ? ` · 搜索「${inventoryQ.trim()}」` : ""}
            </span>
          </div>
          {selectedInventoryBox &&
            selectedInventoryBox.parent_id == null &&
            (selectedInventoryBox.child_boxes?.length ?? 0) === 0 && (
            <div className="toolbar">
              <span className="muted">
                当前 B 箱 #{selectedInventoryBox.box_no}
              </span>
              <label className="inline-filter">
                并入主箱
                <select
                  value={mergeParentBoxId}
                  onChange={(e) => setMergeParentBoxId(e.target.value)}
                >
                  <option value="">选择主箱 A…</option>
                  {stockBoxes
                    .filter(
                      (b) =>
                        b.id !== selectedInventoryBox.id &&
                        b.parent_id == null,
                    )
                    .map((b) => (
                      <option key={b.id} value={String(b.id)}>
                        #{b.box_no}
                        {b.note ? ` · ${b.note}` : ""}
                        {`（${b.order_count} 单`}
                        {b.child_boxes?.length
                          ? ` + ${b.child_boxes.length} 子箱`
                          : ""}
                        ）
                      </option>
                    ))}
                </select>
              </label>
              <button
                type="button"
                className="btn btn-primary"
                onClick={() => void onMergeChildIntoMain()}
              >
                合并为子箱
              </button>
            </div>
          )}
          {selectedInventoryBox?.parent_id != null && (
            <div className="toolbar">
              <span className="muted">
                当前为子箱 #{selectedInventoryBox.box_no}，隶属于主箱 #
                {selectedInventoryBox.parent_box_no}
              </span>
              <button
                type="button"
                className="btn"
                onClick={() => void onDetachChildBox(selectedInventoryBox.id)}
              >
                从主箱拆出
              </button>
            </div>
          )}
          {selectedInventoryBox &&
            selectedInventoryBox.parent_id == null &&
            (selectedInventoryBox.child_boxes?.length ?? 0) > 0 && (
            <div className="toolbar">
              <span className="muted">
                当前为主箱 #{selectedInventoryBox.box_no}，子箱：
                {selectedInventoryBox.child_boxes
                  .map((c) => `#${c.box_no}`)
                  .join("、")}
              </span>
            </div>
          )}
          {filteredInventoryGroups.length > 0 && (
            <div className="toolbar order-select-bar">
              <label className="check-inline">
                <input
                  type="checkbox"
                  checked={
                    filteredInventoryGroups.length > 0 &&
                    filteredInventoryGroups.every(([orderId]) =>
                      selectedInventoryOrderIds.includes(orderId),
                    )
                  }
                  ref={(el) => {
                    if (!el) return;
                    const visibleIds = filteredInventoryGroups.map(
                      ([orderId]) => orderId,
                    );
                    const selectedVisible = visibleIds.filter((id) =>
                      selectedInventoryOrderIds.includes(id),
                    );
                    el.indeterminate =
                      selectedVisible.length > 0 &&
                      selectedVisible.length < visibleIds.length;
                  }}
                  onChange={(e) => {
                    const visibleIds = filteredInventoryGroups.map(
                      ([orderId]) => orderId,
                    );
                    if (e.target.checked) {
                      setSelectedInventoryOrderIds((current) => [
                        ...new Set([...current, ...visibleIds]),
                      ]);
                    } else {
                      const drop = new Set(visibleIds);
                      setSelectedInventoryOrderIds((current) =>
                        current.filter((id) => !drop.has(id)),
                      );
                    }
                  }}
                />
                全选当前列表
              </label>
              <span className="muted">
                列表已选{" "}
                {
                  filteredInventoryGroups.filter(([orderId]) =>
                    selectedInventoryOrderIds.includes(orderId),
                  ).length
                }{" "}
                / {filteredInventoryGroups.length}
                {selectedInventoryOrderIds.length >
                filteredInventoryGroups.filter(([orderId]) =>
                  selectedInventoryOrderIds.includes(orderId),
                ).length
                  ? ` · 合计勾选 ${selectedInventoryOrderIds.length}`
                  : ""}
              </span>
              <button
                type="button"
                className="btn"
                onClick={() => setSelectedInventoryOrderIds([])}
              >
                清空勾选
              </button>
            </div>
          )}
          <div className="item-pick">
            {filteredInventoryGroups.length === 0 ? (
              <div className="empty">
                {stockLines.length === 0
                  ? "暂无在库货品"
                  : "当前筛选下没有订单"}
              </div>
            ) : (
              filteredInventoryGroups.map(([orderId, group]) => {
                const box = stockBoxByOrderId.get(orderId);
                const expanded = expandedInventoryOrderIds.includes(orderId);
                const selected = selectedInventoryOrderIds.includes(orderId);
                const missingCount = group.lines.filter(
                  (line) => !(line.barcode || "").trim(),
                ).length;
                const shopSummary = (() => {
                  const seen = new Set<string>();
                  const shops: string[] = [];
                  for (const line of group.lines) {
                    const shop = (line.shop || "").trim();
                    if (!shop || seen.has(shop)) continue;
                    seen.add(shop);
                    shops.push(shop);
                  }
                  return shops;
                })();
                const ipSummary = (() => {
                  const seen = new Set<string>();
                  const ips: string[] = [];
                  for (const line of group.lines) {
                    const ip = (line.ip || "").trim();
                    if (!ip || seen.has(ip)) continue;
                    seen.add(ip);
                    ips.push(ip);
                  }
                  return ips;
                })();
                return (
                  <div className="order-sub" key={orderId}>
                    <div className="order-sub-head">
                      <div className="order-sub-check">
                        <label className="order-check">
                          <input
                            type="checkbox"
                            checked={selected}
                            onChange={() => toggleInventoryOrderSelected(orderId)}
                          />
                        </label>
                        <button
                          type="button"
                          className="order-ref-btn mono"
                          onClick={() => toggleInventoryOrderExpanded(orderId)}
                        >
                          {group.orderRef}
                        </button>
                        <span className="muted"> · {group.lines.length} 款 / {group.lines.reduce((sum, line) => sum + (line.stock_qty ?? line.qty), 0)} 件</span>
                        {shopSummary.length > 0 && (
                          <span
                            className="muted ellipsis inventory-meta"
                            title={shopSummary.join(" / ")}
                          >
                            {" "}
                            · {shopSummary.join(" / ")}
                          </span>
                        )}
                        {ipSummary.length > 0 && (
                          <span
                            className="muted ellipsis inventory-meta"
                            title={ipSummary.join(" / ")}
                          >
                            {" "}
                            · IP {ipSummary.join(" / ")}
                          </span>
                        )}
                        {missingCount > 0 && (
                          <span className="badge warn-badge">
                            {missingCount} 件无条码
                          </span>
                        )}
                        {box ? (
                          <span className="badge in_stock">
                            {box.parent_box_no != null
                              ? `子箱 #${box.box_no}→主箱 #${box.parent_box_no}`
                              : (box.child_boxes?.length ?? 0) > 0
                                ? `主箱 #${box.box_no}`
                                : `库存箱 #${box.box_no}`}
                            {box.note ? ` · ${box.note}` : ""}
                          </span>
                        ) : (
                          <span className="muted"> · 未合箱</span>
                        )}
                      </div>
                      <span className="order-row-actions">
                        {box && (
                          <button
                            type="button"
                            className="btn"
                            onClick={() =>
                              void onRemoveInventoryOrder(box.id, orderId)
                            }
                          >
                            移出合箱
                          </button>
                        )}
                        <button
                          type="button"
                          className="btn"
                          onClick={() => toggleInventoryOrderExpanded(orderId)}
                        >
                          {expanded ? "收起" : "明细"}
                        </button>
                      </span>
                    </div>
                    {expanded &&
                      group.lines.map((line) => (
                        <div
                          className={`order-line-compact inventory-detail-line${!(line.barcode || "").trim() ? " missing-barcode" : ""}`}
                          key={line.id}
                        >
                          <ProductThumb src={line.image_url} name={line.name} onPreview={() => showProductImage(line)} />
                          <span
                            className="line-name-cell"
                            title={
                              line.product_kind
                                ? `${line.product_kind} · ${line.name}`
                                : line.name
                            }
                          >
                            <KindSelect
                              value={line.product_kind || ""}
                              options={productKinds}
                              onSave={(product_kind) =>
                                void onUpdateLine(line.id, { product_kind })
                              }
                            />
                            <span className="inventory-detail-product">
                              <strong>{line.name}<span className="item-quantity"> × {line.stock_qty ?? line.qty} 件</span></strong>
                              {line.stock_qty != null && line.stock_qty !== line.qty && <small className="muted">下单 {line.qty} 件 · 在库 {line.stock_qty} 件</small>}
                            </span>
                          </span>
                          <BarcodeInput
                            value={line.barcode || ""}
                            onSave={(barcode) =>
                              void onUpdateLine(line.id, { barcode })
                            }
                          />
                        </div>
                      ))}
                  </div>
                );
              })
            )}
          </div>
        </section>
      )}

      {/* ============================================================
          FEATURE: OUTBOUND_BATCH
          [分包工作台] /packing：逐件装箱、按订单查看数量、草稿和 Excel
          [出库] /outbound：核对、创建、编辑、签收和历史批次
          [代码索引] docs/CODE_INDEX.md#feature-outbound_batch
          ============================================================ */}
      {tab === "packing" && (
        <section className="parcel-workspace" aria-label="分包工作台">
          <div className="parcel-overview panel">
            <div className="parcel-overview-head">
              <div>
                <h2>分包工作台</h2>
                <p className="muted">选择库存来源，扫码或点选商品，按实际装入的件数记账。</p>
              </div>
              <div className="parcel-tools">
                <input ref={parcelImportRef} type="file" hidden accept=".json,application/json" onChange={(e) => {
                  const file = e.currentTarget.files?.[0];
                  e.currentTarget.value = "";
                  if (file) void importParcelPlan(file);
                }} />
                <button className="btn" type="button" onClick={() => parcelImportRef.current?.click()}>导入方案</button>
                <button className="btn" type="button" disabled={!draftUnits} onClick={() => exportParcelPlan()}>导出方案</button>
                <button className="btn" type="button" disabled={loading || !draftBoxes.some((box) => box.item_ids.length)}
                  onClick={openParcelRepack}>按金额重新拆分</button>
                {canUndoRepack && !savedRepackBackup?.moveSourceUid && (
                  <button className="btn" type="button" onClick={undoParcelRepack}>撤销重新拆分</button>
                )}
                <button className="btn" type="button" disabled={!draftUnits} onClick={() => void onExportDraftPacking()}>装箱明细 Excel</button>
                <button className="btn" type="button" disabled={!draftUnits} onClick={() => openGroceryExport()}>导出杂货模板</button>
                <button className="btn btn-primary" type="button" disabled={!draftUnits} onClick={goToOutboundReview}>去出库核对</button>
              </div>
            </div>
            <ForwarderImport onApplied={(summary) => {
              // 服务器上的草稿已移出发出的小包；重新载入页面，拿服务器版本
              window.alert(summary);
              window.location.reload();
            }} />
            <dl className="parcel-metrics">
              <div><dt>{isParcelSource ? "原包可移" : "当前来源待装"}</dt><dd>{sourceRemaining}<small> 件</small></dd></div>
              <div><dt>草稿已装</dt><dd>{draftUnits}<small> 件</small></dd></div>
              <div><dt>已完成小包</dt><dd>{packedBoxes}<small> / {draftBoxes.length}</small></dd></div>
            </dl>
            <div className="parcel-strip-head">
              <span className="muted">小包列表 · 草稿自动保存到数据库</span>
              <button className="btn btn-primary" type="button" onClick={openNewParcel}>＋ 新建小包</button>
            </div>
            {draftBoxes.length > 0 && (
              <div className="parcel-strip" aria-label="小包列表">
                {orderedDraftBoxes.map(({ box }) => (
                  <button key={box.uid} type="button" className="parcel-chip" aria-pressed={box.uid === packingBox?.uid}
                    onClick={() => { setPackingBoxUid(box.uid); setError(""); }}>
                    <strong>小包 {box.box_no}</strong>
                    <span>{box.packed ? "已完成" : "装箱中"}</span>
                    <small>{draftItems(box).reduce((sum, item) => sum + item.qty, 0)} 件 · {draftParcelAmount(box)}
                      <span> · {box.gross_weight.trim() ? box.gross_weight + " kg" : "未称毛重"}</span>
                    </small>
                  </button>
                ))}
              </div>
            )}
          </div>

          <dialog ref={repackDialog} className="repack-dialog" aria-labelledby="repack-title" onClose={resetRepackDialog}>
            <form onSubmit={(event) => { event.preventDefault(); void runRepack(false); }}>
              <div className="parcel-card-heading">
                <h2 id="repack-title">按金额重新拆分</h2>
                <button type="button" className="btn" onClick={() => repackDialog.current?.close()}>关闭</button>
              </div>
              <p className="muted">按原包分别拆分, 同款可按件拆开。上限只计商品金额。</p>
              <div className="form-grid repack-inputs">
                <label>拆分范围
                  <select value={repackScope} disabled={repackBusy}
                    onChange={(e) => {
                      const scope = e.target.value;
                      setRepackScope(scope === "source" || scope === "current" ? scope : "all");
                      resetRepackPreview();
                    }}>
                    <option value="all">全部草稿小包</option>
                    {sourceParcel && <option value="source">来源小包 {sourceParcel.box_no}</option>}
                    {packingBox?.uid !== sourceParcel?.uid && (
                      <option value="current" disabled={!packingBox?.item_ids.length}>当前小包{packingBox ? " " + packingBox.box_no : ""}</option>
                    )}
                  </select>
                </label>
                <label>每包金额上限 (日元)
                  <input type="number" min={1} step={1} required value={repackLimit} disabled={repackBusy}
                    onChange={(e) => { setRepackLimit(e.target.value); resetRepackPreview(); }} />
                </label>
              </div>
              <label className="repack-check">
                <input type="checkbox" checked={repackExcludePlush} disabled={repackBusy}
                  onChange={(e) => { setRepackExcludePlush(e.target.checked); resetRepackPreview(); }} />
                毛绒另放 (应用后退回待装)
              </label>
              {repackError && <div className="error" role="alert">{repackError}</div>}
              {repackPreview && (
                repackPreview.groups.length ? (
                  <>
                    <p className="repack-total" role="status">
                      {repackPreview.groups.length} 个原包需调整 · 草稿 {repackPreview.beforeCount} 包 → {repackPreview.afterCount} 包
                      {repackPreview.returnedPieces > 0 && " · 毛绒 " + repackPreview.returnedPieces + " 件另放"}
                    </p>
                    <p className="muted">应用后, 调整的包恢复为装箱中。请按清单重新装包并填写重量、尺寸、运单和运费。小包未再次编辑前可撤销本次拆分。</p>
                    <div className="repack-results" aria-label="逐包拆分预览" tabIndex={0}>
                      {repackPreview.groups.map((group) => (
                        <details key={group.sourceUid} className="repack-group">
                          <summary>
                            <strong>原小包 {group.sourceNo} → {group.parcels.length} 包</strong>
                            <span>{group.originalPieces} 件 · {group.originalGoodsCents == null ? "原金额待核对" : repackYen(group.originalGoodsCents)}</span>
                          </summary>
                          {group.parcels.map((parcel) => (
                            <div className="repack-result" key={parcel.boxNo}>
                              <div className="repack-result-heading">
                                <strong>小包 {parcel.boxNo}{parcel.boxNo === group.sourceNo ? " · 保留原编号" : " · 新增"}</strong>
                                <span>{parcel.pieces} 件 · {repackYen(parcel.goodsCents)}</span>
                              </div>
                              <ul>
                                {parcel.items.map((item) => (
                                  <li key={item.id}>
                                    <span>{item.name}<small>{item.orderRef ? item.orderRef + " · " : ""}明细 #{item.id}</small></span>
                                    <span>{item.qty} 件 · {repackYen(item.unitCents * item.qty)}</span>
                                  </li>
                                ))}
                              </ul>
                            </div>
                          ))}
                          {group.returned.length > 0 && (
                            <div className="repack-result">
                              <strong>取出另放, 退回待装</strong>
                              <ul>
                                {group.returned.map((item) => (
                                  <li key={item.id}>
                                    <span>{item.name}<small>{item.orderRef ? item.orderRef + " · " : ""}明细 #{item.id}</small></span>
                                    <span>{item.qty} 件</span>
                                  </li>
                                ))}
                              </ul>
                            </div>
                          )}
                        </details>
                      ))}
                    </div>
                  </>
                ) : <p className="repack-total" role="status">所选小包均符合当前规则, 无需调整。</p>
              )}
              <div className="parcel-tools repack-buttons">
                {repackBusy && <span className="muted" role="status">正在核对草稿和在库商品…</span>}
                <button type="submit" className={repackPreview?.groups.length ? "btn" : "btn btn-primary"}
                  disabled={repackBusy}>生成预览</button>
                {!!repackPreview?.groups.length && <button type="button" className="btn btn-primary" disabled={repackBusy}
                  onClick={() => void runRepack(true)}>应用到草稿</button>}
              </div>
            </form>
          </dialog>

          <div className="parcel-work-grid">
            <section className="parcel-card panel" aria-label={isParcelSource ? "原包商品" : "待装商品"}>
              <div className="parcel-card-heading">
                <h3>{isParcelSource ? "原包商品" : "待装商品"}</h3>
                <span className="muted">{openStockLines.length} 条{isParcelSource ? "可移" : "待装"}明细</span>
                {packingBox && <a className="parcel-mobile-jump" href="#parcel-current">看当前小包</a>}
              </div>
              <form className="parcel-scanner" onSubmit={submitPacking}>
                <label className="parcel-source">库存来源
                  <select value={packingSourceBox} onChange={(e) => choosePackingSource(e.target.value)}>
                    <option value="">全部在库</option>
                    <option value="unboxed">未合箱</option>
                    {inventoryBoxSelectOptions.map(({ box, kind }) => (
                      <option key={box.id} value={box.id}>
                        {kind === "child" ? "　子箱" : "库存箱"} #{box.box_no}{box.note ? " · " + box.note : ""}
                      </option>
                    ))}
                    <optgroup label="已装货小包">
                      {isParcelSource && !sourceParcel && (
                        <option value={packingSourceBox} disabled>来源小包已空或当前不可用</option>
                      )}
                      {!parcelSourceOptions.length && !isParcelSource && (
                        <option disabled>本浏览器没有可选的小包</option>
                      )}
                      {parcelSourceOptions.map((box) => (
                        <option key={box.uid} value={PACKING_PARCEL_SOURCE + box.uid}>
                          小包 {box.box_no} · {box.packed ? "已完成" : "装箱中"} · {draftItems(box).reduce((sum, item) => sum + item.qty, 0)} 件
                        </option>
                      ))}
                    </optgroup>
                  </select>
                </label>
                <label className="parcel-search">扫码或搜索
                  <input ref={packingSearchRef} type="search" autoComplete="off" value={packingQuery}
                    placeholder="条码 / 品名 / 订单号" onChange={(e) => {
                      setPackingQuery(e.target.value);
                      setPackingItemId("");
                      setPackingPageSize(24);
                    }} />
                </label>
                <div className="parcel-scan-actions">
                  <label>{isParcelSource ? "移入件数" : "装入件数"}
                    <input type="number" inputMode="numeric" min={1} step={1}
                      max={packingLine ? availableFromPackingSource(packingLine) : undefined}
                      placeholder={packingLine ? "全部 " + availableFromPackingSource(packingLine) : "全部"}
                      value={packingQty} onChange={(e) => setPackingQty(e.target.value)} />
                  </label>
                  <button className="btn btn-primary" type="submit" disabled={!packingLine || !canPack}>{packingAction}</button>
                </div>
                {(() => {
                  const estimate = packingEstimate();
                  if (!estimate) return null;
                  return (
                    <p className={"parcel-pack-estimate" + (estimate.over ? " is-over" : "")} role="status" aria-live="polite">
                      {estimate.text}
                      {estimate.over && <strong>　超过 {estimate.limitText} 上限</strong>}
                      {estimate.recommend != null && (
                        <span className="parcel-pack-recommend">
                          {estimate.recommend > 0
                            ? <>推荐装入 {estimate.recommend} 件（装后 {estimate.recommendAfter}）
                                <button type="button" className="btn btn-sm" onClick={() => setPackingQty(String(estimate.recommend))}>用这个数</button></>
                            : <>这个小包已装不下一件，空小包最多可装 {estimate.freshRecommend} 件，建议换一个小包或新建小包</>}
                        </span>
                      )}
                    </p>
                  );
                })()}
              </form>
              {sourceParcel && (
                <p className="parcel-source-summary muted">
                  小包 {sourceParcel.box_no} · 商品金额 {draftParcelAmount(sourceParcel)} → {transferTarget ? "小包 " + transferTarget.box_no : "新小包"}。
                  移动后请重填两包的重量、尺寸、运单和运费。
                </p>
              )}
              <div className="parcel-pick-summary" role="status" aria-live="polite">
                {packingLine ? "已选：" + packingLine.name + (isParcelSource ? " · 可移 " : " · 待装 ") + availableFromPackingSource(packingLine) + " 件"
                  : exactBarcode.length > 1 ? "同一条码对应多条订单明细，请选中实际装入的一条"
                  : isParcelSource && !sourceParcel ? "这个来源没有可移商品, 请选择另一个来源。"
                  : packingTerm ? "找到 " + packingMatches.length + " 条明细" : isParcelSource
                    ? "扫码后按回车可连续移入" : "扫码后按回车可连续装箱"}
              </div>
              <div className="parcel-list-toggle" aria-label="待装清单查看方式">
                <button type="button" className="btn" aria-pressed={packingListView === "products"}
                  onClick={() => { setPackingListView("products"); setPackingPageSize(24); }}>按商品</button>
                <button type="button" className="btn" aria-pressed={packingListView === "orders"}
                  onClick={() => { setPackingListView("orders"); setPackingPageSize(24); }}>按订单</button>
              </div>
              <div className="parcel-pick-list">
                {packingListView === "products" ? (
                  <>
                    {visibleMatches.length === 0 && (
                      <div className="empty">{isParcelSource ? "没有可移的商品" : packingTerm ? "没有可装的匹配商品" : "当前来源没有待装商品"}</div>
                    )}
                    {visibleMatches.map((line) => renderPackingPickRow(line))}
                  </>
                ) : (
                  <>
                    {!packingOrderGroups.length && <div className="empty">{isParcelSource ? "没有可移的订单" : "当前筛选没有在库订单"}</div>}
                    {packingOrderGroups.slice(0, packingPageSize).map(([orderId, group]) => {
                      const source = stockBoxByOrderId.get(orderId);
                      const units = group.lines.reduce((sum, line) => sum + (line.stock_qty ?? line.qty), 0);
                      const pending = group.lines.reduce((sum, line) => sum + Math.max(0, availableFromPackingSource(line)), 0);
                      return (
                        <details key={orderId} className="packing-order">
                          <summary>
                            <strong>{group.orderRef}</strong>
                            <span>{sourceParcel ? "小包 " + sourceParcel.box_no : source ? "库存箱 #" + source.box_no : "未合箱"}</span>
                            <span>{group.lines.length} 款 · {isParcelSource ? "可移 " + pending + " 件" : "在库 " + units + " 件 · 待装 " + pending + " 件"}</span>
                          </summary>
                          <div className="packing-order-lines">
                            {sourceParcel && (
                              <button type="button" className="btn" disabled={!pending || !canPack}
                                onClick={() => moveFromParcelSource(group.lines.map((line) => ({
                                  item_id: line.id, qty: availableFromPackingSource(line),
                                })).filter((item) => item.qty > 0))}>{packingAction} · 本单 {pending} 件</button>
                            )}
                            {group.lines.map((line) => renderPackingPickRow(line, true))}
                          </div>
                        </details>
                      );
                    })}
                  </>
                )}
                {(packingListView === "orders" ? packingOrderGroups.length : scanMatches.length) > packingPageSize && (
                  <button className="btn parcel-more" type="button" onClick={() => setPackingPageSize(packingPageSize + 24)}>
                    显示更多
                  </button>
                )}
              </div>
            </section>

            <section className="parcel-card panel" id="parcel-current" aria-label="当前小包">
              <div className="parcel-card-heading">
                <h3>{packingBox ? "小包 " + packingBox.box_no : "当前小包"}
                  {packingBox && <span className="parcel-heading-amount">{draftParcelAmount(packingBox)}</span>}
                </h3>
                {packingBox && <span className={"parcel-status" + (packingBox.packed ? " is-packed" : "")}>
                  {packingBox.packed ? "已完成" : "装箱中"}
                </span>}
              </div>
              <div className="parcel-feedback" role="status" aria-live="polite">
                <span>{packFeedback || (packingBox?.item_ids.length ? "本包明细可直接核对。" : "装入商品后，这里会显示本包明细。")}</span>
                {lastPack && <button type="button" className="btn" onClick={undoPackedQuantity}>撤销上次装入</button>}
                {canUndoRepack && savedRepackBackup?.moveSourceUid && (
                  <button type="button" className="btn" onClick={undoParcelRepack}>撤销上次移入</button>
                )}
              </div>
              {packingBox && (
                <>
                  <div className="parcel-current-summary">
                    <strong>{draftItems(packingBox).reduce((sum, item) => sum + item.qty, 0)} 件</strong>
                    <span className="muted">{packingBox.item_ids.length} 条明细
                      {" · 商品金额 " + draftParcelAmount(packingBox)}
                    </span>
                    <label>毛重 (kg)
                      <input aria-label="当前小包毛重 (kg)" type="number" min={0} step="0.001"
                        value={packingBox.gross_weight} placeholder="未称重"
                        onChange={(e) => updateDraftBox(activeParcelIndex, { gross_weight: e.target.value })} />
                    </label>
                  </div>
                  <div className="parcel-content-list">
                    {!packingBox.item_ids.length && <div className="empty">这个小包还没有商品</div>}
                    {packingBox.item_ids.map((id) => {
                      const line = stockById.get(id);
                      const qty = draftLineQty(packingBox, id);
                      return (
                        <div className="parcel-content-row" key={id}>
                          <ProductThumb src={line?.image_url} name={line?.name ?? "商品"} onPreview={line ? () => showProductImage(line) : undefined} />
                          <div className="parcel-product">
                            <strong>{line?.name || "明细 #" + id}</strong>
                            <small>{line ? (line.order_ref || "订单 #" + line.order_id) + " · 待装 " + Math.max(0, remaining(line)) + " 件" : "已不在库，请核对"}</small>
                            {line && !line.barcode?.trim() && (
                              <BarcodeInput value={line.barcode || ""} onSave={(barcode) => void onUpdateLine(line.id, { barcode })} />
                            )}
                          </div>
                          {line && !packingBox.packed ? (
                            <div className="parcel-qty-edit parcel-content-qty">
                              <QtyInput label={line.name + " 本包数量"} value={qty} onSave={(value) => updateDraftQuantity(activeParcelIndex, line, value)} />
                              <span>件</span>
                            </div>
                          ) : <strong className="parcel-content-qty">{qty} 件</strong>}
                          {!packingBox.packed && (
                            <button className="btn parcel-content-remove" type="button" aria-label={"移出 " + (line?.name || "明细 #" + id)}
                              onClick={() => removeDraftLine(activeParcelIndex, id)}>移出</button>
                          )}
                        </div>
                      );
                    })}
                  </div>
                  <details className="parcel-details">
                    <summary>尺寸、运单和备注</summary>
                    {renderParcelFields(packingBox, activeParcelIndex, false)}
                  </details>
                  <div className="parcel-actions">
                    <button type="button" className="btn" onClick={() => {
                      const box = packingBox;
                      const destination = Object.keys(box.origins ?? {}).length
                        ? "有来源的商品退回原小包，其余退回待装"
                        : "商品退回待装";
                      if (box.item_ids.length && !confirm("移除小包 " + box.box_no + "？" + destination + "。")) return;
                      returnParcelItems(box, draftItems(box), true, "移除小包");
                    }}>移除小包</button>
                    <button type="button" className={packingBox.packed ? "btn" : "btn btn-primary"}
                      disabled={!packingBox.item_ids.length}
                      onClick={() => {
                        if (!packingBox.packed && draftItems(packingBox).some(({ item_id, qty }) => {
                          const line = stockById.get(item_id);
                          return !line || !Number.isSafeInteger(qty) || qty < 1 || remaining(line) < 0;
                        })) {
                          setError("本包有库存已变化的商品，请核对数量后再完成");
                          return;
                        }
                        updateDraftBox(activeParcelIndex, { packed: !packingBox.packed });
                        setLastPack(null);
                        setPackFeedback("小包 " + packingBox.box_no + (packingBox.packed ? " 已重新打开" : " 已完成"));
                        setError("");
                      }}>
                      {packingBox.packed ? "重新打开小包" : "完成小包"}
                    </button>
                  </div>
                </>
              )}
            </section>
          </div>

          {!isParcelSource && <details className="panel parcel-bulk">
            <summary>按库存箱或订单批量装入</summary>
            <p className="muted">
              已合箱的订单按库存箱分组；勾选箱头可选中该箱全部在库行；点「展开」可再按单勾选。
            </p>
            <div className="item-pick">
              {stockLines.length === 0 ? (
                <div className="empty">没有可出库的在库货品</div>
              ) : outboundPickSections.boxed.length === 0 &&
                outboundPickSections.unboxed.length === 0 ? (
                <div className="empty">
                  {showAssignedOutboundPick
                    ? "没有可出库的在库货品"
                    : "已全部分配到下方箱子；勾选「显示已分配」可再查看"}
                </div>
              ) : (
                <>
                  {outboundPickSections.boxed.map(({ box, orderGroups }) => {
                    const boxSelectableIds = selectableLineIdsForStockBox(box);
                    const boxChecked =
                      boxSelectableIds.length > 0 &&
                      boxSelectableIds.every((id) =>
                        selectedStockIds.includes(id),
                      );
                    const boxAllAssigned = boxSelectableIds.length === 0;
                    const boxExpanded = expandedOutboundStockBoxIds.includes(
                      box.id,
                    );
                    return (
                      <div className="order-sub outbound-stock-box" key={`box-${box.id}`}>
                        <div className="order-sub-head">
                          <div className="order-sub-check">
                            <label className="order-check">
                              <input
                                type="checkbox"
                                disabled={boxAllAssigned}
                                checked={boxChecked || boxAllAssigned}
                                onChange={() => toggleStockBox(box)}
                              />
                            </label>
                            <button
                              type="button"
                              className="order-ref-btn"
                              onClick={() =>
                                toggleOutboundStockBoxExpanded(box.id)
                              }
                            >
                              库存箱 #{box.box_no}
                              {box.parent_box_no != null
                                ? ` · 子箱（主箱 #${box.parent_box_no}）`
                                : (box.child_boxes?.length ?? 0) > 0
                                  ? " · 主箱"
                                  : ""}
                            </button>
                            <span className="muted">
                              {" "}
                              · {orderGroups.length} 单 · {boxSelectableIds.length}{" "}
                              行可分
                            </span>
                            {box.note ? (
                              <span className="badge in_stock">{box.note}</span>
                            ) : null}
                          </div>
                          <button
                            type="button"
                            className="btn"
                            onClick={() =>
                              toggleOutboundStockBoxExpanded(box.id)
                            }
                          >
                            {boxExpanded ? "收起" : "展开"}
                          </button>
                        </div>
                        {boxExpanded &&
                          orderGroups.map(([orderId, group]) => {
                          const selectableIds = selectableLineIdsForOrder(orderId);
                          const orderChecked =
                            selectableIds.length > 0 &&
                            selectableIds.every((id) =>
                              selectedStockIds.includes(id),
                            );
                          const allAssigned = selectableIds.length === 0;
                          const expanded =
                            expandedOutboundOrderIds.includes(orderId);
                          const missingCount = group.lines.filter(
                            (line) => !(line.barcode || "").trim(),
                          ).length;
                          return (
                            <div className="order-sub outbound-box-order" key={orderId}>
                              <div className="order-sub-head">
                                <div className="order-sub-check">
                                  <label className="order-check">
                                    <input
                                      type="checkbox"
                                      disabled={allAssigned}
                                      checked={orderChecked || allAssigned}
                                      onChange={() =>
                                        toggleStockOrder(group.lines[0])
                                      }
                                    />
                                  </label>
                                  <button
                                    type="button"
                                    className="order-ref-btn mono"
                                    onClick={() =>
                                      toggleOutboundOrderExpanded(orderId)
                                    }
                                  >
                                    {group.orderRef}
                                  </button>
                                  <span className="muted">
                                    {" "}
                                    · {group.lines.length} 行
                                  </span>
                                  {missingCount > 0 && (
                                    <span className="badge warn-badge">
                                      {missingCount} 件无条码
                                    </span>
                                  )}
                                </div>
                                <button
                                  type="button"
                                  className="btn"
                                  onClick={() =>
                                    toggleOutboundOrderExpanded(orderId)
                                  }
                                >
                                  {expanded ? "收起" : "明细"}
                                </button>
                              </div>
                              {expanded &&
                                group.lines.map((line) => (
                                  <label
                                    key={line.id}
                                    className={
                                      assignedIds.has(line.id) &&
                                      !showAssignedOutboundPick
                                        ? "source-disabled"
                                        : ""
                                    }
                                  >
                                    <input
                                      type="checkbox"
                                      disabled={assignedIds.has(line.id)}
                                      checked={selectedStockIds.includes(line.id) && !assignedIds.has(line.id)}
                                      onChange={() => toggleStockLine(line.id)}
                                    />
                                    {line.image_url ? (
                                      <img
                                        className="thumb"
                                        src={line.image_url}
                                        alt=""
                                        referrerPolicy="no-referrer"
                                      />
                                    ) : (
                                      <span className="thumb placeholder" />
                                    )}
                                    <span>
                                      {line.name}
                                      <span className="muted">
                                        {" "}
                                        · 待装 {Math.max(0, remaining(line))} / 在库 {line.stock_qty ?? line.qty} 件
                                        {assignedIds.has(line.id)
                                          ? " · 已分箱"
                                          : ""}
                                        {!(line.barcode || "").trim()
                                          ? " · 无条码"
                                          : ""}
                                      </span>
                                    </span>
                                  </label>
                                ))}
                            </div>
                          );
                        })}
                      </div>
                    );
                  })}
                  {outboundPickSections.unboxed.map(([orderId, group]) => {
                    const selectableIds = selectableLineIdsForOrder(orderId);
                    const orderChecked =
                      selectableIds.length > 0 &&
                      selectableIds.every((id) => selectedStockIds.includes(id));
                    const allAssigned = selectableIds.length === 0;
                    const expanded = expandedOutboundOrderIds.includes(orderId);
                    const missingCount = group.lines.filter(
                      (line) => !(line.barcode || "").trim(),
                    ).length;
                    return (
                      <div className="order-sub" key={orderId}>
                        <div className="order-sub-head">
                          <div className="order-sub-check">
                            <label className="order-check">
                              <input
                                type="checkbox"
                                disabled={allAssigned}
                                checked={orderChecked || allAssigned}
                                onChange={() => toggleStockOrder(group.lines[0])}
                              />
                            </label>
                            <button
                              type="button"
                              className="order-ref-btn mono"
                              onClick={() => toggleOutboundOrderExpanded(orderId)}
                            >
                              {group.orderRef}
                            </button>
                            <span className="muted"> · {group.lines.length} 行</span>
                            {missingCount > 0 && (
                              <span className="badge warn-badge">
                                {missingCount} 件无条码
                              </span>
                            )}
                          </div>
                          <button
                            type="button"
                            className="btn"
                            onClick={() => toggleOutboundOrderExpanded(orderId)}
                          >
                            {expanded ? "收起" : "明细"}
                          </button>
                        </div>
                        {expanded &&
                          group.lines.map((line) => (
                            <label
                              key={line.id}
                              className={
                                assignedIds.has(line.id) &&
                                !showAssignedOutboundPick
                                  ? "source-disabled"
                                  : ""
                              }
                            >
                              <input
                                type="checkbox"
                                disabled={assignedIds.has(line.id)}
                                checked={selectedStockIds.includes(line.id) && !assignedIds.has(line.id)}
                                onChange={() => toggleStockLine(line.id)}
                              />
                              {line.image_url ? (
                                <img
                                  className="thumb"
                                  src={line.image_url}
                                  alt=""
                                  referrerPolicy="no-referrer"
                                />
                              ) : (
                                <span className="thumb placeholder" />
                              )}
                              <span>
                                {line.name}
                                <span className="muted">
                                  {" "}
                                  · 待装 {Math.max(0, remaining(line))} / 在库 {line.stock_qty ?? line.qty} 件
                                  {assignedIds.has(line.id) ? " · 已分箱" : ""}
                                  {!(line.barcode || "").trim() ? " · 无条码" : ""}
                                </span>
                              </span>
                            </label>
                          ))}
                      </div>
                    );
                  })}
                </>
              )}
            </div>
            <div className="toolbar">
              <button type="button" className="btn btn-primary" onClick={addDraftBox}>
                已选装入新包 ({selectedStockIds.length})
              </button>
              <button type="button" className="btn" disabled={!packingBox || packingBox.packed || !selectedStockIds.length}
                onClick={() => addSelectedToDraftBox(activeParcelIndex)}>已选装入当前小包</button>
              <button type="button" className="btn" onClick={applyStockBoxSuggestions}>
                按合箱建议分箱
              </button>
              <label className="inline-check">
                <input
                  type="checkbox"
                  checked={showAssignedOutboundPick}
                  onChange={(e) => setShowAssignedOutboundPick(e.target.checked)}
                />
                显示已分配
              </label>
            </div>

          </details>}
        </section>
      )}

      {tab === "outbound" && (
        <section className="parcel-workspace" aria-label="出库">
          <nav className="parcel-nav" aria-label="出库工作区">
            {([
              ["review", "核对出库"],
              ["history", "已有批次"],
            ] as const).map(([key, label]) => (
              <button type="button" key={key} className="btn" aria-pressed={outboundView === key}
                onClick={() => { setOutboundView(key); setError(""); }}>
                {label}{key === "review" && draftBoxes.length > 0 ? " (" + draftBoxes.length + ")" : ""}
              </button>
            ))}
          </nav>

          {outboundView === "review" && (
            <section className="panel parcel-review">
              <div className="parcel-card-heading">
                <h2>核对出库</h2>
                <span className="muted">{draftBoxes.length} 包 · {draftUnits} 件</span>
                <button type="button" className="btn" onClick={() => goToTab("packing")}>打开分包工作台</button>
              </div>
              {!draftBoxes.length && <div className="empty">请先在分包工作台装入商品</div>}
              {orderedDraftBoxes.map(({ box, index }) => (
                <details key={box.uid} className="parcel-details parcel-review-box">
                  <summary>
                    <strong>小包 {box.box_no}</strong>
                    <span>{draftItems(box).reduce((sum, item) => sum + item.qty, 0)} 件</span>
                    <span className={box.tracking_no.trim() ? "muted" : "warn-text"}>
                      {box.tracking_no.trim() || "待填写运单"}
                    </span>
                    <span className="muted">{box.gross_weight.trim() ? box.gross_weight + " kg" : "未称毛重"}</span>
                  </summary>
                  <ul className="parcel-review-products" aria-label={"小包 " + box.box_no + " 商品明细"}>
                    {draftItems(box).map(({ item_id, qty }) => {
                      const line = stockById.get(item_id);
                      return (
                        <li key={item_id}>
                          <ProductThumb src={line?.image_url} name={line?.name ?? "商品"} onPreview={line ? () => showProductImage(line) : undefined} />
                          <span className="parcel-product">
                            <strong>{line?.name ?? "明细 #" + item_id}<span className="item-quantity"> × {qty} 件</span></strong>
                            <small className="muted">{line ? (line.order_ref || "订单 #" + line.order_id) : "已不在库，请核对"}</small>
                          </span>
                        </li>
                      );
                    })}
                    {!box.item_ids.length && <li className="warn-text">空包，请回工作台调整</li>}
                  </ul>
                  {renderParcelFields(box, index, true)}
                  <button type="button" className="btn" onClick={() => {
                    setPackingBoxUid(box.uid);
                    goToTab("packing");
                  }}>去工作台调整</button>
                </details>
              ))}
              {draftMissingBarcodeLines.length > 0 && (
                <div className="warn-banner">
                  当前装箱中有 {draftMissingBarcodeLines.length} 行未登记条形码，创建批次前须补齐，或勾选特殊情况并备注。
                </div>
              )}
              <label className="inline-filter">
                批次备注
                <input
                  value={batchNote}
                  onChange={(e) => setBatchNote(e.target.value)}
                />
              </label>
              <div className="form-grid">
                <label>
                  运费汇率（国际）
                  <input
                    type="number"
                    min={0}
                    step="0.0001"
                    value={freightExchangeRate}
                    placeholder="可后补"
                    onChange={(e) => setFreightExchangeRate(e.target.value)}
                  />
                </label>
                <label>
                  运费单价（JPY）
                  <input
                    type="number"
                    min={0}
                    step="1"
                    value={freightUnitPrice}
                    placeholder="可后补"
                    onChange={(e) => setFreightUnitPrice(e.target.value)}
                  />
                </label>
                <label>
                  计费重量
                  <input
                    type="number"
                    min={0}
                    step="0.01"
                    value={chargeableWeight}
                    placeholder="可后补"
                    onChange={(e) => setChargeableWeight(e.target.value)}
                  />
                </label>
                <label>
                  发货日期
                  <input
                    type="date"
                    value={invoiceShipDate}
                    onChange={(e) => setInvoiceShipDate(e.target.value)}
                  />
                </label>
              </div>
              <label className="inline-check">
                <input
                  type="checkbox"
                  checked={outboundAllowMissingBarcode}
                  onChange={(e) => setOutboundAllowMissingBarcode(e.target.checked)}
                />
                特殊情况：允许无条形码出库
              </label>
              {outboundAllowMissingBarcode && (
                <label className="inline-filter">
                  特殊情况备注 *
                  <input
                    value={outboundMissingBarcodeNote}
                    placeholder="说明为何无条码仍出库"
                    onChange={(e) => setOutboundMissingBarcodeNote(e.target.value)}
                  />
                </label>
              )}
              <div className="toolbar">
                <button type="button" className="btn" onClick={() => void onExportDraftPacking()}>装箱明细 Excel</button>
                <button type="button" className="btn" disabled={!draftUnits} onClick={() => openGroceryExport()}>导出杂货模板</button>
                <button type="button" className="btn" onClick={() => exportParcelPlan()}>导出分箱方案</button>
                <button
                  type="button"
                  className="btn"
                  onClick={() => void onExportDraftInv()}
                >
                  导出 INV
                </button>
                <button
                  type="button"
                  className="btn"
                  onClick={() => void onExportDraftSf()}
                >
                  导出 SF
                </button>
                <button
                  type="button"
                  className="btn btn-primary"
                  onClick={() => void onCreateOutbound()}
                  disabled={!draftBoxes.length || outboundSubmitting}
                >
                  {outboundSubmitting ? "正在创建…" : "创建出库批次 (" + draftBoxes.length + " 包)"}
                </button>
              </div>
              <p className="muted">
                建议先核对分箱、包装尺寸与运单后导出 INV / SF，再创建出库批次；已创建批次也可随时导出。
              </p>

            </section>
          )}

          {outboundView === "history" && (
            <section className="panel parcel-history">
              <h2>已有出库批次</h2>
              {batches.length === 0 ? <div className="empty">暂无出库批次</div> : batches.map((batch) => (
                <article className="ship-card" key={batch.id}>
                  <header>
                    <div>
                      <strong>批次 #{batch.id}</strong>
                      <span className="muted">
                        {" "}
                        · {batch.box_count} 箱 · {batch.item_count} 行 ·{" "}
                        {formatDate(batch.created_at)}
                      </span>
                      <span className={`badge ${batch.payment_status}`}>
                        {PAYMENT_LABEL[batch.payment_status] || batch.payment_status}
                      </span>
                      {batch.note && <div>{batch.note}</div>}
                      <div className="muted">
                        货款CNY {moneyText(batch.goods_receivable_cny)} · 运费CNY{" "}
                        {moneyText(batch.freight_cny)} · 应收{" "}
                        {moneyText(batch.amount_receivable_cny)} · 已收{" "}
                        {moneyText(batch.amount_received_cny, "0")} · 未收{" "}
                        {moneyText(batch.amount_unreceived_cny)}
                      </div>
                    </div>
                    <div className="toolbar">
                      <button type="button" className="btn" onClick={() => void downloadOutboundPacking(batch.id).catch((err) => setError(errorText(err)))}>
                        装箱明细 Excel
                      </button>
                      <button type="button" className="btn" onClick={() => openGroceryExport(batch)}>导出杂货模板</button>
                      {meta?.is_shadow && (
                        <button type="button" className="btn" onClick={() => exportParcelPlan(batch)}>导出分箱方案</button>
                      )}
                      <button
                        type="button"
                        className="btn"
                        onClick={() => {
                          const incomplete = batch.boxes.find(
                            (box) =>
                              box.net_weight == null ||
                              box.gross_weight == null ||
                              box.length_cm == null ||
                              box.width_cm == null ||
                              box.height_cm == null,
                          );
                          if (incomplete) {
                            setError(
                              `导出 INV 前请先点「编辑批次」，填写第 ${incomplete.box_no} 箱净重、毛重与长宽高（cm）`,
                            );
                            return;
                          }
                          void downloadOutboundInv(batch.id).catch((err) =>
                            setError(errorText(err)),
                          );
                        }}
                      >
                        导出 INV
                      </button>
                      <button
                        type="button"
                        className="btn"
                        onClick={() =>
                          void downloadOutboundSf(batch.id).catch((err) =>
                            setError(errorText(err)),
                          )
                        }
                      >
                        导出 SF
                      </button>
                      <button
                        type="button"
                        className="btn"
                        onClick={() =>
                          void downloadOutboundFeeDetail(batch.id).catch((err) =>
                            setError(errorText(err)),
                          )
                        }
                      >
                        费用明细 Excel
                      </button>
                      {batch.boxes.every((box) => box.status === "shipped") && (
                        <button
                          type="button"
                          className="btn"
                          onClick={() =>
                            editingBatchId === batch.id
                              ? cancelEditBatch()
                              : startEditBatch(batch)
                          }
                        >
                          {editingBatchId === batch.id ? "取消编辑" : "编辑批次"}
                        </button>
                      )}
                      {batch.boxes.some((box) => box.status === "shipped") && (
                        <button
                          type="button"
                          className="btn btn-primary"
                          onClick={() => void onConfirmBatch(batch.id)}
                        >
                          确认整批签收
                        </button>
                      )}
                    </div>
                  </header>
                  {editingBatchId === batch.id ? (
                    <div className="batch-edit-panel">
                      <label className="full">
                        批次备注
                        <AutoGrowTextarea
                          className="box-note-textarea"
                          value={batchEditNote}
                          placeholder="批次备注"
                          onChange={setBatchEditNote}
                        />
                      </label>
                      <label>
                        发货日期
                        <input
                          type="date"
                          value={batchEditInvoiceShipDate}
                          onChange={(e) =>
                            setBatchEditInvoiceShipDate(e.target.value)
                          }
                        />
                      </label>
                      {batchEditBoxes.map((box, boxIndex) => (
                        <div className="box-card" key={`edit-${batch.id}-${boxIndex}`}>
                          <div className="form-grid">
                            <label>
                              箱号
                              <input
                                type="number"
                                min={1}
                                value={box.box_no}
                                onChange={(e) =>
                                  updateBatchEditBox(boxIndex, {
                                    box_no: Number(e.target.value) || 1,
                                  })
                                }
                              />
                            </label>
                            <CarrierSelect
                              value={box.carrier}
                              onChange={(value) =>
                                updateBatchEditBox(boxIndex, { carrier: value })
                              }
                            />
                            <label>
                              快递单号 *
                              <input
                                value={box.tracking_no}
                                onChange={(e) =>
                                  updateBatchEditBox(boxIndex, {
                                    tracking_no: e.target.value,
                                  })
                                }
                              />
                            </label>
                            <label>
                              运费 (JPY)
                              <input
                                type="number"
                                min={0}
                                step="1"
                                value={box.freight_jpy}
                                onChange={(e) =>
                                  updateBatchEditBox(boxIndex, {
                                    freight_jpy: e.target.value,
                                  })
                                }
                              />
                            </label>
                            <label>
                              净重 (kg)
                              <input
                                type="number"
                                min={0}
                                step="0.01"
                                value={box.net_weight}
                                onChange={(e) =>
                                  updateBatchEditBox(boxIndex, {
                                    net_weight: e.target.value,
                                  })
                                }
                              />
                            </label>
                            <label>
                              毛重 (kg)
                              <input
                                type="number"
                                min={0}
                                step="0.01"
                                value={box.gross_weight}
                                onChange={(e) =>
                                  updateBatchEditBox(boxIndex, {
                                    gross_weight: e.target.value,
                                  })
                                }
                              />
                            </label>
                            <label>
                              长 (cm)
                              <input
                                type="number"
                                min={0}
                                step="0.1"
                                value={box.length_cm}
                                onChange={(e) =>
                                  updateBatchEditBox(boxIndex, {
                                    length_cm: e.target.value,
                                  })
                                }
                              />
                            </label>
                            <label>
                              宽 (cm)
                              <input
                                type="number"
                                min={0}
                                step="0.1"
                                value={box.width_cm}
                                onChange={(e) =>
                                  updateBatchEditBox(boxIndex, {
                                    width_cm: e.target.value,
                                  })
                                }
                              />
                            </label>
                            <label>
                              高 (cm)
                              <input
                                type="number"
                                min={0}
                                step="0.1"
                                value={box.height_cm}
                                onChange={(e) =>
                                  updateBatchEditBox(boxIndex, {
                                    height_cm: e.target.value,
                                  })
                                }
                              />
                            </label>
                            <label className="full">
                              本箱备注
                              <AutoGrowTextarea
                                className="box-note-textarea"
                                value={box.note}
                                placeholder="本箱备注"
                                onChange={(note) =>
                                  updateBatchEditBox(boxIndex, { note })
                                }
                              />
                            </label>
                          </div>
                          {box.items.map((item) => (
                            <div className="order-line-compact" key={item.item_id}>
                              <span className="mono muted">{item.order_ref}</span>
                              <span className="ellipsis" title={item.name}>
                                {item.name}
                              </span>
                              <label className="inline-filter">
                                数量
                                <input
                                  type="number"
                                  min={1}
                                  value={item.qty}
                                  onChange={(e) =>
                                    updateBatchEditItemQty(
                                      boxIndex,
                                      item.item_id,
                                      e.target.value,
                                    )
                                  }
                                />
                              </label>
                              <button
                                type="button"
                                className="btn btn-danger"
                                onClick={() =>
                                  removeBatchEditItem(boxIndex, item.item_id)
                                }
                              >
                                移出
                              </button>
                            </div>
                          ))}
                        </div>
                      ))}
                      <div className="toolbar">
                        <button
                          type="button"
                          className="btn btn-primary"
                          disabled={batchEditBusy}
                          onClick={() => void onSaveEditBatch()}
                        >
                          {batchEditBusy ? "保存中…" : "保存批次修改"}
                        </button>
                        <button
                          type="button"
                          className="btn"
                          disabled={batchEditBusy}
                          onClick={cancelEditBatch}
                        >
                          取消
                        </button>
                      </div>
                      <p className="muted">
                        移出的商品会回到在库；减少的数量也会回到在库。已签收批次不可编辑。
                      </p>
                    </div>
                  ) : null}
                  <form
                    className="form-grid"
                    onSubmit={(e) => {
                      e.preventDefault();
                      void onSaveBatchFreight(batch, e.currentTarget);
                    }}
                  >
                    <label>
                      运费汇率
                      <input
                        name="freight_rate"
                        type="number"
                        min={0}
                        step="0.0001"
                        defaultValue={batch.freight_exchange_rate ?? ""}
                      />
                    </label>
                    <label>
                      运费单价JPY
                      <input
                        name="freight_unit"
                        type="number"
                        min={0}
                        step="1"
                        defaultValue={batch.freight_unit_price_jpy ?? ""}
                      />
                    </label>
                    <label>
                      计费重量
                      <input
                        name="freight_weight"
                        type="number"
                        min={0}
                        step="0.01"
                        defaultValue={batch.chargeable_weight ?? ""}
                      />
                    </label>
                    <label className="full">
                      <button type="submit" className="btn">
                        保存国际运费
                      </button>
                    </label>
                  </form>
                  <div className="toolbar">
                    <label className="inline-filter">
                      已收款（CNY）
                      <input
                        type="number"
                        min={0}
                        step="0.01"
                        value={batchReceivedDraft[batch.id] ?? "0"}
                        onChange={(e) =>
                          setBatchReceivedDraft((current) => ({
                            ...current,
                            [batch.id]: e.target.value,
                          }))
                        }
                      />
                    </label>
                    <button
                      type="button"
                      className="btn btn-primary"
                      onClick={() => void onSaveBatchReceived(batch)}
                    >
                      登记收款
                    </button>
                  </div>
                  {batch.boxes.map((box) => (
                    <div className="box-card" key={box.id}>
                      <strong>箱 {box.box_no}</strong> · {CARRIER_LABEL[box.carrier]} · <span className="mono">{box.tracking_no}</span>
                      {box.freight_jpy != null ? ` · 运费JPY ${moneyText(box.freight_jpy)}` : ""}
                      {" · "}
                      <span className={`badge ${box.status === "delivered" ? "delivered" : "outbound_shipped"}`}>{box.status === "delivered" ? "已签收" : "运输中"}</span>
                      {box.note ? (
                        <div className="muted box-note-display">{box.note}</div>
                      ) : null}
                      <OrderGroups groups={box.order_groups} fallback={box.items} />
                    </div>
                  ))}
                </article>
              ))}
            </section>
          )}
        </section>
      )}

      {/* ============================================================
          FEATURE: ACTION_LOG
          [功能] 操作日志列表（撤回在页头）
          [前端 API] fetchActionLogs / undoActionLog
          [后端] /api/action-logs*
          [代码索引] docs/CODE_INDEX.md#feature-action_log
          ============================================================ */}
      {tab === "logs" && (
        <section className="panel">
          <p className="muted">仅可撤回最近一步且尚未被后续状态变更影响的操作。</p>
          {visibleLogs.length === 0 ? <div className="empty">暂无操作日志</div> : (
            <div className="table-wrap"><table><thead><tr><th>时间</th><th>操作</th><th>流转</th><th>状态</th><th /></tr></thead><tbody>
              {visibleLogs.map((log) => {
                const canUndo = !log.draft && log.undoable && latestLog?.id === log.id;
                return (
                  <tr key={log.id}>
                    <td className="muted">{formatDate(log.created_at)}</td>
                    <td>{log.summary}{!log.draft && log.actor_user_id != null ? ` · #${log.actor_user_id}` : ""}</td>
                    <td>{log.flow_from && log.flow_to ? log.flow_from + " → " + log.flow_to : "—"}</td>
                    <td>{log.draft ? <span className="badge">本机草稿</span> :
                      log.undone_at ? <span className="badge cancelled">已撤回</span> :
                      canUndo ? <span className="badge in_stock">可撤回</span> : "—"}</td>
                    <td>{canUndo && <button type="button" className="btn" disabled={undoBusy}
                      onClick={() => void onUndo(log.id)}>撤回</button>}</td>
                  </tr>
                );
              })}
            </tbody></table></div>
          )}
        </section>
      )}

      {/* ============================================================
          FEATURE: USER_MANAGEMENT
          [功能] 管理员创建/启用/停用账号
          [前端 API] fetchUsers / createUser / setUserActive
          [后端] GET|POST /api/users  PATCH /api/users/{id}/active
          [代码索引] docs/CODE_INDEX.md#feature-user_management
          ============================================================ */}
      {tab === "users" && authUser?.role === "admin" && (
        <section className="panel">
          <h3>用户管理</h3>
          <form
            className="auth-form"
            onSubmit={(e) => {
              e.preventDefault();
              void (async () => {
                try {
                  await createUser({
                    email: newUserEmail.trim(),
                    password: newUserPassword,
                    role: newUserRole,
                    display_name: newUserName.trim(),
                  });
                  setNewUserEmail("");
                  setNewUserPassword("");
                  setNewUserName("");
                  setUsers(await fetchUsers());
                  setMessage("用户已创建");
                } catch (err) {
                  setError(errorText(err));
                }
              })();
            }}
          >
            <label>
              邮箱
              <input
                type="email"
                value={newUserEmail}
                onChange={(e) => setNewUserEmail(e.target.value)}
                required
              />
            </label>
            <label>
              密码
              <input
                type="password"
                value={newUserPassword}
                onChange={(e) => setNewUserPassword(e.target.value)}
                required
                minLength={8}
              />
            </label>
            <label>
              昵称
              <input
                value={newUserName}
                onChange={(e) => setNewUserName(e.target.value)}
              />
            </label>
            <label>
              角色
              <select
                value={newUserRole}
                onChange={(e) => setNewUserRole(e.target.value as UserRole)}
              >
                <option value="admin">admin</option>
                <option value="warehouse">warehouse</option>
                <option value="finance">finance</option>
                <option value="customer">customer</option>
              </select>
            </label>
            <button type="submit" className="btn primary">
              创建用户
            </button>
          </form>
          <div className="table-wrap" style={{ marginTop: "1rem" }}>
            <table>
              <thead>
                <tr>
                  <th>ID</th>
                  <th>邮箱</th>
                  <th>角色</th>
                  <th>状态</th>
                  <th />
                </tr>
              </thead>
              <tbody>
                {users.map((u) => (
                  <tr key={u.id}>
                    <td>{u.id}</td>
                    <td>
                      {u.display_name || "—"}
                      <div className="muted">{u.email}</div>
                    </td>
                    <td>{u.role}</td>
                    <td>{u.is_active ? "启用" : "停用"}</td>
                    <td>
                      <button
                        type="button"
                        className="btn"
                        onClick={() => {
                          void setUserActive(u.id, !u.is_active)
                            .then(() => fetchUsers())
                            .then(setUsers)
                            .catch((err) => setError(errorText(err)));
                        }}
                      >
                        {u.is_active ? "停用" : "启用"}
                      </button>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </section>
      )}
    </div>
  );
}

function OrderCard({
  order,
  selected,
  expanded,
  onToggleSelect,
  onToggleExpand,
  onEnsureExpanded,
  onBarcode,
  onQty,
  onProductKind,
  onCancelLine,
  onShippingFee,
  onExchangeRate,
  onOrderRef,
  productKinds,
}: {
  order: Order;
  selected: boolean;
  expanded: boolean;
  onToggleSelect: () => void;
  onToggleExpand: () => void;
  onEnsureExpanded: () => void;
  onBarcode: (id: number, value: string) => void;
  onQty: (id: number, qty: number) => void;
  onProductKind: (id: number, product_kind: string) => void;
  onCancelLine: (id: number) => void;
  onShippingFee: (fee: number | null) => void;
  onExchangeRate: (rate: number | null) => void;
  onOrderRef: (orderRef: string) => void;
  productKinds: string[];
}) {
  const [editing, setEditing] = useState(false);
  const [feeDraft, setFeeDraft] = useState(
    order.shipping_fee != null ? String(order.shipping_fee) : "0",
  );
  const [rateDraft, setRateDraft] = useState(
    order.exchange_rate != null ? String(order.exchange_rate) : "",
  );
  const [refDraft, setRefDraft] = useState(order.order_ref || "");
  useEffect(() => {
    setFeeDraft(order.shipping_fee != null ? String(order.shipping_fee) : "0");
  }, [order.shipping_fee]);
  useEffect(() => {
    setRateDraft(order.exchange_rate != null ? String(order.exchange_rate) : "");
  }, [order.exchange_rate]);
  useEffect(() => {
    setRefDraft(order.order_ref || "");
  }, [order.order_ref]);

  const ipSummary = (() => {
    const ips: string[] = [];
    const seen = new Set<string>();
    for (const line of order.lines) {
      const ip = (line.ip || "").trim();
      if (!ip || seen.has(ip)) continue;
      seen.add(ip);
      ips.push(ip);
    }
    return ips;
  })();

  function commitFee() {
    const text = feeDraft.trim();
    const next = text === "" ? 0 : Number(text);
    const normalized = Number.isNaN(next) ? 0 : Math.max(0, next);
    const prev = order.shipping_fee ?? 0;
    if (normalized !== prev) onShippingFee(normalized);
  }

  function commitRate() {
    const text = rateDraft.trim();
    if (!text) {
      if (order.exchange_rate != null) onExchangeRate(null);
      return;
    }
    const next = Number(text);
    if (Number.isNaN(next) || next <= 0) return;
    if (next !== order.exchange_rate) onExchangeRate(next);
  }

  function commitOrderRef() {
    const next = refDraft.trim();
    if (next !== (order.order_ref || "")) onOrderRef(next);
  }

  function startEditing() {
    setRefDraft(order.order_ref || "");
    setFeeDraft(
      order.shipping_fee != null ? String(order.shipping_fee) : "0",
    );
    setRateDraft(
      order.exchange_rate != null ? String(order.exchange_rate) : "",
    );
    setEditing(true);
    onEnsureExpanded();
  }

  function finishEditing() {
    commitOrderRef();
    commitFee();
    commitRate();
    setEditing(false);
  }

  return (
    <article
      className={`order-row${selected ? " selected" : ""}${editing ? " editing" : ""}`}
    >
      <div className="order-row-main">
        <label className="order-check">
          <input type="checkbox" checked={selected} onChange={onToggleSelect} />
        </label>
        <div className="order-cell-ref order-ref-with-thumb">
          {(() => {
            const preview =
              order.lines.find((line) => (line.image_url || "").trim())?.image_url ||
              order.order_image_url ||
              "";
            return preview ? (
              <img
                className="order-preview"
                src={preview}
                alt=""
                referrerPolicy="no-referrer"
              />
            ) : (
              <span className="order-preview placeholder" />
            );
          })()}
          {editing ? (
          <label className="order-ref-inline">
            <input
              className="mono"
              value={refDraft}
              placeholder={`#${order.id}`}
              onClick={(e) => e.stopPropagation()}
              onChange={(e) => setRefDraft(e.target.value)}
              onBlur={commitOrderRef}
              onKeyDown={(e) => {
                if (e.key === "Enter") {
                  e.preventDefault();
                  (e.target as HTMLInputElement).blur();
                }
              }}
            />
          </label>
        ) : (
          <button
            type="button"
            className="order-ref-btn mono"
            onClick={onToggleExpand}
          >
            {order.order_ref || `#${order.id}`}
          </button>
        )}
        </div>
        <span className={`badge ${order.status} order-cell-status`}>
          {STATUS_LABEL[order.status]}
        </span>
        <span className="ellipsis order-cell-shop" title={order.shop || ""}>
          {order.shop || "—"}
        </span>
        <span
          className="ellipsis order-cell-ip"
          title={ipSummary.join(" / ") || "—"}
        >
          {ipSummary.length ? ipSummary.join(" / ") : "—"}
          <span className="muted">
            {" "}
            · {order.line_count}行/{order.total_qty}件
          </span>
        </span>
        {editing ? (
          <label className="order-fee-inline order-cell-rate">
            <input
              type="number"
              min={0}
              step="0.0001"
              value={rateDraft}
              placeholder="—"
              onClick={(e) => e.stopPropagation()}
              onChange={(e) => setRateDraft(e.target.value)}
              onBlur={commitRate}
            />
          </label>
        ) : (
          <span className="order-cell-rate">
            {order.exchange_rate != null ? order.exchange_rate : "—"}
          </span>
        )}
        <span className="order-cell-goods">
          {order.goods_total != null ? order.goods_total : "—"}
          {order.goods_total_cny != null && (
            <span className="muted block-mini">¥{order.goods_total_cny}</span>
          )}
        </span>
        {editing ? (
          <label className="order-fee-inline order-cell-fee">
            <input
              type="number"
              min={0}
              step="1"
              value={feeDraft}
              placeholder="—"
              onClick={(e) => e.stopPropagation()}
              onChange={(e) => setFeeDraft(e.target.value)}
              onBlur={commitFee}
            />
          </label>
        ) : (
          <span className="order-cell-fee">
            {order.shipping_fee != null ? order.shipping_fee : 0}
            {order.shipping_fee_cny != null && (
              <span className="muted block-mini">¥{order.shipping_fee_cny}</span>
            )}
          </span>
        )}
        <span className="strong order-cell-total">
          {order.order_total != null ? order.order_total : "—"}
          {order.order_total_cny != null && (
            <span className="muted block-mini">¥{order.order_total_cny}</span>
          )}
        </span>
        <span className="ellipsis order-cell-ship">
          {order.expected_ship_at
            ? formatExpectedShip(order.expected_ship_at, order.expected_ship_period)
            : "—"}
        </span>
        <span className="order-row-actions">
          {editing ? (
            <button type="button" className="btn btn-primary" onClick={finishEditing}>
              完成
            </button>
          ) : (
            <button type="button" className="btn" onClick={startEditing}>
              编辑
            </button>
          )}
          <button type="button" className="btn" onClick={onToggleExpand}>
            {expanded ? "收起" : "明细"}
          </button>
        </span>
      </div>
      {expanded && (
        <div className="order-row-detail">
          <div className="order-detail-meta">
            {order.order_image_url && (
              <a href={order.order_image_url} target="_blank" rel="noreferrer" className="order-shot-mini-link">
                <img className="order-shot-mini" src={order.order_image_url} alt="订单截图" referrerPolicy="no-referrer" />
              </a>
            )}
            {order.note && <span className="muted">备注：{order.note}</span>}
            {!editing && (
              <span className="muted">点「编辑」后可改订单号 / 汇率 / 运费 / 数量 / 条码</span>
            )}
          </div>
          {order.lines.map((line) => (
            <div className="order-line-compact" key={line.id}>
              {line.image_url ? (
                <img src={line.image_url} className="thumb-sm" alt="" referrerPolicy="no-referrer" />
              ) : (
                <span className="thumb-sm placeholder" />
              )}
              <span
                className="line-name-cell"
                title={
                  line.product_kind
                    ? `${line.product_kind} · ${line.name}`
                    : line.name
                }
              >
                <KindSelect
                  value={line.product_kind || ""}
                  options={productKinds}
                  onSave={(product_kind) => onProductKind(line.id, product_kind)}
                />
                <span className="ellipsis">{line.name}</span>
              </span>
              {editing ? (
                <QtyInput value={line.qty} onSave={(qty) => onQty(line.id, qty)} />
              ) : (
                <span className="item-quantity">× {line.qty}</span>
              )}
              <span>{line.unit_cost != null ? `¥${line.unit_cost}` : "—"}</span>
              <span className="ellipsis">{line.ip || "—"}</span>
              <span className={`badge ${line.status}`}>{STATUS_LABEL[line.status]}</span>
              <BarcodeInput
                value={line.barcode || ""}
                editable={editing}
                onSave={(value) => onBarcode(line.id, value)}
              />
              {line.source_url ? (
                <a className="link" href={line.source_url} target="_blank" rel="noreferrer">链接</a>
              ) : (
                <span />
              )}
              {editing &&
              line.status !== "cancelled" &&
              line.status !== "delivered" ? (
                <button type="button" className="btn btn-danger" onClick={() => onCancelLine(line.id)}>
                  取消行
                </button>
              ) : (
                <span />
              )}
            </div>
          ))}
        </div>
      )}
    </article>
  );
}

function CarrierSelect({
  value,
  onChange,
}: {
  value: Carrier;
  onChange: (value: Carrier) => void;
}) {
  return (
    <label>
      承运商
      <select value={value} onChange={(e) => onChange(e.target.value as Carrier)}>
        <option value="yamato">Yamato</option>
        <option value="sagawa">佐川急便</option>
        <option value="other">其他</option>
      </select>
    </label>
  );
}

function KindSelect({
  value,
  options,
  onSave,
}: {
  value: string;
  options: string[];
  onSave: (kind: string) => void;
}) {
  const choices = useMemo(() => {
    const set = new Set(options);
    if (value && !set.has(value)) set.add(value);
    return Array.from(set);
  }, [options, value]);

  return (
    <select
      className="kind-select"
      title="商品种类"
      value={value}
      onClick={(e) => e.stopPropagation()}
      onChange={(e) => {
        const next = e.target.value;
        if (next !== value) onSave(next);
      }}
    >
      <option value="">种类</option>
      {choices.map((kind) => (
        <option key={kind} value={kind}>
          {kind}
        </option>
      ))}
    </select>
  );
}

function QtyInput({
  value,
  onSave,
  label,
}: {
  value: number;
  onSave: (qty: number) => boolean | void;
  label?: string;
}) {
  const [draft, setDraft] = useState(String(value));
  useEffect(() => setDraft(String(value)), [value]);
  return (
    <input
      className="cell-qty"
      aria-label={label}
      type="number"
      min={1}
      step={1}
      value={draft}
      onChange={(e) => setDraft(e.target.value)}
      onBlur={() => {
        const next = label ? Number(draft) : Math.max(1, Math.floor(Number(draft) || 1));
        const accepted = next === value || onSave(next) !== false;
        setDraft(String(accepted ? next : value));
      }}
      onKeyDown={(e) => {
        if (e.key === "Enter") {
          e.preventDefault();
          (e.target as HTMLInputElement).blur();
        }
      }}
    />
  );
}

function BarcodeInput({
  value,
  onSave,
  editable = true,
}: {
  value: string;
  onSave: (value: string) => void;
  editable?: boolean;
}) {
  const [draft, setDraft] = useState(value);
  useEffect(() => setDraft(value), [value]);
  return (
    <input
      className={`cell-barcode${editable ? "" : " readonly"}`}
      placeholder={editable ? "到货后补条形码" : "—"}
      value={draft}
      readOnly={!editable}
      disabled={!editable}
      onChange={(e) => {
        if (!editable) return;
        setDraft(e.target.value);
      }}
      onBlur={() => {
        if (!editable) return;
        if (draft.trim() !== value) onSave(draft.trim());
      }}
    />
  );
}

function ProductThumb({
  src,
  name,
  onPreview,
}: {
  src?: string | null;
  name: string;
  onPreview?: () => void;
}) {
  const [failedSrc, setFailedSrc] = useState<string | null>(null);
  if (!src || failedSrc === src) {
    return <span className="product-thumb product-thumb-empty" aria-label="暂无图片">无图</span>;
  }
  const image = <img src={src} alt="" loading="lazy" decoding="async" referrerPolicy="no-referrer"
    onError={() => setFailedSrc(src)} />;
  return onPreview ? (
    <button type="button" className="product-thumb" onClick={onPreview}
      aria-label={"查看 " + name + " 的图片"}>{image}</button>
  ) : <span className="product-thumb">{image}</span>;
}

function OrderGroups({
  groups,
  fallback,
  barcode,
}: {
  groups?: { order_id: number | null; order_ref: string; items: Shipment["items"] }[];
  fallback: Shipment["items"];
  barcode?: (id: number, value: string) => void;
}) {
  const normalized = groups?.length
    ? groups
    : [{ order_id: null, order_ref: "未分组订单", items: fallback }];
  return (
    <>
      {normalized.map((group, index) => (
        <div className="order-sub" key={`${group.order_id ?? "none"}-${index}`}>
          <strong>{group.order_ref || "无订单号"}</strong>
          <ul className={barcode ? "ship-items" : undefined}>
            {group.items.map((item) => (
              <li key={item.id}>
                <span>{item.name}<span className="item-quantity"> × {item.qty} 件</span>
                  <span className="muted"> · {item.shop || "无店铺"}</span>
                </span>
                {barcode && <BarcodeInput value={item.barcode || ""} onSave={(value) => barcode(item.id, value)} />}
              </li>
            ))}
          </ul>
        </div>
      ))}
    </>
  );
}
