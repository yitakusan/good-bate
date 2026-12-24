from __future__ import annotations

from copy import copy
from io import BytesIO
from typing import Any

from fastapi import HTTPException
from openpyxl import load_workbook

from app.product_kind import ProductKindNormalizer
from app.settings import DATA_DIR, get_settings

# FEATURE: GROCERY_EXPORT
# Layout and row styles come from the blank carrier workbook.
TEMPLATE_PATH = DATA_DIR / "templates" / "grocery_export.xlsx"
_DECLARATION_NAMES = {"立牌": "亚克力立牌", "吧唧": "徽章", "小卡": "卡片"}


def _declaration_name(item: dict[str, Any], detector: ProductKindNormalizer | None) -> str | None:
    name = item["name"] or ""
    if "缶バッジセット" in name.replace(" ", ""):
        return "徽章套装"
    if "グッズセット" in name.replace(" ", ""):
        return "动漫周边套装"
    kind = (item["product_kind"] or "").strip()
    if not kind and detector is not None:
        kind = detector.detect(name)
    return _DECLARATION_NAMES.get(kind, kind) or None


_RECIPIENT_COLUMNS = (
    (13, "name"), (14, "phone"), (15, "country"), (16, "postcode"),
    (17, "province"), (18, "city"), (19, "district"), (20, "address"), (23, "id_number"),
)


def build_grocery_xlsx(
    parcels: list[dict[str, Any]],
    shipping_route: str = "",
    recipients: dict[int, dict[str, Any]] | None = None,
    ship_method: str = "",
    value_added: str = "",
) -> bytes:
    parcels = [box for box in parcels if box["items"]]
    if not parcels:
        raise HTTPException(status_code=400, detail="请选择有商品的小包")
    numbers = {box["box_no"] for box in parcels}
    if len(numbers) != len(parcels):
        raise HTTPException(status_code=400, detail="存在重复箱号，请核对分箱")
    if not TEMPLATE_PATH.is_file():
        raise HTTPException(status_code=500, detail="缺少杂货导出模板")

    kind_path = get_settings().product_kind_path
    detector = ProductKindNormalizer(kind_path) if kind_path.is_file() else None
    route = shipping_route.strip() or None
    workbook = load_workbook(TEMPLATE_PATH)
    sheet = workbook["批量模板"]
    styles = [[copy(cell._style) for cell in sheet[row]] for row in (2, 3)]
    heights = [sheet.row_dimensions[row].height for row in (2, 3)]
    row_no = 2

    for box in sorted(parcels, key=lambda parcel: parcel["box_no"]):
        for index, item in enumerate(box["items"]):
            first = index == 0
            style_index = 0 if first else 1
            sheet.row_dimensions[row_no].height = heights[style_index]
            for column, style in enumerate(styles[style_index], 1):
                sheet.cell(row_no, column)._style = style
            if first:
                sheet.cell(row_no, 1, f"{box['box_no']:02d}")
                sheet.cell(row_no, 2, box.get("gross_weight") or 1)
                for column, field in enumerate(("length_cm", "width_cm", "height_cm"), 3):
                    sheet.cell(row_no, column, box.get(field) or None)
                sheet.cell(row_no, 21, route)
                person = (recipients or {}).get(box["box_no"])
                if person:
                    for column, field in _RECIPIENT_COLUMNS:
                        sheet.cell(row_no, column, (person.get(field) or "").strip() or None)
                method = ship_method.strip()
                if method:
                    sheet.cell(row_no, 22, int(method) if method.isdigit() else method)
                sheet.cell(row_no, 24, value_added.strip() or None)

            goods = (
                str(item["barcode"]) if item["barcode"] else None,
                item["name"],
                _declaration_name(item, detector),
                (item["ip"] or "").strip() or None,
                "件",
                item["qty"],
                item["unit_cost"],
            )
            for column, value in enumerate(goods, 6):
                sheet.cell(row_no, column, value)
            for cell in sheet[row_no]:
                if isinstance(cell.value, str):
                    cell.data_type = "s"
            row_no += 1

    if row_no == 3:
        sheet.delete_rows(3)
        del sheet.row_dimensions[3]
    buffer = BytesIO()
    workbook.save(buffer)
    return buffer.getvalue()
