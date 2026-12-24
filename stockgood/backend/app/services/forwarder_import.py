"""回单导入：上传转运公司的发货表，按「条码 + 件数」对上分包草稿里的小包，一键标记发出。

表格按表头认列（顺序无所谓）：系统单号、快递单号、主单号、线路、条形码、数量。
同一包裹的后续行系统单号留空，归到上一包。表里的客户姓名、电话、地址一律不读、不存。
对上的小包按主单号分组建出库批次（和手工「创建出库批次」走同一个 create_batch），
然后从草稿里删掉这些小包。
"""

from __future__ import annotations

import csv
import io
from collections import Counter, OrderedDict
from typing import Any, Optional

from fastapi import HTTPException

from app.database import get_conn
from app.services import outbound_batches as outbound_svc
from app.services import outbound_draft as draft_svc
from app.services.order_status import outbound_quantities

COLUMNS = {
    "sys": ("系统单号",),
    "exp": ("快递单号", "国内单号", "运单号"),
    "main": ("主单号", "提单号"),
    "route": ("线路", "渠道"),
    "barcode": ("条形码", "条码", "JAN"),
    "qty": ("数量", "件数"),
}


def _cell(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, float) and value.is_integer():
        value = int(value)
    return str(value).strip()


def _rows(raw: bytes, filename: str) -> list[list[str]]:
    name = (filename or "").lower()
    if name.endswith(".csv"):
        text = raw.decode("utf-8-sig", errors="replace")
        return [[_cell(c) for c in row] for row in csv.reader(io.StringIO(text))]
    import openpyxl

    try:
        wb = openpyxl.load_workbook(io.BytesIO(raw), read_only=True, data_only=True)
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(status_code=400, detail=f"读不了这个表格：{exc}") from exc
    ws = wb.worksheets[0]
    return [[_cell(c) for c in row] for row in ws.iter_rows(values_only=True)]


def _header_map(row: list[str]) -> Optional[dict[str, int]]:
    found: dict[str, int] = {}
    for key, names in COLUMNS.items():
        for idx, cell in enumerate(row):
            if cell in names:
                found[key] = idx
                break
    if {"sys", "barcode", "qty"} <= found.keys():
        return found
    return None


def parse_sheet(raw: bytes, filename: str) -> list[dict[str, Any]]:
    rows = _rows(raw, filename)
    header: Optional[dict[str, int]] = None
    parcels: list[dict[str, Any]] = []
    current: Optional[dict[str, Any]] = None

    def get(row: list[str], key: str) -> str:
        idx = header.get(key) if header else None
        return row[idx] if idx is not None and idx < len(row) else ""

    for row in rows:
        maybe = _header_map(row)
        if maybe:
            header = maybe  # 表中间重复的表头行也会走到这里，直接跳过
            continue
        if header is None or not any(row):
            continue
        sys_no = get(row, "sys")
        if sys_no:
            current = {
                "sys": sys_no,
                "exp": get(row, "exp"),
                "main": get(row, "main"),
                "route": get(row, "route"),
                "lines": Counter(),
            }
            parcels.append(current)
        barcode = get(row, "barcode")
        qty_text = get(row, "qty")
        if current is None or not barcode or not qty_text:
            continue
        try:
            qty = int(float(qty_text))
        except ValueError:
            continue
        if qty > 0:
            current["lines"][barcode] += qty
    if header is None:
        raise HTTPException(status_code=400, detail="没找到表头：至少要有「系统单号」「条形码」「数量」三列")
    if not parcels:
        raise HTTPException(status_code=400, detail="表里没有包裹行")
    return parcels


def _draft_boxes(conn) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    draft = draft_svc.get_draft()
    data = draft.get("data") or {}
    boxes = data.get("draftBoxes") or []
    ids = {int(i) for box in boxes for i in box.get("item_ids") or []}
    items: dict[int, dict[str, Any]] = {}
    if ids:
        marks = ",".join("?" * len(ids))
        for row in conn.execute(
            f"SELECT id, barcode, qty, status FROM items WHERE id IN ({marks})", tuple(ids)
        ).fetchall():
            items[int(row["id"])] = dict(row)
    out = []
    for box in boxes:
        quantities = box.get("quantities") or {}
        counter: Counter = Counter()
        payload_items = []
        problem = ""
        for raw_id in box.get("item_ids") or []:
            item_id = int(raw_id)
            item = items.get(item_id)
            if not item or item["status"] != "in_stock":
                problem = f"明细 #{item_id} 已不在库"
                continue
            qty = quantities.get(str(item_id), quantities.get(item_id))
            if qty is None:
                qty = int(item["qty"]) - int(outbound_quantities(conn, item_id)["packed"])
            qty = int(qty)
            counter[(item["barcode"] or "").strip() or f"(无条码 #{item_id})"] += qty
            payload_items.append({"item_id": item_id, "qty": qty})
        out.append({"box": box, "counter": counter, "items": payload_items, "problem": problem})
    return draft, out


def preview(raw: bytes, filename: str) -> dict[str, Any]:
    parcels = parse_sheet(raw, filename)
    with get_conn() as conn:
        draft, boxes = _draft_boxes(conn)
    used: set[int] = set()
    result = []
    for parcel in parcels:
        match = None
        for idx, entry in enumerate(boxes):
            if idx in used or entry["problem"] or entry["counter"] != parcel["lines"]:
                continue
            match = idx
            break
        if match is not None:
            used.add(match)
        box = boxes[match]["box"] if match is not None else None
        result.append(
            {
                "sys": parcel["sys"],
                "exp": parcel["exp"],
                "main": parcel["main"],
                "route": parcel["route"],
                "pieces": sum(parcel["lines"].values()),
                "lines": [{"barcode": b, "qty": q} for b, q in parcel["lines"].items()],
                "box_uid": box.get("uid") if box else None,
                "box_no": box.get("box_no") if box else None,
            }
        )
    return {
        "draft_rev": draft.get("rev"),
        "parcels": result,
        "matched": sum(1 for p in result if p["box_uid"]),
        "unmatched_boxes": [
            entry["box"].get("box_no") for idx, entry in enumerate(boxes) if idx not in used
        ],
    }


def _num(value: Any) -> Optional[float]:
    if value in (None, ""):
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def apply(raw: bytes, filename: str, draft_rev: Optional[int]) -> dict[str, Any]:
    """重新解析和匹配（不信任前端传回的结果），按主单号建批次并把小包移出草稿。"""
    plan = preview(raw, filename)
    if draft_rev is not None and plan["draft_rev"] != draft_rev:
        raise HTTPException(status_code=409, detail="分包草稿在预览后有变化，请重新上传预览")
    matched = [p for p in plan["parcels"] if p["box_uid"]]
    if not matched:
        raise HTTPException(status_code=400, detail="没有对上任何小包")
    with get_conn() as conn:
        draft, boxes = _draft_boxes(conn)
    by_uid = {entry["box"].get("uid"): entry for entry in boxes}
    groups: "OrderedDict[str, list[dict[str, Any]]]" = OrderedDict()
    for parcel in matched:
        groups.setdefault(parcel["main"] or "（无主单号）", []).append(parcel)

    created = []
    shipped_uids: set[str] = set()
    for main, parcels in groups.items():
        payload = []
        for parcel in sorted(parcels, key=lambda p: p["box_no"] or 0):
            entry = by_uid[parcel["box_uid"]]
            box = entry["box"]
            note = f"系统单号 {parcel['sys']}"
            if parcel["main"]:
                note += f" · 主单号 {parcel['main']}"
            if parcel["route"]:
                note += f" · 线路 {parcel['route']}"
            payload.append(
                {
                    "box_no": box.get("box_no"),
                    "carrier": "other",
                    "tracking_no": parcel["exp"] or parcel["sys"],
                    "note": note,
                    "item_ids": [],
                    "items": entry["items"],
                    "freight_jpy": _num(box.get("freight_jpy")),
                    "net_weight": _num(box.get("net_weight")),
                    "gross_weight": _num(box.get("gross_weight")),
                    "length_cm": _num(box.get("length_cm")),
                    "width_cm": _num(box.get("width_cm")),
                    "height_cm": _num(box.get("height_cm")),
                }
            )
        batch = outbound_svc.create_batch(
            boxes=payload,
            note=f"主单号 {main}（回单导入 {filename}）",
            allow_missing_barcode=True,
            missing_barcode_note="回单导入：按转运表条码和件数对上",
        )
        created.append({"batch_id": batch["id"], "main": main, "boxes": len(payload)})
        shipped_uids.update(p["box_uid"] for p in parcels)

    data = dict(draft.get("data") or {})
    data["draftBoxes"] = [b for b in data.get("draftBoxes") or [] if b.get("uid") not in shipped_uids]
    if data.get("activeParcelUid") in shipped_uids:
        data["activeParcelUid"] = data["draftBoxes"][0]["uid"] if data["draftBoxes"] else ""
    data.pop("repackBackup", None)
    saved = draft_svc.save_draft(data, base_rev=draft.get("rev"))
    return {
        "batches": created,
        "shipped_boxes": sorted(p["box_no"] for p in matched),
        "unmatched_parcels": [p["sys"] for p in plan["parcels"] if not p["box_uid"]],
        "draft_rev": saved["rev"],
    }
