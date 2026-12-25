"""从页面文字里读发售日 / 发货时间，各站共用。

日本商店的写法差别很大，都在这里统一处理：

- 标签和日期在同一行：「発売日：2026年10月下旬」「発売予定/2027年8月」
- 标签单独一行，日期在下一行：「お届け予定日」⏎「2026年12月下旬予定」
- 日期在前：「2027年3月下旬以降順次発送予定」「2026/11/14 発売」「【 01/26 発送予定】」
  「2027年05月 中 発売」是这个月之内，不是中旬；「10月前半」「8月後半」也只取到月份
- 一段时间：「2026年11月中旬～12月上旬以降順次発送」「5月上旬～中旬発送」取开始的那个
- 没写年份：取离今天最近的那一年（12 月看到「2月下旬」是明年 2 月）；「26年07月」是 2026 年

販売期間、予約期間、受注締切、開催期間 这类日期不是发货时间，不取；
「12月25日(金)にお届け」是现货下单后的送达日，也不取；
「12月28日14時以降のご注文につきましては、1月4日より順次発送」是全店的放假通知，也不取。
隔一个多月，或只写到旬、月的不是放假通知，是这件商品的下一批：「2/25以降のご注文：7月中旬頃より順次配送予定」。
返回 `YYYY-MM-上旬|中旬|下旬`、`YYYY-MM-DD` 或 `YYYY-MM`，与 `map_release_to_expected_ship` 对应。
"""

from __future__ import annotations

import html as html_lib
import re
import unicodedata
from datetime import date, datetime, timedelta, timezone
from typing import Iterable, Optional

_JST = timezone(timedelta(hours=9))

_MONTH = r"(?:1[0-2]|0?[1-9])"
_DAY = r"(?:3[01]|[12]\d|0?[1-9])"
# 三种日期写法。第三种（MM/DD）太容易和别的数字混，只在紧跟发货词时才认。
_DATE_RE = re.compile(
    rf"(?:(?<![\d和成])(?P<y1>20\d\d|[2-4]\d)\s*年\s*)?(?<!\d)(?P<m1>{_MONTH})\s*月(?!\s*(?:額|間|曜))"
    rf"\s*(?:(?P<p1>上旬|中旬|下旬|初旬|初め|半ば|末)|前半|後半|(?P<d1>{_DAY})\s*日)?"
    rf"|(?<!\d)(?P<y2>20\d\d)\s*[/.\-]\s*(?P<m2>{_MONTH})(?:\s*[/.\-]\s*(?P<d2>{_DAY}))?(?![\d/])"
    rf"|(?<![\d/])(?P<m3>{_MONTH})/(?P<d3>{_DAY})(?![\d/])"
)
_WEEKDAY = r"(?:\s*\((?:[月火水木金土日](?:・?祝)?|祝)\))?"
_RANGE_RE = re.compile(r"\s*[~〜\-ー]\s*")
# 一段时间的后一半不写月份：「5月上旬～中旬」「5月10日～15日」
_SAME_MONTH_RE = re.compile(rf"上旬|中旬|下旬|初旬|末|{_DAY}\s*日")

# 「发送」「发货」：浏览器把网页翻成中文后的写法
_SHIP_VERB = r"(?:発送|お届け|配送|出荷|発売|入荷|リリース|发送|发货)(?!日|時期)"
_AFTER_RE = re.compile(
    rf"{_WEEKDAY}(?:\s|中|より|から|以降|以後|頃|ごろ|に|の|を|目処|目途|目安|メド|予定|順次|随時"
    rf"|までに|再販|事後|~|〜|,|、)*{_SHIP_VERB}"
)
# 写到哪一天、没写年份、也不是「予定」：现货的送达日
_ARRIVES_RE = re.compile(rf"{_WEEKDAY}\s*に?\s*お届け(?!予定)")
_LABEL_RE = re.compile(
    r"(?:商品のお届け|お届け(?:時期|予定日?|日|は)|配送(?:時期|予定日?)|発送(?:時期|予定日?|開始日?|日)"
    r"|発売(?:予定日?|時期|日)|出荷(?:予定日?|時期|開始予定日?|日)|入荷(?:予定日?|時期)|リリース日)"
)
# 单独一行的标签（下一行才是日期）
_LABEL_LINE_RE = re.compile(
    r"^[\s\[【(■●・◆▼※]*(?:メーカー)?(?:商品の)?(?:お届け|配送|発送|発売|出荷|入荷|リリース)"
    r"(?:時期|予定日?|開始(?:予定)?日?|日|について|時期について)?[\s\]】):]*$"
)
_NOT_SHIP_RE = re.compile(r"期間|締切|締め切|受付|終了|開催|入金|更新|販売開始|予約開始|まで")
# 日期前面写着这些：年末年始放假前后下的单什么时候发，和这件商品无关
_HOLIDAY_RE = re.compile(r"休業")
_LATE_ORDER_RE = re.compile(r"以降の?ご?注文")
_PERIOD = {"初旬": "上旬", "初め": "上旬", "半ば": "中旬", "末": "下旬"}

_HTML_RE = re.compile(r"<[a-zA-Z!/]")
_HIDDEN_RE = re.compile(
    r"<!--.*?-->|<(script|style|noscript|template|svg|head)\b.*?</\1\s*>", re.S | re.I
)
_INLINE_TAG_RE = re.compile(
    r"</?(?:a|abbr|b|bdi|big|em|font|i|label|mark|s|small|span|strong|sub|sup|time|u|wbr)\b[^>]*>",
    re.I,
)
_TAG_RE = re.compile(r"<[^>]+>")


def today_jst() -> date:
    return datetime.now(_JST).date()


def visible_lines(text: str) -> list[str]:
    """网页源代码 → 页面上看得到的各行文字（不含脚本）；本来就是文字时按换行分。"""
    if _HTML_RE.search(text):
        text = re.sub(r"\s+", " ", _HIDDEN_RE.sub("\n", text))
        text = html_lib.unescape(_TAG_RE.sub("\n", _INLINE_TAG_RE.sub("", text)))
    return text.splitlines()


def nearest_year(month: int, today: date) -> int:
    """没写年份时，取落在「5 个月前 ～ 6 个月后」里的那一年。"""
    offset = month - today.month
    if offset > 6:
        return today.year - 1
    if offset < -5:
        return today.year + 1
    return today.year


def period_of(day: date) -> str:
    """2027-01-25 → 2027-01-下旬。网页上写「1月下旬」，资料里却是具体一天的店用。"""
    return f"{day:%Y-%m}-{'上旬' if day.day <= 10 else '中旬' if day.day <= 20 else '下旬'}"


def _format(match: re.Match[str], today: date) -> str:
    year = match.group("y1") or match.group("y2")
    month = int(match.group("m1") or match.group("m2") or match.group("m3"))
    day = match.group("d1") or match.group("d2") or match.group("d3")
    period = match.group("p1")
    y = int(year) if year else nearest_year(month, today)
    if y < 100:
        y += 2000
    if period:
        return f"{y:04d}-{month:02d}-{_PERIOD.get(period, period)}"
    if day:
        return f"{y:04d}-{month:02d}-{int(day):02d}"
    return f"{y:04d}-{month:02d}"


def _end_of_range(line: str, end: int) -> int:
    """「11月中旬～12月上旬」看成一段，返回后一个日期的结尾。"""
    weekday = re.compile(_WEEKDAY).match(line, end)
    start = weekday.end() if weekday else end
    sep = _RANGE_RE.match(line, start)
    if not sep:
        return end
    second = _DATE_RE.match(line, sep.end()) or _SAME_MONTH_RE.match(line, sep.end())
    return second.end() if second else end


def _is_holiday_notice(before: str, shipped: re.Match[str], today: date) -> bool:
    if _HOLIDAY_RE.search(before):
        return True
    late_order = _LATE_ORDER_RE.search(before)
    day = _format(shipped, today)
    if not late_order or not re.fullmatch(r"\d{4}-\d\d-\d\d", day):
        return False
    ordered = [_format(match, today) for match in _DATE_RE.finditer(before[: late_order.start()])]
    try:
        return date.fromisoformat(day) - date.fromisoformat(ordered[-1]) <= timedelta(days=31)
    except (IndexError, ValueError):
        return True


def _date_in_line(line: str, previous: str, today: date) -> Optional[str]:
    for match in _DATE_RE.finditer(line):
        end = _end_of_range(line, match.end())
        no_year = match.group("d3") or match.group("d1") and not match.group("y1")
        if no_year and _ARRIVES_RE.match(line, end):
            continue
        before = line[: match.start()]
        if _is_holiday_notice(before, match, today):
            continue
        if _AFTER_RE.match(line, end):
            return _format(match, today)
        if match.group("m3"):
            continue
        labels = list(_LABEL_RE.finditer(before))
        if labels:
            gap = before[labels[-1].end():]
            if (
                len(gap) <= 40
                and not re.search(r"[。．]", gap)
                and not _NOT_SHIP_RE.search(gap)
                and not re.match(rf"{_WEEKDAY}\s*(?:\d{{1,2}}:\d\d)?\s*(?:まで|迄|締)", line[end:])
            ):
                return _format(match, today)
        elif len(before.strip(" 　[]【】()・※")) <= 2 and _LABEL_LINE_RE.match(previous):
            return _format(match, today)
    return None


def extract_release(text: str, *, today: Optional[date] = None) -> Optional[str]:
    """`text` 可以是网页源代码，也可以是分好行的文字。取第一个能确定的日期。"""
    return release_from_lines(visible_lines(text or ""), today=today)


def release_from_lines(lines: Iterable[str], *, today: Optional[date] = None) -> Optional[str]:
    now = today or today_jst()
    previous = ""
    for raw in lines:
        line = unicodedata.normalize("NFKC", raw).strip()
        if not line:
            continue
        # 很长的一行是整段说明，逐句看
        for part in re.split(r"(?<=[。．])", line) if len(line) > 200 else (line,):
            found = _date_in_line(part, previous, now)
            if found:
                return found
            previous = part
    return None
