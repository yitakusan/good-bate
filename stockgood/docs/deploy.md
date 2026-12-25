# Stockgood 服务器部署

- 只把客户网站放到服务器上，数据留在店里的电脑：用「客户网站在服务器，数据在电脑」。
- 整个 Stockgood 都放到服务器上：用「独占一台服务器」。

## 客户网站在服务器，数据在电脑

```text
客户 ── 临时隧道网址 ── cloudflared ── 服务器 127.0.0.1:8012  客户网站（网页文件）
                                            │ 接口
                                       服务器 127.0.0.1:8013
                                            │ SSH，由电脑连出去
                                       电脑 127.0.0.1:8012  客户进程：下单接口、抓取商品
                                       电脑 127.0.0.1:8002  员工后台，照旧，外面没有入口
```

- 服务器上不存客户资料和库存数据，可以和别的网站共用，不改它们的配置，不装 Docker 和 Nginx。
- 电脑关机、睡眠或断网时，客户能打开网页，但会看到「店里的电脑暂时没有连上」，不能抓取和下单。连上后自动恢复。
- 隧道网址在每次重启隧道或服务器时会变，要重新发给客户。现在的网址在员工后台侧栏底部。电脑重启不会变。

### 服务器

文件在 [`deploy/shared-server/`](../deploy/shared-server/)，放到 `/srv/stockgood`：

| 位置 | 内容 |
|---|---|
| `customer-site.mjs`、`link.sh` | 客户网站和 SSH 连接用的脚本 |
| `dist/` | 打包好的 `frontend/dist`。电脑上的版本更新后这里也要换，再重启 `stockgood-site` |
| `bin/cloudflared` | 官方单个文件，核对 SHA256 |
| `logs/tunnel.log` | 隧道日志，要先建好，`stockgood-web` 可写，`stockgood-link` 可读 |

两个用户：`stockgood-web`（不能登录，运行两个服务）和 `stockgood-link`（只给电脑连接用）。`stockgood-link` 的 `authorized_keys` 只有一行，这把密钥只能转发 8013，不能登录服务器，也不能连服务器上的其他端口：

```text
restrict,port-forwarding,permitlisten="127.0.0.1:8013",permitopen="127.0.0.1:1",command="/bin/sh /srv/stockgood/link.sh" ssh-ed25519 …
```

服务：`stockgood-site`（客户网站）、`stockgood-tunnel`（隧道）。

安装和更新都用 `install.sh`。它先检查端口、用户和 SSH 设置，有冲突就停，不改别的网站。把这个目录和打包好的 `dist/` 放在一起，从电脑传过去运行：

```bash
tar czf - customer-site.mjs link.sh install.sh stockgood-*.service dist | ssh 管理员连接 'd=$(mktemp -d) && tar xzf - -C "$d" && bash "$d/install.sh" "ssh-ed25519 电脑的公钥"; rm -rf "$d"'
```

做完「开放前检查」再开隧道：`systemctl enable --now stockgood-tunnel`。

卸载：停用并删除这两个服务文件，删除 `/srv/stockgood` 和两个用户，服务器就和安装前一样。

### 电脑

1. 在 `~/.ssh/config` 里给 `stockgood-link` 加一个名字，用单独的密钥。
2. 在 `stockgood/` 建 `customer-link.txt`，第一行写这个名字。
3. 重新运行 `启动.bat`。它会在后台启动 `scripts/customer_link.py`，没有窗口，断线自己重连。`停止.bat` 会一起停掉。

不想对外开放时，停掉服务器上的 `stockgood-tunnel`，或删掉 `customer-link.txt` 再重启 Stockgood。

### 开放前检查

```bash
for p in /api/orders /api/recipients /orders /apply /api/auth/me; do
  curl -s -o /dev/null -w "$p %{http_code}\n" http://127.0.0.1:8012$p
done
```

前三个必须是 404，后两个是 200。

## 独占一台服务器

（模式 B）单机 VPS + Docker Compose：应用（FastAPI + 静态前端）+ Nginx + 日备。

## 快速开始

1. 复制环境文件并改密钥：

```bash
cp .env.production.example .env.production
# 编辑 SESSION_SECRET、BOOTSTRAP_ADMIN_*、CORS_ORIGINS、域名相关
```

2. 构建并启动：

```bash
docker compose up -d --build
```

3. 浏览器打开 `http://服务器IP/`，用 bootstrap 管理员登录。  
   客户申请页：`/apply`；客户门户：`/me`。

4. HTTPS：把 `fullchain.pem` / `privkey.pem` 放到 `deploy/certs/`，按 [`deploy/nginx.conf`](../deploy/nginx.conf) 注释启用 443，并设 `STOCKGOOD_COOKIE_SECURE=true`。

## 备份与恢复

- 容器 `backup` 每天调用 [`scripts/backup-db.sh`](../scripts/backup-db.sh)，文件在数据卷 `backend/data/backups/`。
- 手动：`docker compose exec backup /app/scripts/backup-db.sh manual`
- 恢复：停应用后，用备份覆盖 `stockgood.sqlite`（并删除对应 `-wal`/`-shm`），再启动。**请先在影子库演练。**

## 健康检查

`GET /api/health` 返回 `status`、磁盘用量、`last_backup`、`user_count`。

## 账号角色

| 角色 | 能力 |
|---|---|
| admin | 全部 + 用户管理 |
| warehouse | 订单/进库/库存/出库/申请处理 |
| finance | 财务写 + 员工只读 |
| customer | 自助注册、我的申请、可绑定提交 |

本地开发无用户且未设 `STOCKGOOD_AUTH_REQUIRED=true` 时，员工 API 仍可无登录访问（与旧行为兼容）。生产务必 `AUTH_REQUIRED=true` 并 bootstrap 管理员。

## 阶段 4（按需，未默认启用）

详见 [`ops-later.md`](ops-later.md)：Postgres、客户地址簿、监控建议；多租户 / 自动下单明确不做。

## 监控建议

- 对 `/api/health` 做外探（Uptime Kuma / 云监控）。
- 告警：`free_bytes` 过低、容器重启、备份目录长时间无新文件。
