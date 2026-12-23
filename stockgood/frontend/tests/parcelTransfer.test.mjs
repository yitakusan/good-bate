import assert from "node:assert/strict";
import test from "node:test";
import { moveParcelOrigins, takeParcelLots, transferParcelItems, validateParcelOrigins } from "../src/parcelTransfer.ts";

const count = (item_id, qty) => ({ item_id, qty });

test("moves the exact quantities from a completed draft into an open draft", () => {
  const source = { uid: "old", packed: true, items: [count(4, 6), count(7, 2)] };
  const target = { uid: "new", packed: false, items: [count(4, 2), count(9, 1)] };
  const result = transferParcelItems(source, target, [count(4, 4), count(7, 2)]);
  assert.deepEqual(result.source, [count(4, 2)]);
  assert.deepEqual(result.target, [count(4, 6), count(9, 1), count(7, 2)]);
  assert.deepEqual(source.items, [count(4, 6), count(7, 2)]);
  assert.deepEqual(target.items, [count(4, 2), count(9, 1)]);
});

test("moving the last piece empties its source", () => {
  const source = { uid: "old", items: [count(5, 1)] };
  const result = transferParcelItems(source, { uid: "new", items: [] }, [count(5, 1)]);
  assert.deepEqual(result, { source: [], target: [count(5, 1)] });
});

test("a mixed parcel keeps the quantities from each original parcel and stock", () => {
  const origins = {};
  const first = { uid: "source-a", boxNo: 3 };
  const second = { uid: "source-b", boxNo: 4 };
  moveParcelOrigins({}, origins, [count(5, 2)], first);
  moveParcelOrigins({}, origins, [count(5, 3)], second);
  validateParcelOrigins(origins, "target", [count(5, 7)]);
  assert.deepEqual(takeParcelLots(origins, 5, 4), [
    { qty: 1, trail: [first] },
    { qty: 3, trail: [second] },
  ]);
  assert.deepEqual(takeParcelLots(origins, 5, 3), [
    { qty: 2, trail: [] },
    { qty: 1, trail: [first] },
  ]);
  assert.deepEqual(origins, {});
});

test("moving goods again retains the path needed for consecutive returns", () => {
  const middle = {};
  const target = {};
  const first = { uid: "first", boxNo: 1 };
  const second = { uid: "second", boxNo: 2 };
  moveParcelOrigins({}, middle, [count(3, 1)], first);
  moveParcelOrigins(middle, target, [count(3, 1)], second);
  assert.deepEqual(middle, {});
  assert.deepEqual(takeParcelLots(target, 3, 1), [{ qty: 1, trail: [first, second] }]);
  assert.throws(() => validateParcelOrigins({ 3: [{ qty: 2, trail: [first] }] }, "target", [count(3, 1)]), /件数不符/);
});

test("a failed bulk move leaves both packages unchanged", () => {
  const source = { uid: "old", items: [count(4, 2), count(7, 1)] };
  const target = { uid: "new", items: [count(7, 3)] };
  assert.throws(() => transferParcelItems(source, target, [count(4, 1), count(7, 2)]), /超过原小包/);
  assert.deepEqual(source.items, [count(4, 2), count(7, 1)]);
  assert.deepEqual(target.items, [count(7, 3)]);
});

test("rejects a locked destination or the source itself", () => {
  const source = { uid: "old", packed: true, items: [count(4, 2)] };
  assert.throws(() => transferParcelItems(source, { ...source, packed: false }, [count(4, 1)]), /另一个未完成/);
  assert.throws(() => transferParcelItems(source, { uid: "new", packed: true, items: [] }, [count(4, 1)]), /另一个未完成/);
});
