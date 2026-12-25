#!/bin/sh
# 店主电脑每次用 SSH 连上来都运行这个（写在 authorized_keys 里），把隧道日志传回去，员工页从里面读出现在的网址。
# 电脑睡眠或断网后，旧连接可能还占着端口，新连接就转发不了。所以先断开旧连接，让电脑几秒后再连一次。
mine=$PPID
while [ "$mine" -gt 1 ] && ! grep -q '^sshd' "/proc/$mine/comm"; do
  mine=$(ps -o ppid= -p "$mine" | tr -d ' ')
done
old=$(pgrep -u "$(id -u)" -x 'sshd(-session)?' | grep -vx "$mine")
if [ -n "$old" ]; then
  kill $old
  echo "closed an older connection, please reconnect" >&2
  exit 0
fi
exec tail -n 200 -F "${STOCKGOOD_TUNNEL_LOG:-/srv/stockgood/logs/tunnel.log}" 2>/dev/null
