#!/usr/bin/env python3
"""chain_gen.py — 按镜头清单逐镜生成，支持帧链接续

用法:
  python3 chain_gen.py --config shots.json [--only 1,2] [--dry-run]

流程:
  1. 读 shots.json
  2. 保证首帧锚点存在（底板抽帧 / 上一镜末帧 / 指定图片）
  3. 切出该镜头的深度段 + 音频段（带音轨）
  4. 调 ComfyUI /prompt 生成
  5. 轮询 /history，拿到输出 mp4
  6. 按计划时长裁剪 + 剪头 head_trim → shots_out/shot_<id>.mp4
  7. 抽末帧 → 供下一镜链式使用
  8. 写 gen_report.json（每镜时长、输出路径、指标）
"""
import argparse
import json
import os
import subprocess
import sys
import time
import urllib.error
import urllib.request
import uuid

BASE = "http://127.0.0.1:6006"
COMFY_INPUT = "/root/ComfyUI/input"
COMFY_OUTPUT = "/root/ComfyUI/output/MiniMaxH3"
WORK = "/root/comfytv/work"


def sh(cmd):
    subprocess.run(cmd, check=True)


def ffprobe_dur(path):
    out = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration",
                          "-of", "csv=p=0", path], capture_output=True, text=True)
    try:
        return float(out.stdout.strip())
    except Exception:
        return 0.0


def post(u, o):
    r = urllib.request.Request(u, data=json.dumps(o).encode(),
                               headers={"Content-Type": "application/json"})
    try:
        return json.load(urllib.request.urlopen(r, timeout=120))
    except urllib.error.HTTPError as e:
        print("HTTP", e.code, e.read().decode("utf-8", "ignore")[:1200])
        raise


def wait(pid, timeout=2400):
    t0 = time.time()
    while time.time() - t0 < timeout:
        h = json.load(urllib.request.urlopen(BASE + "/history/" + pid, timeout=300))
        if pid in h:
            st = h[pid].get("status", {})
            if st.get("status_str") == "error":
                raise RuntimeError("generation failed: " + json.dumps(st)[:600])
            for _, v in h[pid].get("outputs", {}).items():
                for it in (v.get("gifs") or []):
                    fn = it.get("filename")
                    if fn and fn.endswith(".mp4"):
                        return os.path.join(COMFY_OUTPUT, fn)
            return None
        time.sleep(6)
    raise TimeoutError("generation timeout")


def build_api(api, shot, first_img, last_img, scene_img, dur):
    person = shot.get("_person")
    product = shot.get("_product")
    api["72"]["inputs"]["image"] = person
    api["104"]["inputs"]["image"] = product
    api["102"]["inputs"]["video"] = shot["_depth_av"]
    api["102"]["inputs"]["frame_load_cap"] = 48
    api["102"]["inputs"]["select_every_nth"] = 1
    api["79"]["inputs"]["value"] = open(shot["_prompt_path"], encoding="utf-8").read()
    if "73" in api:
        api["73"]["inputs"]["value"] = float(dur)
    if "65" in api:
        api["65"]["inputs"]["steps"] = 14

    links = {k: v for k, v in api["76"]["inputs"].items() if isinstance(v, list)}
    links.update({"task_type": "auto", "audio_mode": "lock_source", "audio_denoise_strength": 0.35,
                  "add_source_as_reference": True, "prompt_primary_audio_ordinal": 1,
                  "strict_prompt_tags": True, "ref_image_size": "max",
                  "reference_video_policy": "official_2_to_15s", "allow_above_reference_area": True})

    nid = 105
    api[str(nid)] = {"class_type": "LoadImage", "inputs": {"image": first_img}}
    links["first_frame"] = [str(nid), 0]
    nid += 1
    if last_img:
        api[str(nid)] = {"class_type": "LoadImage", "inputs": {"image": last_img}}
        links["last_frame"] = [str(nid), 0]
        nid += 1
    if scene_img:
        api[str(nid)] = {"class_type": "LoadImage", "inputs": {"image": scene_img}}
        links["ref_images.ref_image_2"] = [str(nid), 0]

    api["76"]["inputs"] = links
    return api


def make_depth_segment(cfg, shot, audio, out_av):
    """切深度段 + 对应音频段，合成带音轨的驱动视频"""
    dur = shot["end"] - shot["start"]
    depth = shot["_depth"]
    if not os.path.isabs(depth):
        cand = os.path.join(COMFY_INPUT, depth)
        if os.path.exists(cand):
            depth = cand
        else:
            cand2 = os.path.join(os.path.dirname(os.path.abspath(cfg.get("_config_path", "."))), depth)
            if os.path.exists(cand2):
                depth = cand2
    sh(["ffmpeg", "-y", "-hide_banner", "-loglevel", "error",
        "-ss", str(shot["start"]), "-t", str(dur), "-i", depth,
        "-ss", str(shot["start"]), "-t", str(dur), "-i", audio,
        "-map", "0:v", "-map", "1:a",
        "-c:v", "libx264", "-crf", "16", "-preset", "veryfast", "-pix_fmt", "yuv420p",
        "-c:a", "aac", "-b:a", "192k", out_av])


def extract_frame(video, t, out_png):
    sh(["ffmpeg", "-y", "-hide_banner", "-loglevel", "error",
        "-ss", str(t), "-i", video, "-frames:v", "1", out_png])


def trim_shot(src, dur, head_trim, dst):
    args = ["ffmpeg", "-y", "-hide_banner", "-loglevel", "error"]
    if head_trim and head_trim > 0:
        args += ["-ss", str(head_trim)]
    args += ["-i", src, "-t", str(dur), "-c:v", "libx264", "-crf", "16",
             "-preset", "veryfast", "-pix_fmt", "yuv420p", "-an", dst]
    sh(args)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--config", required=True)
    ap.add_argument("--only", default="")
    ap.add_argument("--dry-run", action="store_true")
    a = ap.parse_args()

    cfg = json.load(open(a.config, encoding="utf-8"))
    cfg["_config_path"] = os.path.abspath(a.config)
    root = os.path.dirname(os.path.abspath(a.config))
    os.makedirs(WORK, exist_ok=True)
    out_dir = os.path.join(WORK, "shots")
    os.makedirs(out_dir, exist_ok=True)

    audio = cfg["audio"]
    person = cfg["person"]
    product = cfg["product"]
    fps = cfg.get("fps", 24)

    # 先确保 person/product 在 comfy input
    for kind, name in (("person", person), ("product", product)):
        p = os.path.join(COMFY_INPUT, name)
        if not os.path.exists(p):
            src = ((cfg.get("resolved") or {}).get(kind) or {}).get("file")
            if src and os.path.exists(src):
                try:
                    import shutil as _shutil
                    _shutil.copy2(src, p)
                    print("同步输入图:", src, "->", p)
                except Exception as _e:
                    print("⚠️ 同步输入图失败:", src, _e)
            else:
                print("⚠️ 缺少输入图:", p)

    plate_frames = {}
    if cfg.get("plate", {}).get("enabled"):
        plate_video = cfg["plate"].get("plate_video") or os.path.join(WORK, "plate.mp4")
        for t in cfg["plate"].get("first_frames", []):
            fn = os.path.join(COMFY_INPUT, "plate_f_%s.jpg" % str(t).replace(".", "_"))
            if os.path.exists(plate_video):
                extract_frame(plate_video, t, fn)
            if os.path.exists(fn):
                plate_frames[float(t)] = os.path.basename(fn)

    report = []
    prev_last = None
    only = {int(x) for x in a.only.split(",") if x.strip()}

    for shot in cfg["shots"]:
        sid = shot["id"]
        if only and sid not in only:
            continue
        shot["_person"] = person
        shot["_product"] = product
        shot["_depth"] = shot["depth"]
        shot["_prompt_path"] = os.path.join(root, shot["prompt"]) if not os.path.isabs(shot["prompt"]) else shot["prompt"]
        dur = shot["end"] - shot["start"]
        if dur < 2.1 and not a.dry_run:
            raise SystemExit("镜头 %d 时长 %.2fs < 2.1s（H3 要求参考视频 ≥48 帧）；"
                             "请把该镜头合并到相邻镜头" % (sid, dur))
        depth_av = os.path.join(COMFY_INPUT, "depth_shot%d_av.mp4" % sid)

        anchor = shot.get("anchor", "plate")

        def _need_prev():
            nonlocal prev_last
            if not prev_last and not a.dry_run:
                prev_file = os.path.join(out_dir, "shot_%d.mp4" % (sid - 1))
                if os.path.exists(prev_file):
                    pf = os.path.join(WORK, "last_%d.png" % (sid - 1))
                    extract_frame(prev_file, max(0.0, ffprobe_dur(prev_file) - 0.1), pf)
                    prev_last = pf
                    print("resume: 复用上一镜末帧", pf)
            if prev_last:
                return os.path.basename(prev_last)
            if a.dry_run:
                return "(等待上一镜末帧)"
            raise SystemExit("镜头 %d 使用 chain 锚点，但上一镜未生成；先跑 --only %d"
                             % (sid, sid - 1))

        if anchor == "chain":
            first_img = _need_prev()
            if prev_last and not a.dry_run:
                sh(["cp", prev_last, os.path.join(COMFY_INPUT, first_img)])
        elif anchor == "plate":
            first_img = plate_frames.get(float(shot.get("anchor_time", 0.0)))
            if not first_img:
                raise SystemExit("plate 首帧缺失，请先运行 make_plate 或检查 anchor_time")
        elif anchor.startswith("image:"):
            src = anchor.split(":", 1)[1]
            if src == "chain":
                first_img = _need_prev()
                if prev_last and not a.dry_run:
                    sh(["cp", prev_last, os.path.join(COMFY_INPUT, first_img)])
            else:
                first_img = os.path.basename(src)
                if not a.dry_run:
                    sh(["cp", src, os.path.join(COMFY_INPUT, first_img)])
        else:
            raise SystemExit("未知 anchor: " + anchor)

        last_img = None
        if shot.get("last"):
            last_img = os.path.basename(shot["last"])
            if not a.dry_run:
                sh(["cp", shot["last"], os.path.join(COMFY_INPUT, last_img)])

        scene_img = None
        if shot.get("scene"):
            scene_img = os.path.basename(shot["scene"])
            if not a.dry_run:
                sh(["cp", shot["scene"], os.path.join(COMFY_INPUT, scene_img)])

        print("\n=== 镜头 %d  %.1f–%.1fs (%.2fs) ===" % (sid, shot["start"], shot["end"], dur))
        print("first:", first_img, "| last:", last_img, "| scene:", scene_img)

        if a.dry_run:
            continue

        make_depth_segment(cfg, shot, audio, depth_av)
        shot["_depth_av"] = os.path.basename(depth_av)

        api = json.load(open("/root/replica_api.json", encoding="utf-8"))["prompt"]
        api = build_api(api, shot, first_img, last_img, scene_img, dur)
        pid = post(BASE + "/prompt", {"prompt": api, "client_id": str(uuid.uuid4())})["prompt_id"]
        print("queued", pid)
        out = wait(pid)
        print("generated:", out)

        trimmed = os.path.join(out_dir, "shot_%d.mp4" % sid)
        trim_shot(out, dur, shot.get("head_trim", 0.0), trimmed)
        real_dur = ffprobe_dur(trimmed)
        print("trimmed: %.3fs" % real_dur)

        last_frame = os.path.join(WORK, "last_%d.png" % sid)
        extract_frame(trimmed, max(0.0, real_dur - 0.1), last_frame)
        prev_last = last_frame

        report.append({"id": sid, "file": trimmed, "duration": real_dur,
                       "target": dur, "last_frame": last_frame})

    with open(os.path.join(WORK, "gen_report.json"), "w", encoding="utf-8") as f:
        json.dump(report, f, ensure_ascii=False, indent=1)
    print("\n完成，报告:", os.path.join(WORK, "gen_report.json"))


if __name__ == "__main__":
    main()
