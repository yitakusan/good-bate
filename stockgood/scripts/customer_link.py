# -*- coding: utf-8 -*-
"""在后台把这台电脑连到服务器上的客户网站，没有窗口。

网站在服务器上，库存数据和抓取商品在这台电脑上：
  客户 -> 隧道 -> 服务器上的网站 -> SSH -> 这里的客户进程（8012，只有下单要用的接口）

根目录有 customer-link.txt（第一行写 ~/.ssh/config 里的名字）时，start.bat 会启动它，stop.bat 会停掉它。
断线后自己重连。记录在 logs/customer-link.log。
"""
from __future__ import annotations

import os
import socket
import subprocess
import sys
import threading
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
LOGS = ROOT / "logs"
CONFIG = ROOT / "customer-link.txt"
STAFF_PORT = 8002
CUSTOMER_PORT = 8012
LOCK_PORT = 8013  # 占住它表示已经在运行；stop.bat 按这个端口找到并停掉整组进程
SERVER_PORT = 8013  # 服务器那头的端口，和本机的 LOCK_PORT 没有关系
RETRY_SECONDS = 10
HIDDEN = getattr(subprocess, "CREATE_NO_WINDOW", 0)


def log(text: str) -> None:
    with (LOGS / "customer-link.log").open("a", encoding="utf-8") as f:
        f.write(f"[{time.strftime('%Y-%m-%d %H:%M:%S')}] {text}\n")


def listening(port: int) -> bool:
    with socket.socket() as s:
        s.settimeout(1)
        return s.connect_ex(("127.0.0.1", port)) == 0


def run_customer_process() -> None:
    env = dict(
        os.environ,
        STOCKGOOD_DB_MODE="production",
        STOCKGOOD_PUBLIC_ONLY="true",
        STOCKGOOD_COOKIE_SECURE="true",
        PYTHONUTF8="1",
    )
    python = Path(sys.executable)
    if python.name.lower() == "pythonw.exe":
        python = python.with_name("python.exe")
    command = [str(python), "-m", "uvicorn", "app.main:app", "--host", "127.0.0.1", "--port", str(CUSTOMER_PORT)]
    while True:
        # 员工进程启动时会更新数据库结构，等它好了再开
        while not listening(STAFF_PORT):
            time.sleep(2)
        with (LOGS / "customer.log").open("wb") as out:
            code = subprocess.call(
                command, cwd=ROOT / "backend", env=env, stdin=subprocess.DEVNULL,
                stdout=out, stderr=subprocess.STDOUT, creationflags=HIDDEN,
            )
        log(f"customer process ended ({code}), starting again")
        time.sleep(RETRY_SECONDS)


def keep_connected(host: str) -> None:
    command = [
        "ssh", "-T",
        "-o", "BatchMode=yes",
        "-o", "ConnectTimeout=20",
        "-o", "ServerAliveInterval=30",
        "-o", "ServerAliveCountMax=3",
        "-R", f"127.0.0.1:{SERVER_PORT}:127.0.0.1:{CUSTOMER_PORT}",
        host,
    ]
    tunnel_log = LOGS / "customer-tunnel.log"
    while True:
        log("connecting")
        with tunnel_log.open("wb") as out, (LOGS / "customer-link.log").open("ab") as err:
            code = subprocess.call(
                command, stdin=subprocess.DEVNULL, stdout=out, stderr=err, creationflags=HIDDEN
            )
        tunnel_log.write_bytes(b"")  # 断开后员工页不再显示网址
        log(f"disconnected ({code}), trying again in {RETRY_SECONDS} seconds")
        time.sleep(RETRY_SECONDS)


def main() -> int:
    LOGS.mkdir(parents=True, exist_ok=True)
    words = CONFIG.read_text(encoding="utf-8-sig").split() if CONFIG.is_file() else []
    if not words or words[0].startswith("-"):
        log("customer-link.txt has no server name")
        return 1
    lock = socket.socket()
    try:
        lock.bind(("127.0.0.1", LOCK_PORT))
        lock.listen()
    except OSError:
        log("already running")
        return 0
    threading.Thread(target=run_customer_process, daemon=True).start()
    keep_connected(words[0])
    return 0


if __name__ == "__main__":
    sys.exit(main())
