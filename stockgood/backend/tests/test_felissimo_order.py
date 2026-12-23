from __future__ import annotations

import unittest

from app.scrapers.felissimo import (
    is_felissimo_order_detail_html,
    parse_felissimo_order_detail_html,
)

HTML = """<html><head><title>お申し込み内容の詳細｜フェリシモ</title></head><body>
<dl><dt>ご注文番号：</dt><dd>000000010542601</dd></dl>
<div>総合計（税込み）</div><div>190 点</div><div>¥620,212</div>
<dl><dt>送料</dt><dd>¥0</dd></dl>
<dl><dt>お届け番号（伝票番号）</dt><dd>54384600118</dd></dl>
<div class="allm_history-item-group">
  <div class="allm_history-item-summary__name"> Ｐ３０ｔｈ猫化マスコットＰ３ </div>
  <dl><dt>お申し込み番号：</dt><dd>398484</dd></dl>
  <dl><dt>数量：</dt><dd>63</dd></dl>
  <div class="allm_history-item-summary__price">単価：<span class="allm_history-item-summary__price-number">¥3,299</span></div>
</div>
<div class="allm_history-item-group">
  <div class="allm_history-item-summary__name">Ｐ３０ｔｈ猫化マスコットＰ５</div>
  <dl><dt>お申し込み番号：</dt><dd>398504</dd></dl>
  <dl><dt>数量：</dt><dd>62</dd></dl>
  <div class="allm_history-item-summary__price">単価：<span class="allm_history-item-summary__price-number">¥3,299</span></div>
</div>
</body></html>"""


class FelissimoOrderTests(unittest.TestCase):
    def test_parses_lines_and_meta(self) -> None:
        self.assertTrue(is_felissimo_order_detail_html(HTML))
        parsed = parse_felissimo_order_detail_html(HTML)
        self.assertEqual(parsed["order_ref"], "000000010542601")
        self.assertEqual(parsed["slip_no"], "54384600118")
        self.assertEqual(parsed["shipping_fee"], 0.0)
        self.assertEqual(parsed["order_total"], 620212.0)
        names = [p["name"] for p in parsed["products"]]
        self.assertEqual(names, ["P30th猫化マスコットP3", "P30th猫化マスコットP5"])
        self.assertEqual([p["qty"] for p in parsed["products"]], [63, 62])
        self.assertEqual({p["unit_cost"] for p in parsed["products"]}, {3299.0})


if __name__ == "__main__":
    unittest.main()
