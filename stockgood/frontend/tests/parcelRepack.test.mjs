import assert from "node:assert/strict";
import test from "node:test";
import { DEFAULT_PARCEL_LIMIT_JPY, planParcelRepack } from "../src/parcelRepack.ts";

const options = { limitJpy: DEFAULT_PARCEL_LIMIT_JPY, excludePlush: true };

function item(id, unitCost, qty, productKind = "", stockQty = qty) {
  return {
    id, name: "商品 " + id, order_ref: "订单 1", qty, stock_qty: stockQty,
    unit_cost: unitCost, product_kind: productKind,
  };
}

function box(boxNo, quantities) {
  return { uid: String(boxNo), box_no: boxNo, item_ids: Object.keys(quantities).map(Number), quantities };
}

function lineMap(...lines) {
  return new Map(lines.map((line) => [line.id, line]));
}

test("repacking preserves each source's non-plush quantities and keeps draft numbers unique", () => {
  const boxes = [box(1, { 1: 3, 2: 50, 3: 2 }), box(5, { 1: 1, 4: 1 }), box(8, { 1: 1 })];
  const lines = lineMap(item(1, 22000, 5), item(2, 0, 50), item(3, 2800, 2, "玩偶"), item(4, 23000.01, 1));
  const original = structuredClone(boxes);
  const result = planParcelRepack(boxes, lines, options);
  assert.deepEqual(boxes, original);
  assert.deepEqual(result.groups.map((group) => group.sourceNo), [1, 5]);
  assert.equal(result.beforeCount, 3);
  assert.equal(result.afterCount, 5);
  assert.equal(result.returnedPieces, 2);
  assert.deepEqual(result.groups[0].returned.map(({ id, qty }) => [id, qty]), [[3, 2]]);

  const numbers = new Set([8]);
  for (const group of result.groups) {
    assert.equal(group.parcels[0].boxNo, group.sourceNo);
    const quantities = {};
    for (const parcel of group.parcels) {
      assert.ok(parcel.goodsCents <= 4500000);
      assert.ok(!numbers.has(parcel.boxNo));
      numbers.add(parcel.boxNo);
      for (const line of parcel.items) quantities[line.id] = (quantities[line.id] ?? 0) + line.qty;
    }
    const expected = original.find((source) => source.box_no === group.sourceNo).quantities;
    assert.deepEqual({ ...quantities, ...Object.fromEntries(group.returned.map(({ id, qty }) => [id, qty])) }, expected);
  }
});

test("a single-box preview reads remaining stock for legacy drafts and checks shared items", () => {
  const legacyBox = { uid: "legacy", box_no: 3, item_ids: [1] };
  const lines = lineMap(item(1, 25000, 5, "", 2));
  const result = planParcelRepack([legacyBox, box(6, { 2: 1 })], lines, { ...options, sourceUid: "legacy" });
  assert.equal(result.groups[0].originalPieces, 2);
  assert.deepEqual(result.groups[0].parcels.map((parcel) => parcel.boxNo), [3, 7]);
  assert.throws(
    () => planParcelRepack([legacyBox, box(6, { 1: 1 })], lines, { ...options, sourceUid: "legacy" }),
    /超过在库数量/,
  );
});

test("items at the limit pass, zero-priced items count, and unknown or oversized prices block", () => {
  const boxes = [box(1, { 1: 1, 2: 1 })];
  assert.equal(planParcelRepack(boxes, lineMap(item(1, 45000, 1), item(2, 0, 1)), options).groups.length, 0);
  assert.throws(() => planParcelRepack(boxes, lineMap(item(1, 44999, 1), item(2, null, 1)), options), /有效单价/);
  assert.throws(() => planParcelRepack(boxes, lineMap(item(1, 45000.01, 1), item(2, 0, 1)), options), /单件已超过上限/);
});

test("a plush-only box can be returned, or left packed when exclusion is unchecked", () => {
  const boxes = [box(3, { 1: 2 })];
  const lines = lineMap(item(1, 2800, 2, "玩偶"));
  const excluded = planParcelRepack(boxes, lines, options);
  assert.equal(excluded.afterCount, 0);
  assert.equal(excluded.returnedPieces, 2);
  assert.equal(planParcelRepack(boxes, lines, { ...options, excludePlush: false }).groups.length, 0);
});
