"""ComfyTV 节点引擎：负责读取资产库、生成 shots 配置、调用流水线脚本"""
import json
import os
import subprocess
import sys

HOME = os.environ.get("COMFYTV_HOME", "/root/comfytv")
ASSETS = os.path.join(HOME, "assets")
WORK = os.path.join(HOME, "work")


def ensure_dirs():
    for d in (WORK, os.path.join(WORK, "node")):
        os.makedirs(d, exist_ok=True)


def load_json(path, default=None):
    if not os.path.exists(path):
        return default if default is not None else {}
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def registry():
    return load_json(os.path.join(ASSETS, "registry.json"))


def _labeled(reg, kind, fallback):
    out = []
    for k, v in reg.get(kind, {}).items():
        label = v.get("label") or k
        out.append("%s 【%s】" % (label, k))
    return out or [fallback]


def person_choices():
    return _labeled(registry(), "person", "elder_default")


def product_choices():
    return _labeled(registry(), "product", "fu_hanging")


def scene_choices():
    return _labeled(registry(), "scene", "corridor_fu")


def captions_choices():
    return _labeled(registry(), "captions", "default_fu")


def voice_choices():
    if HOME not in sys.path:
        sys.path.insert(0, HOME)
    try:
        import voice_utils as vu
        items = vu.list_voices()
        clone = [v for v in items if v["type"] != "preset"]
        preset = [v for v in items if v["type"] == "preset"]
        return ["%s 【%s】" % (v["label"], v["id"]) for v in (clone + preset)]
    except Exception:
        return ["elder_vo_final 【elder_vo_final】"]


def id_of(text):
    if "【" in text and "】" in text:
        return text.split("【")[-1].rstrip("】")
    return text.strip()


def run_script(script, args, cwd=None):
    ensure_dirs()
    cmd = [sys.executable, os.path.join(HOME, script)] + args
    p = subprocess.run(cmd, cwd=cwd or HOME, capture_output=True, text=True,
                       encoding="utf-8", errors="ignore")
    if p.returncode != 0:
        raise RuntimeError("%s 失败:\n%s" % (script, (p.stderr or p.stdout or "")[-1500:]))
    return (p.stdout or "").strip()


def build_shots(person, product, scene, voice, captions, plate_mode, render_mode, name="node"):
    ensure_dirs()
    idp, idpr = id_of(person), id_of(product)
    ids, idv, idc = id_of(scene), id_of(voice), id_of(captions)

    cfg = load_json(os.path.join(HOME, "shots.example.json"))
    cfg["name"] = name
    cfg["assets"] = {"person": idp, "product": idpr, "scene": ids}
    cfg["voice"] = idv
    cfg.setdefault("captions", {})
    cfg["captions"]["enabled"] = bool(idc)
    cfg["captions"]["texts_file"] = os.path.join(ASSETS, "captions", idc + ".json")
    cfg["delivery"] = cfg.get("delivery") or {}
    cfg["delivery"]["render_mode"] = render_mode
    cfg["plate"] = cfg.get("plate") or {}

    out = os.path.join(WORK, "node", "shots_%s.json" % name)
    with open(out, "w", encoding="utf-8") as f:
        json.dump(cfg, f, ensure_ascii=False, indent=2)
    return out


def resolved(config_path):
    """解析资产 → work/resolved_node.json，返回路径"""
    ensure_dirs()
    out = os.path.join(WORK, "resolved_node.json")
    run_script("resolve_assets.py", ["--config", config_path, "--out", out])
    return out


def step_plate(config_path, mode):
    run_script("make_plate.py", ["--config", config_path, "--mode", mode])
    return os.path.join(WORK, "plate_manifest.json")


def step_generate(config_path):
    run_script("chain_gen.py", ["--config", config_path])
    return os.path.join(WORK, "gen_report.json")


def step_assemble(config_path, video="", upscale=False):
    args = ["--config", config_path]
    if video:
        args += ["--video", video]
    if upscale:
        args.append("--upscale")
    run_script("assemble.py", args)
    if upscale:
        return "/root/ComfyUI/output/final_1080.mp4"
    return os.path.join(WORK, "assemble", "final_video.mp4")


def step_lipsync(config_path, video):
    run_script("lipsync_all.py", ["--config", config_path, "--video", video])
    return os.path.join(WORK, "lipsync", "synced_av.mp4")


def step_render(config_path, video, bgm=""):
    cfg = load_json(config_path)
    cap = (cfg.get("captions") or {}).get("texts_file", "")
    out = os.path.join(WORK, "assemble", "final_cloud.mp4")
    args = ["--video", video, "--voice", cfg.get("audio", ""), "--out", out]
    if cap and os.path.exists(cap):
        args += ["--captions", cap]
    if bgm:
        args += ["--bgm", bgm]
    run_script("render_final.py", args)
    return out
