"""用系统自带的 curl 打开网页（Windows: curl.exe）。

1999.co.jp 和 STORES 的商品页常拒绝 httpx，curl 有时能过。不要给别的店加：
店铺拒绝自动访问时不绕过，请用户粘贴网页源代码。
"""

from __future__ import annotations

import asyncio
import os
import shutil
import subprocess
from typing import Optional

import httpx

from app.scrapers.preview import HEADERS


def _run(url: str) -> Optional[httpx.Response]:
    curl = shutil.which("curl.exe" if os.name == "nt" else "curl")
    if not curl:
        return None
    try:
        done = subprocess.run(
            [
                curl,
                "-sL",
                "--max-time",
                "40",
                "-A",
                HEADERS["User-Agent"],
                "-H",
                "Accept: text/html,application/xhtml+xml",
                "-H",
                f"Accept-Language: {HEADERS['Accept-Language']}",
                # 网页后面再加一行：状态码和最后到达的网址，用来分清已下架、被拒绝、转到首页
                "-w",
                r"\n%{http_code} %{url_effective}",
                url,
            ],
            capture_output=True,
            timeout=45,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired):
        return None
    if done.returncode != 0:
        return None
    body, _, tail = done.stdout.rpartition(b"\n")
    status, _, final_url = tail.decode("utf-8", "replace").partition(" ")
    return httpx.Response(
        int(status),
        content=body,
        headers={"content-type": "text/html; charset=utf-8"},
        request=httpx.Request("GET", final_url),
    )


async def fetch_with_curl(url: str) -> Optional[httpx.Response]:
    """没有 curl、连不上或超时返回 None。

    放在线程里跑：Windows 上 uvicorn 的事件循环不支持 asyncio 的子进程。
    """
    return await asyncio.to_thread(_run, url)
