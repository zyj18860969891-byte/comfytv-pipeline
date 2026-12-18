#!/usr/bin/env python3
"""app_remote.py — ComfyTV 远程版 Gradio 面板（ModelScope 免费 CPU 创空间前端）

本面板不跑任何 GPU 任务；所有生成/上传都通过 HTTPS 调用 AutoDL 上的 remote_api.py。
环境变量（在 ModelScope 创空间设置中配置，运行时注入）：
  AUTODL_API_BASE   例如 https://xxxx.trycloudflare.com
  AUTODL_API_TOKEN  AutoDL 端 /root/.comfytv_token 的内容
"""
import argparse
import json
import os
import time
import uuid

import gradio as gr
import requests

API_BASE = os.environ.get("AUTODL_API_BASE", "").rstrip("/")
API_TOKEN = os.environ.get("AUTODL_API_TOKEN", "")
SESSION_ID = uuid.uuid4().hex
RESULT_DIR = os.path.join(os.environ.get("TMPDIR", "/tmp"), "comfytv_results")
os.makedirs(RESULT_DIR, exist_ok=True)

DEFAULTS = {
    "person": [{"id": "elder_default", "label": "老人（贝雷帽·深色棉袄）"}],
    "product": [{"id": "fu_hanging", "label": "福字盘结挂饰（富贵平安）"}],
    "scene": [{"id": "corridor_fu", "label": "白墙走廊·福字挂饰位"}],
    "voice": [{"id": "elder_vo_final", "label": "老人克隆音（13.3s）"}],
    "captions": [{"id": "default_fu", "label": "福字盘结·7 条卖点字幕"}],
}


def _configured():
    return bool(API_BASE and API_TOKEN)


def _headers():
    return {"X-API-Key": API_TOKEN, "X-Session-Id": SESSION_ID}


def _timeout(path=""):
    if path.endswith("/result"):
        return (15, 600)
    if path.endswith("/upload") or path.endswith("/source/upload"):
        return (15, 300)
    return (10, 60)


def _api_get(path):
    r = requests.get(API_BASE + path, headers=_headers(), timeout=_timeout(path))
    r.raise_for_status()
    return r.json()


def _api_post(path, payload=None, files=None, data=None):
    r = requests.post(API_BASE + path, headers=_headers(), json=payload if files is None else None,
                      files=files, data=data, timeout=_timeout(path))
    r.raise_for_status()
    return r.json()


def _api_download(path, dst):
    with requests.get(API_BASE + path, headers=_headers(), timeout=_timeout(path), stream=True) as r:
        r.raise_for_status()
        with open(dst, "wb") as f:
            for chunk in r.iter_content(chunk_size=1024 * 256):
                if chunk:
                    f.write(chunk)
    return dst


def _fetch_assets():
    if not _configured():
        return DEFAULTS
    try:
        return _api_get("/assets")
    except Exception:
        return DEFAULTS


def _choices(assets, kind, fallback=None):
    items = assets.get(kind) or fallback or []
    if not items:
        items = DEFAULTS.get(kind) or []
    return [("%s 【%s】" % (x.get("label") or x["id"], x["id"]), x["id"]) for x in items]


def _first_value(choices):
    return choices[0][1] if choices else ""


def _status_banner():
    if not _configured():
        return ("### ⚠️ 未配置远程 GPU API\n"
                "请在 ModelScope 创空间「设置 → 环境变量」中配置：\n"
                "- `AUTODL_API_BASE`：AutoDL 远程 API 的公网地址\n"
                "- `AUTODL_API_TOKEN`：AutoDL 端 `/root/.comfytv_token`\n"
                "保存后重启创空间。")
    try:
        h = _api_get("/health")
        comfy = "就绪" if h.get("comfyui") else "启动中/未就绪"
        return "### ✅ 已连接远程 GPU API\nComfyUI：%s ｜ 排队：%s ｜ 运行中：%s" % (
            comfy, h.get("jobs_queued", 0), h.get("jobs_running", 0))
    except Exception as e:
        return "### ⚠️ 远程 API 暂时不可达\n`%s`\n配置：`%s`" % (str(e)[:160], API_BASE)


def refresh_choices():
    assets = _fetch_assets()
    persons = _choices(assets, "person")
    products = _choices(assets, "product")
    scenes = _choices(assets, "scene")
    voices = _choices(assets, "voice")
    caps = _choices(assets, "captions")
    return (gr.update(choices=persons), gr.update(choices=products),
            gr.update(choices=scenes), gr.update(choices=voices),
            gr.update(choices=caps))


def upload_source(file):
    if not file:
        return "未选择文件", ""
    if not _configured():
        return "未配置远程 API，无法上传（请先设置环境变量）", ""
    path = file.name if hasattr(file, "name") else str(file)
    try:
        with open(path, "rb") as f:
            r = _api_post("/source/upload", files={"file": (os.path.basename(path), f, "video/mp4")})
        p = r.get("path") or ""
        return "源视频已上传到 AutoDL：%s" % p, p
    except Exception as e:
        return "源视频上传失败：%s" % str(e)[:300], ""


def upload_person(file, name):
    if not file:
        return "未选择文件", *refresh_choices()
    if not _configured():
        return "未配置远程 API", *_fallback_choices()
    try:
        path = file.name if hasattr(file, "name") else str(file)
        with open(path, "rb") as f:
            _api_post("/assets/upload", files={"file": (os.path.basename(path), f, "image/png")},
                      data={"kind": "person", "name": (name or ("person_%s" % time.strftime("%H%M%S"))).strip()})
        return "已登记人物", *refresh_choices()
    except Exception as e:
        return "登记失败：%s" % str(e)[:300], *_fallback_choices()


def upload_product(file, name):
    if not file:
        return "未选择文件", *refresh_choices()
    if not _configured():
        return "未配置远程 API", *_fallback_choices()
    try:
        path = file.name if hasattr(file, "name") else str(file)
        with open(path, "rb") as f:
            _api_post("/assets/upload", files={"file": (os.path.basename(path), f, "image/png")},
                      data={"kind": "product", "name": (name or ("product_%s" % time.strftime("%H%M%S"))).strip()})
        return "已登记产品", *refresh_choices()
    except Exception as e:
        return "登记失败：%s" % str(e)[:300], *_fallback_choices()


def _fallback_choices():
    assets = DEFAULTS
    return (_choices(assets, "person"), _choices(assets, "product"), _choices(assets, "scene"),
            _choices(assets, "voice"), _choices(assets, "captions"))


def start_job(source_path, person, product, scene, voice, caps,
              plate_mode, render_mode, f_edit, f_fx, f_subs, skip_gen):
    if not _configured():
        return "⚠️ 未配置 AUTODL_API_BASE / AUTODL_API_TOKEN，请到创空间设置里填写环境变量并重启。", ""
    payload = {
        "source": source_path or "",
        "person": person, "product": product, "scene": scene, "voice": voice,
        "captions": caps,
        "plate_mode": plate_mode,
        "render_mode": render_mode,
        "flags": {"needs_editable": bool(f_edit), "needs_effects": bool(f_fx),
                  "needs_manual_subs": bool(f_subs), "want_preview": True},
        "skip": "gen,plate,sync" if skip_gen else "",
    }
    try:
        r = _api_post("/jobs", payload=payload)
        return ("已提交任务 %s\n（任务在 AutoDL GPU 上执行）" % r.get("job_id", "")), r.get("job_id", "")
    except Exception as e:
        return "提交失败：%s" % str(e)[:400], ""


def poll_job(job_id):
    if not job_id:
        return "无任务", "", None
    if not _configured():
        return "未配置远程 API", "", None
    try:
        r = _api_get("/jobs/%s" % job_id)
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
            _api_download("/jobs/%s/result" % job_id, dst)
            video = dst
            msg += "\n成片已下载（%s）" % os.path.basename(dst)
        except Exception as e:
            msg += "\n成片下载失败：%s" % str(e)[:200]
    return msg, log, video


def build_ui():
    assets = _fetch_assets()
    persons = _choices(assets, "person")
    products = _choices(assets, "product")
    scenes = _choices(assets, "scene")
    voices = _choices(assets, "voice")
    caps = _choices(assets, "captions")
    with gr.Blocks(title="ComfyTV 二创短视频生成") as demo:
        banner = gr.Markdown(_status_banner())
        gr.Markdown("# ComfyTV 二创短视频生成\nModelScope 前端 → AutoDL GPU 远程执行")
        with gr.Tab("① 素材"):
            src_file = gr.File(label="上传源视频（对标参考）", file_types=["video"], type="filepath")
            src_msg = gr.Textbox(visible=False)
            src_path = gr.Textbox(label="源视频远程路径", interactive=False)
            src_file.change(upload_source, [src_file], [src_msg, src_path])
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
            person_dd = gr.Dropdown(persons, value=_first_value(persons), label="人物")
            product_dd = gr.Dropdown(products, value=_first_value(products), label="产品")
            scene_dd = gr.Dropdown(scenes, value=_first_value(scenes), label="场景（底板资产）")
            voice_dd = gr.Dropdown(voices, value=_first_value(voices), label="音色")
            caps_dd = gr.Dropdown(caps, value=_first_value(caps), label="字幕模板")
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
            skip_gen = gr.Checkbox(label="复用已有镜头（跳过生成，快速验证）", value=False)
            run_btn = gr.Button("开始生成", variant="primary")
            run_msg = gr.Textbox(label="任务状态", interactive=False, lines=4)
            job_id_box = gr.Textbox(label="job id", visible=False)
            status_btn = gr.Button("刷新状态 / 下载成片")
            video_out = gr.Video(label="成片")
            log_box = gr.Textbox(label="运行日志", lines=16, interactive=False)
        p_btn.click(upload_person, [p_file, p_name], [p_msg, person_dd, product_dd, scene_dd, voice_dd, caps_dd])
        pr_btn.click(upload_product, [pr_file, pr_name], [pr_msg, person_dd, product_dd, scene_dd, voice_dd, caps_dd])
        refresh_btn.click(refresh_choices, [], [person_dd, product_dd, scene_dd, voice_dd, caps_dd])
        run_btn.click(start_job, [src_path, person_dd, product_dd, scene_dd, voice_dd, caps_dd,
                                  plate_mode, render_mode, f_edit, f_fx, f_subs, skip_gen],
                      [run_msg, job_id_box])
        status_btn.click(poll_job, [job_id_box], [run_msg, log_box, video_out])
    return demo


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--host", default="0.0.0.0")
    ap.add_argument("--port", type=int, default=7860)
    a = ap.parse_args()
    host = os.environ.get("GRADIO_SERVER_NAME") or a.host
    port = int(os.environ.get("GRADIO_SERVER_PORT") or a.port)
    build_ui().launch(server_name=host, server_port=port, show_error=True)


if __name__ == "__main__":
    main()
