#!/usr/bin/env python3
"""make_draft.py — 生成剪映草稿（视频 + 配音 + 精确字幕）

用法:
  python3 make_draft.py --config shots.json --video final.mp4 [--audio vo.m4a]

依赖本地（Windows）剪映自动化脚本 jy_text_draft.py：
  --video <视频> --bgm <音频> --texts-file <字幕json> --name <草稿名>
"""
import argparse
import json
import os
import subprocess
import sys

DEFAULT_TOOL = r"C:\Users\Administrator\Desktop\视频工作区\tools\jy_text_draft.py"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--config", required=True)
    ap.add_argument("--video", required=True)
    ap.add_argument("--audio", default="")
    ap.add_argument("--tool", default=DEFAULT_TOOL)
    a = ap.parse_args()

    cfg = json.load(open(a.config, encoding="utf-8"))
    cap = cfg.get("captions", {})
    if not cap.get("enabled", True):
        print("字幕未启用，跳过")
        return

    audio = a.audio or cfg["audio"]
    name = cap.get("draft_name") or ("auto_" + cfg.get("name", "draft"))

    cmd = [sys.executable, a.tool,
           "--video", a.video,
           "--bgm", audio,
           "--texts-file", cap["texts_file"],
           "--name", name]
    print("执行:", " ".join(cmd))
    subprocess.run(cmd, check=True)
    print("草稿完成:", name)


if __name__ == "__main__":
    main()
