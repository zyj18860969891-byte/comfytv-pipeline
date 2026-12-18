#!/usr/bin/env bash
# start_remote.sh — AutoDL 端：ComfyUI(6006) + 远程 API(8001) + 可选 Cloudflare 隧道
# 用法：
#   bash start_remote.sh              # 仅启动本地服务
#   INSTALL_TUNNEL=1 bash start_remote.sh   # 自动下载 cloudflared 并开公网隧道
set -u

HOME_DIR=/root/comfytv
TOKEN_FILE=/root/.comfytv_token
API_PORT=${API_PORT:-8001}
LOG_MAIN=/root/remote_api.log
LOG_TUN=/root/tunnel.log

# 1) 生成/读取 API Token
if [ ! -s "$TOKEN_FILE" ]; then
  python3 -c "import secrets; print(secrets.token_urlsafe(32))" > "$TOKEN_FILE"
  chmod 600 "$TOKEN_FILE"
  echo "已生成新 Token: $TOKEN_FILE"
fi
export COMFYTV_API_TOKEN=$(cat "$TOKEN_FILE")

# 2) ComfyUI（6006）
if ! curl -s -m 3 http://127.0.0.1:6006/ >/dev/null 2>&1; then
  echo "启动 ComfyUI (6006) ..."
  cd /root/ComfyUI
  nohup python3 main.py --listen 0.0.0.0 --port 6006 --bf16-vae --disable-pinned-memory > /root/comfy.log 2>&1 &
  for i in $(seq 1 60); do
    curl -s -m 2 http://127.0.0.1:6006/ >/dev/null 2>&1 && break
    sleep 2
  done
fi

# 3) 远程 API（8001）
python3 -c "import fastapi, uvicorn, multipart" 2>/dev/null || \
  pip install -q -i https://mirrors.aliyun.com/pypi/simple -r "$HOME_DIR/requirements-remote.txt"
pkill -f "remote_api.py" 2>/dev/null || true
sleep 1
cd "$HOME_DIR"
nohup env COMFYTV_API_TOKEN="$COMFYTV_API_TOKEN" python3 remote_api.py --host 0.0.0.0 --port "$API_PORT" > "$LOG_MAIN" 2>&1 &
echo "远程 API 启动中 (:$API_PORT)"
sleep 3
curl -s -m 5 "http://127.0.0.1:$API_PORT/health" || echo "API 尚未就绪，查看 $LOG_MAIN"

# 4) 隧道（可选）
if [ "${INSTALL_TUNNEL:-0}" = "1" ] && ! command -v cloudflared >/dev/null 2>&1; then
  echo "安装 cloudflared ..."
  (wget -q -O /usr/local/bin/cloudflared https://github.com/cloudflare/cloudflared/releases/latest/download/cloudflared-linux-amd64 \
    || wget -q -O /usr/local/bin/cloudflared https://gh-proxy.com/https://github.com/cloudflare/cloudflared/releases/latest/download/cloudflared-linux-amd64 \
    || wget -q -O /usr/local/bin/cloudflared https://ghfast.top/https://github.com/cloudflare/cloudflared/releases/latest/download/cloudflared-linux-amd64) && chmod +x /usr/local/bin/cloudflared
fi

if command -v cloudflared >/dev/null 2>&1; then
  pkill -f "cloudflared tunnel" 2>/dev/null || true
  nohup cloudflared tunnel --url "http://127.0.0.1:$API_PORT" > "$LOG_TUN" 2>&1 &
  sleep 8
  URL=$(grep -oE 'https://[a-zA-Z0-9.-]+\.trycloudflare\.com' "$LOG_TUN" | tail -1)
  if [ -n "$URL" ]; then
    echo "公网 API 地址: $URL"
  else
    echo "隧道启动中/失败，查看 $LOG_TUN"
  fi
fi

echo
echo "===== 复制到 ModelScope 创空间环境变量 ====="
echo "AUTODL_API_BASE=<你的公网 API 地址，如 https://xxx.trycloudflare.com>"
echo "AUTODL_API_TOKEN=$(cat $TOKEN_FILE)"
echo "============================================"
