#!/usr/bin/env python3
"""export_job.py — 把成片素材打包成本地剪映任务（job JSON）

用法:
  python3 export_job.py --config shots.json [--video final_1080.mp4] \
      [--out-dir /root/comfytv/jobs/pending]

产物:
  jobs/pending/<job_id>.json     任务描述（本地 agent 轮询）
  jobs/pending/<job_id>/         素材软链接或副本说明

本地 agent 读取后用剪映脚本生成草稿。
"""
import argparse
import json
import os
import shutil
import time

HERE = os.path.dirname(os.path.abspath(__file__))
WORK = os.path.join(HERE, "work")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--config", required=True)
    ap.add_argument("--video", default="")
    ap.add_argument("--out-dir", default=os.path.join(HERE, "jobs", "pending"))
    a = ap.parse_args()

    cfg = json.load(open(a.config, encoding="utf-8"))
    d = cfg.get("delivery", {}) or {}
    cap = cfg.get("captions", {}) or {}

    job_id = "%s_%s" % (cfg.get("name", "job"), time.strftime("%Y%m%d_%H%M%S"))
    video = a.video or os.path.join(WORK, "assemble", "final_1080.mp4")
    if not os.path.exists(video):
        video = os.path.join(WORK, "assemble", "final_av.mp4")

    os.makedirs(a.out_dir, exist_ok=True)
    jobs = os.path.join(a.out_dir, job_id)
    os.makedirs(jobs, exist_ok=True)

    assets = {
        "video": video,
        "voice": cfg.get("audio", ""),
        "captions": cap.get("texts_file", ""),
        "bgm": d.get("bgm", ""),
        "sfx": d.get("sfx", ""),
    }

    # 复制小文件到任务目录，便于本地直接读取（视频给出路径引用）
    for k in ("voice", "captions", "bgm", "sfx"):
        p = assets.get(k)
        if p and os.path.exists(p) and os.path.getsize(p) < 20 * 1024 * 1024:
            dst = os.path.join(jobs, os.path.basename(p))
            shutil.copy2(p, dst)
            assets[k] = dst

    payload = {
        "job_id": job_id,
        "created": time.strftime("%Y-%m-%d %H:%M:%S"),
        "type": "jianying_draft",
        "assets": assets,
        "draft": {
            "name": cap.get("draft_name") or ("auto_" + cfg.get("name", "draft")),
            "template": d.get("template", ""),
            "add_bgm": bool(assets.get("bgm")),
            "add_sfx": bool(assets.get("sfx")),
        },
        "cloud_video_available": os.path.exists(video),
    }

    path = os.path.join(a.out_dir, job_id + ".json")
    with open(path, "w", encoding="utf-8") as f:
        json.dump(payload, f, ensure_ascii=False, indent=1)

    print("任务已导出:", path)
    print(json.dumps(payload, ensure_ascii=False, indent=1)[:800])


if __name__ == "__main__":
    main()
