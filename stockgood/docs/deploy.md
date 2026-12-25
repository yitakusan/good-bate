# Stockgood 服务器部署

- 服务器只跑 Stockgood：用下面的「独占一台服务器」。
- 服务器上已经有别的网站：用「和别的网站共用一台服务器」，不装 Docker 和 Nginx，不改现有网站的配置。

## 和别的网站共用一台服务器

```text
客户 ── 临时隧道网址 ── cloudflared ── 127.0.0.1:8012  客户进程，只有 /apply 和 /me
你的电脑 ── SSH 转发 ─────────────── 127.0.0.1:8002  员工进程，外面没有入口
                                     两个进程用同一个数据库
```

文件都在 `/srv/stockgood`，用专门的 `stockgood` 用户运行，服务文件在 [`deploy/shared-server/`](../deploy/shared-server/)。

| 位置 | 内容 |
|---|---|
| `app/` | 本仓库的 `stockgood/`，加上打包好的 `frontend/dist`（在别处打包，不在服务器上跑 npm） |
| `app/backend/data/` | 数据库、图片、每天的备份。更新程序时不能覆盖 |
| `app/logs/` | 隧道日志。第一次要先建好 |
| `venv/` | `python3 -m venv`，装 `backend/requirements.txt` |
| `bin/cloudflared` | 官方单个文件，核对 SHA256 |
| `stockgood.env` | 只有一行 `STOCKGOOD_SESSION_SECRET=随机长字符串`，权限 600 |

启动顺序：`stockgood-staff`（启动时更新数据库结构）、`stockgood-public`、`stockgood-tunnel`，再开 `stockgood-backup.timer`。

开隧道前先在服务器上确认，前三个必须是 404，最后一个是 200：

```bash
for p in /api/orders /api/recipients /orders /apply; do
  curl -s -o /dev/null -w "$p %{http_code}\n" http://127.0.0.1:8012$p
done
```

- **隧道网址**：每次重启隧道或服务器都会变，要重新发给客户。当前网址在员工后台侧栏底部。
- **打开员工后台**：在电脑的 `~/.ssh/config` 里加一个 `stockgood-hk`，运行 `deploy/shared-server/open-staff.bat`。给它单独的密钥，服务器上的 `authorized_keys` 写成 `restrict,port-forwarding,permitopen="127.0.0.1:8002"`，这把密钥就只能打开后台，不能登录服务器。
- **退回**：停掉这几个服务，数据库拷回电脑，再启动电脑上的 Stockgood。两边不要同时用，否则会变成两份数据。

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
