#!/usr/bin/env python3
"""pipeline.py — 一键编排（含交付方式分支）

流程:
  0. resolve_assets   资产引用 → 实际路径
  1. make_plate       场景底板（auto/real/reuse/generate）
  2. chain_gen        逐镜生成 + 链式 + 裁剪
  3. lipsync_all      自动露脸段精修
  4. assemble         拼接 + 配音 + ESRGAN 1080p
  5. delivery         交付决策
       ├─ cloud_final  → render_final（混音+烧字幕）→ final_cloud.mp4
       ├─ local_draft  → export_job（任务入队，本地剪映执行）
       └─ both         → 两者都做

用法:
  python3 pipeline.py --config shots.json [--skip plate,gen,sync,assemble,render]
"""
import argparse
import json
import os
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
WORK = os.path.join(HERE, "work")
sys.path.insert(0, HERE)


def run(script, args):
    cmd = [sys.executable, os.path.join(HERE, script)] + args
    print("\n>>>", " ".join(cmd), flush=True)
    subprocess.run(cmd, check=True)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--config", required=True)
    ap.add_argument("--skip", default="")
    ap.add_argument("--plate-mode", default="auto")
    a = ap.parse_args()

    cfg = json.load(open(a.config, encoding="utf-8"))
    skips = {s.strip() for s in a.skip.split(",") if s.strip()}
    os.makedirs(WORK, exist_ok=True)
    resolved = os.path.join(WORK, "resolved.json")

    # 0) 资产解析
    run("resolve_assets.py", ["--config", a.config, "--out", resolved])
    rcfg = json.load(open(resolved, encoding="utf-8"))

    # 0.5) 把解析出的人物/产品图片同步到 ComfyUI/input（支持任意资产/远程上传资产）
    import shutil
    _ci = os.environ.get("COMFY_INPUT", "/root/ComfyUI/input")
    os.makedirs(_ci, exist_ok=True)
    for _kind in ("person", "product"):
        _fp = ((rcfg.get("resolved") or {}).get(_kind) or {}).get("file")
        if _fp and os.path.exists(_fp):
            _dst = os.path.join(_ci, os.path.basename(_fp))
            try:
                if not os.path.exists(_dst) or os.path.getmtime(_fp) > os.path.getmtime(_dst):
                    shutil.copy2(_fp, _dst)
            except Exception as _e:
                print("⚠️ 同步输入图失败:", _kind, _fp, _e)

    # 1) 底板
    if "plate" not in skips and rcfg.get("plate", {}).get("enabled", True):
        run("make_plate.py", ["--config", resolved, "--mode", a.plate_mode])

    # 2) 逐镜生成
    if "gen" not in skips:
        run("chain_gen.py", ["--config", resolved])

    # 3) 口型精修
    if "sync" not in skips and rcfg.get("lipsync", {}).get("enabled"):
        assembled = os.path.join(WORK, "assemble", "final_video.mp4")
        args = ["--config", resolved]
        if os.path.exists(assembled):
            args += ["--video", assembled]
        run("lipsync_all.py", args)

    # 4) 组装 + 放大
    if "assemble" not in skips:
        synced = os.path.join(WORK, "lipsync", "synced_av.mp4")
        args = ["--config", resolved, "--upscale"]
        if os.path.exists(synced):
            args += ["--video", synced]
        run("assemble.py", args)

    # 5) 交付
    if "render" not in skips:
        import delivery
        dec = delivery.decide(rcfg)
        print("\n交付方式:", dec["mode"], "|", "、".join(dec["reasons"]))

        video = os.path.join(WORK, "assemble", "final_1080.mp4")
        if not os.path.exists(video):
            video = os.path.join(WORK, "assemble", "final_av.mp4")

        if dec["mode"] in ("cloud_final", "both"):
            cap = rcfg.get("captions", {}) or {}
            d = rcfg.get("delivery", {}) or {}
            args = ["--video", video, "--voice", rcfg.get("audio", ""),
                    "--out", os.path.join(WORK, "assemble", "final_cloud.mp4")]
            if cap.get("enabled") and cap.get("texts_file"):
                args += ["--captions", cap["texts_file"]]
            if d.get("bgm"):
                args += ["--bgm", d["bgm"]]
            if d.get("lut"):
                args += ["--lut", d["lut"]]
            run("render_final.py", args)

        if dec["mode"] in ("local_draft", "both"):
            run("export_job.py", ["--config", resolved, "--video", video])

    print("\n✅ 完成")


if __name__ == "__main__":
    main()
