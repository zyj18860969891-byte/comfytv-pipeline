#!/usr/bin/env python3
"""resolve_assets.py — 把 shots.json 的资产引用展开为实际路径

用法:
  python3 resolve_assets.py --config shots.json [--out work/resolved.json]

规则:
  shots.json 可写:
    "assets": {"person":"elder_default", "product":"fu_hanging", "scene":"corridor_fu"}
    "voice":  "elder_vo_final"
    "captions":"default_fu"
  未指定则回退 assets/defaults.json。
资产名也可直接写路径（含 / 或以 .png/.mp4 结尾）。
"""
import argparse
import json
import os

ROOT = os.path.dirname(os.path.abspath(__file__))
ASSETS = os.path.join(ROOT, "assets")


def load(p):
    with open(p, encoding="utf-8") as f:
        return json.load(f)


def resolve_one(reg, kind, ref, defaults):
    """返回 (id, entry)"""
    ref = ref or defaults.get(kind)
    if kind == "voice" and isinstance(ref, str) and ref.startswith("preset_"):
        return ref, {"file": "", "label": ref + "（预置音色，需先生成配音）"}
    if not ref:
        return None, None
    if ref in reg.get(kind, {}):
        return ref, reg[kind][ref]
    # 直接路径
    if os.path.exists(ref):
        if kind == "scene":
            return ref, {"dir": os.path.dirname(ref), "plate_video": ref}
        return ref, {"file": ref}
    raise SystemExit("资产不存在: %s/%s（也不是有效路径）" % (kind, ref))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--config", required=True)
    ap.add_argument("--out", default="")
    a = ap.parse_args()

    cfg = load(a.config)
    defaults = load(os.path.join(ASSETS, "defaults.json"))
    reg = load(os.path.join(ASSETS, "registry.json"))

    out = dict(cfg)
    aref = cfg.get("assets", {})

    person_id, person = resolve_one(reg, "person", aref.get("person"), defaults)
    product_id, product = resolve_one(reg, "product", aref.get("product"), defaults)
    scene_id, scene = resolve_one(reg, "scene", aref.get("scene"), defaults)
    voice_id, voice = resolve_one(reg, "voice", cfg.get("voice"), defaults)
    cap_ref = cfg.get("captions")
    if isinstance(cap_ref, dict):
        cap_ref = cap_ref.get("asset") or defaults.get("captions")
    cap_id, caps = resolve_one(reg, "captions", cap_ref, defaults)

    out["resolved"] = {
        "person": {"id": person_id, "file": person.get("file")},
        "product": {"id": product_id, "file": product.get("file")},
        "scene": {"id": scene_id, "dir": scene.get("dir"),
                  "plate_video": scene.get("plate_video"),
                  "depth_video": scene.get("depth_video"),
                  "plate_prompt": scene.get("plate_prompt")},
        "voice": {"id": voice_id, "file": voice.get("file")},
        "captions": {"id": cap_id, "file": caps.get("file")},
    }

    # 兼容旧字段
    if not out.get("person"):
        out["person"] = os.path.basename(person.get("file", ""))
    if not out.get("product"):
        out["product"] = os.path.basename(product.get("file", ""))
    if not out.get("audio") and voice.get("file"):
        out["audio"] = voice["file"]
    if out.get("plate") is None:
        out["plate"] = {}
    out["plate"].setdefault("source_video", scene.get("plate_video", ""))
    out["plate"].setdefault("depth", scene.get("depth_video", ""))
    out["plate"].setdefault("prompt", scene.get("plate_prompt", "prompts/plate.txt"))
    if out.get("captions") is None:
        out["captions"] = {}

    if isinstance(out.get("captions"), dict):
        out["captions"].setdefault("texts_file", caps.get("file"))

    def _abs_prompt(pth):
        if not pth:
            return pth
        if os.path.isabs(pth):
            return pth
        cand = os.path.join(ROOT, pth)
        return cand if os.path.exists(cand) else pth

    if isinstance(out.get("plate"), dict):
        out["plate"]["prompt"] = _abs_prompt(out["plate"].get("prompt", ""))
    for _s in out.get("shots", []):
        _s["prompt"] = _abs_prompt(_s.get("prompt", ""))

    dst = a.out or os.path.join(ROOT, "work", "resolved.json")
    os.makedirs(os.path.dirname(dst), exist_ok=True)
    with open(dst, "w", encoding="utf-8") as f:
        json.dump(out, f, ensure_ascii=False, indent=1)

    print("person :", person_id, "->", person.get("file"))
    print("product:", product_id, "->", product.get("file"))
    print("scene  :", scene_id, "->", scene.get("plate_video") or scene.get("dir"))
    print("voice  :", voice_id, "->", voice.get("file"))
    print("captions:", cap_id, "->", caps.get("file"))
    print("写入:", dst)


if __name__ == "__main__":
    main()
