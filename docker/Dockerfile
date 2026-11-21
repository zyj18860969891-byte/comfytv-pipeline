# ComfyTV 镜像：ComfyUI + MiniMaxH3 + LatentSync + comfytv 流水线
# 基镜：AutoDL PyTorch 2.x + CUDA 12.4（5090 可用）
FROM pytorch/pytorch:2.5.1-cuda12.4-cudnn9-devel

ENV DEBIAN_FRONTEND=noninteractive \
    HF_ENDPOINT=https://hf-mirror.com \
    PIP_INDEX_URL=https://pypi.tuna.tsinghua.edu.cn/simple \
    PYTHONUNBUFFERED=1

RUN apt-get update && apt-get install -y --no-install-recommends \
    git wget curl ffmpeg libgl1 libglib2.0-0 unzip \
    && rm -rf /var/lib/apt/lists/*

# ---------- ComfyUI ----------
RUN git clone --depth 1 https://github.com/comfyanonymous/ComfyUI.git /root/ComfyUI

# 自定义节点（H3 相关需按实际仓库替换）
RUN cd /root/ComfyUI/custom_nodes \
    && git clone --depth 1 https://github.com/Kosinkadink/ComfyUI-VideoHelperSuite.git \
    && git clone --depth 1 https://github.com/kijai/ComfyUI-KJNodes.git

RUN pip install --no-cache-dir -r /root/ComfyUI/requirements.txt

# ---------- LatentSync ----------
RUN git clone --depth 1 https://github.com/bytedance/LatentSync.git /root/LatentSync \
    && pip install --no-cache-dir -r /root/LatentSync/requirements.txt || true

# ---------- comfytv pipeline ----------
COPY . /root/comfytv
RUN pip install --no-cache-dir -r /root/comfytv/requirements.txt

# 入口
COPY docker/start.sh /root/start.sh
RUN chmod +x /root/start.sh

EXPOSE 6006 8888
CMD ["/root/start.sh"]
