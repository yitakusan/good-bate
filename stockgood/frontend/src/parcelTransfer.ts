// FEATURE: OUTBOUND_BATCH

type ParcelItemCount = { item_id: number; qty: number };

export type ParcelOrigin = { uid: string; boxNo: number };
type ParcelLot = { qty: number; trail: ParcelOrigin[] };
export type ParcelOrigins = Record<number, ParcelLot[]>;

// Tracked pieces are taken newest first. Any untracked remainder came from
// stock or a draft that predates origin tracking.
export function takeParcelLots(origins: ParcelOrigins, id: number, qty: number) {
  const kept = [...(origins[id] ?? [])];
  const removed: ParcelLot[] = [];
  let needed = qty;
  while (needed > 0 && kept.length) {
    const lot = kept.pop()!;
    const taken = Math.min(needed, lot.qty);
    removed.push({ ...lot, qty: taken });
    if (taken < lot.qty) kept.push({ ...lot, qty: lot.qty - taken });
    needed -= taken;
  }
  if (needed > 0) removed.push({ qty: needed, trail: [] });
  if (kept.length) origins[id] = kept;
  else delete origins[id];
  return removed.reverse();
}

export function moveParcelOrigins(
  from: ParcelOrigins,
  to: ParcelOrigins,
  items: readonly ParcelItemCount[],
  via?: ParcelOrigin,
) {
  for (const { item_id, qty } of items) {
    const moved = takeParcelLots(from, item_id, qty);
    const tracked = via
      ? moved.map((lot) => ({ ...lot, trail: [...lot.trail, via] }))
      : moved.filter((lot) => lot.trail.length);
    if (tracked.length) to[item_id] = [...(to[item_id] ?? []), ...tracked];
  }
}

export function validateParcelOrigins(origins: ParcelOrigins, uid: string, items: readonly ParcelItemCount[]) {
  const counts = itemCounts(items);
  for (const [key, lots] of Object.entries(origins)) {
    const available = counts.get(Number(key));
    if (!available || String(Number(key)) !== key || !Array.isArray(lots) || !lots.length ||
        lots.some((lot) => !lot || !Number.isSafeInteger(lot.qty) || lot.qty < 1 ||
          !Array.isArray(lot.trail) || !lot.trail.length || lot.trail[lot.trail.length - 1]?.uid === uid ||
          lot.trail.some((origin) => !origin || typeof origin.uid !== "string" || !origin.uid ||
            !Number.isSafeInteger(origin.boxNo) || origin.boxNo < 1)) ||
        lots.reduce((sum, lot) => sum + lot.qty, 0) > available) {
      throw new Error("小包来源记录与装入件数不符，请核对分箱方案。");
    }
  }
}

type ParcelContents = {
  uid: string;
  packed?: boolean;
  items: readonly ParcelItemCount[];
};

function itemCounts(items: readonly ParcelItemCount[]) {
  const counts = new Map<number, number>();
  for (const { item_id, qty } of items) {
    if (!Number.isSafeInteger(item_id) || item_id < 1 || !Number.isSafeInteger(qty) || qty < 1 || counts.has(item_id)) {
      throw new Error("小包明细的数量或编号异常, 请先核对。");
    }
    counts.set(item_id, qty);
  }
  return counts;
}

export function transferParcelItems(
  from: ParcelContents,
  to: ParcelContents,
  itemsToMove: readonly ParcelItemCount[],
) {
  if (from.uid === to.uid || to.packed) throw new Error("请选择另一个未完成的小包。");
  if (!itemsToMove.length) throw new Error("请选择要移入的商品。");

  const source = itemCounts(from.items);
  const target = itemCounts(to.items);
  for (const [id, qty] of itemCounts(itemsToMove)) {
    const available = source.get(id) ?? 0;
    if (qty > available) throw new Error("移入数量超过原小包的可移件数, 请先核对。");
    const updated = (target.get(id) ?? 0) + qty;
    if (!Number.isSafeInteger(updated)) throw new Error("目标包数量过大, 请先核对。");
    if (qty === available) source.delete(id);
    else source.set(id, available - qty);
    target.set(id, updated);
  }

  const toItems = (counts: Map<number, number>) =>
    Array.from(counts, ([item_id, qty]) => ({ item_id, qty }));
  return { source: toItems(source), target: toItems(target) };
}
