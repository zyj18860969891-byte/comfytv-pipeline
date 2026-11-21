#!/usr/bin/env bash
# 启动 ComfyTV 生成面板
set -e
cd "$(dirname "$0")/.."
export PYTHONPATH="$PWD:$PYTHONPATH"
exec python3 webapp/app.py --host 0.0.0.0 --port "${1:-7001}"
