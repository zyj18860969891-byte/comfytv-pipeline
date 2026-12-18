#!/usr/bin/env python3
"""app.py — ComfyTV 生成面板（Gradio）

启动:
  python3 webapp/app.py --host 0.0.0.0 --port 7001

功能:
  - 上传/选择：源视频、人物、产品、音色、文案、场景、字幕
  - 新建：人物/产品上传登记、音色从音频或视频提取、文案生成配音
  - 底板模式：auto / reuse / generate
  - 交付方式：cloud_final / local_draft / both + 需求勾选
  - 一键生成：后台跑 pipeline.py，面板显示进度与日志
"""
import argparse
import glob
import json
import os
import subprocess
import sys
import threading
import time
import uuid

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
ASSETS = os.path.join(ROOT, "assets")
WORK = os.path.join(ROOT, "work")
sys.path.insert(0, ROOT)

import gradio as gr  # noqa: E402

import delivery  # noqa: E402
import voice_utils as vu  # noqa: E402

JOBS = {}


def load_json(p, d=None):
    if not os.path.exists(p):
        return d if d is not None else {}
    with open(p, encoding="utf-8") as f:
        return json.load(f)


def registry():
    return load_json(os.path.join(ASSETS, "registry.json"))


def _labeled(reg, kind, default_id):
    """把资产库转成 [(中文标签, id), ...]"""
    out = []
    for k, v in reg.get(kind, {}).items():
        label = v.get("label") or k
        out.append(("%s 【%s】" % (label, k), k))
    ids = [i[1] for i in out]
    if default_id not in ids:
        out.insert(0, (default_id, default_id))
    return out or [(default_id, default_id)]


def refresh_choices():
    reg = registry()
    persons = _labeled(reg, "person", "elder_default")
    products = _labeled(reg, "product", "fu_hanging")
    scenes = _labeled(reg, "scene", "corridor_fu")
    caps = _labeled(reg, "captions", "default_fu")
    _v = [("%s 【%s】" % (v["label"], v["id"]), v["id"]) for v in vu.list_voices()]
    voices = [x for x in _v if not x[1].startswith("preset_")] + [x for x in _v if x[1].startswith("preset_")]
    return (gr.update(choices=persons), gr.update(choices=products),
            gr.update(choices=scenes), gr.update(choices=voices),
            gr.update(choices=caps))


def register_asset(kind, name, local_path, label=""):
    reg = registry()
    reg.setdefault(kind, {})
    if kind == "person":
        dst_dir = os.path.join(ASSETS, "person")
    elif kind == "product":
        dst_dir = os.path.join(ASSETS, "product")
    else:
        raise SystemExit("未知类型")
    os.makedirs(dst_dir, exist_ok=True)
    ext = os.path.splitext(local_path)[1] or ".png"
    dst = os.path.join(dst_dir, name + ext)
    subprocess.run(["cp", local_path, dst], check=True)
    reg[kind][name] = {"file": dst, "label": label or name, "created": time.strftime("%Y-%m-%d")}
    with open(os.path.join(ASSETS, "registry.json"), "w", encoding="utf-8") as f:
        json.dump(reg, f, ensure_ascii=False, indent=2)
    return dst


def upload_person(file, name):
    if not file:
        return "未选择文件", *refresh_choices()
    name = (name or "person_%s" % time.strftime("%H%M%S")).strip()
    dst = register_asset("person", name, file, label=name)
    return "已登记人物: " + dst, *refresh_choices()


def upload_product(file, name):
    if not file:
        return "未选择文件", *refresh_choices()
    name = (name or "product_%s" % time.strftime("%H%M%S")).strip()
    dst = register_asset("product", name, file, label=name)
    return "已登记产品: " + dst, *refresh_choices()


def upload_source(file):
    if not file:
        return "未选择文件", ""
    os.makedirs(os.path.join(WORK, "inputs"), exist_ok=True)
    dst = os.path.join(WORK, "inputs", "source_%s.mp4" % time.strftime("%H%M%S"))
    subprocess.run(["cp", file, dst], check=True)
    return "源视频: " + dst, dst


def import_voice_ui(file, vid, label, separate):
    if not file:
        return "未选择文件", *refresh_choices()
    vid = (vid or "voice_%s" % time.strftime("%H%M%S")).strip()
    cmd = [sys.executable, os.path.join(ROOT, "import_voice.py"),
           "--input", file, "--id", vid, "--label", label or vid]
    if separate:
        cmd.append("--separate")
    r = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="ignore")
    ok = r.returncode == 0
    msg = (r.stdout or "")[-600:] if ok else ("失败:\n" + (r.stderr or "")[-800:])
    return msg, *refresh_choices()


def gen_voice_ui(text, voice_id, target_dur):
    if not text.strip():
        return "请输入文案"
    out = os.path.join(WORK, "voice", "gen_%s.m4a" % time.strftime("%H%M%S"))
    os.makedirs(os.path.dirname(out), exist_ok=True)
    cmd = [sys.executable, os.path.join(ROOT, "make_voice.py"),
           "--text", text, "--out", out, "--target-duration", str(target_dur)]
    if voice_id:
        cmd += ["--voice", voice_id]
    r = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="ignore")
    if r.returncode != 0:
        return "配音失败:\n" + (r.stderr or "")[-800:]
    return "配音完成: " + out


def build_config(source, person, product, scene, voice, caps, plate_mode,
                 render_mode, f_edit, f_fx, f_subs):
    base = load_json(os.path.join(ROOT, "shots.example.json"))
    base["name"] = "panel_%s" % time.strftime("%H%M%S")
    base["source"] = source or base.get("source", "")
    base["assets"] = {"person": person, "product": product, "scene": scene}
    base["voice"] = voice
    base["captions"]["asset"] = caps
    base["captions"]["texts_file"] = os.path.join(ASSETS, "captions", caps + ".json") if caps else ""
    base["captions"]["enabled"] = bool(caps)
    # 清掉示例里遗留的默认人物/产品/音频字段，让 resolve_assets 使用上面选择的资产
    for k in ("person", "product", "audio"):
        base.pop(k, None)
    base["delivery"] = {
        "render_mode": render_mode,
        "flags": {"needs_editable": bool(f_edit), "needs_effects": bool(f_fx),
                  "needs_manual_subs": bool(f_subs), "batch": False, "want_preview": True},
        "bgm": "", "sfx": "", "lut": "", "template": "",
    }
    cfg_path = os.path.join(WORK, "panel_%s.json" % time.strftime("%H%M%S"))
    os.makedirs(WORK, exist_ok=True)
    with open(cfg_path, "w", encoding="utf-8") as f:
        json.dump(base, f, ensure_ascii=False, indent=2)
    return cfg_path, base


def start_job(cfg_path, skip="", plate_mode=""):
    job_id = uuid.uuid4().hex[:8]
    log = os.path.join(WORK, "logs", job_id + ".log")
    os.makedirs(os.path.dirname(log), exist_ok=True)

    def runner():
        with open(log, "w", encoding="utf-8") as f:
            cmd = [sys.executable, os.path.join(ROOT, "pipeline.py"), "--config", cfg_path]
            if skip:
                cmd += ["--skip", skip]
            if plate_mode:
                cmd += ["--plate-mode", plate_mode]
            p = subprocess.Popen(cmd,
                                 stdout=f, stderr=subprocess.STDOUT)
            JOBS[job_id] = {"proc": p, "log": log, "start": time.time()}
            p.wait()
            JOBS[job_id]["done"] = True

    t = threading.Thread(target=runner, daemon=True)
    t.start()
    return job_id, log


def status(job_id):
    if not job_id or job_id not in JOBS:
        return "无任务"
    j = JOBS[job_id]
    log = j["log"]
    txt = ""
    if os.path.exists(log):
        txt = open(log, encoding="utf-8", errors="ignore").read()[-4000:]
    state = "完成" if j.get("done") else "运行中"
    return "%s | 日志: %s\n\n%s" % (state, log, txt)


def run_all(source, person, product, scene, voice, caps, plate_mode,
            render_mode, f_edit, f_fx, f_subs, skip_gen=False):
    cfg_path, _ = build_config(source, person, product, scene, voice, caps,
                               plate_mode, render_mode, f_edit, f_fx, f_subs)
    job_id, log = start_job(cfg_path, "gen,plate,sync" if skip_gen else "", plate_mode=plate_mode)
    _plate_cn = {"auto": "自动判断", "reuse": "复用已有底板", "generate": "重新生成底板"}
    _mode_cn = {"cloud_final": "云端成片", "local_draft": "本地剪映工程", "both": "两者都要"}
    return ("已启动任务 %s\n配置: %s\n日志: %s\n交付方式: %s"
            % (job_id, cfg_path, log, _mode_cn.get(render_mode, render_mode))), job_id


def build_ui():
    reg = registry()
    persons = _labeled(reg, "person", "elder_default")
    products = _labeled(reg, "product", "fu_hanging")
    scenes = _labeled(reg, "scene", "corridor_fu")
    caps = _labeled(reg, "captions", "default_fu")
    _v = [("%s 【%s】" % (v["label"], v["id"]), v["id"]) for v in vu.list_voices()]
    voices = [x for x in _v if not x[1].startswith("preset_")] + [x for x in _v if x[1].startswith("preset_")]

    with gr.Blocks(title="ComfyTV 二创生成") as demo:
        gr.Markdown("# ComfyTV 二创短视频生成\n上传素材 → 选择资产 → 一键生成")

        with gr.Tab("① 素材"):
            src_file = gr.File(label="上传源视频（对标参考）", file_types=["video"])
            src_path = gr.Textbox(label="源视频路径", interactive=False)
            src_file.change(upload_source, [src_file], [gr.Textbox(visible=False), src_path])

            with gr.Row():
                with gr.Column():
                    p_file = gr.File(label="上传人物图", file_types=["image"])
                    p_name = gr.Textbox(label="人物资产名", placeholder="elder_v2")
                    p_btn = gr.Button("登记人物")
                    p_msg = gr.Textbox(label="结果", interactive=False)
                with gr.Column():
                    pr_file = gr.File(label="上传产品图", file_types=["image"])
                    pr_name = gr.Textbox(label="产品资产名", placeholder="fu_hanging_v2")
                    pr_btn = gr.Button("登记产品")
                    pr_msg = gr.Textbox(label="结果", interactive=False)

        with gr.Tab("② 选择资产"):
            person_dd = gr.Dropdown(persons, value=persons[0][1], label="人物")
            product_dd = gr.Dropdown(products, value=products[0][1], label="产品")
            scene_dd = gr.Dropdown(scenes, value=scenes[0][1], label="场景（底板资产）")
            voice_dd = gr.Dropdown(voices, value=voices[0][1], label="音色")
            caps_dd = gr.Dropdown(caps, value=caps[0][1], label="字幕模板")
            refresh_btn = gr.Button("刷新列表")

        with gr.Tab("③ 音色与文案"):
            with gr.Row():
                v_file = gr.File(label="上传音频/视频（提取音色）", file_types=["audio", "video"])
                v_id = gr.Textbox(label="新音色 id", placeholder="elder_v2")
                v_label = gr.Textbox(label="音色说明", placeholder="老人·v2")
                v_sep = gr.Checkbox(label="去背景音乐（demucs）", value=False)
                v_btn = gr.Button("提取并登记音色")
            v_msg = gr.Textbox(label="结果", interactive=False)

            copy_text = gr.Textbox(label="文案（可编辑）", lines=3,
                                   value=(reg.get("voice", {}).get(voices[-1], {}) or {}).get("text", ""))
            dur = gr.Number(label="目标时长（秒）", value=13.3)
            gen_voice_btn = gr.Button("生成配音")
            voice_msg = gr.Textbox(label="配音结果", interactive=False)

        with gr.Tab("④ 生成与交付"):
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
            status_btn = gr.Button("刷新状态")
            log_box = gr.Textbox(label="运行日志", lines=18, interactive=False)

        p_btn.click(upload_person, [p_file, p_name], [p_msg, person_dd, product_dd, scene_dd, voice_dd, caps_dd])
        pr_btn.click(upload_product, [pr_file, pr_name], [pr_msg, person_dd, product_dd, scene_dd, voice_dd, caps_dd])
        v_btn.click(import_voice_ui, [v_file, v_id, v_label, v_sep], [v_msg, person_dd, product_dd, scene_dd, voice_dd, caps_dd])
        gen_voice_btn.click(gen_voice_ui, [copy_text, voice_dd, dur], [voice_msg])
        refresh_btn.click(refresh_choices, [], [person_dd, product_dd, scene_dd, voice_dd, caps_dd])
        run_btn.click(run_all, [src_path, person_dd, product_dd, scene_dd, voice_dd, caps_dd,
                                plate_mode, render_mode, f_edit, f_fx, f_subs, skip_gen],
                      [run_msg, job_id_box])
        status_btn.click(status, [job_id_box], [log_box])

    return demo


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--host", default="0.0.0.0")
    ap.add_argument("--port", type=int, default=7001)
    a = ap.parse_args()
    demo = build_ui()
    demo.launch(server_name=a.host, server_port=a.port, show_error=True)


if __name__ == "__main__":
    main()
