#!/usr/bin/env python3
"""lipsync_all.py — 自动检测露脸段并用 LatentSync 精修，再重组

用法:
  python3 lipsync_all.py --config shots.json [--video final.mp4] [--audio vo.m4a]

流程:
  1. 逐帧用 insightface 检测人脸（CPU，快）
  2. 按"可检测/不可检测"切成连续段
  3. 只对可检测段调用 LatentSync（每段一次）
  4. 用原片帧补回不可检测段
  5. 按原始时间轴重组，输出 synced.mp4
"""
import argparse
import json
import os
import shutil
import subprocess
import sys

import cv2

LATENTSYNC = "/root/LatentSync"
WORK = "/root/comfytv/work/lipsync"
INSPECT_FPS = 0.04


def sh(cmd, **kw):
    subprocess.run(cmd, check=True, **kw)


def ffprobe_dur(path):
    out = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration",
                          "-of", "csv=p=0", path], capture_output=True, text=True)
    try:
        return float(out.stdout.strip())
    except Exception:
        return 0.0


def scan_faces(video, min_w=50, min_h=80, score=0.5):
    """返回每个采样点的 (t, has_face)"""
    _cwd = os.getcwd()
    os.chdir(LATENTSYNC)
    video = os.path.abspath(video)
    from insightface.app import FaceAnalysis  # noqa
    app = FaceAnalysis(name="buffalo_l", root="checkpoints/auxiliary",
                       providers=["CPUExecutionProvider"])
    app.prepare(ctx_id=-1, det_size=(512, 512))

    cap = cv2.VideoCapture(video)
    fps = cap.get(cv2.CAP_PROP_FPS) or 24
    total = int(cap.get(cv2.CAP_PROP_FRAME_COUNT))
    dur = total / fps
    rows = []
    t = 0.0
    while t < dur:
        cap.set(cv2.CAP_PROP_POS_FRAMES, int(t * fps))
        ok, f = cap.read()
        if not ok:
            break
        faces = app.get(f)
        good = []
        for x in faces:
            bw = float(x.bbox[2] - x.bbox[0])
            bh = float(x.bbox[3] - x.bbox[1])
            ratio = bw / max(bh, 1e-6)
            if bw >= min_w and bh >= min_h and x.det_score >= score and 0.2 <= ratio <= 1.5:
                good.append(x)
        rows.append((round(t, 2), bool(good)))
        t += INSPECT_FPS
    cap.release()
    os.chdir(_cwd)
    return rows, dur


def to_runs(rows, dur, max_gap=0.3):
    """把有脸帧聚成连续区间；容忍小间隙"""
    runs = []
    start = None
    last_good = None
    for t, good in rows:
        if good:
            if start is None:
                start = t
            last_good = t
        else:
            if start is not None and (t - last_good) > max_gap:
                runs.append((start, last_good))
                start = None
    if start is not None:
        runs.append((start, last_good))
    # 去掉过短区间
    return [(max(0, s), min(dur, e)) for s, e in runs if e - s >= 0.4]


def run_latentsync(video, audio, out, steps, gs):
    cmd = [sys.executable, "-m", "scripts.inference",
           "--unet_config_path", "configs/unet/stage2.yaml",
           "--inference_ckpt_path", "checkpoints/latentsync_unet.pt",
           "--video_path", video, "--audio_path", audio,
           "--video_out_path", out,
           "--guidance_scale", str(gs), "--inference_steps", str(steps)]
    env = dict(os.environ, HF_ENDPOINT=os.environ.get("HF_ENDPOINT", "https://hf-mirror.com"))
    subprocess.run(cmd, cwd=LATENTSYNC, check=True, env=env)


def cut(src, start, dur, out, silent=True, fps=None):
    args = ["ffmpeg", "-y", "-hide_banner", "-loglevel", "error", "-ss", str(start), "-t", str(dur), "-i", src]
    if silent:
        args += ["-an"]
    if fps:
        args += ["-vf", "fps=%d" % fps]
    args += ["-c:v", "libx264", "-crf", "16", "-preset", "veryfast", "-pix_fmt", "yuv420p", out]
    sh(args)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--config", required=True)
    ap.add_argument("--video", default="")
    ap.add_argument("--audio", default="")
    a = ap.parse_args()

    cfg = json.load(open(a.config, encoding="utf-8"))
    root = os.path.dirname(os.path.abspath(a.config))
    os.makedirs(WORK, exist_ok=True)

    video = a.video or os.path.join(WORK, "..", "assemble", "final_video.mp4")
    audio = a.audio or cfg["audio"]
    ls = cfg.get("lipsync", {})
    fps = cfg.get("fps", 24)
    steps = ls.get("steps", 20)
    gs = ls.get("guidance_scale", 1.5)
    max_gap = ls.get("max_bad_gap", 0.3)

    video = os.path.abspath(video)
    audio = os.path.abspath(audio)
    if not os.path.exists(video):
        raise SystemExit("找不到输入视频: " + video)

    print("扫描人脸:", video)
    rows, dur = scan_faces(video)
    runs = to_runs(rows, dur, min(max_gap, 0.06))
    print("露脸区间:", [(round(s, 2), round(e, 2)) for s, e in runs])

    if not runs:
        print("⚠️ 未检测到可精修的露脸段，直接使用原视频")
        merged = os.path.join(WORK, "synced_video.mp4")
        final = os.path.join(WORK, "synced_av.mp4")
        sh(["cp", video, merged])
        sh(["ffmpeg", "-y", "-hide_banner", "-loglevel", "error",
            "-i", merged, "-i", audio, "-map", "0:v", "-map", "1:a",
            "-c:v", "copy", "-c:a", "aac", "-b:a", "192k", "-shortest", final])
        print("输出:", final)
        return

    parts = []
    cursor = 0.0
    for idx, (s, e) in enumerate(runs):
        if s > cursor + 0.02:
            seg = os.path.join(WORK, "orig_%d.mp4" % idx)
            cut(video, cursor, s - cursor, seg, silent=True)
            parts.append((cursor, s, seg))
        seg_v = os.path.join(WORK, "face_%d_v.mp4" % idx)
        seg_a = os.path.join(WORK, "face_%d_a.m4a" % idx)
        cut(video, s, e - s, seg_v, silent=True)
        cut(audio, s, e - s, seg_a, silent=False)
        out_raw = os.path.join(WORK, "face_%d_raw.mp4" % idx)
        print("精修段 %d: %.2f–%.2fs" % (idx, s, e))
        try:
            run_latentsync(seg_v, seg_a, out_raw, steps, gs)
        except Exception as exc:
            print("[warn] 该段 LatentSync 失败，保留原画面:", str(exc)[:200])
            sh(["cp", seg_v, out_raw])
        out_24 = os.path.join(WORK, "face_%d_24.mp4" % idx)
        sh(["ffmpeg", "-y", "-hide_banner", "-loglevel", "error", "-i", out_raw,
            "-t", "%.3f" % (e - s), "-vf", "fps=%d" % fps, "-an",
            "-c:v", "libx264", "-crf", "16", "-preset", "veryfast", "-pix_fmt", "yuv420p", out_24])
        parts.append((s, e, out_24))
        cursor = e

    if cursor < dur - 0.02:
        tail = os.path.join(WORK, "orig_tail.mp4")
        cut(video, cursor, dur - cursor, tail, silent=True)
        parts.append((cursor, dur, tail))

    lst = os.path.join(WORK, "concat.txt")
    with open(lst, "w", encoding="utf-8") as f:
        for _, _, p in parts:
            f.write("file '%s'\n" % p)

    merged = os.path.join(WORK, "synced_video.mp4")
    sh(["ffmpeg", "-y", "-hide_banner", "-loglevel", "error", "-f", "concat", "-safe", "0",
        "-i", lst, "-c:v", "libx264", "-crf", "16", "-preset", "veryfast",
        "-pix_fmt", "yuv420p", "-an", merged])

    final = os.path.join(WORK, "synced_av.mp4")
    sh(["ffmpeg", "-y", "-hide_banner", "-loglevel", "error",
        "-i", merged, "-i", audio, "-map", "0:v", "-map", "1:a",
        "-c:v", "copy", "-c:a", "aac", "-b:a", "192k", "-shortest", final])
    print("输出:", final, "时长 %.2f" % ffprobe_dur(final))


if __name__ == "__main__":
    main()
