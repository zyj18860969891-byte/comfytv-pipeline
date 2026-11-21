#!/usr/bin/env python3
"""import_voice.py — 从上传的视频/音频创建音色资产

用法:
  # 从视频提取（自动选干净段 8s + 尝试转写）
  python3 import_voice.py --input /path/video.mp4 --id elder_v2 --label "老人·v2"

  # 从音频提取，指定区间
  python3 import_voice.py --input /path/audio.wav --id elder_v3 --label "老人·v3" \
      --start 2.0 --dur 8.0

  # 去背景音乐（需 demucs）
  python3 import_voice.py --input video.mp4 --id v4 --label "v4" --separate

输出:
  assets/voice/<id>_ref.wav  +  registry.json 注册
"""
import argparse
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import voice_utils as vu  # noqa: E402


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--input", required=True)
    ap.add_argument("--id", required=True)
    ap.add_argument("--label", default="")
    ap.add_argument("--ref-text", default="")
    ap.add_argument("--start", type=float, default=-1)
    ap.add_argument("--dur", type=float, default=-1)
    ap.add_argument("--min-s", type=float, default=5.0)
    ap.add_argument("--max-s", type=float, default=12.0)
    ap.add_argument("--separate", action="store_true")
    ap.add_argument("--no-transcribe", action="store_true")
    a = ap.parse_args()

    if not os.path.exists(a.input):
        raise SystemExit("输入不存在: " + a.input)

    os.makedirs(vu.VOICE_DIR, exist_ok=True)
    tmp_full = os.path.join("/root/comfytv/work/voice", a.id + "_full.wav")
    os.makedirs(os.path.dirname(tmp_full), exist_ok=True)

    print("① 抽取音频")
    vu.extract_audio(a.input, tmp_full)
    print("   时长 %.2fs" % vu.ffprobe_dur(tmp_full))

    src = tmp_full
    if a.separate:
        print("② 分离人声（demucs）")
        sep = os.path.join("/root/comfytv/work/voice", a.id + "_vocals.wav")
        vu.try_separate_vocals(tmp_full, sep)
        src = sep

    if a.start >= 0 and a.dur > 0:
        start, dur = a.start, a.dur
    else:
        print("③ 自动挑选干净人声段")
        start, dur = vu.pick_clean_window(src, a.min_s, a.max_s)
    print("   使用区间 %.2fs 起，时长 %.2fs" % (start, dur))

    ref = os.path.join(vu.VOICE_DIR, a.id + "_ref.wav")
    vu.cut_wav(src, start, dur, ref)
    print("④ 参考音色:", ref, "%.2fs" % vu.ffprobe_dur(ref))

    text = a.ref_text
    if not text and not a.no_transcribe:
        print("⑤ 转写参考文字（whisper）")
        text = vu.transcribe(ref)
        print("   文字:", text[:60] if text else "(未转写)")

    entry = vu.register_voice(a.id, a.label or a.id, ref, text, source=a.input)
    print("⑥ 已注册音色:", a.id, "->", entry["label"], "| %.2fs" % entry["duration"])
    print("\n使用方式:")
    print("  python3 make_voice.py --text \"文案\" --voice %s --out out.m4a --target-duration 13.3" % a.id)


if __name__ == "__main__":
    main()
