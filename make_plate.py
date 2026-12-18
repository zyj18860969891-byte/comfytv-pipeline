#!/usr/bin/env python3
"""make_plate.py — 场景底板（frames / auto / real / repair / generate）

用法:
  python3 make_plate.py --config shots.json [--mode auto]

模式:
  auto      扫描源视频：有≥1.5s 无人物段 → real；否则 repair 或 generate
  real      源视频直接作底板（真实帧，最准）
  repair    LaMa 单帧修补（人物只遮边角时）
  generate  深度 + 提示词 + 产品图 生成底板（16 分钟）
  reuse     直接复用 scene.plate_video（已在资产库）

输出:
  work/plate.mp4（若有视频）
  work/plate_manifest.json
  /root/ComfyUI/input/plate_f_<t>.jpg（兼容 chain_gen）
"""
import argparse
import json
import os
import subprocess
import sys

WORK = "/root/comfytv/work"
COMFY_INPUT = "/root/ComfyUI/input"
COMFY_OUTPUT = "/root/ComfyUI/output/MiniMaxH3"
POSE_MODEL = "/root/pose_landmarker_full.task"
W, H = 768, 1376


def sh(cmd):
    subprocess.run(cmd, check=True)


def extract(video, t, out_png):
    sh(["ffmpeg", "-y", "-hide_banner", "-loglevel", "error",
        "-ss", str(t), "-i", video, "-frames:v", "1", out_png])


def scan_clean_runs(video, step=0.2, min_run=1.5):
    """返回无人物连续区段 [(s,e), ...]"""
    import cv2
    import mediapipe as mp

    lk = mp.tasks.vision.PoseLandmarker.create_from_options(
        mp.tasks.vision.PoseLandmarkerOptions(
            base_options=mp.tasks.BaseOptions(model_asset_path=POSE_MODEL),
            running_mode=mp.tasks.vision.RunningMode.IMAGE, num_poses=2,
            min_pose_detection_confidence=0.2, min_pose_presence_confidence=0.2))

    cap = cv2.VideoCapture(video)
    fps = cap.get(cv2.CAP_PROP_FPS) or 24
    dur = int(cap.get(cv2.CAP_PROP_FRAME_COUNT)) / fps
    rows = []
    t = 0.0
    while t < dur:
        cap.set(cv2.CAP_PROP_POS_FRAMES, int(t * fps))
        ok, f = cap.read()
        if not ok:
            break
        img = cv2.resize(f, (W, H))
        r = lk.detect(mp.Image(image_format=mp.ImageFormat.SRGB,
                               data=cv2.cvtColor(img, cv2.COLOR_BGR2RGB)))
        has = bool(r.pose_landmarks)
        rows.append((t, has))
        t += step
    cap.release()
    lk.close()

    runs = []
    start = None
    for t, has in rows:
        if not has:
            if start is None:
                start = t
        else:
            if start is not None and t - start >= min_run:
                runs.append((start, t))
            start = None
    if start is not None and rows and rows[-1][0] - start >= min_run:
        runs.append((start, rows[-1][0]))
    return runs


def pick_clean_time(runs, t, tol=0.6):
    for s, e in runs:
        if s - tol <= t <= e + tol:
            return max(s, min(e, t))
    return None


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--config", required=True)
    ap.add_argument("--mode", default="auto")
    a = ap.parse_args()

    cfg = json.load(open(a.config, encoding="utf-8"))
    root = os.path.dirname(os.path.abspath(a.config))
    os.makedirs(WORK, exist_ok=True)
    plate_cfg = cfg.get("plate", {})
    times = plate_cfg.get("first_frames", [0.0])
    manifest = {"mode": a.mode, "frames": {}, "video": None}

    src = plate_cfg.get("source_video", "")
    source_ref = cfg.get("source", "")
    mode = a.mode

    if mode == "auto":
        ref_video = source_ref if source_ref and os.path.exists(source_ref) else src
        print("扫描源视频干净段:", ref_video)
        runs = scan_clean_runs(ref_video) if ref_video and os.path.exists(ref_video) else []
        print("无人物区间:", [(round(s, 2), round(e, 2)) for s, e in runs])
        ok = all(pick_clean_time(runs, t) is not None for t in times)
        mode = "real" if ok else "generate"

    print("底板模式:", mode)

    _has_video = bool((src and os.path.exists(src)) or (source_ref and os.path.exists(source_ref)))
    if mode in ("reuse", "real") and not _has_video:
        print("⚠️ reuse/real 找不到底板视频，回退 generate")
        mode = "generate"

    if mode in ("reuse", "real") and _has_video:
        video = src if (src and os.path.exists(src)) else source_ref
        if mode == "real":
            video = source_ref if (source_ref and os.path.exists(source_ref)) else src
        target = os.path.join(WORK, "plate.mp4")
        sh(["ffmpeg", "-y", "-hide_banner", "-loglevel", "error",
            "-i", video, "-c:v", "libx264", "-crf", "16",
            "-preset", "veryfast", "-pix_fmt", "yuv420p", "-an", target])
        manifest["video"] = target
        for t in times:
            fn = os.path.join(COMFY_INPUT, "plate_f_%s.jpg" % str(t).replace(".", "_"))
            extract(target, t, fn)
            manifest["frames"][str(t)] = fn
            print("首帧:", fn)

    elif mode == "generate":
        prompt = plate_cfg.get("prompt", "prompts/plate.txt")
        if not os.path.isabs(prompt):
            prompt = os.path.join(root, prompt)
        depth = plate_cfg.get("depth", "")
        if not os.path.isabs(depth):
            c1 = os.path.join(COMFY_INPUT, depth)
            c2 = os.path.join(root, depth)
            depth = c1 if os.path.exists(c1) else c2
        dur = plate_cfg.get("duration", 13.3)
        product = cfg.get("product") or cfg.get("resolved", {}).get("product", {}).get("file")
        if product and os.path.sep in product:
            product = os.path.basename(product)

        print("生成底板: depth=%s dur=%s product=%s" % (depth, dur, product))
        sh([sys.executable, "/root/run_gen.py", depth, prompt, str(dur), product])

        files = sorted((os.path.join(COMFY_OUTPUT, f) for f in os.listdir(COMFY_OUTPUT)
                        if f.endswith("-audio.mp4")), key=os.path.getmtime)
        if not files:
            raise SystemExit("未找到生成的底板输出")
        target = os.path.join(WORK, "plate.mp4")
        sh(["cp", files[-1], target])
        manifest["video"] = target
        for t in times:
            fn = os.path.join(COMFY_INPUT, "plate_f_%s.jpg" % str(t).replace(".", "_"))
            extract(target, t, fn)
            manifest["frames"][str(t)] = fn
            print("首帧:", fn)

    elif mode == "repair":
        print("repair 模式：请先运行 clean_rect.py 生成修补帧，再作为 source_video 传入")
        raise SystemExit(2)
    else:
        raise SystemExit("未知/缺少素材的模式: " + mode)

    mp_path = os.path.join(WORK, "plate_manifest.json")
    with open(mp_path, "w", encoding="utf-8") as f:
        json.dump(manifest, f, ensure_ascii=False, indent=1)
    print("清单:", mp_path)


if __name__ == "__main__":
    main()
