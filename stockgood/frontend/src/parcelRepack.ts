// FEATURE: OUTBOUND_BATCH

export const DEFAULT_PARCEL_LIMIT_JPY = 45000;

type RepackSource = {
  uid: string;
  box_no: number;
  item_ids: readonly number[];
  quantities?: Readonly<Record<number, number>>;
};

type RepackLine = {
  id: number;
  name: string;
  order_ref: string;
  qty: number;
  stock_qty?: number | null;
  unit_cost: number | null;
  product_kind?: string | null;
};

type RepackItem = {
  id: number;
  name: string;
  orderRef: string;
  qty: number;
  unitCents: number | null;
};

type PricedRepackItem = RepackItem & { unitCents: number };

type RepackParcel = {
  boxNo: number;
  pieces: number;
  goodsCents: number;
  items: PricedRepackItem[];
};

type RepackGroup = {
  sourceUid: string;
  sourceNo: number;
  originalPieces: number;
  originalGoodsCents: number | null;
  returned: RepackItem[];
  parcels: RepackParcel[];
};

export type ParcelRepackOptions = {
  limitJpy: number;
  excludePlush: boolean;
  sourceUid?: string;
  reservedBoxNo?: number;
};

export type ParcelRepackPlan = {
  groups: RepackGroup[];
  beforeCount: number;
  afterCount: number;
  returnedPieces: number;
};

// Guard against an accidentally tiny cap creating a preview the browser can't render.
const MAX_AFFECTED_PARCELS = 2000;

function priceCents(price: number | null): number | null {
  if (price == null || price < 0) return null;
  const cents = Math.round(price * 100);
  return Number.isSafeInteger(cents) && cents / 100 === price ? cents : null;
}

function isPlush(line: RepackLine) {
  const kind = line.product_kind?.normalize("NFKC").trim();
  return /^(玩偶|毛绒|毛絨|毛绒玩具|毛絨玩具|ぬいぐるみ|ぬい|ぬいマス|マスコット|プラッシュ|plush(?: toys?)?)$/i.test(kind ?? "") ||
    (!kind && /ぬいぐるみ|ぬいマス|毛[绒絨]|\bplush\b/i.test(line.name.normalize("NFKC")));
}

function sumGoodsCents(items: readonly RepackItem[]) {
  let total = 0;
  for (const item of items) {
    if (item.unitCents == null) return null;
    total += item.unitCents * item.qty;
    if (!Number.isSafeInteger(total)) return null;
  }
  return total;
}

function addPieces(parcel: RepackParcel, item: PricedRepackItem, qty: number) {
  parcel.items.push({ ...item, qty });
  parcel.pieces += qty;
  parcel.goodsCents += item.unitCents * qty;
}

function splitByAmount(
  items: PricedRepackItem[],
  capCents: number,
  maxParcels: number,
) {
  const parcels: RepackParcel[] = [];
  const sorted = [...items].sort((a, b) => b.unitCents - a.unitCents || b.id - a.id);
  for (const item of sorted) {
    const unit = item.unitCents;
    let remaining = item.qty;
    // First fit in descending price order. Move identical pieces together where they fit.
    for (const parcel of parcels) {
      const qty = unit === 0 ? remaining : Math.min(remaining, Math.floor((capCents - parcel.goodsCents) / unit));
      if (qty > 0) addPieces(parcel, item, qty);
      remaining -= qty;
      if (!remaining) break;
    }
    while (remaining > 0) {
      if (parcels.length >= maxParcels) {
        throw new Error("本次预览超过 " + MAX_AFFECTED_PARCELS + " 包, 请提高金额上限或分次拆分。");
      }
      const qty = unit === 0 ? remaining : Math.min(remaining, Math.floor(capCents / unit));
      const parcel: RepackParcel = { boxNo: 0, pieces: 0, goodsCents: 0, items: [] };
      addPieces(parcel, item, qty);
      parcels.push(parcel);
      remaining -= qty;
    }
  }
  return parcels.sort((a, b) => b.pieces - a.pieces || b.goodsCents - a.goodsCents);
}

export function planParcelRepack(
  boxes: readonly RepackSource[],
  lines: ReadonlyMap<number, RepackLine>,
  { limitJpy, excludePlush, sourceUid, reservedBoxNo = 0 }: ParcelRepackOptions,
): ParcelRepackPlan {
  const capCents = limitJpy * 100;
  if (!Number.isSafeInteger(limitJpy) || capCents <= 0 || !Number.isSafeInteger(capCents)) {
    throw new Error("每包金额上限须为正整数日元。");
  }
  const targets = boxes.filter((box) => box.item_ids.length && (sourceUid == null || sourceUid === box.uid));
  if (!targets.length) throw new Error("所选范围没有已装入草稿的商品。");

  const numbers = new Set<number>();
  const uids = new Set<string>();
  let nextBoxNo = reservedBoxNo;
  for (const box of boxes) {
    if (!Number.isSafeInteger(box.box_no) || box.box_no < 1 || numbers.has(box.box_no) || uids.has(box.uid)) {
      throw new Error("草稿有无效或重复的小包编号, 请先核对。");
    }
    numbers.add(box.box_no);
    uids.add(box.uid);
    nextBoxNo = Math.max(nextBoxNo, box.box_no);
  }

  const targetIds = new Set(targets.flatMap((box) => box.item_ids));
  const assigned = new Map<number, number>();
  const allocations = new Map<string, RepackItem[]>();
  for (const box of boxes) {
    const items: RepackItem[] = [];
    const seen = new Set<number>();
    for (const id of box.item_ids) {
      if (!targetIds.has(id)) continue;
      const line = lines.get(id);
      const inStock = line?.stock_qty ?? line?.qty;
      const qty = box.quantities?.[id] ?? inStock;
      if (!line || qty == null || inStock == null || !Number.isSafeInteger(qty) || qty < 1 ||
          !Number.isSafeInteger(inStock) || seen.has(id)) {
        throw new Error("小包 " + box.box_no + " 的商品「" + (line?.name ?? "#" + id) + "」数量异常或已不在库。");
      }
      seen.add(id);
      const total = (assigned.get(id) ?? 0) + qty;
      if (total > inStock) {
        throw new Error("「" + line.name + "」已装总数超过在库数量, 请先核对。");
      }
      assigned.set(id, total);
      items.push({ id, name: line.name, orderRef: line.order_ref, qty, unitCents: priceCents(line.unit_cost) });
    }
    allocations.set(box.uid, items);
  }

  const groups: RepackGroup[] = [];
  let afterCount = boxes.length;
  let affectedParcels = 0;
  let returnedPieces = 0;
  for (const box of targets) {
    const items = allocations.get(box.uid)!;
    const returned: RepackItem[] = [];
    const included: PricedRepackItem[] = [];
    for (const item of items) {
      if (excludePlush && isPlush(lines.get(item.id)!)) {
        returned.push(item);
        continue;
      }
      if (item.unitCents == null) {
        throw new Error("小包 " + box.box_no + " 的「" + item.name + "」没有有效单价, 请核对日元单价 (最多两位小数)。");
      }
      if (item.unitCents > capCents) {
        throw new Error("小包 " + box.box_no + " 的「" + item.name + "」单件已超过上限, 无法按件拆分。");
      }
      included.push({ ...item, unitCents: item.unitCents });
    }
    const goodsCents = sumGoodsCents(included);
    const originalPieces = items.reduce((sum, item) => sum + item.qty, 0);
    if (goodsCents == null || !Number.isSafeInteger(originalPieces)) {
      throw new Error("小包 " + box.box_no + " 的总金额或件数过大, 请核对明细。");
    }
    if (!returned.length && goodsCents <= capCents) continue;

    const parcels = splitByAmount(included, capCents, MAX_AFFECTED_PARCELS - affectedParcels);
    for (const [index, parcel] of parcels.entries()) {
      parcel.boxNo = index === 0 ? box.box_no : ++nextBoxNo;
      if (!Number.isSafeInteger(parcel.boxNo)) throw new Error("无法分配新小包编号, 请核对现有编号。");
    }
    groups.push({
      sourceUid: box.uid,
      sourceNo: box.box_no,
      originalPieces,
      originalGoodsCents: sumGoodsCents(items),
      returned,
      parcels,
    });
    afterCount += parcels.length - 1;
    affectedParcels += parcels.length;
    returnedPieces += returned.reduce((sum, item) => sum + item.qty, 0);
  }

  return { groups, beforeCount: boxes.length, afterCount, returnedPieces };
}
