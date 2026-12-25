from __future__ import annotations

"""放到公网前要守住的几条：网页服务不给目录外的文件，登录不能无限次试。"""

import asyncio
import os
import re
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import httpx
from fastapi.testclient import TestClient

from app import rate_limit as rate_limit_module
from app.main import _spa_file, app
from app.public_only import is_customer_request
from app.scrapers.public_address import PUBLIC_SITES_ONLY, is_public
from app.settings import get_settings
from app.tunnel_status import get_tunnel_status
from harness import IsolatedDbTestCase


class SpaFileTests(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        base = Path(tmp.name).resolve()
        self.root = base / "frontend" / "dist"
        (self.root / "assets").mkdir(parents=True)
        (self.root / "index.html").write_text("index", encoding="utf-8")
        (self.root / "assets" / "a.js").write_text("js", encoding="utf-8")
        self.secret = base / "backend" / "data" / "stockgood.sqlite"
        self.secret.parent.mkdir(parents=True)
        self.secret.write_text("secret", encoding="utf-8")
        # 名字以 dist 开头的旁边目录也不算在内
        (base / "frontend" / "dist-old").mkdir()
        (base / "frontend" / "dist-old" / "b.js").write_text("old", encoding="utf-8")

    def test_files_inside_are_served(self) -> None:
        self.assertEqual(_spa_file(self.root, "index.html"), self.root / "index.html")
        self.assertEqual(_spa_file(self.root, "assets/a.js"), self.root / "assets" / "a.js")

    def test_files_outside_are_not(self) -> None:
        for path in (
            "../../backend/data/stockgood.sqlite",
            "assets/../../../backend/data/stockgood.sqlite",
            "../dist-old/b.js",
            str(self.secret),
            "/" + str(self.secret),
        ):
            with self.subTest(path=path):
                self.assertIsNone(_spa_file(self.root, path))

    def test_pages_and_odd_paths_fall_back(self) -> None:
        for path in ("", "orders", "assets", "..", "a\0b"):
            with self.subTest(path=path):
                self.assertIsNone(_spa_file(self.root, path))


class LoginRateLimitTests(IsolatedDbTestCase):
    auth_required = True

    def setUp(self) -> None:
        super().setUp()
        rate_limit_module._hits.clear()
        self.addCleanup(rate_limit_module._hits.clear)
        cm = TestClient(app)
        self.client = cm.__enter__()
        self.addCleanup(cm.__exit__, None, None, None)

    def test_repeated_wrong_passwords_are_stopped(self) -> None:
        codes = [
            self.client.post(
                "/api/auth/login",
                json={"email": "nobody@example.com", "password": "wrong-password"},
            ).status_code
            for _ in range(11)
        ]
        self.assertEqual(codes[:10], [401] * 10)
        self.assertEqual(codes[10], 429)


class CustomerPagesOnlyTests(IsolatedDbTestCase):
    """接隧道的进程：客户能下单，员工的一切都不存在。"""

    def setUp(self) -> None:
        super().setUp()
        rate_limit_module._hits.clear()
        self.addCleanup(rate_limit_module._hits.clear)
        cm = TestClient(app)
        self.client = cm.__enter__()
        self.addCleanup(cm.__exit__, None, None, None)
        # 员工登录没开也要挡住，所以这里不设 auth_required
        env = patch.dict(os.environ, {"STOCKGOOD_PUBLIC_ONLY": "true"})
        env.start()
        get_settings.cache_clear()
        self.addCleanup(get_settings.cache_clear)
        self.addCleanup(env.stop)

    def test_every_other_route_is_hidden(self) -> None:
        hidden = 0
        for route in app.routes:
            for method in getattr(route, "methods", None) or {"GET"}:
                path = re.sub(r"\{[^}]+\}", "1", route.path)
                if is_customer_request(method, path) or path == "/":
                    continue
                with self.subTest(method=method, path=path):
                    res = self.client.request(method, path)
                    self.assertEqual(res.status_code, 404)
                    if method != "HEAD":
                        self.assertEqual(res.json(), {"detail": "not found"})
                hidden += 1
        self.assertGreater(hidden, 60)

    def test_only_customer_addresses_are_open(self) -> None:
        opened = {
            route.path
            for route in app.routes
            for method in getattr(route, "methods", None) or {"GET"}
            if is_customer_request(method, route.path)
        }
        for path in opened:
            self.assertRegex(path, r"^/(apply|me|assets|api/(public|me|auth))(/|$)")

    def test_customer_can_register_order_and_look(self) -> None:
        res = self.client.post(
            "/api/auth/register",
            json={"email": "c@example.com", "password": "password1", "display_name": "C"},
        )
        self.assertEqual(res.status_code, 200, res.text)
        item = {"name": "商品", "shop": "店", "unit_cost": 100, "source_url": "https://example.com/1", "qty": 1}
        res = self.client.post("/api/public/order-requests/batch", json={"items": [item]})
        self.assertEqual(res.status_code, 200, res.text)
        self.assertEqual(len(self.client.get("/api/me/order-requests").json()), 1)

    def test_first_page_goes_to_the_order_page(self) -> None:
        res = self.client.get("/", follow_redirects=False)
        self.assertEqual(res.headers["location"], "/apply")


class PublicSitesOnlyTests(unittest.TestCase):
    def test_addresses(self) -> None:
        for address in ("127.0.0.1", "10.0.0.97", "192.168.1.1", "169.254.169.254",
                        "100.100.100.200", "0.0.0.0", "::1", "fe80::1%eth0", "::ffff:127.0.0.1"):
            with self.subTest(address=address):
                self.assertFalse(is_public(address))
        for address in ("8.8.8.8", "2001:4860:4860::8888", "198.18.0.5"):
            with self.subTest(address=address):
                self.assertTrue(is_public(address))

    def test_a_redirect_into_the_machine_is_stopped(self) -> None:
        asked: list[str] = []

        def answer(request: httpx.Request) -> httpx.Response:
            asked.append(str(request.url))
            return httpx.Response(302, headers={"location": "http://127.0.0.1:2019/config/"})

        async def go() -> None:
            async with httpx.AsyncClient(
                transport=httpx.MockTransport(answer), event_hooks=PUBLIC_SITES_ONLY
            ) as client:
                await client.get("http://8.8.8.8/", follow_redirects=True)

        with self.assertRaises(ValueError):
            asyncio.run(go())
        self.assertEqual(asked, ["http://8.8.8.8/"])

    def test_every_scraper_client_checks(self) -> None:
        folder = Path(__file__).resolve().parent.parent / "app" / "scrapers"
        for file in folder.glob("*.py"):
            text = file.read_text(encoding="utf-8")
            for call in re.findall(r"httpx\.AsyncClient\((.*?)\) as ", text, re.S):
                with self.subTest(file=file.name):
                    self.assertIn("event_hooks=PUBLIC_SITES_ONLY", call)


class ManagedTunnelTests(unittest.TestCase):
    def test_shows_the_newest_address(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            log = Path(tmp) / "tunnel.log"
            with patch.dict(os.environ, {"STOCKGOOD_TUNNEL_LOG": str(log)}):
                get_settings.cache_clear()
                self.addCleanup(get_settings.cache_clear)
                self.assertFalse(get_tunnel_status()["running"])
                start = "INF Requesting new quick Tunnel on trycloudflare.com...\n"
                log.write_text(start + "https://old-one.trycloudflare.com\n" + start, encoding="utf-8")
                self.assertEqual(get_tunnel_status()["url"], "")
                with log.open("a", encoding="utf-8") as f:
                    f.write("INF |  https://new-one.trycloudflare.com  |\n")
                self.assertEqual(get_tunnel_status()["url"], "https://new-one.trycloudflare.com")


if __name__ == "__main__":
    unittest.main()
