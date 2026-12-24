from __future__ import annotations

import unittest
from datetime import date

from app.scrapers.release_text import extract_release

TODAY = date(2026, 12, 23)


class ReleaseTextTests(unittest.TestCase):
    def check(self, cases: dict[str, str | None]) -> None:
        for text, expected in cases.items():
            with self.subTest(text):
                self.assertEqual(extract_release(text, today=TODAY), expected)

    def test_label_and_date_on_one_line(self) -> None:
        self.check(
            {
                "発売日：2026年10月下旬": "2026-10-下旬",
                "発売予定/2027年8月": "2027-08",
                "お届け予定日 2027/01/26": "2027-01-26",
                "出荷開始予定日：2026年12月25日（金）": "2026-12-25",
            }
        )

    def test_label_on_its_own_line(self) -> None:
        self.check(
            {
                "お届け予定日\n2026年12月下旬予定": "2026-12-下旬",
                "<dt>発売日</dt><dd>2027年2月</dd>": "2027-02",
                "発売日\n２７年０７月未定": "2027-07",
            }
        )

    def test_date_before_the_verb(self) -> None:
        self.check(
            {
                "2027年3月下旬以降順次発送予定": "2027-03-下旬",
                "2026/11/14 発売": "2026-11-14",
                "2026年12月22日(火)より発売": "2026-12-22",
                "2027年3月初旬頃お届け": "2027-03-上旬",
                "3月再販 発売予定": "2027-03",
                "2027年1月18日发送": "2027-01-18",
            }
        )

    def test_within_the_month_is_not_the_middle_of_the_month(self) -> None:
        self.check(
            {
                "2027年05月 中 発売": "2027-05",
                "〈2027年3月中発送〉忍たま乱太郎": "2027-03",
                "2026年11月 中旬 発売": "2026-11-中旬",
                "【8月後半事後発売】缶バッジ": "2026-08",
                "【2027年3月前半発送予定】": "2027-03",
            }
        )

    def test_range_uses_its_start(self) -> None:
        self.check(
            {
                "【2026年11月中旬～12月上旬以降順次発送】": "2026-11-中旬",
                "【2025年5月上旬～中旬以降順次発送】": "2025-05-上旬",
                "2027年5月10日～15日発送": "2027-05-10",
            }
        )

    def test_missing_year_is_the_nearest_one(self) -> None:
        self.check(
            {
                "「2月下旬頃以降発送」缶バッジ": "2027-02-下旬",
                "「10月下旬頃以降発送」缶バッジ": "2026-10-下旬",
                "【 01/26 発送予定】ブロマイド": "2027-01-26",
                "1月25日(月)お届け予定": "2027-01-25",
                "令和9年2月発売": "2027-02",
            }
        )
        listed_on = date(2026, 5, 22)
        self.assertEqual(
            extract_release("「7月中旬頃以降発送」", today=listed_on), "2026-07-中旬"
        )

    def test_other_dates_are_not_ship_dates(self) -> None:
        self.check(
            {
                "【販売期間：2026年12月9日(水)12:00〜2027年1月11日(月・祝)23:59】": None,
                "予約受付締切：2027年1月5日": None,
                "2026年8月28日(金)～9月13日(日)開催": None,
                "発送は1月5日までにお問い合わせください": None,
                "あと8時間51分以内のご注文で12月25日(金)にお届け": None,
                "最短12/25(金)お届け": None,
                "3月間保証": None,
            }
        )

    def test_scripts_and_comments_are_ignored(self) -> None:
        html = (
            "<script>var a='発売日：2020年1月'</script><!-- 発売日：2021年2月 -->"
            "<p>発売日：<span>2027年4月</span>上旬</p>"
        )
        self.assertEqual(extract_release(html, today=TODAY), "2027-04-上旬")


if __name__ == "__main__":
    unittest.main()
