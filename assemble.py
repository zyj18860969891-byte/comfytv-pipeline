#!/usr/bin/env python3
"""assemble.py — 拼接镜头 + 配音 + 放大 1080p

用法:
  python3 assemble.py --config shots.json [--upscale]

输入: work/shots/shot_<id>.mp4（chain_gen 产物）
输出: work/assemble/final_video.mp4, final_av.mp4, final_1080.mp4
"""
import argparse
import json
import os
import subprocess

WORK = "/root/comfytv/work"
OUT = os.path.join(WORK, "assemble")


def sh(cmd):
    subprocess.run(cmd, check=True)


def ffprobe_dur(path):
    out = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration",
                          "-of", "csv=p=0", path], capture_output=True, text=True)
    try:
        return float(out.stdout.strip())
    except Exception:
        return 0.0


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--config", required=True)
    ap.add_argument("--video", default="", help="可选择已精修视频（跳过拼接）")
    ap.add_argument("--upscale", action="store_true")
    a = ap.parse_args()

    cfg = json.load(open(a.config, encoding="utf-8"))
    os.makedirs(OUT, exist_ok=True)
    audio = cfg["audio"]

    if a.video:
        merged = a.video
        print("使用已有视频:", merged)
    else:
        files = []
        for shot in cfg["shots"]:
            p = os.path.join(WORK, "shots", "shot_%d.mp4" % shot["id"])
            if not os.path.exists(p):
                raise SystemExit("缺少镜头文件: " + p)
            files.append(p)

        lst = os.path.join(OUT, "concat.txt")
        with open(lst, "w", encoding="utf-8") as f:
            for p in files:
                f.write("file '%s'\n" % p)

        merged = os.path.join(OUT, "final_video.mp4")
        sh(["ffmpeg", "-y", "-hide_banner", "-loglevel", "error", "-f", "concat", "-safe", "0",
            "-i", lst, "-c:v", "libx264", "-crf", "16", "-preset", "veryfast",
            "-pix_fmt", "yuv420p", "-an", merged])
        print("拼接后: %.2fs" % ffprobe_dur(merged))

    final_av = os.path.join(OUT, "final_av.mp4")
    sh(["ffmpeg", "-y", "-hide_banner", "-loglevel", "error",
        "-i", merged, "-i", audio, "-map", "0:v", "-map", "1:a",
        "-c:v", "copy", "-c:a", "aac", "-b:a", "192k", "-shortest", final_av])
    print("带配音: %.2fs" % ffprobe_dur(final_av))

    if a.upscale or cfg.get("upscale", {}).get("enabled"):
        up = cfg.get("upscale", {})
        script = up.get("script", "/root/esrgan_video.py")
        out_dir = up.get("out_dir", "/root/ComfyUI/output")
        silent = os.path.join(OUT, "final_silent.mp4")
        sh(["ffmpeg", "-y", "-hide_banner", "-loglevel", "error",
            "-i", final_av, "-an", silent])
        # 释放 ComfyUI 显存
        subprocess.run(["curl", "-s", "-X", "POST", "http://127.0.0.1:6006/free",
                        "-H", "Content-Type: application/json",
                        "-d", '{"unload_models":true,"free_memory":true}'],
                       capture_output=True)
        sh(["python3", script, silent, os.path.join(out_dir, "final_1080.mp4")])
        print("1080p:", os.path.join(out_dir, "final_1080.mp4"))


if __name__ == "__main__":
    main()
