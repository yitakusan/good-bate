from __future__ import annotations

"""1999.co.jp and STORES are opened with the system's curl. Checked with the real curl on a local server."""

import asyncio
import shutil
import threading
import unittest
from http.server import BaseHTTPRequestHandler, HTTPServer
from unittest.mock import patch

from app.scrapers.curl_fetch import fetch_with_curl


class _Shop(BaseHTTPRequestHandler):
    def do_GET(self) -> None:
        if self.path == "/old":
            self.send_response(302)
            self.send_header("Location", "/gone")
            self.end_headers()
            return
        self.send_response(404 if self.path == "/gone" else 200)
        self.end_headers()
        self.wfile.write(f"<p>缶バッジ</p>\n{self.path}".encode())

    def log_message(self, *args: object) -> None:
        pass


class CurlTests(unittest.TestCase):
    def setUp(self) -> None:
        server = HTTPServer(("127.0.0.1", 0), _Shop)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        self.shop = f"http://127.0.0.1:{server.server_port}"

    @unittest.skipUnless(shutil.which("curl"), "curl is not installed")
    def test_page_status_and_final_address(self) -> None:
        with patch.dict("os.environ", {"NO_PROXY": "127.0.0.1", "no_proxy": "127.0.0.1"}):
            page = asyncio.run(fetch_with_curl(f"{self.shop}/new"))
            moved = asyncio.run(fetch_with_curl(f"{self.shop}/old"))
        self.assertEqual((page.status_code, page.text), (200, "<p>缶バッジ</p>\n/new"))
        self.assertEqual(str(page.url), f"{self.shop}/new")
        self.assertEqual((moved.status_code, str(moved.url)), (404, f"{self.shop}/gone"))

    def test_without_curl_there_is_no_answer(self) -> None:
        with patch("shutil.which", lambda name: None):
            self.assertIsNone(asyncio.run(fetch_with_curl(f"{self.shop}/new")))


if __name__ == "__main__":
    unittest.main()
