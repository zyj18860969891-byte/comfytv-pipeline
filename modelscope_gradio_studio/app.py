#!/usr/bin/env python3
"""ModelScope 创空间前端（公开产品展示 + 访问码隐藏生成区）

默认状态（公开访客）：
  - 只展示产品介绍、示例成片、流程、交付、FAQ、私信联系
  - 不调用 AutoDL API，不产生 GPU 费用

输入有效访问码后：
  - 显示生成面板（上传素材、选择资产、提交任务、刷新状态/下载成片）
  - 通过 HTTPS + X-API-Key + X-Session-Id 调用 AutoDL 远程 API
  - 每个浏览器会话生成独立 session id，任务/资产/成片按会话隔离

环境变量（ModelScope 创空间 → 设置 → 环境变量）：
  AUTODL_API_BASE      AutoDL 公网 API 地址
  AUTODL_API_TOKEN     AutoDL /root/.comfytv_token
  ACCESS_CODES         逗号分隔的访问码列表（例如 CF-AAA-111,CF-BBB-222）
"""
import hmac
import os
import time
import uuid

import gradio as gr
import requests

HERE = os.path.dirname(os.path.abspath(__file__))
SAMPLE_VIDEO = os.path.join(HERE, "samples", "elder_v14_1080.mp4")
SAMPLE_COVER = os.path.join(HERE, "samples", "cover.jpg")

API_BASE = os.environ.get("AUTODL_API_BASE", "").rstrip("/")
API_TOKEN = os.environ.get("AUTODL_API_TOKEN", "")
RESULT_DIR = os.path.join(os.environ.get("TMPDIR", "/tmp"), "comfytv_results")
os.makedirs(RESULT_DIR, exist_ok=True)

ACCESS_CODES = [c.strip() for c in os.environ.get("ACCESS_CODES", "").split(",") if c.strip()]
if not ACCESS_CODES and os.environ.get("ACCESS_CODE", "").strip():
    ACCESS_CODES = [os.environ["ACCESS_CODE"].strip()]

DEFAULTS = {
    "person": [{"id": "elder_default", "label": "老人（贝雷帽·深色棉袄）"}],
    "product": [{"id": "fu_hanging", "label": "福字盘结挂饰（富贵平安）"}],
    "scene": [{"id": "corridor_fu", "label": "白墙走廊·福字挂饰位"}],
    "voice": [{"id": "elder_vo_final", "label": "老人克隆音（13.3s）"}],
    "captions": [{"id": "default_fu", "label": "福字盘结·7 条卖点字幕"}],
}

CONTACT_MD = """
## 联系我们 / 真实使用

本创空间为 **公开产品展示页**：不输入访问码时，页面不会执行视频生成，也不会调用或消耗 AutoDL GPU。

如需真实使用完整出片服务（或开通长期使用权限、批量生产、定制资产/音色/字幕模板）：

1. 在 ModelScope 打开本创空间主页
2. 点击作者头像 → **私信**（说明「二创短视频生产」）
3. 发送：参考视频/对标链接、人物图、产品图、配音文案或样音、目标时长与交付格式
4. 我们会评估素材与工期，再单独提供访问码或定制交付方案
"""


# ---------------- 访问码 & 远程 API ----------------
def _code_ok(code):
    code = (code or "").strip()
    if not code:
        return False
    for c in ACCESS_CODES:
        if hmac.compare_digest(code, c):
            return True
    return False


def _configured():
    return bool(API_BASE and API_TOKEN)


def _headers(sid=""):
    h = {"X-API-Key": API_TOKEN}
    if sid:
        h["X-Session-Id"] = sid
    return h


def _timeout(path=""):
    if path.endswith("/result"):
        return (15, 600)
    if "upload" in path:
        return (15, 300)
    return (10, 60)


def _api_get(path, sid="", timeout=None):
    r = requests.get(API_BASE + path, headers=_headers(sid), timeout=timeout or _timeout(path))
    r.raise_for_status()
    return r.json()


def _api_post(path, payload=None, files=None, data=None, sid="", timeout=None):
    r = requests.post(API_BASE + path, headers=_headers(sid),
                      json=payload if files is None else None,
                      files=files, data=data, timeout=timeout or _timeout(path))
    r.raise_for_status()
    return r.json()


def _api_download(path, dst, sid=""):
    with requests.get(API_BASE + path, headers=_headers(sid), timeout=_timeout(path), stream=True) as r:
        r.raise_for_status()
        with open(dst, "wb") as f:
            for chunk in r.iter_content(chunk_size=1024 * 256):
                if chunk:
                    f.write(chunk)
    return dst


def _choices(assets, kind):
    items = (assets or {}).get(kind) or DEFAULTS.get(kind) or []
    return [("%s 【%s】" % (x.get("label") or x["id"], x["id"]), x["id"]) for x in items]


def _first(choices):
    return choices[0][1] if choices else ""


def _fallback_choices():
    return (_choices(DEFAULTS, "person"), _choices(DEFAULTS, "product"),
            _choices(DEFAULTS, "scene"), _choices(DEFAULTS, "voice"),
            _choices(DEFAULTS, "captions"))


def verify_code(code):
    """验证访问码：成功则显示生成区并创建独立 session id"""
    if not _configured():
        return (gr.update(visible=False), gr.update(), gr.update(), gr.update(), gr.update(),
                gr.update(), "", "⚠️ 后台未配置 AUTODL_API_BASE / AUTODL_API_TOKEN，请联系作者。")
    if not ACCESS_CODES:
        return (gr.update(visible=False), gr.update(), gr.update(), gr.update(), gr.update(),
                gr.update(), "", "⚠️ 未配置访问码，请联系作者。")
    if not _code_ok(code):
        return (gr.update(visible=False), gr.update(), gr.update(), gr.update(), gr.update(),
                gr.update(), "", "❌ 访问码无效，请确认后重试。")
    sid = uuid.uuid4().hex
    try:
        assets = _api_get("/assets", sid)
    except Exception as e:
        return (gr.update(visible=False), gr.update(), gr.update(), gr.update(), gr.update(),
                gr.update(), "", "⚠️ 访问码有效，但后台暂不可达：%s" % str(e)[:150])
    persons = _choices(assets, "person")
    products = _choices(assets, "product")
    scenes = _choices(assets, "scene")
    voices = _choices(assets, "voice")
    caps = _choices(assets, "captions")
    return (gr.update(visible=True),
            gr.update(choices=persons, value=_first(persons)),
            gr.update(choices=products, value=_first(products)),
            gr.update(choices=scenes, value=_first(scenes)),
            gr.update(choices=voices, value=_first(voices)),
            gr.update(choices=caps, value=_first(caps)),
            sid,
            "✅ 访问码有效，已进入生成面板（会话 %s）" % sid[:8])


def refresh_choices(sid):
    if not sid:
        return (gr.update(), gr.update(), gr.update(), gr.update(), gr.update())
    try:
        assets = _api_get("/assets", sid)
    except Exception:
        return (gr.update(), gr.update(), gr.update(), gr.update(), gr.update())
    persons = _choices(assets, "person")
    products = _choices(assets, "product")
    scenes = _choices(assets, "scene")
    voices = _choices(assets, "voice")
    caps = _choices(assets, "captions")
    return (gr.update(choices=persons, value=_first(persons)),
            gr.update(choices=products, value=_first(products)),
            gr.update(choices=scenes, value=_first(scenes)),
            gr.update(choices=voices, value=_first(voices)),
            gr.update(choices=caps, value=_first(caps)))


def upload_source(file, sid):
    if not sid:
        return "请先输入访问码", ""
    if not file:
        return "未选择文件", ""
    path = file if isinstance(file, str) else getattr(file, "name", str(file))
    try:
        with open(path, "rb") as f:
            r = _api_post("/source/upload", files={"file": (os.path.basename(path), f, "video/mp4")}, sid=sid)
        p = r.get("path") or ""
        return "源视频已上传：%s" % p, p
    except Exception as e:
        return "源视频上传失败：%s" % str(e)[:300], ""


def _upload_asset_common(file, name, kind, sid):
    if not sid:
        return ("请先输入访问码", *_fallback_choices())
    if not file:
        return ("未选择文件", *_fallback_choices())
    path = file if isinstance(file, str) else getattr(file, "name", str(file))
    try:
        with open(path, "rb") as f:
            _api_post("/assets/upload",
                      files={"file": (os.path.basename(path), f, "image/png")},
                      data={"kind": kind, "name": (name or ("%s_%s" % (kind, time.strftime("%H%M%S")))).strip()},
                      sid=sid)
        assets = _api_get("/assets", sid)
        return ("已登记到本会话资产库", *_choices6(assets))
    except Exception as e:
        return ("登记失败：%s" % str(e)[:300], *_fallback_choices())


def _choices6(assets):
    return (_choices(assets, "person"), _choices(assets, "product"),
            _choices(assets, "scene"), _choices(assets, "voice"),
            _choices(assets, "captions"))


def upload_person(file, name, sid):
    return _upload_asset_common(file, name, "person", sid)


def upload_product(file, name, sid):
    return _upload_asset_common(file, name, "product", sid)


def start_job(source_path, person, product, scene, voice, caps,
              plate_mode, render_mode, f_edit, f_fx, f_subs, sid):
    if not sid:
        return "请先输入访问码", ""
    if not _configured():
        return "⚠️ 后台未配置 AUTODL_API_BASE / AUTODL_API_TOKEN", ""
    payload = {
        "source": source_path or "",
        "person": person, "product": product, "scene": scene, "voice": voice,
        "captions": caps,
        "plate_mode": plate_mode,
        "render_mode": render_mode,
        "flags": {"needs_editable": bool(f_edit), "needs_effects": bool(f_fx),
                  "needs_manual_subs": bool(f_subs), "want_preview": True},
    }
    try:
        r = _api_post("/jobs", payload=payload, sid=sid)
        return "已提交任务 %s（AutoDL GPU 执行，串行排队）" % r.get("job_id", ""), r.get("job_id", "")
    except Exception as e:
        return "提交失败：%s" % str(e)[:400], ""


def poll_job(job_id, sid):
    if not job_id or not sid:
        return "无任务", "", None
    try:
        r = _api_get("/jobs/%s" % job_id, sid=sid)
    except Exception as e:
        return "查询失败：%s" % str(e)[:300], "", None
    job = r.get("job") or {}
    st = job.get("status") or "unknown"
    log = r.get("log_tail") or ""
    msg = "状态：%s" % st
    if job.get("error"):
        msg += "\n错误：%s" % job["error"]
    video = None
    if st == "done" and job.get("result"):
        try:
            dst = os.path.join(RESULT_DIR, "comfytv_%s.mp4" % job_id)
            _api_download("/jobs/%s/result" % job_id, dst, sid=sid)
            video = dst
            msg += "\n成片已下载（%s）" % os.path.basename(dst)
        except Exception as e:
            msg += "\n成片下载失败：%s" % str(e)[:200]
    return msg, log, video


# ---------------- UI ----------------
def build_ui():
    video_value = SAMPLE_VIDEO if os.path.exists(SAMPLE_VIDEO) else None
    cover_value = SAMPLE_COVER if os.path.exists(SAMPLE_COVER) else None
    with gr.Blocks(title="ComfyTV 二创短视频流水线 | 产品展示") as demo:
        gr.Markdown(
            "# ComfyTV 二创短视频流水线\n"
            "### 一句话生成「对口播 + 对产品 + 对口型」的带货二创成片\n\n"
            "> 本页面为公开产品展示页，**不执行在线生成、不消耗 AutoDL GPU**。"
            "真实使用请查看「合作联系」页私信作者；已有访问码的用户可在下方「授权使用」输入访问码开启生成面板。"
        )
        with gr.Tabs():
            with gr.Tab("📖 产品介绍"):
                with gr.Row():
                    with gr.Column(scale=2):
                        gr.Markdown(
                            """
## 这是什么

**ComfyTV 二创短视频流水线** 是面向电商带货、短视频二创、口播种草场景的一体化生产工具：
上传参考视频与人物/产品素材，自动完成 **镜头拆分 → 视频生成 → 口型精修 → 拼接混音 → 字幕烧录 → 交付成片/剪映工程**。

它解决的是传统「AI 生成只能做几秒、人物/产品不一致、口型对不上、还要手工反复剪辑」的问题。
                            """
                        )
                    with gr.Column(scale=1):
                        if cover_value:
                            gr.Image(value=cover_value, label="示例封面", interactive=False)
                gr.Markdown(
                    """
## 核心能力

| 能力 | 说明 |
| --- | --- |
| **参考视频复刻** | 对标原片的分镜/动作/节奏/场景，逐镜生成并做首尾帧衔接 |
| **人物与产品一致** | 人物、产品可来自资产库或上传，产品位置跨镜头追踪 + 漂移校验 |
| **神韵动作与口型** | MiniMax H3 生成 + LatentSync 自动露脸段口型精修 |
| **声音与情绪** | 老人克隆音/预置音色、文案配音、时长自适应、BGM 闪避混音 |
| **自动化剪辑交付** | 自动拼接、1080p 放大、字幕烧录；可输出云端成片或剪映草稿工程 |
| **资产库与复现** | 人物/产品/场景/音色/字幕模板统一管理；任务日志、断点续跑 |
| **质量检查** | 切点产品位移检测、冻结段检测、镜内漂移检测，提供通过/返工建议 |
                    """
                )
            with gr.Tab("🎬 示例成片"):
                gr.Markdown(
                    "### 示例：老人 × 福字盘结挂饰（1080×1920 / 13.33s）\n"
                    "以下为真实历史成片（展示样片），包含参考视频分镜复刻、老人人物、福字挂饰产品、口播字幕与混音。"
                )
                if video_value:
                    gr.Video(value=video_value, label="示例成片（13.33s / 1080p）", interactive=False)
                else:
                    gr.Markdown("> 示例视频暂未随本仓库打包，请联系作者获取。")
                if cover_value:
                    with gr.Row():
                        gr.Image(value=cover_value, label="封面帧", interactive=False)
            with gr.Tab("⚙️ 生产流程"):
                gr.Markdown(
                    """
## 6 步生产流程

```
① 素材准备      上传参考视频 / 选择人物、产品、场景、音色、字幕模板
② 底板与分镜    扫描干净帧或复用底板；逐镜检查动作、时长与首尾衔接
③ 逐镜生成      MiniMax H3 参考生成：首帧/尾帧/参考图/参考视频约束
④ 口型精修      LatentSync 自动识别露脸区间，分段精修并失败降级
⑤ 拼接与放大    镜头裁剪拼接、配音混音、ESRGAN 1080p 放大
⑥ 交付          云端成片（字幕烧录） / 剪映工程（可再编辑） / 两者
```

### 质量与稳定性保障

- 镜头时长受控、生成结果强制裁剪、切点落在动作中
- 产品参考图锚定 + 跨镜头位移阈值检查
- 断点续跑与任务队列，长任务可恢复
- 全流程日志记录，便于排查与复盘
                    """
                )
            with gr.Tab("📦 交付与适用场景"):
                gr.Markdown(
                    """
## 交付形式

| 交付 | 内容 | 适用 |
| --- | --- | --- |
| **云端成片** | 混音 + 字幕烧录的 mp4，可直接发布 | 快速上新、批量铺量 |
| **本地剪映工程** | 任务包 + 素材，本地剪映生成草稿 | 需要二次剪辑、改字幕/花字/转场 |
| **两者都要** | 预览成片 + 可编辑工程 | 既要快速看效果又要精修 |

## 适用场景

- 电商商品展示/带货口播（福字挂饰、对联、年货、家居饰品等）
- 参考爆款视频的「同款二创」
- 人物 IP 口播、产品种草、场景化展示
- 批量矩阵账号内容生产
                    """
                )
            with gr.Tab("💬 合作联系"):
                gr.Markdown(CONTACT_MD)
            with gr.Tab("❓ 常见问题"):
                with gr.Accordion("这个页面可以直接上传视频生成吗？", open=True):
                    gr.Markdown(
                        "默认**不提供在线生成入口**，也不会连接 AutoDL GPU，因此不会产生 GPU 费用。"
                        "已获得访问码的用户可在下方「授权使用」输入访问码开启生成面板。"
                    )
                with gr.Accordion("真实使用时如何计费？", open=False):
                    gr.Markdown(
                        "本展示页不收费；真实使用按需求评估（单条/套餐/定制交付），"
                        "具体报价与授权方式请私信沟通。"
                    )
                with gr.Accordion("使用什么素材？是否支持我的人物/产品？", open=False):
                    gr.Markdown(
                        "支持上传参考视频、人物图、产品图、音色样本与字幕文案；"
                        "也支持使用资产库中已配置的人物/产品/场景/模板。"
                    )
                with gr.Accordion("成片分辨率、时长和格式？", open=False):
                    gr.Markdown(
                        "默认竖屏 1080×1920、24fps、mp4（H.264 + AAC）；时长按分镜规划，"
                        "常见 10–15 秒，也可扩展。"
                    )
                with gr.Accordion("版权与合规提示", open=False):
                    gr.Markdown(
                        "请确保使用的参考视频、人物肖像、产品图、配音与音乐素材拥有合法授权；"
                        "本工具仅用于合规的原创与二创生产。"
                    )

        # ---------- 访问码入口（未配置后台时对外隐藏，避免公开访客看到测试入口） ----------
        has_backend = _configured()
        with gr.Column(visible=has_backend):
            gr.Markdown("---\n## 🔐 授权使用（已有访问码）")
            with gr.Row():
                code_box = gr.Textbox(label="访问码", placeholder="例如 CF-XXXX-XXXX", type="password")
                verify_btn = gr.Button("验证访问码并进入生成面板", variant="primary")
            auth_msg = gr.Markdown("输入访问码后，下方生成面板才会显示并连接 AutoDL 后台。")
        if not has_backend:
            gr.Markdown("> 🔒 在线生成暂未开放，如需真实使用完整服务请私信作者。")
        state_sid = gr.State("")
        state_job = gr.State("")

        # ---------- 隐藏生成区（默认不显示） ----------
        auth_col = gr.Column(visible=False)
        with auth_col:
            gr.Markdown("### 🛠 生成工作台（已授权）")
            with gr.Tabs():
                with gr.Tab("① 素材"):
                    src_file = gr.File(label="上传源视频（对标参考）", file_types=["video"], type="filepath")
                    src_msg = gr.Textbox(visible=False)
                    src_path = gr.Textbox(label="源视频远程路径", interactive=False)
                    src_file.change(upload_source, [src_file, state_sid], [src_msg, src_path])
                    with gr.Row():
                        with gr.Column():
                            p_file = gr.File(label="上传人物图", file_types=["image"], type="filepath")
                            p_name = gr.Textbox(label="人物资产名", placeholder="elder_v2")
                            p_btn = gr.Button("登记人物")
                            p_msg = gr.Textbox(label="结果", interactive=False)
                        with gr.Column():
                            pr_file = gr.File(label="上传产品图", file_types=["image"], type="filepath")
                            pr_name = gr.Textbox(label="产品资产名", placeholder="fu_hanging_v2")
                            pr_btn = gr.Button("登记产品")
                            pr_msg = gr.Textbox(label="结果", interactive=False)
                with gr.Tab("② 选择资产"):
                    _d = _fallback_choices()
                    person_dd = gr.Dropdown(_d[0], value=_first(_d[0]), label="人物")
                    product_dd = gr.Dropdown(_d[1], value=_first(_d[1]), label="产品")
                    scene_dd = gr.Dropdown(_d[2], value=_first(_d[2]), label="场景（底板资产）")
                    voice_dd = gr.Dropdown(_d[3], value=_first(_d[3]), label="音色")
                    caps_dd = gr.Dropdown(_d[4], value=_first(_d[4]), label="字幕模板")
                    refresh_btn = gr.Button("刷新列表")
                with gr.Tab("③ 生成与交付"):
                    plate_mode = gr.Radio(
                        [("自动判断（扫描源片）", "auto"),
                         ("复用已有底板（最快）", "reuse"),
                         ("重新生成底板（约 16 分钟）", "generate")],
                        value="auto", label="底板模式")
                    render_mode = gr.Radio(
                        [("云端成片（可直接发布）", "cloud_final"),
                         ("本地剪映工程（可再编辑）", "local_draft"),
                         ("两者都要（预览 + 工程）", "both")],
                        value="cloud_final", label="交付方式")
                    with gr.Row():
                        f_edit = gr.Checkbox(label="需要可编辑工程", value=False)
                        f_fx = gr.Checkbox(label="需要花字/复杂转场", value=False)
                        f_subs = gr.Checkbox(label="需要人工精修字幕", value=False)
                    run_btn = gr.Button("开始生成", variant="primary")
                    run_msg = gr.Textbox(label="任务状态", interactive=False, lines=4)
                    status_btn = gr.Button("刷新状态 / 下载成片")
                    video_out = gr.Video(label="成片")
                    log_box = gr.Textbox(label="运行日志", lines=14, interactive=False)

        verify_btn.click(
            verify_code, [code_box],
            [auth_col, person_dd, product_dd, scene_dd, voice_dd, caps_dd, state_sid, auth_msg],
        )
        p_btn.click(upload_person, [p_file, p_name, state_sid],
                    [p_msg, person_dd, product_dd, scene_dd, voice_dd, caps_dd])
        pr_btn.click(upload_product, [pr_file, pr_name, state_sid],
                     [pr_msg, person_dd, product_dd, scene_dd, voice_dd, caps_dd])
        refresh_btn.click(refresh_choices, [state_sid],
                          [person_dd, product_dd, scene_dd, voice_dd, caps_dd])
        run_btn.click(start_job,
                      [src_path, person_dd, product_dd, scene_dd, voice_dd, caps_dd,
                       plate_mode, render_mode, f_edit, f_fx, f_subs, state_sid],
                      [run_msg, state_job])
        status_btn.click(poll_job, [state_job, state_sid], [run_msg, log_box, video_out])

    return demo


def main():
    host = os.environ.get("GRADIO_SERVER_NAME", "0.0.0.0")
    port = int(os.environ.get("GRADIO_SERVER_PORT", "7860"))
    build_ui().launch(server_name=host, server_port=port, show_error=True)


if __name__ == "__main__":
    main()
