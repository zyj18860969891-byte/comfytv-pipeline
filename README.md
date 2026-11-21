# ComfyTV 二创短视频流水线（v1）

把「源片 → 分镜 → 生成 → 口型精修 → 拼接 → 剪映草稿」固化为配置驱动的流水线，
并打包成 **AutoDL 可发布镜像**（ComfyUI + LatentSync 一体实例）。

## 架构

```
shots.json（唯一手工输入）
      │
      ├─ analyze_shots.py   源片分析：切点、产品/人物轨迹 → shots.json
      ├─ make_plate.py      生成"空镜底板"（或使用真实无人物帧）
      ├─ chain_gen.py       逐镜生成：first/last 帧 + 深度 + 3 参考图 + 链式接续
      ├─ lipsync_all.py     自动检测露脸段 → LatentSync 精修 → 重组
      ├─ assemble.py        裁计划时长 + 剪头 → concat → 配音 → ESRGAN 1080p
      └─ make_draft.py      剪映草稿（视频 + 配音 + 精确字幕）
```

## 目录

```
comfytv/
├── shots.example.json      镜头清单模板
├── analyze_shots.py        源片分析
├── chain_gen.py            逐镜生成（调用 ComfyUI API）
├── lipsync_all.py          口型精修（自动分段）
├── assemble.py             组装与放大
├── make_draft.py           剪映草稿
├── prompts/                提示词模板（场景块 / 镜头动作）
└── docker/                 AutoDL 镜像构建
    ├── Dockerfile
    └── start.sh
```

## 环境（AutoDL 5090 已验证）

| 组件 | 版本 |
| --- | --- |
| ComfyUI | 0.37.0 + MiniMaxH3 节点 |
| Python | 3.12 |
| numpy | ≥2（ComfyUI 需要） |
| opencv | 4.11 |
| LatentSync | 独立 venv 或同环境（需 numpy 兼容的 skimage/cv2） |
| ModelScope LaMa | `damo/cv_fft_inpainting_lama`（单帧修补） |

安装：

```bash
pip install -r requirements.txt
python3 -c "import comfyui" 2>/dev/null || true
```

## 快速开始

### 1. 准备素材

```
/root/ComfyUI/input/
├── source.mp4             源视频（对标参考）
├── person.png             人物参考图
└── product.png            产品参考图
```

### 2. 写镜头清单

复制 `shots.example.json`，填入切点、时长、锚点、提示词。

### 3. 跑完整流程

```bash
cd /root/comfytv
python3 analyze_shots.py --source source.mp4 --out shots.json      # 可选：自动分析
python3 chain_gen.py --config shots.json                            # 逐镜生成
python3 lipsync_all.py --config shots.json                         # 口型精修
python3 assemble.py --config shots.json                            # 拼接 + 放大
python3 make_draft.py --config shots.json                          # 剪映草稿
```

## 镜头清单字段

```jsonc
{
  "source": "source.mp4",
  "fps": 24,
  "person": "person.png",
  "product": "product.png",
  "product_ref_size": "max",
  "plate": {                       // 空镜底板（可选）
    "enabled": true,
    "prompt": "prompts/plate.txt",
    "duration": 13.3
  },
  "shots": [
    {
      "id": 1,
      "start": 0.0,
      "end": 6.2,                  // 计划时长 6.2s（生成后强制裁剪）
      "depth": "depth_ext.mp4",    // 该镜头深度段（脚本自动切）
      "anchor": "plate",           // plate / chain / image:<path>
      "prompt": "prompts/shot1.txt",
      "refs": ["person", "product"],
      "head_trim": 0.25            // 开头重复帧裁剪
    }
  ],
  "audio": "vo_final.m4a",         // 完整配音（不切分）
  "lipsync": { "enabled": true, "max_bad_gap": 0.3, "steps": 20 },
  "upscale": { "enabled": true, "method": "esrgan" },
  "captions": "captions.json"
}
```

## 打包成 AutoDL 镜像（提供服务）

1. 仓库推送到 GitHub（本目录即仓库根）
2. AutoDL → 发布镜像 → 填 GitHub 地址 + 镜像名
3. 镜像内包含：
   - ComfyUI + H3 节点、模型权重（按 AutoDL 规范放在 `/root/ComfyUI/models`）
   - LatentSync（`/root/LatentSync`）
   - 本流水线（`/root/comfytv`）
4. 启动脚本 `docker/start.sh`：先起 ComfyUI（6006），再起 JupyterLab/API

## 验收阈值（写进 QA）

| 指标 | 通过 | 警告 | 失败 |
| --- | --- | --- | --- |
| 切点产品位置偏差 | <0.05 | 0.05–0.10 | ≥0.10 |
| 切点人物位置偏差 | <0.06 | 0.06–0.12 | ≥0.12 |
| 开头冻结时长 | <0.10s | 0.10–0.25s | ≥0.25s |
| 段内产品漂移 | <0.08 | 0.08–0.12 | ≥0.12 |

## 已知限制

- H3 生成时长 ≈ 请求 × 1.1–1.3，必须裁剪
- LatentSync 要求每帧可检测到人脸，出画/遮挡帧需跳过
- 空镜底板房间为"接近真实"，不是像素级还原

---

## 十、交付方式（云端成片 / 本地剪映工程）

### 结构

```
云端生成 → 组装(1080p) → delivery.decide()
   ├─ cloud_final  → render_final.py → final_cloud.mp4（混音+烧字幕，可直接发布）
   ├─ local_draft  → export_job.py → jobs/pending/<job>.json
   │                                  → 本地 local_agent.py 轮询 → 剪映草稿（可编辑）
   └─ both         → 两者并行
```

### 决策规则（delivery.py）

| 条件 | 结果 |
| --- | --- |
| 显式 `render_mode` | 按指定 |
| 勾选 needs_editable / needs_effects / needs_manual_subs | both（默认带预览）或 local_draft |
| batch 批量 | cloud_final |
| 默认 | cloud_final |

### 任务队列（本地 agent）

```
jobs/pending/<id>.json      待处理
jobs/processing/<id>.json   处理中
jobs/done/<id>.json         完成（含 result）
jobs/failed/<id>.json       失败（含 error）
```

本地启动：

```bash
python local_agent.py --queue "C:\comfytv\jobs" --tool "C:\...\jy_text_draft.py" --interval 5
```

### 判定“交付给谁”的建议

| 客户需求 | 交付 |
| --- | --- |
| 快速出片、直接发布 | cloud_final |
| 需要改字幕/加花字/复杂转场 | local_draft |
| 先看预览再定稿 | both |

---

## 十一、Web 面板（Gradio）

```bash
pip install -i https://pypi.tuna.tsinghua.edu.cn/simple -q -r webapp/requirements-web.txt
bash webapp/start.sh 7001     # 浏览器打开 http://<host>:7001
```

面板能力：

| 页签 | 功能 |
| --- | --- |
| ① 素材 | 上传源视频、人物图、产品图（自动登记资产） |
| ② 选择资产 | 人物/产品/场景/音色/字幕 下拉 |
| ③ 音色与文案 | 从音频/视频提取音色；文案 → 生成配音（可调目标时长） |
| ④ 生成与交付 | 底板模式（auto/reuse/generate）+ 交付方式（cloud_final/local_draft/both）+ 需求勾选 → 开始生成 → 实时日志 |

说明：面板调用 `pipeline.py`，进度写在 `work/logs/<job>.log`。
