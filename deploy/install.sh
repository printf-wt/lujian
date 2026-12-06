#!/usr/bin/env bash
# 在华为云服务器上安装听行云端 MCP 适配服务。
#
# 适用系统：Ubuntu 24.04（自带 Python 3.12）。
# 用法：把项目中的 tinghang/、deploy/ 和 .env 上传到服务器同一目录，
#       然后在该目录执行：sudo bash deploy/install.sh
#
# 服务器上只运行云端部分（MCP 服务和任务队列），不需要 Excel。
# .env 中的两把密钥必须与本地电脑上的 .env 一致。

set -euo pipefail

APP_DIR=/opt/tinghang
SRC_DIR="$(cd "$(dirname "$0")/.." && pwd)"
PORT="${TINGHANG_CLOUD_PORT:-8710}"
PIP_INDEX=https://repo.huaweicloud.com/repository/pypi/simple

if [[ $EUID -ne 0 ]]; then
    echo "请用 sudo 运行。" >&2
    exit 1
fi
if [[ ! -f "$SRC_DIR/.env" ]]; then
    echo "缺少 $SRC_DIR/.env，请把本地的 .env 一并上传。" >&2
    exit 1
fi
for key in TINGHANG_API_KEY TINGHANG_DEVICE_KEY; do
    if ! grep -q "^${key}=.\+" "$SRC_DIR/.env"; then
        echo ".env 中缺少 ${key}。" >&2
        exit 1
    fi
done

apt-get update -y
apt-get install -y python3-venv

id -u tinghang >/dev/null 2>&1 || useradd --system --home "$APP_DIR" --shell /usr/sbin/nologin tinghang

mkdir -p "$APP_DIR"
rm -rf "$APP_DIR/tinghang"
cp -r "$SRC_DIR/tinghang" "$APP_DIR/tinghang"
install -m 600 "$SRC_DIR/.env" "$APP_DIR/.env"
# 在 Windows 上生成的 .env 每行末尾带回车符，会被当成密钥的一部分，必须去掉。
sed -i 's/\r$//' "$APP_DIR/.env"

python3 -m venv "$APP_DIR/.venv"
"$APP_DIR/.venv/bin/pip" install --quiet --index-url "$PIP_INDEX" \
    "mcp==2.3.0" starlette uvicorn

chown -R tinghang:tinghang "$APP_DIR"

cat >/etc/systemd/system/tinghang.service <<UNIT
[Unit]
Description=Tinghang cloud MCP adapter
After=network-online.target
Wants=network-online.target

[Service]
User=tinghang
WorkingDirectory=$APP_DIR
EnvironmentFile=$APP_DIR/.env
Environment=TINGHANG_CLOUD_HOST=0.0.0.0
Environment=TINGHANG_CLOUD_PORT=$PORT
Environment=TINGHANG_STATE_DIR=$APP_DIR/state
Environment=PYTHONUNBUFFERED=1
ExecStart=$APP_DIR/.venv/bin/python -m tinghang.cloud.server
Restart=always
RestartSec=3

[Install]
WantedBy=multi-user.target
UNIT

systemctl daemon-reload
systemctl enable --now tinghang.service
sleep 2

if curl -fsS "http://127.0.0.1:$PORT/healthz" >/dev/null; then
    echo "安装完成，服务已在端口 $PORT 运行。"
    echo "请在华为云控制台的安全组中放行 TCP $PORT 入方向。"
else
    echo "服务未能启动，查看日志：journalctl -u tinghang -n 50" >&2
    exit 1
fi
