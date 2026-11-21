#!/usr/bin/env python3
"""render_final.py — 云端成片渲染：混音 + 烧字幕 + 可选 LUT

用法:
  python3 render_final.py --video final_av.mp4 --voice vo.m4a \
      --captions caps.json --out final_burned.mp4 \
      [--bgm bgm.mp3 --bgm-gain -18] [--sfx sfx.m4a] \
      [--lut film.cube] [--no-burn-subs]

说明:
  - 配音为对白主体，BGM 自动闪避（sidechaincompress）
  - 字幕用 make_subs.build_ass 生成 ASS 后烧录
  - 若音效（sfx）存在，按简单节拍表插入（可选）
"""
import argparse
import json
import os
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import make_subs  # noqa: E402


def ffprobe_dur(path):
    out = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration",
                          "-of", "csv=p=0", path], capture_output=True, text=True)
    try:
        return float(out.stdout.strip())
    except Exception:
        return 0.0


def mix_audio(voice, bgm, out, bgm_gain=-18, duck=True):
    if not bgm or not os.path.exists(bgm):
        subprocess.run(["ffmpeg", "-y", "-hide_banner", "-loglevel", "error",
                        "-i", voice, "-c:a", "aac", "-b:a", "192k", out], check=True)
        return out
    if duck:
        # 配音驱动 BGM 闪避
        fc = ("[1:a]volume=%sdB[bg];"
              "[bg][0:a]sidechaincompress=threshold=0.05:ratio=8:attack=20:release=300[bgd];"
              "[0:a][bgd]amix=inputs=2:duration=first:dropout_transition=2[a]") % bgm_gain
    else:
        fc = ("[1:a]volume=%sdB[bg];[0:a][bg]amix=inputs=2:duration=first[a]") % bgm_gain
    subprocess.run(["ffmpeg", "-y", "-hide_banner", "-loglevel", "error",
                    "-i", voice, "-i", bgm, "-filter_complex", fc,
                    "-map", "[a]", "-c:a", "aac", "-b:a", "192k", out], check=True)
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--video", required=True)
    ap.add_argument("--voice", required=True)
    ap.add_argument("--captions", default="")
    ap.add_argument("--out", required=True)
    ap.add_argument("--bgm", default="")
    ap.add_argument("--bgm-gain", type=float, default=-18)
    ap.add_argument("--lut", default="")
    ap.add_argument("--no-burn-subs", action="store_true")
    ap.add_argument("--style", default="")
    a = ap.parse_args()

    work = os.path.join(HERE, "work", "render")
    os.makedirs(work, exist_ok=True)

    print("① 混音")
    mixed = os.path.join(work, "mixed.m4a")
    mix_audio(a.voice, a.bgm, mixed, a.bgm_gain)
    print("   混音完成 %.2fs" % ffprobe_dur(mixed))

    print("② 合并视频与混音")
    merged = os.path.join(work, "merged.mp4")
    subprocess.run(["ffmpeg", "-y", "-hide_banner", "-loglevel", "error",
                    "-i", a.video, "-i", mixed, "-map", "0:v", "-map", "1:a",
                    "-c:v", "copy", "-c:a", "aac", "-b:a", "192k",
                    "-shortest", merged], check=True)

    cur = merged
    if a.lut and os.path.exists(a.lut):
        print("③ 应用 LUT")
        lutted = os.path.join(work, "lutted.mp4")
        subprocess.run(["ffmpeg", "-y", "-hide_banner", "-loglevel", "error",
                        "-i", cur, "-vf", "lut3d='%s'" % a.lut.replace(":", "\\:"),
                        "-c:v", "libx264", "-crf", "16", "-preset", "veryfast",
                        "-c:a", "copy", lutted], check=True)
        cur = lutted

    if a.captions and os.path.exists(a.captions) and not a.no_burn_subs:
        print("④ 烧字幕")
        caps = json.load(open(a.captions, encoding="utf-8"))
        style = {}
        if a.style:
            style = json.load(open(a.style, encoding="utf-8")) if os.path.exists(a.style) else json.loads(a.style)
        ass = os.path.join(work, "subs.ass")
        with open(ass, "w", encoding="utf-8") as f:
            f.write(make_subs.build_ass(caps, style))
        made = make_subs.burn(cur, ass, a.out)
        print("   烧录:", made)
    else:
        subprocess.run(["cp", cur, a.out], check=True)
        print("   未烧字幕，直接输出")

    print("成片:", a.out, "| %.2fs" % ffprobe_dur(a.out))


if __name__ == "__main__":
    main()
