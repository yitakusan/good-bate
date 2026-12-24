"""发货收件人：保存姓名、电话、地址，导出杂货发货模板时按小包填入。

2026-12-12 起按用户决定保存客户地址（之前的规则是不保存）。
导入：从发货模板（收件人名称*…收件详细地址*）读取，按表里出现的顺序返回；
姓名+电话+详细地址相同的视为同一人，不重复建。
"""

from __future__ import annotations

import io
from datetime import datetime, timezone
from typing import Any, Optional

from fastapi import HTTPException

from app.database import get_conn

FIELDS = ("name", "phone", "country", "postcode", "province", "city", "district", "address", "id_number", "note")
TEMPLATE_HEADERS = {
    "name": ("收件人名称*", "收件人名称", "收件人", "客户"),
    "phone": ("收件人电话*", "收件人电话", "电话号码", "电话"),
    "country": ("收件人国家*", "收件人国家"),
    "postcode": ("收件邮编*", "收件邮编", "邮编"),
    "province": ("收件省*", "收件省", "省"),
    "city": ("收件市*", "收件市", "市"),
    "district": ("收件县区*", "收件县区", "区"),
    "address": ("收件详细地址*", "收件详细地址", "地址"),
    "id_number": ("身份证号",),
}


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _clean(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, float) and value.is_integer():
        value = int(value)
    return str(value).strip()


def _normalize(data: dict[str, Any]) -> dict[str, str]:
    out = {key: _clean(data.get(key)) for key in FIELDS}
    out["country"] = out["country"] or "中国"
    if not out["name"]:
        raise HTTPException(status_code=400, detail="收件人姓名不能为空")
    return out


def list_recipients() -> list[dict[str, Any]]:
    with get_conn() as conn:
        return [dict(r) for r in conn.execute("SELECT * FROM recipients ORDER BY id").fetchall()]


def get_many(ids: list[int]) -> dict[int, dict[str, Any]]:
    if not ids:
        return {}
    marks = ",".join("?" * len(ids))
    with get_conn() as conn:
        rows = conn.execute(f"SELECT * FROM recipients WHERE id IN ({marks})", tuple(ids)).fetchall()
    found = {int(r["id"]): dict(r) for r in rows}
    missing = [i for i in ids if i not in found]
    if missing:
        raise HTTPException(status_code=404, detail=f"收件人不存在：{missing}")
    return found


def _find_same(conn, data: dict[str, str]) -> Optional[int]:
    row = conn.execute(
        "SELECT id FROM recipients WHERE name = ? AND phone = ? AND address = ?",
        (data["name"], data["phone"], data["address"]),
    ).fetchone()
    return int(row["id"]) if row else None


def upsert(conn, raw: dict[str, Any]) -> int:
    data = _normalize(raw)
    same = _find_same(conn, data)
    now = _now()
    if same:
        conn.execute(
            f"UPDATE recipients SET {', '.join(f'{k} = ?' for k in FIELDS if k != 'note')}, updated_at = ? WHERE id = ?",
            (*[data[k] for k in FIELDS if k != "note"], now, same),
        )
        return same
    cur = conn.execute(
        f"INSERT INTO recipients ({', '.join(FIELDS)}, created_at, updated_at) VALUES ({', '.join('?' * len(FIELDS))}, ?, ?)",
        (*[data[k] for k in FIELDS], now, now),
    )
    return int(cur.lastrowid)


def create(raw: dict[str, Any]) -> dict[str, Any]:
    with get_conn() as conn:
        rid = upsert(conn, raw)
    return get_many([rid])[rid]


def update(recipient_id: int, raw: dict[str, Any]) -> dict[str, Any]:
    data = _normalize(raw)
    with get_conn() as conn:
        cur = conn.execute(
            f"UPDATE recipients SET {', '.join(f'{k} = ?' for k in FIELDS)}, updated_at = ? WHERE id = ?",
            (*[data[k] for k in FIELDS], _now(), recipient_id),
        )
        if not cur.rowcount:
            raise HTTPException(status_code=404, detail="收件人不存在")
    return get_many([recipient_id])[recipient_id]


def delete(recipient_id: int) -> None:
    with get_conn() as conn:
        conn.execute("DELETE FROM recipients WHERE id = ?", (recipient_id,))


def import_sheet(raw: bytes, filename: str) -> list[dict[str, Any]]:
    """读发货模板里的收件人，按出现顺序返回（同一人只出现一次）。"""
    import openpyxl

    try:
        wb = openpyxl.load_workbook(io.BytesIO(raw), read_only=True, data_only=True)
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(status_code=400, detail=f"读不了这个表格：{exc}") from exc
    header: Optional[dict[str, int]] = None
    people: list[dict[str, str]] = []
    for row in wb.worksheets[0].iter_rows(values_only=True):
        cells = [_clean(c) for c in row]
        found = {}
        for key, names in TEMPLATE_HEADERS.items():
            for idx, cell in enumerate(cells):
                if cell in names:
                    found[key] = idx
                    break
        if "name" in found and "address" in found:
            header = found
            continue
        if header is None:
            continue
        person = {key: cells[idx] if idx < len(cells) else "" for key, idx in header.items()}
        if person.get("name") and person.get("address"):
            people.append(person)
    if header is None:
        raise HTTPException(status_code=400, detail="没找到「收件人名称」「收件详细地址」列")
    ids: list[int] = []
    with get_conn() as conn:
        for person in people:
            rid = upsert(conn, person)
            if rid not in ids:
                ids.append(rid)
    found_rows = get_many(ids)
    return [found_rows[i] for i in ids]
