#!/usr/bin/env python3
"""make_subs.py — 字幕 JSON → ASS 字幕文件（可选：烧录进视频）

字幕 JSON 格式（与 jy_text_draft 一致）：
  [{"text":"...", "start":0.23, "dur":2.92}, ...]

用法:
  python3 make_subs.py --captions caps.json --out caps.ass [--video v.mp4 --burn to.mp4]

样式默认值针对 1080×1920 竖屏；可在 --style 里覆盖。
"""
import argparse
import json
import os
import subprocess


DEFAULT_STYLE = {
    "font": "Microsoft YaHei",
    "font_size": 62,
    "primary": "&H00FFFFFF",      # 白
    "outline": "&H00000000",      # 黑边
    "outline_w": 3,
    "shadow": 1,
    "margin_v": 300,
    "bold": 1,
    "play_res_x": 1080,
    "play_res_y": 1920,
}


def ts(t):
    h = int(t // 3600)
    m = int((t % 3600) // 60)
    s = t % 60
    return "%d:%02d:%05.2f" % (h, m, s)


def build_ass(captions, style):
    st = DEFAULT_STYLE.copy()
    st.update(style or {})
    head = """[Script Info]
ScriptType: v4.00+
PlayResX: %(play_res_x)d
PlayResY: %(play_res_y)d
WrapStyle: 0
ScaledBorderAndShadow: yes

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: Default,%(font)s,%(size)d,%(primary)s,&H000000FF,%(outline)s,&H80000000,%(bold)d,0,0,0,100,100,0,0,1,%(ow)d,%(sh)d,2,60,60,%(mv)d,1

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
""" % {
        "play_res_x": st["play_res_x"],
        "play_res_y": st["play_res_y"],
        "font": st["font"],
        "size": st["font_size"],
        "primary": st["primary"],
        "outline": st["outline"],
        "bold": st["bold"],
        "ow": st["outline_w"],
        "sh": st["shadow"],
        "mv": st["margin_v"],
    }

    lines = []
    for it in captions:
        start = float(it["start"])
        dur = float(it.get("dur", 2.0))
        end = start + dur
        text = str(it["text"]).replace("\n", "\\N")
        # 淡入淡出 200ms
        text = "{\\fad(200,200)}" + text
        lines.append("Dialogue: 0,%s,%s,Default,,0,0,0,,%s" % (ts(start), ts(end), text))
    return head + "\n".join(lines) + "\n"


def burn(video, ass, out):
    # ass 路径需要转义（ffmpeg filter 语法）
    esc = ass.replace("\\", "/").replace(":", "\\:")
    subprocess.run(["ffmpeg", "-y", "-hide_banner", "-loglevel", "error",
                    "-i", video, "-vf", "ass='%s'" % esc,
                    "-c:v", "libx264", "-crf", "16", "-preset", "veryfast",
                    "-c:a", "copy", out], check=True)
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--captions", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--video", default="")
    ap.add_argument("--burn", default="")
    ap.add_argument("--style", default="", help="JSON 字符串或文件路径")
    a = ap.parse_args()

    caps = json.load(open(a.captions, encoding="utf-8"))
    style = {}
    if a.style:
        if os.path.exists(a.style):
            style = json.load(open(a.style, encoding="utf-8"))
        else:
            style = json.loads(a.style)

    os.makedirs(os.path.dirname(os.path.abspath(a.out)) or ".", exist_ok=True)
    ass = build_ass(caps, style)
    with open(a.out, "w", encoding="utf-8") as f:
        f.write(ass)
    print("ASS 输出:", a.out, "| 条数:", len(caps))

    if a.video and a.burn:
        burn(a.video, a.out, a.burn)
        print("烧录完成:", a.burn)


if __name__ == "__main__":
    main()
