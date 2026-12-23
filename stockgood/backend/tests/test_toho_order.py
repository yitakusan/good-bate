import asyncio
import unittest
from pathlib import Path

from app.scrapers.movic import is_movic_order_detail_html, parse_movic_order_detail_html
from app.scrapers.preview import scrape_html_document

FIXTURE = Path(__file__).parent / "fixtures" / "toho_order_detail.html"


class TohoOrderTests(unittest.TestCase):
    def setUp(self):
        self.html = FIXTURE.read_text(encoding="utf-8")

    def test_detected_and_parsed(self):
        self.assertTrue(is_movic_order_detail_html(self.html))
        parsed = parse_movic_order_detail_html(self.html)
        self.assertEqual(parsed["order_ref"], "EC260627-207367378")
        self.assertEqual(len(parsed["products"]), 7)
        self.assertEqual(sum(p["qty"] for p in parsed["products"]), 19)
        self.assertEqual(parsed["shipping_fee"], 770)
        self.assertEqual(parsed["order_total"], 42570)
        self.assertEqual(parsed["handling_fee"], 0)

    def test_unit_price_from_yen_line_total(self):
        parsed = parse_movic_order_detail_html(self.html)
        self.assertEqual({p["unit_cost"] for p in parsed["products"]}, {2200.0})
        self.assertTrue(all(p["source_url"].startswith("https://tohoentertainmentonline.com/shop/g/g") for p in parsed["products"]))
        self.assertEqual(parsed["products"][0]["image_url"], "https://tohoentertainmentonline.com/img/goods/S/TASG08981a.jpg")

    def test_scrape_message_names_toho(self):
        result = asyncio.run(scrape_html_document(self.html, ""))
        self.assertIn("TOHO ENTERTAINMENT ONLINE", result["message"])
        self.assertIn("EC260627-207367378", result["message"])


if __name__ == "__main__":
    unittest.main()
