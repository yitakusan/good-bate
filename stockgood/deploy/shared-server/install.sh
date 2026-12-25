#!/bin/bash
# 在服务器上安装客户网站。用 root 运行，所在目录要有本目录的其他文件和打包好的 dist/。
#   bash install.sh "ssh-ed25519 AAAA… 电脑的公钥"
# 只新建 /srv/stockgood、两个用户和两个服务，不改 SSH、Caddy 和别的网站。装完隧道没有打开，检查过再开：
#   systemctl enable --now stockgood-tunnel
# 已经装过时再运行，只更新网页和程序文件。
set -euo pipefail
KEY="${1:-}"
HERE="$(cd "$(dirname "$0")" && pwd)"
ROOT=/srv/stockgood
CLOUDFLARED=2026.10.7
CLOUDFLARED_SHA=1f99fb518b83dec2ba8d870a7cc991d82a77e6196295a3d2754ba17ab9f91872

stop() { echo "STOP: $*" >&2; exit 1; }

# ---- 检查，有问题就停，什么都还没有改 ----
[ "$(id -u)" = 0 ] || stop "need root"
[ "$(uname -m)" = x86_64 ] || stop "cloudflared here is for x86_64"
echo "$KEY" | grep -Eq '^ssh-ed25519 [A-Za-z0-9+/=]+( [A-Za-z0-9@._-]+)?$' || stop "give the computer's ssh-ed25519 public key"
for f in customer-site.mjs link.sh stockgood-site.service stockgood-tunnel.service dist/index.html; do
  [ -f "$HERE/$f" ] || stop "missing $f"
done
NODE="$(command -v node)" || stop "no node"
command -v ss >/dev/null || stop "no ss"
case "$(readlink -f "$NODE")" in /root/*|/home/*) stop "node is in a home folder, other users cannot run it" ;; esac
FIRST=no
if [ ! -e "$ROOT/.stockgood" ]; then
  FIRST=yes
  [ ! -e "$ROOT" ] || stop "$ROOT exists and was not made by this script"
  for u in stockgood-web stockgood-link; do ! id "$u" >/dev/null 2>&1 || stop "user $u exists"; done
  for p in 8012 8013; do [ -z "$(ss -Htln "sport = :$p")" ] || stop "port $p is in use"; done
fi
SSHD="$(sshd -T -C user=stockgood-link,host=localhost,addr=127.0.0.1)"
! echo "$SSHD" | grep -Eq '^(allowusers|allowgroups) ' || stop "sshd only lets listed users in"
echo "$SSHD" | grep -Eq '^allowtcpforwarding (yes|all|remote)$' || stop "sshd does not allow forwarding"
echo "$SSHD" | grep -q '^pubkeyauthentication yes$' || stop "sshd does not allow keys"

# ---- 安装 ----
if [ "$FIRST" = yes ]; then
  mkdir -p "$ROOT"
  touch "$ROOT/.stockgood"
  useradd --system --no-create-home --home-dir /nonexistent --shell /usr/sbin/nologin stockgood-web
  useradd --system --no-create-home --home-dir "$ROOT/link-home" --shell /bin/sh stockgood-link
fi
install -d -m 755 "$ROOT/bin" "$ROOT/logs" "$ROOT/link-home" "$ROOT/link-home/.ssh"
if ! echo "$CLOUDFLARED_SHA  $ROOT/bin/cloudflared" | sha256sum -c --status 2>/dev/null; then
  curl -fsSL --max-time 900 -o "$ROOT/bin/cloudflared.new" \
    "https://github.com/cloudflare/cloudflared/releases/download/$CLOUDFLARED/cloudflared-linux-amd64"
  echo "$CLOUDFLARED_SHA  $ROOT/bin/cloudflared.new" | sha256sum -c --status || stop "cloudflared checksum is wrong"
  chmod 755 "$ROOT/bin/cloudflared.new"
  mv "$ROOT/bin/cloudflared.new" "$ROOT/bin/cloudflared"
fi
install -m 644 "$HERE/customer-site.mjs" "$HERE/link.sh" "$ROOT/"
# 新网页先放好再换上，旧的留一份
rm -rf "$ROOT/dist.new" "$ROOT/dist.old"
cp -r "$HERE/dist" "$ROOT/dist.new"
chown -R root:root "$ROOT/dist.new"
chmod -R u=rwX,go=rX "$ROOT/dist.new"
[ ! -d "$ROOT/dist" ] || mv "$ROOT/dist" "$ROOT/dist.old"
mv "$ROOT/dist.new" "$ROOT/dist"

echo "restrict,port-forwarding,permitlisten=\"127.0.0.1:8013\",permitopen=\"127.0.0.1:1\",command=\"/bin/sh $ROOT/link.sh\" $KEY" \
  > "$ROOT/link-home/.ssh/authorized_keys"
chmod 644 "$ROOT/link-home/.ssh/authorized_keys"
touch "$ROOT/logs/tunnel.log"
chown stockgood-web:stockgood-link "$ROOT/logs/tunnel.log"
chmod 640 "$ROOT/logs/tunnel.log"

install -m 644 "$HERE/stockgood-site.service" "$HERE/stockgood-tunnel.service" /etc/systemd/system/
systemctl daemon-reload
systemctl enable --quiet stockgood-site
systemctl restart stockgood-site
sleep 2
systemctl is-active --quiet stockgood-site || stop "the site did not start: journalctl -u stockgood-site"
for want in "/apply 200" "/orders 404" "/etc/passwd 404" "/api/auth/me 503|200"; do
  code="$(curl -s -o /dev/null -w '%{http_code}' "http://127.0.0.1:8012${want% *}")"
  echo "${want% *} $code"
  echo "$code" | grep -Eqx "${want#* }" || stop "expected ${want#* }"
done
echo "INSTALLED"
