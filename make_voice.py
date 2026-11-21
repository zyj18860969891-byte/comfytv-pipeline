#!/usr/bin/env python3
"""make_voice.py — 文案 → 配音（预置音色 / 克隆音色），自动对齐目标时长

用法:
  # 列出可用音色（下拉数据源）
  python3 make_voice.py --list-voices

  # 用资产库音色（推荐）
  python3 make_voice.py --text "文案" --voice elder_vo_final --out out.m4a --target-duration 13.3

  # 用预置音色
  python3 make_voice.py --text "文案" --voice preset_yunxi --out out.m4a

  # 临时克隆（不注册）
  python3 make_voice.py --text "文案" --mode clone --ref-audio x.wav --ref-text "..." --out out.m4a

  # 临时 TTS（指定 edge-tts 音色名）
  python3 make_voice.py --text "文案" --mode tts --voice zh-CN-YunxiNeural --out out.m4a
"""
import argparse
import json
import os
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import voice_utils as vu  # noqa: E402

ASSETS = os.path.join(HERE, "assets")


def sh(cmd):
    subprocess.run(cmd, check=True)


def ffprobe_dur(path):
    out = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration",
                          "-of", "csv=p=0", path], capture_output=True, text=True)
    try:
        return float(out.stdout.strip())
    except Exception:
        return 0.0


def tts_edgetts(text, out_mp3, voice="zh-CN-YunxiNeural"):
    try:
        import edge_tts  # noqa
    except ImportError:
        sh([sys.executable, "-m", "pip", "install", "-q", "edge-tts"])
    import asyncio

    import edge_tts

    async def run():
        c = edge_tts.Communicate(text, voice, rate="+0%")
        await c.save(out_mp3)

    asyncio.run(run())
    return out_mp3


def clone_f5(text, ref_audio, ref_text, out_wav, speed=0.88):
    script = "/root/clone_voice.py"
    if not os.path.exists(script):
        raise SystemExit("缺少 /root/clone_voice.py（F5-TTS 克隆脚本）")
    sh([sys.executable, script, "--text", text, "--ref-audio", ref_audio,
        "--ref-text", ref_text, "--out", out_wav, "--speed", str(speed)])
    return out_wav


def fit_duration(src, out, target):
    dur = ffprobe_dur(src)
    if target <= 0 or dur <= 0:
        sh(["ffmpeg", "-y", "-hide_banner", "-loglevel", "error",
            "-i", src, "-c:a", "aac", "-b:a", "192k", out])
        return ffprobe_dur(out)
    ratio = dur / target
    if 0.5 <= ratio <= 1.8:
        sh(["ffmpeg", "-y", "-hide_banner", "-loglevel", "error",
            "-i", src, "-filter:a", "atempo=%.4f" % ratio,
            "-c:a", "aac", "-b:a", "192k", out])
    else:
        sh(["ffmpeg", "-y", "-hide_banner", "-loglevel", "error",
            "-i", src, "-c:a", "aac", "-b:a", "192k", out])
    return ffprobe_dur(out)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--list-voices", action="store_true")
    ap.add_argument("--text", default="")
    ap.add_argument("--text-file", default="")
    ap.add_argument("--out", default="")
    ap.add_argument("--voice", default="", help="音色 id（资产库或预置）")
    ap.add_argument("--mode", default="", choices=["", "tts", "clone"])
    ap.add_argument("--ref-audio", default="")
    ap.add_argument("--ref-text", default="")
    ap.add_argument("--speed", type=float, default=0.88)
    ap.add_argument("--target-duration", type=float, default=0.0)
    a = ap.parse_args()

    if a.list_voices:
        items = vu.list_voices()
        print("| id | 类型 | 说明 |")
        print("| --- | --- | --- |")
        for it in items:
            print("| %s | %s | %s |" % (it["id"], it["type"], it["label"]))
        return

    defaults = json.load(open(os.path.join(ASSETS, "defaults.json"), encoding="utf-8"))
    ve = defaults.get("voice_engine", {})

    text = a.text
    if a.text_file:
        text = open(a.text_file, encoding="utf-8").read().strip()
    if not text:
        raise SystemExit("需要 --text 或 --text-file")
    if not a.out:
        raise SystemExit("需要 --out")

    engine = a.mode
    ref_audio = a.ref_audio
    ref_text = a.ref_text
    tts_voice = a.voice if a.voice and not a.voice.startswith(("preset_", "elder", "clone")) else ""

    if a.voice and not a.mode:
        v = vu.resolve_voice(a.voice)
        engine = v["engine"]
        if engine == "clone":
            ref_audio = v["ref_audio"]
            ref_text = v["ref_text"]
        else:
            tts_voice = v["voice"]

    if not engine:
        engine = ve.get("mode", "tts")

    os.makedirs(os.path.dirname(os.path.abspath(a.out)) or ".", exist_ok=True)
    tmp_dir = os.path.join(HERE, "work", "voice")
    os.makedirs(tmp_dir, exist_ok=True)
    tmp = os.path.join(tmp_dir, "tmp_vo")

    if engine == "clone":
        ref = ref_audio or ve.get("clone_ref_audio", "")
        rt = ref_text or ve.get("clone_ref_text", "")
        if not ref or not os.path.exists(ref):
            raise SystemExit("克隆模式需要有效参考音频: " + str(ref))
        raw = clone_f5(text, ref, rt, tmp + ".wav", a.speed)
    else:
        raw = tts_edgetts(text, tmp + ".mp3", tts_voice or ve.get("tts_voice", "zh-CN-YunxiNeural"))

    target = a.target_duration or ve.get("target_duration", 0)
    final = fit_duration(raw, a.out, target)
    print("配音输出:", a.out, "| 引擎:", engine, "| 时长 %.2fs" % final)


if __name__ == "__main__":
    main()
