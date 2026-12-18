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

---

## 十二、已验证记录与踩坑清单（v1 实测）

### 已完成验证

| 环节 | 结果 |
| --- | --- |
| 资产解析（人物/产品/场景/音色/字幕） | ✅ |
| 空镜底板（reuse / generate） | ✅ |
| 逐镜生成 + 帧链 + 断点续跑 | ✅（镜头 1/2/3 全部生成） |
| 口型精修（自动露脸段 + 失败降级） | ✅（6.8–13.36s 精修成功） |
| 拼接 + 配音 + ESRGAN 1080p | ✅ |
| 云端成片（混音 + 烧字幕） | ✅ 768p / 1080p 均通过 |
| Web 面板（上传/下拉/一键生成） | ✅ 端到端跑通 |

### 踩坑清单（已修复）

| 问题 | 根因 | 修复 |
| --- | --- | --- |
| H3 400 `Invalid video file` | 深度段写在 work/，VHS 只认 ComfyUI/input | 写入 input 并传 basename |
| 生成时长 > 计划 | H3 输出 ≈ 请求 × 1.1–1.3 | 每段强制 `-t` 裁剪 |
| 镜头 <2.1s 报 48 帧错误 | 官方参考策略要求 ≥48 帧 | 镜头最短 2.1s，合并过短镜头 |
| 跨镜头重复走入 | first_frame 非严格首帧 | 提示词「已站定、禁止走入」+ 帧链 + 头裁剪 |
| LatentSync `Face not detected` | 边界帧/侧脸检测失败 | 严格分段 + 单段失败自动保留原画面 |
| 露脸区间为空 | `os.chdir` 后相对路径失效 | 路径转绝对 + 恢复 cwd |
| 预置音色解析失败 | registry 无 preset 条目 | resolve_assets 特判 `preset_*` |
| 面板下拉英文 | 直接用 id | 改用 `(中文标签, id)` 元组 |
| 快速模式仍跑 16 分钟 | 只跳过 gen | 跳过 `gen,plate,sync` |
| ASS 报错 | 头部 `%d` 与字典格式冲突 | 改 `%(play_res_x)d` |
| 中文字幕变方块 | 容器无中文字体 | 安装 fonts-noto-cjk |

### 性能参考（RTX 5090 32G）

| 步骤 | 耗时 |
| --- | --- |
| 生成底板（13.3s） | 约 16 分钟 |
| 单镜头生成（2–6s） | 4–10 分钟 |
| LatentSync（165 帧） | 5–8 分钟 |
| ESRGAN 1080p（13s） | 2–4 分钟 |
| 完整一条视频（3 镜头 + 精修 + 1080p） | 40–60 分钟 |

## 十三、发布为 AutoDL 镜像

```bash
# ① 推送到 GitHub
cd /root/comfytv
git init && git add . && git commit -m "ComfyTV pipeline v1"
git branch -M main
git remote add origin https://github.com/<你的账号>/comfytv-pipeline.git
git push -u origin main
```

```bash
# ② 构建镜像并上传到 AutoDL 镜像仓库（按 AutoDL 文档）
docker build -f docker/Dockerfile -t comfytv:v1 .
```

```text
# ③ AutoDL 控制台 → 发布镜像
GitHub 仓库地址：https://github.com/<你>/comfytv-pipeline
镜像名称：comfytv-pipeline
镜像描述：ComfyUI+MiniMaxH3+LatentSync 二创短视频流水线（含 Web 面板）
```

启动后自动提供：
- `:6006` ComfyUI
- `:6008` 生成面板
- `:8888` JupyterLab

> 模型权重（H3 / LatentSync / VAE / buffalo_l）体积大，不打包进镜像，需在实例数据盘放置或做启动时下载脚本。

---

## 十四、ModelScope 免费 CPU 前端 + AutoDL 远程 GPU API

适用场景：ModelScope 创空间免费 CPU 资源（2 核 / 16G）只跑 UI，H3 等 GPU 任务仍在 AutoDL 实例执行。

### AutoDL 端（GPU 实例）

```bash
cd /root/comfytv
pip install -i https://mirrors.aliyun.com/pypi/simple -r requirements-remote.txt
bash start_remote.sh                       # 起 ComfyUI(6006) + 远程 API(8001)
# 需要公网 HTTPS 地址（自动下载 cloudflared 并开隧道）：
INSTALL_TUNNEL=1 bash start_remote.sh
```

输出会给出公网 API 地址与 Token（Token 同时保存在 `/root/.comfytv_token`）。

远程 API 接口（均需 `X-API-Key: <token>`，`/health` 除外）：

| 方法 | 路径 | 说明 |
| --- | --- | --- |
| GET | `/health` | 健康检查（含 ComfyUI 状态） |
| GET | `/assets` | 资产库（人物/产品/场景/音色/字幕） |
| POST | `/assets/upload` | 上传并登记人物/产品图（multipart: file/kind/name） |
| POST | `/source/upload` | 上传源视频（multipart: file），返回 AutoDL 端路径 |
| POST | `/jobs` | 提交生成任务（JSON：person/product/scene/voice/captions/plate_mode/render_mode/flags/skip） |
| GET | `/jobs/{id}` | 任务状态 + 日志尾部 |
| GET | `/jobs/{id}/result` | 下载成片 mp4 |

### ModelScope 端（Gradio 免费 CPU 创空间）

目录：`pipeline/modelscope_gradio_studio/`（`app.py`、`requirements.txt`、`README.md`、`ms_deploy.json`、`samples/`）。

**默认 = 公开产品展示页 + 访问码隐藏生成区**（`app.py`）：
- 公开区域展示产品介绍、能力、流程、示例成片、适用场景、FAQ、合作联系方式
- **默认不执行在线生成，不调用 AutoDL GPU，不产生 GPU 费用**
- 页面提示：真实使用请在 ModelScope 本创空间主页私信作者
- 输入有效访问码后，才显示生成面板；每个会话独立 `X-Session-Id`，任务/上传资产/成片按会话隔离
- 环境变量：`ACCESS_CODES`（逗号分隔）、`AUTODL_API_BASE`、`AUTODL_API_TOKEN`

部署：

1. 创建「编程式创空间 → SDK: Gradio」，资源选免费 CPU（`platform/2v-cpu-16g-mem`）
2. 上传该目录全部文件（含 `samples/`）并上线

**需要启用真实在线生成时**（改为非公开或加访问码/OAuth 白名单后）：
1. 将 `webapp/app_remote.py` 覆盖创空间里的 `app.py`
2. 在创空间「设置 → 环境变量」配置：
   - `AUTODL_API_BASE` = AutoDL 公网 API 地址
   - `AUTODL_API_TOKEN` = `/root/.comfytv_token` 内容
3. 重启创空间后打开页面：上传素材 → 选择资产 → 开始生成 → 刷新状态/下载成片

> 注意：cloudflared 快速隧道地址每次重启会变化，需要同步更新 `AUTODL_API_BASE`；生产环境请用固定域名（named tunnel / frp / AutoDL 自定义服务）。
> 远程前端目前支持素材上传、资产选择、生成与取片；音色提取/配音生成等高级功能仍留在 AutoDL 面板（`:6008`）或命令行。
