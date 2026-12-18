---
domain:
  - multi-modal
  - cv
  - audio
tags:
  - ComfyUI
  - MiniMaxH3
  - LatentSync
  - 二创短视频
  - 产品展示
models:
  - Comfy-Org/MiniMax-H3
license: Apache License 2.0
deployspec:
  entry_file: app.py
---

# ComfyTV 二创短视频流水线（ModelScope 展示页 + 访问码授权生成）

本创空间包含两部分：

1. **公开产品展示页**（所有人可见）
   - 产品介绍、核心能力、生产流程、交付形式、适用场景、FAQ
   - 真实示例成片 `samples/elder_v14_1080.mp4`
   - 提示：真实使用请在 ModelScope 本创空间主页私信作者
   - **默认不调用 AutoDL，不产生 GPU 费用**
2. **授权生成面板（默认隐藏）**
   - 输入正确访问码后才显示
   - 调用 AutoDL 远程 API（ComfyUI + H3 + LatentSync）
   - 每个会话有独立 session id，本会话上传的资产/任务/成片互相隔离

## 部署

1. 创建「编程式创空间 → SDK: Gradio」→ 资源选免费 CPU（`platform/2v-cpu-16g-mem`）
2. 上传本目录全部文件（`app.py`、`requirements.txt`、`README.md`、`ms_deploy.json`、`samples/`）→ 上线
3. 创空间「设置 → 环境变量」添加：
   - `ACCESS_CODES`：逗号分隔的访问码，例如 `CF-AAAA-1111,CF-BBBB-2222`
   - `AUTODL_API_BASE`：AutoDL 远程 API 公网地址
   - `AUTODL_API_TOKEN`：AutoDL `/root/.comfytv_token` 的内容
4. 保存后重启创空间

> 如果暂不开放线上生成，可以不配置 `AUTODL_API_BASE/AUTODL_API_TOKEN`，只保留公开产品展示页；
> 但若要启用验证入口，请把后台地址/Token 配好。

## AutoDL 端

```bash
cd /root/comfytv
pip install -i https://mirrors.aliyun.com/pypi/simple -r requirements-remote.txt
bash start_remote.sh
# 需要公网地址：
INSTALL_TUNNEL=1 bash start_remote.sh
```

## 多用户说明

- 同一访问码可发给多个客户；每个浏览器会话在验证后获得独立 session id
- 任务串行排队执行（同一时刻一个 pipeline），不会并行抢 GPU
- 本会话上传的人物/产品/源视频/任务状态/成片仅本会话可见
- 历史任务不跨会话展示；如需严格物理隔离，建议按客户开独立 AutoDL 实例

## 资产说明

- 默认示例视频 `samples/elder_v14_1080.mp4` 约 13.6MB；如平台限制仓库单文件大小，可删除 `samples/`，页面会自动显示提示。
- 公开页不加载远程资产库；只有输入访问码后才会请求 `/assets`。
