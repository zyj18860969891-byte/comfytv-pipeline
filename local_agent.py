#!/usr/bin/env python3
"""local_agent.py — 本地剪映任务代理（Windows，轮询云端任务队列）

运行在本地（装有剪映 + pyJianYingDraft 的机器）：

  python local_agent.py --queue "\\\\?\\C:\\comfytv\\jobs" --tool jy_text_draft.py --interval 5

队列约定:
  <queue>/pending/<job_id>.json     待处理
  <queue>/processing/<job_id>.json  处理中
  <queue>/done/<job_id>.json        完成（含 result）
  <queue>/failed/<job_id>.json      失败（含 error）

任务类型:
  jianying_draft → 调用 jy_text_draft.py 生成剪映草稿
"""
import argparse
import json
import os
import shutil
import subprocess
import sys
import time
import traceback


def now():
    return time.strftime("%Y-%m-%d %H:%M:%S")


def move(src, dst_dir):
    os.makedirs(dst_dir, exist_ok=True)
    dst = os.path.join(dst_dir, os.path.basename(src))
    shutil.move(src, dst)
    return dst


def run_draft(tool, job):
    assets = job["assets"]
    draft = job.get("draft", {})
    video = assets["video"]
    voice = assets.get("voice", "")
    captions = assets.get("captions", "")
    name = draft.get("name", "auto_draft")

    if not os.path.exists(video):
        raise FileNotFoundError("视频不存在: " + video)
    if not os.path.exists(tool):
        raise FileNotFoundError("剪映脚本不存在: " + tool)

    cmd = [sys.executable, tool, "--video", video, "--name", name]
    if voice and os.path.exists(voice):
        cmd += ["--bgm", voice]
    if captions and os.path.exists(captions):
        cmd += ["--texts-file", captions]

    print("[agent] 执行:", " ".join(cmd), flush=True)
    r = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="ignore")
    if r.returncode != 0:
        raise RuntimeError("剪映脚本失败:\n" + (r.stderr or "")[-2000:])
    return {"draft_name": name, "stdout": (r.stdout or "")[-800:]}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--queue", required=True, help="任务队列根目录（需与云端同步）")
    ap.add_argument("--tool", default="jy_text_draft.py")
    ap.add_argument("--interval", type=float, default=5.0)
    ap.add_argument("--once", action="store_true")
    a = ap.parse_args()

    pending = os.path.join(a.queue, "pending")
    processing = os.path.join(a.queue, "processing")
    done = os.path.join(a.queue, "done")
    failed = os.path.join(a.queue, "failed")
    for p in (pending, processing, done, failed):
        os.makedirs(p, exist_ok=True)

    print("[agent] 监听:", pending)
    while True:
        jobs = [f for f in os.listdir(pending) if f.endswith(".json")]
        jobs.sort()
        for fn in jobs:
            src = os.path.join(pending, fn)
            cur = move(src, processing)
            try:
                job = json.load(open(cur, encoding="utf-8"))
                print("[agent]", now(), "处理", job.get("job_id"), flush=True)
                result = run_draft(a.tool, job)
                job["result"] = result
                job["finished"] = now()
                dst = os.path.join(done, fn)
                with open(dst, "w", encoding="utf-8") as f:
                    json.dump(job, f, ensure_ascii=False, indent=1)
                os.remove(cur)
                print("[agent] 完成:", dst, flush=True)
            except Exception as e:
                job = {}
                try:
                    job = json.load(open(cur, encoding="utf-8"))
                except Exception:
                    pass
                job["error"] = str(e)
                job["trace"] = traceback.format_exc()[-1200:]
                job["finished"] = now()
                dst = os.path.join(failed, fn)
                with open(dst, "w", encoding="utf-8") as f:
                    json.dump(job, f, ensure_ascii=False, indent=1)
                if os.path.exists(cur):
                    os.remove(cur)
                print("[agent] 失败:", dst, str(e)[:200], flush=True)

        if a.once:
            break
        time.sleep(a.interval)


if __name__ == "__main__":
    main()
