"""对外只开客户端：设了 STOCKGOOD_PUBLIC_ONLY=true 的进程只回答下单页要用的网址。"""

# ============================================================
# SHARED MODULE
#
# [用途] 服务器上跑两个进程：员工后台只在本机能打开，这个模式的进程接到隧道上给客户用
# [使用功能] FEATURE: ORDER_REQUEST / CUSTOMER_PORTAL / AUTH
# [代码索引] docs/CODE_INDEX.md#shared-modules
# ============================================================
from __future__ import annotations

# 只写允许的，没写到的一律 404。以后新加的员工接口不用改这里，默认就不对外。
_ALLOWED: frozenset[tuple[str, str]] = frozenset(
    {
        ("GET", "/apply"),
        ("GET", "/me"),
        ("GET", "/api/auth/me"),
        ("POST", "/api/auth/login"),
        ("POST", "/api/auth/logout"),
        ("POST", "/api/auth/register"),
        ("GET", "/api/me/order-requests"),
        ("POST", "/api/public/scrape"),
        ("POST", "/api/public/order-requests"),
        ("POST", "/api/public/order-requests/batch"),
    }
)


def is_customer_request(method: str, path: str) -> bool:
    if method == "GET" and path.startswith("/assets/"):
        return True
    if path in ("/apply/", "/me/"):
        path = path[:-1]
    return (method, path) in _ALLOWED
