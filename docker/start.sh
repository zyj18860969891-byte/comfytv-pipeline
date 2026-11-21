#!/usr/bin/env bash
# ComfyTV 镜像启动脚本：ComfyUI(6006) + JupyterLab(8888) + 流水线就绪
set -e

echo "=== ComfyTV 容器启动 ==="
nvidia-smi || true

# 1) 启动 ComfyUI
cd /root/ComfyUI
nohup python3 main.py --listen 0.0.0.0 --port 6006 \
  --bf16-vae --disable-pinned-memory > /root/comfy.log 2>&1 &
echo "ComfyUI PID $!"

# 2) 等待就绪
for i in $(seq 1 90); do
  if curl -s -m 2 http://127.0.0.1:6006/object_info >/dev/null 2>&1; then
    echo "ComfyUI ready"
    break
  fi
  sleep 2
done

# 3) 启动 JupyterLab（AutoDL 常用端口）
nohup jupyter lab --allow-root --no-browser --ip=0.0.0.0 --port=8888 \
  --NotebookApp.token='' --NotebookApp.password='' \
  --notebook-dir=/root > /root/jupyter.log 2>&1 &
echo "JupyterLab PID $!"

# 4) 提示
cat <<'EOF'

=== 可用服务 ===
  ComfyUI : http://<host>:6006
  Jupyter : http://<host>:8888

=== 流水线 ===
  cd /root/comfytv
  python3 pipeline.py --config shots.json

EOF

# 保持容器前台
tail -f /root/comfy.log
