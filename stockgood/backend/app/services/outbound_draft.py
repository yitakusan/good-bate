"""出库草稿（分包工作台的草稿小包）存进数据库，换浏览器、换网址也能看到。

只存一份全站草稿（和以前浏览器 localStorage 里的一份一致）。
rev 每次保存加一；前端带 base_rev 保存，和库里不一致时返回 409，避免旧页面覆盖新草稿。
"""

from __future__ import annotations

import json
from datetime import datetime, timezone
from typing import Any, Optional

from fastapi import HTTPException

from app.database import get_conn

DRAFT_SCOPE = "default"
MAX_DRAFT_BYTES = 4 * 1024 * 1024


def _now() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


def _row(conn) -> Optional[Any]:
    return conn.execute(
        "SELECT data_json, rev, updated_at FROM outbound_drafts WHERE scope = ?",
        (DRAFT_SCOPE,),
    ).fetchone()


def get_draft() -> dict[str, Any]:
    with get_conn() as conn:
        row = _row(conn)
    if row is None:
        return {"data": None, "rev": 0, "updated_at": None}
    data = json.loads(row["data_json"]) if row["data_json"] else None
    return {"data": data, "rev": int(row["rev"]), "updated_at": row["updated_at"]}


def save_draft(data: Optional[dict[str, Any]], base_rev: Optional[int]) -> dict[str, Any]:
    """data 为 None 表示清空草稿。base_rev 为 None 时不做冲突检查。"""
    if data is not None:
        if not isinstance(data.get("draftBoxes"), list):
            raise HTTPException(status_code=400, detail="草稿格式不对：缺少 draftBoxes")
        raw = json.dumps(data, ensure_ascii=False, separators=(",", ":"))
        if len(raw.encode("utf-8")) > MAX_DRAFT_BYTES:
            raise HTTPException(status_code=413, detail="草稿太大，无法保存")
    else:
        raw = None
    now = _now()
    with get_conn() as conn:
        row = _row(conn)
        current = int(row["rev"]) if row is not None else 0
        if base_rev is not None and int(base_rev) != current:
            raise HTTPException(
                status_code=409,
                detail={"message": "草稿已在别的页面更新", "rev": current},
            )
        rev = current + 1
        if row is None:
            conn.execute(
                "INSERT INTO outbound_drafts (scope, data_json, rev, updated_at) VALUES (?, ?, ?, ?)",
                (DRAFT_SCOPE, raw, rev, now),
            )
        else:
            conn.execute(
                "UPDATE outbound_drafts SET data_json = ?, rev = ?, updated_at = ? WHERE scope = ?",
                (raw, rev, now, DRAFT_SCOPE),
            )
    return {"rev": rev, "updated_at": now}
