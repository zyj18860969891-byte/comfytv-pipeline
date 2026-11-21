#!/usr/bin/env bash
# 部署到 AutoDL 云端：把本目录同步到 /root/comfytv 并检查依赖
set -e
DST=${1:-/root/comfytv}
mkdir -p "$DST"
rsync -a --exclude work --exclude __pycache__ ./ "$DST"/
cd "$DST"
python3 -c "import cv2, numpy, mediapipe; print('deps OK', numpy.__version__, cv2.__version__)"
python3 -m py_compile analyze_shots.py chain_gen.py lipsync_all.py assemble.py make_plate.py pipeline.py
echo "部署完成: $DST"
echo "下一步: python3 /root/comfytv/pipeline.py --config /root/comfytv/shots.json"
