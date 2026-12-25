"""Strict JAN / EAN barcode extraction for product scrape auto-fill.

Accepts only well-formed retail barcodes so random analytics IDs
(e.g. BASE page shared numbers) are not treated as JAN.
"""

from __future__ import annotations

import re
from typing import Any, Optional
from urllib.parse import urlparse

from bs4 import BeautifulSoup

# Japan retail JAN-13 commonly starts with 45 or 49.
# Also allow EAN-13 from other regions when check digit + label are strong.
_JP_PREFIXES = ("45", "49")

# Digits only after normalization (hyphens / spaces removed).
_DIGIT_RE = re.compile(r"^\d{8}$|^\d{13}$")

# Labeled JAN in text / HTML (capture group = candidate digits with optional separators).
_LABELED_JAN_RE = re.compile(
    r"(?:"
    r"JAN(?:\s*コード|\s*ｺｰﾄﾞ|\s*Code|\s*CODE|\s*CD|\s*/\s*ISBN)?"
    r"|バーコード|ﾊﾞｰｺｰﾄﾞ|Barcode|BARCODE"
    r"|GTIN(?:-?13|-?8)?"
    r"|EAN(?:-?13|-?8)?"
    r")"
    # 「＜JAN＞」「【JANCD】」后面接条码
    r"\s*[＞>】\]]?\s*[:：]?\s*"
    # 条码后面隔着空格还有别的数字时，只取连着的 13 位
    r"(\d{13}(?!\d)|[0-9][0-9\-\s]{6,20}[0-9])",
    re.IGNORECASE,
)

# JSON-LD / meta product identifiers.
_GTIN_KEYS = (
    "gtin13",
    "gtin8",
    "gtin",
    "gtin14",
    "isbn",
    "ean",
    "jan",
)


def normalize_jan_digits(value: str) -> str:
    return re.sub(r"[\s\-]", "", (value or "").strip())


def _ean_check_digit(body: str) -> str:
    """Compute EAN/JAN check digit for an 7- or 12-digit body."""
    total = 0
    # Weights from the right: odd positions ×3, even ×1 (1-based from right).
    for i, ch in enumerate(reversed(body)):
        n = int(ch)
        total += n * 3 if i % 2 == 0 else n
    return str((10 - (total % 10)) % 10)


def is_valid_jan(value: str, *, require_jp_prefix: bool = False) -> bool:
    """True if value is a valid JAN-8 / JAN-13 (EAN check digit)."""
    digits = normalize_jan_digits(value)
    if not _DIGIT_RE.fullmatch(digits):
        return False
    if len(digits) == 13 and require_jp_prefix and not digits.startswith(_JP_PREFIXES):
        return False
    body, check = digits[:-1], digits[-1]
    return _ean_check_digit(body) == check


def canonicalize_jan(value: str, *, require_jp_prefix: bool = False) -> Optional[str]:
    digits = normalize_jan_digits(value)
    if len(digits) == 12 and digits.isdigit():
        # UPC-A → EAN-13 with leading zero (common in Shopify barcodes).
        digits = "0" + digits
    if is_valid_jan(digits, require_jp_prefix=require_jp_prefix):
        return digits
    return None


def _pick_best(candidates: list[str]) -> Optional[str]:
    """Prefer Japan-prefix JAN-13, then any valid 13, then 8."""
    normalized: list[str] = []
    for raw in candidates:
        jan = canonicalize_jan(raw, require_jp_prefix=False)
        if jan and jan not in normalized:
            normalized.append(jan)
    if not normalized:
        return None
    jp13 = [j for j in normalized if len(j) == 13 and j.startswith(_JP_PREFIXES)]
    if jp13:
        return jp13[0]
    d13 = [j for j in normalized if len(j) == 13]
    if d13:
        return d13[0]
    return normalized[0]


def _from_json_ld_node(node: Any, out: list[str]) -> None:
    if isinstance(node, list):
        for item in node:
            _from_json_ld_node(item, out)
        return
    if not isinstance(node, dict):
        return
    for key in _GTIN_KEYS:
        val = node.get(key)
        if isinstance(val, (str, int)):
            out.append(str(val))
    for nested_key in ("offers", "itemOffered", "product", "mainEntity"):
        if nested_key in node:
            _from_json_ld_node(node[nested_key], out)


def extract_jan_from_json_ld(soup: BeautifulSoup) -> Optional[str]:
    import json

    candidates: list[str] = []
    for script in soup.find_all("script", attrs={"type": re.compile(r"ld\+json", re.I)}):
        raw = (script.string or script.get_text() or "").strip()
        if not raw:
            continue
        try:
            data = json.loads(raw)
        except Exception:
            # Fall back to regex on malformed JSON-LD.
            for key in _GTIN_KEYS:
                for m in re.finditer(
                    rf'"{key}"\s*:\s*"?(?P<v>\d[\d\-\s]{{6,20}}\d)"?',
                    raw,
                    flags=re.I,
                ):
                    candidates.append(m.group("v"))
            continue
        _from_json_ld_node(data, candidates)
        # Regex backup for string values nested oddly.
        for key in _GTIN_KEYS:
            for m in re.finditer(
                rf'"{key}"\s*:\s*"?(?P<v>\d[\d\-\s]{{6,20}}\d)"?',
                raw,
                flags=re.I,
            ):
                candidates.append(m.group("v"))
    return _pick_best(candidates)


def extract_jan_from_meta(soup: BeautifulSoup) -> Optional[str]:
    candidates: list[str] = []
    for key in ("product:retailer_item_id", "og:upc", "product:upc", "barcode", "gtin"):
        tag = soup.find("meta", attrs={"property": key}) or soup.find(
            "meta", attrs={"name": key}
        )
        if tag and tag.get("content"):
            candidates.append(str(tag["content"]))
    return _pick_best(candidates)


def extract_jan_from_keywords(soup: BeautifulSoup) -> Optional[str]:
    """有的店把条码写在 keywords 里（ホビーストック）。只有一个时才算。"""
    tag = soup.find("meta", attrs={"name": "keywords"})
    found = {
        jan
        for word in re.split(r"[,、\s]+", str(tag.get("content") or "") if tag else "")
        if len(word) == 13 and (jan := canonicalize_jan(word, require_jp_prefix=True))
    }
    return found.pop() if len(found) == 1 else None


def _jan_or_isbn(code: str) -> str:
    """没写明是条码的一栏里的 13 位数字，是日本的条码或书的 ISBN 才算。"""
    digits = normalize_jan_digits(code)
    return digits if re.match(r"(?=\d{13}$)(?:45|49|978)", digits) and is_valid_jan(digits) else ""


_CODE_LABEL_RE = re.compile(r"^(?:ISBN|(?:型番|品番)(?:[(（](?:型番|品番)[)）])?)\s*[:：]?$")


def extract_jan_from_code_row(soup: BeautifulSoup) -> Optional[str]:
    """有的店把条码写在「型番（品番）」「ISBN」一栏（セブンネット）。只认 13 位，短的是店里自己的编号。"""
    for label in soup.find_all(["dt", "th"]):
        value = label.find_next_sibling(["dd", "td"])
        if value and _CODE_LABEL_RE.match(label.get_text(" ", strip=True)):
            jan = _jan_or_isbn(value.get_text(" ", strip=True))
            if jan:
                return jan
    return None


# Bic Camera 的 "goodsStkNo":"45…"，メロンブックス 的 zaiko({ product_code:'978…'
_STOCK_NUMBER_RE = re.compile(
    r"""(?:"goodsStkNo"\s*:\s*|\bzaiko\(\{\s*product_code\s*:\s*)["'](\d{13})["']"""
)


def extract_jan_from_stock_number(html: str) -> Optional[str]:
    """商品页上看不到条码，只写在查库存的脚本里的店。只有一个时才算；2 开头的是店里自己的编号。"""
    found = {jan for code in _STOCK_NUMBER_RE.findall(html or "") if (jan := _jan_or_isbn(code))}
    return found.pop() if len(found) == 1 else None


def extract_jan_from_labeled_text(text: str) -> Optional[str]:
    candidates = [m.group(1) for m in _LABELED_JAN_RE.finditer(text or "")]
    return _pick_best(candidates)


def extract_jan_from_definition_lists(soup: BeautifulSoup) -> Optional[str]:
    """dt/dd or th/td rows labeled JAN / バーコード."""
    candidates: list[str] = []
    label_re = re.compile(
        r"^(?:JAN(?:\s*コード|\s*ｺｰﾄﾞ|\s*Code)?|バーコード|ﾊﾞｰｺｰﾄﾞ|Barcode|GTIN(?:-?13|-?8)?|EAN(?:-?13|-?8)?)\s*[:：]?$",
        re.IGNORECASE,
    )
    for dt in soup.find_all("dt"):
        if not label_re.match(dt.get_text(" ", strip=True)):
            continue
        dd = dt.find_next_sibling("dd")
        if dd:
            candidates.append(dd.get_text(" ", strip=True))
    for cell in soup.find_all(["th", "td"]):
        label = cell.get_text(" ", strip=True)
        if label_re.match(label):
            sibling = cell.find_next_sibling(["td", "th"])
            if sibling:
                candidates.append(sibling.get_text(" ", strip=True))
        # Same cell: "JANコード：490123..."
        if len(label) <= 48:
            candidates.extend(m.group(1) for m in _LABELED_JAN_RE.finditer(label))
    return _pick_best(candidates)


def extract_jan_from_shopify_product(item: dict[str, Any]) -> Optional[str]:
    candidates: list[str] = []
    for variant in item.get("variants") or []:
        if not isinstance(variant, dict):
            continue
        for key in ("barcode", "sku"):
            val = variant.get(key)
            if val is None:
                continue
            text = str(val).strip()
            # SKU is often not JAN; only accept if it validates as JAN.
            # 8 位的商品编号（JUMP SHOP）每十个就有一个碰巧通过 JAN-8 的校验，见 jan_from_code
            if key == "sku" and len(normalize_jan_digits(text)) != 13:
                continue
            jan = canonicalize_jan(text, require_jp_prefix=False)
            if jan:
                candidates.append(jan)
    # body_html labeled JAN
    body = str(item.get("body_html") or "")
    if body:
        text = BeautifulSoup(body, "html.parser").get_text(" ", strip=True)
        labeled = extract_jan_from_labeled_text(text)
        if labeled:
            candidates.append(labeled)
    return _pick_best(candidates)


def extract_jan_from_html(html: str, soup: Optional[BeautifulSoup] = None) -> Optional[str]:
    """
    Extract a single best JAN from a product page.

    Priority:
      1) JSON-LD / meta gtin*
      2) Labeled table / definition list rows
      3) Labeled text patterns (JANコード：…)
      4) 13-digit codes in rows labeled 型番 / ISBN
      5) meta keywords, only when it holds exactly one JAN
      6) the stock number in the page script (Bic Camera, メロンブックス)
    Never picks unlabeled bare 13-digit runs (avoids analytics IDs).
    """
    soup = soup or BeautifulSoup(html or "", "html.parser")
    for getter in (
        lambda: extract_jan_from_json_ld(soup),
        lambda: extract_jan_from_meta(soup),
        lambda: extract_jan_from_definition_lists(soup),
        lambda: extract_jan_from_labeled_text(soup.get_text(" ", strip=True)),
        lambda: extract_jan_from_code_row(soup),
        lambda: extract_jan_from_keywords(soup),
        lambda: extract_jan_from_stock_number(html),
    ):
        try:
            found = getter()
        except Exception:
            found = None
        if found:
            return found
    return None


def extract_jan_near_product_name(text: str, product_name: str) -> Optional[str]:
    """
    For order-history pages: JAN often appears as Name (4582764...) nearby.
    Only accept parenthetical 13/8-digit with valid check digit.
    """
    if not text or not product_name:
        return None
    # Prefer pattern: product name ... (digits)
    escaped = re.escape(product_name[:40])
    m = re.search(
        rf"{escaped}.{{0,120}}?\((\d{{8}}|\d{{13}})\)",
        text,
        flags=re.DOTALL,
    )
    if m:
        return canonicalize_jan(m.group(1))
    # Generic: any labeled JAN in the same blob
    return extract_jan_from_labeled_text(text)


def jan_from_code(code: str) -> str:
    """有的店用条码当商品编号（ジャンプ公式、EDITH、ufotable）。

    只认 13 位：8 位的商品编号每十个就有一个碰巧通过 JAN-8 的校验（HMV、1999、Bic Camera、gamers）。
    """
    digits = normalize_jan_digits(code)
    return (canonicalize_jan(digits, require_jp_prefix=True) or "") if len(digits) == 13 else ""


_JAN_IN_IMAGE_RE = re.compile(r"(?<!\d)(\d{13})(?!\d)")


def jan_in_image(image_url: str) -> str:
    """有的店页面上不写条码，但商品图的文件名就是条码（movic、アソビストア、ソフマップ、animate）。"""
    parts = urlparse(image_url or "")
    found = _JAN_IN_IMAGE_RE.search(f"{parts.path}?{parts.query}")
    return jan_from_code(found.group(1)) if found else ""
