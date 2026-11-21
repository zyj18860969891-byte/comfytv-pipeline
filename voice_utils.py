#!/usr/bin/env python3
"""voice_utils.py — 音色资产工具

能力:
  - 列出可用音色（预置 edge-tts + 克隆资产库）
  - 从视频/音频提取干净参考人声段
  - 可选：去除背景音乐（demucs，若已安装）
  - 注册新音色到 assets/registry.json
"""
import json
import os
import subprocess
import sys

ROOT = os.path.dirname(os.path.abspath(__file__))
ASSETS = os.path.join(ROOT, "assets")
REG = os.path.join(ASSETS, "registry.json")
VOICE_DIR = os.path.join(ASSETS, "voice")

# edge-tts 常用中文预置音色（可扩展）
PRESET_VOICES = [
    {"id": "preset_yunxi", "engine": "tts", "voice": "zh-CN-YunxiNeural", "label": "预置·云希（男·青年）"},
    {"id": "preset_yunyang", "engine": "tts", "voice": "zh-CN-YunyangNeural", "label": "预置·云扬（男·新闻）"},
    {"id": "preset_yunjian", "engine": "tts", "voice": "zh-CN-YunjianNeural", "label": "预置·云健（男·浑厚）"},
    {"id": "preset_xiaoxiao", "engine": "tts", "voice": "zh-CN-XiaoxiaoNeural", "label": "预置·晓晓（女·温柔）"},
    {"id": "preset_xiaoyi", "engine": "tts", "voice": "zh-CN-XiaoyiNeural", "label": "预置·晓伊（女·活泼）"},
]


def load_json(p, default=None):
    if not os.path.exists(p):
        return default if default is not None else {}
    with open(p, encoding="utf-8") as f:
        return json.load(f)


def save_registry(reg):
    os.makedirs(os.path.dirname(REG), exist_ok=True)
    with open(REG, "w", encoding="utf-8") as f:
        json.dump(reg, f, ensure_ascii=False, indent=2)


def list_voices():
    reg = load_json(REG)
    voices = load_json(os.path.join(ASSETS, "voice_registry.json"),
                       {"preset": PRESET_VOICES, "clone": {}})
    clone = reg.get("voice", {})
    items = []
    for p in PRESET_VOICES:
        items.append({"id": p["id"], "type": "preset", "label": p["label"], "file": ""})
    for vid, v in clone.items():
        items.append({"id": vid, "type": "clone", "label": v.get("label", vid),
                      "file": v.get("file", "")})
    return items


def resolve_voice(voice_id):
    """返回 dict: {engine, voice?, ref_audio?, ref_text?}"""
    for p in PRESET_VOICES:
        if p["id"] == voice_id:
            return {"engine": "tts", "voice": p["voice"], "label": p["label"]}
    reg = load_json(REG)
    v = reg.get("voice", {}).get(voice_id)
    if not v:
        raise SystemExit("找不到音色: %s（用 --list-voices 查看）" % voice_id)
    return {"engine": "clone", "ref_audio": v["file"], "ref_text": v.get("text", ""),
            "label": v.get("label", voice_id)}


def _run(cmd):
    subprocess.run(cmd, check=True)


def ffprobe_dur(path):
    out = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration",
                          "-of", "csv=p=0", path], capture_output=True, text=True)
    try:
        return float(out.stdout.strip())
    except Exception:
        return 0.0


def extract_audio(inp, out_wav):
    """视频/音频 → 16k 单声道 wav"""
    _run(["ffmpeg", "-y", "-hide_banner", "-loglevel", "error",
          "-i", inp, "-vn", "-ac", "1", "-ar", "16000",
          "-c:a", "pcm_s16le", out_wav])
    return out_wav


def try_separate_vocals(in_wav, out_wav):
    """若装了 demucs 则分离人声，否则原样复制"""
    try:
        import torch  # noqa
        import demucs  # noqa
    except Exception:
        print("[voice] 未安装 demucs，跳过去背景音乐")
        _run(["cp", in_wav, out_wav])
        return out_wav
    try:
        _run([sys.executable, "-m", "demucs", "--two-stems", "vocals",
              "-n", "htdemucs", "-o", "/tmp/demucs", in_wav])
        base = os.path.splitext(os.path.basename(in_wav))[0]
        cand = os.path.join("/tmp/demucs", "htdemucs", base, "vocals.wav")
        if os.path.exists(cand):
            _run(["cp", cand, out_wav])
            print("[voice] 已分离人声:", out_wav)
            return out_wav
    except Exception as e:
        print("[voice] demucs 失败:", e)
    _run(["cp", in_wav, out_wav])
    return out_wav


def pick_clean_window(wav, min_s=5.0, max_s=12.0, hop=0.2):
    """按短时能量挑最干净（能量稳定、无长静音）的连续区间"""
    import wave

    import numpy as np

    with wave.open(wav, "rb") as w:
        sr = w.getframerate()
        n = w.getnframes()
        data = np.frombuffer(w.readframes(n), dtype=np.int16).astype(np.float32) / 32768.0
    dur = n / sr
    win = int(sr * hop)
    if win <= 0 or len(data) < win:
        return 0.0, min(dur, max_s)
    rms = np.array([float(np.sqrt(np.mean(data[i:i + win] ** 2)))
                    for i in range(0, len(data) - win, win)])
    thr = max(0.008, float(np.percentile(rms, 60)) * 0.6)
    voiced = rms > thr

    # 找连续发声段
    runs = []
    start = None
    for i, ok in enumerate(voiced):
        if ok and start is None:
            start = i
        elif not ok and start is not None:
            runs.append((start, i))
            start = None
    if start is not None:
        runs.append((start, len(voiced)))

    best = None
    for s, e in runs:
        length = (e - s) * hop
        if length >= min_s:
            score = length - abs(length - (min_s + max_s) / 2) * 0.2
            if best is None or score > best[0]:
                best = (score, s * hop, min((e - s) * hop, max_s))
    if best is None:
        return 0.0, min(dur, max_s)
    return best[1], best[2]


def cut_wav(inp, start, dur, out):
    _run(["ffmpeg", "-y", "-hide_banner", "-loglevel", "error",
          "-ss", str(start), "-t", str(dur), "-i", inp,
          "-ac", "1", "-ar", "16000", "-c:a", "pcm_s16le", out])
    return out


def register_voice(voice_id, label, ref_file, ref_text, source=""):
    reg = load_json(REG)
    reg.setdefault("voice", {})
    reg["voice"][voice_id] = {
        "file": ref_file,
        "label": label,
        "text": ref_text,
        "source": source,
        "duration": round(ffprobe_dur(ref_file), 2),
        "created": "2026-11-21",
    }
    save_registry(reg)
    return reg["voice"][voice_id]


def transcribe(wav):
    """若本地有 whisper 则转写；否则返回空"""
    try:
        import whisper  # noqa
    except Exception:
        return ""
    try:
        model = whisper.load_model("medium")
        r = model.transcribe(wav, language="zh")
        return (r.get("text") or "").strip()
    except Exception as e:
        print("[voice] whisper 失败:", e)
        return ""
