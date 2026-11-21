#!/usr/bin/env bash
# download_models.sh — 轻量镜像方案：启动时按需下载公开权重
# 用法：bash docker/download_models.sh [--all]
#
# 说明：
#  - H3（MiniMaxH3）为定制节点，其模型不在公开地址，需手动放置到
#    /root/ComfyUI/models/ 对应目录（见文末清单）
#  - 本脚本只负责公开可下载的辅助模型（LatentSync、VAE、人脸、whisper、LaMa）
set -u

HF="${HF_ENDPOINT:-https://hf-mirror.com}"
CKPT_ROOT="${CKPT_ROOT:-/root}"

log() { echo -e "[models] $*"; }
have() { [ -e "$1" ]; }

# ---------- 1) SD VAE（LatentSync 需要） ----------
VAE_DIR="$CKPT_ROOT/sd-vae-ft-mse"
if have "$VAE_DIR/diffusion_pytorch_model.bin" || have "$VAE_DIR/diffusion_pytorch_model.safetensors"; then
  log "SD VAE 已存在，跳过"
else
  log "下载 SD VAE"
  mkdir -p "$VAE_DIR"
  wget -q -O "$VAE_DIR/config.json" "$HF/stabilityai/sd-vae-ft-mse/resolve/main/config.json" || true
  wget -q -O "$VAE_DIR/diffusion_pytorch_model.bin" \
    "$HF/stabilityai/sd-vae-ft-mse/resolve/main/diffusion_pytorch_model.bin" || log "SD VAE 下载失败，请手动放置"
fi

# ---------- 2) LatentSync 主权重 ----------
LS=/root/LatentSync/checkpoints/latentsync_unet.pt
if have "$LS"; then
  log "LatentSync unet 已存在，跳过"
else
  log "下载 LatentSync unet（约 4.8GB）"
  mkdir -p /root/LatentSync/checkpoints
  wget -q -O "$LS" "$HF/ByteDance/LatentSync-1.5/resolve/main/latentsync_unet.pt" \
    || wget -q -O "$LS" "$HF/ByteDance/LatentSync/resolve/main/latentsync_unet.pt" \
    || log "LatentSync 权重下载失败，请手动放置到 $LS"
fi

# ---------- 3) 人脸检测 buffalo_l ----------
BUF=/root/LatentSync/checkpoints/auxiliary/models/buffalo_l
if have "$BUF/det_10g.onnx" && have "$BUF/w600k_r50.onnx"; then
  log "buffalo_l 已存在，跳过"
else
  log "下载 buffalo_l（约 326MB）"
  mkdir -p "$BUF"
  BASE="$HF/deepghs/insightface/resolve/main/buffalo_l"
  for f in det_10g.onnx 2d106det.onnx 1k3d68.onnx genderage.onnx w600k_r50.onnx; do
    wget -q -O "$BUF/$f" "$BASE/$f" || log "  $f 下载失败"
  done
fi

# ---------- 4) whisper tiny（音频编码） ----------
WH=/root/whisper-tiny
if have "$WH/model.bin"; then
  log "whisper-tiny 已存在，跳过"
else
  log "下载 whisper-tiny（约 150MB）"
  mkdir -p "$WH"
  for f in config.json model.bin tokenizer.json vocab.json merges.txt; do
    wget -q -O "$WH/$f" "$HF/openai/whisper-tiny/resolve/main/$f" || log "  $f 下载失败"
  done
fi

# ---------- 5) LaMa（单帧修补，可选） ----------
LAMA=/root/lama_ckpt/big-lama.pt
if have "$LAMA"; then
  log "LaMa 已存在，跳过"
else
  log "下载 LaMa（约 196MB，可选）"
  mkdir -p /root/lama_ckpt
  wget -q -O "$LAMA" "$HF/okaris/big-lama/resolve/main/big-lama.pt" || log "LaMa 下载失败（可选，不影响主流程）"
fi

# ---------- 6) ModelScope LaMa pipeline（可选） ----------
log "如需单帧修补：pip install simple-lama-inpainting 或使用 ModelScope damo/cv_fft_inpainting_lama"

cat <<'EOF'

======== 仍需手动放置的模型（H3 定制节点） ========
目录：/root/ComfyUI/models/
  - 视频/音频 VAE（minimax_h3_video_vae_*.safetensors 等）
  - CLIP / 文本编码器（qwen3vl_*.safetensors 等）
  - H3 主模型权重
  - 其它该节点要求的权重
说明：这些模型非公开地址，需从你现有实例复制或按节点文档下载。
EOF

log "完成检查"
