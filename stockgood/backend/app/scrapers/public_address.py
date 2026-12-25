"""只打开公开网站。

抓取的网址是别人填的，下单页不登录也能抓。不检查的话，填 http://127.0.0.1:端口 就能让
这台机器去访问自己的内部服务，网页跳转过去也一样，所以每一次请求（含跳转）都查。
"""

from __future__ import annotations

import asyncio
import ipaddress
import socket

import httpx

# 有些代理软件把所有域名都解析成这一段的假地址，再转去真网站，不能当成内网
_PROXY_FAKE_RANGE = ipaddress.ip_network("198.18.0.0/15")


def is_public(address: str) -> bool:
    ip = ipaddress.ip_address(address.split("%", 1)[0])
    mapped = getattr(ip, "ipv4_mapped", None)
    ip = mapped or ip
    if ip.version == 4 and ip in _PROXY_FAKE_RANGE:
        return True
    return ip.is_global and not ip.is_multicast


async def _addresses(host: str, port: int) -> list[str]:
    try:
        return [str(ipaddress.ip_address(host))]
    except ValueError:
        pass
    try:
        found = await asyncio.get_running_loop().getaddrinfo(
            host, port, type=socket.SOCK_STREAM
        )
    except OSError:
        return []  # 查不到域名时照常往下走，由请求自己报错
    return [str(info[4][0]) for info in found]


async def _check(request: httpx.Request) -> None:
    port = request.url.port or (443 if request.url.scheme == "https" else 80)
    for address in await _addresses(request.url.host, port):
        if not is_public(address):
            raise ValueError("这个链接不是公开的网站，不能抓取。")


# 抓取用的 httpx.AsyncClient 都要带上：event_hooks=PUBLIC_SITES_ONLY
PUBLIC_SITES_ONLY = {"request": [_check]}
