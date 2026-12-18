#!/usr/bin/env bash
# ComfyTV 镜像启动：ComfyUI(6006) + 生成面板(6008) + JupyterLab(8888)
set -e

echo "======== ComfyTV 服务启动 ========"
nvidia-smi || true
free -g || true

# 1) ComfyUI
pkill -f "ComfyUI/main.py" 2>/dev/null || true
cd /root/ComfyUI
nohup python3 main.py --listen 0.0.0.0 --port 6006 \
  --bf16-vae --disable-pinned-memory > /root/comfy.log 2>&1 &
echo "[1/3] ComfyUI 启动中 (PID $!)"

for i in $(seq 1 120); do
  if curl -s -m 2 http://127.0.0.1:6006/object_info >/dev/null 2>&1; then
    echo "      ComfyUI 就绪"
    break
  fi
  sleep 2
done

# 2) 生成面板（6008）
pkill -f "webapp/app.py" 2>/dev/null || true
cd /root/comfytv
nohup python3 webapp/app.py --host 0.0.0.0 --port 6008 > /root/panel.log 2>&1 &
echo "[2/3] 生成面板启动中 (PID $!)"
sleep 8

# 3) JupyterLab（AutoDL 常用 8888）
nohup jupyter lab --allow-root --no-browser --ip=0.0.0.0 --port=8888 \
  --NotebookApp.token='' --NotebookApp.password='' \
  --notebook-dir=/root > /root/jupyter.log 2>&1 &
echo "[3/3] JupyterLab 启动中 (PID $!)"

cat <<'EOF'

======== 可用服务 ========
  ComfyUI   : http://<host>:6006
  生成面板   : http://<host>:6008
  JupyterLab: http://<host>:8888

======== 流水线 ========
  cd /root/comfytv
  python3 pipeline.py --config shots.json          # 完整流程
  python3 pipeline.py --config shots.json --skip gen,plate,sync    # 快速复用

EOF

tail -f /root/comfy.log
