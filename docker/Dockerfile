# ComfyTV 镜像：ComfyUI + MiniMaxH3 节点 + LatentSync + comfytv 流水线 + Web 面板
# 基础镜像：PyTorch 2.5.1 + CUDA 12.4（RTX 5090 可用）
FROM pytorch/pytorch:2.5.1-cuda12.4-cudnn9-devel

ENV DEBIAN_FRONTEND=noninteractive \
    HF_ENDPOINT=https://hf-mirror.com \
    PIP_INDEX_URL=https://pypi.tuna.tsinghua.edu.cn/simple \
    GRADIO_ANALYTICS_ENABLED=False \
    PYTHONUNBUFFERED=1

# 系统依赖（含中文字体，烧字幕必需）
RUN apt-get update && apt-get install -y --no-install-recommends \
    git wget curl ffmpeg unzip zip \
    libgl1 libglib2.0-0 libsm6 libxext6 \
    fonts-noto-cjk fonts-wqy-zenhei \
    && rm -rf /var/lib/apt/lists/* \
    && fc-cache -f

# ---------- ComfyUI ----------
RUN git clone --depth 1 https://github.com/comfyanonymous/ComfyUI.git /root/ComfyUI
RUN pip install --no-cache-dir -r /root/ComfyUI/requirements.txt

# 自定义节点（VideoHelperSuite / KJNodes 为必需）
# 注意：MiniMaxH3 为定制节点，请替换为你实际使用的仓库地址
RUN cd /root/ComfyUI/custom_nodes \
    && git clone --depth 1 https://github.com/Kosinkadink/ComfyUI-VideoHelperSuite.git \
    && git clone --depth 1 https://github.com/kijai/ComfyUI-KJNodes.git \
    && git clone --depth 1 https://github.com/Comfy-Org/ComfyUI-Manager.git || true

# ---------- LatentSync（口型精修） ----------
RUN git clone --depth 1 https://github.com/bytedance/LatentSync.git /root/LatentSync \
    && pip install --no-cache-dir -r /root/LatentSync/requirements.txt || true

# ---------- comfytv 流水线 ----------
COPY . /root/comfytv
RUN pip install --no-cache-dir -r /root/comfytv/requirements.txt \
    && pip install --no-cache-dir -r /root/comfytv/webapp/requirements-web.txt

# 模型与权重需在构建后放到 AutoDL 数据盘（体积过大，不打包进镜像）
#  /root/ComfyUI/models/**             H3 相关模型
#  /root/LatentSync/checkpoints/       latentsync_unet.pt 等
#  /root/sd-vae-ft-mse/                SD VAE
#  /root/LatentSync/checkpoints/auxiliary/models/buffalo_l/  人脸检测

COPY docker/start.sh /root/start.sh
RUN chmod +x /root/start.sh

EXPOSE 6006 6008 8888
CMD ["/root/start.sh"]
