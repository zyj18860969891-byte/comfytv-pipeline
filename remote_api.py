#!/usr/bin/env python3
"""remote_api.py — ComfyTV AutoDL 远程 GPU API（支持多用户会话隔离）

运行位置：AutoDL GPU 实例（/root/comfytv）
作用：给 ModelScope 免费 CPU 创空间的前端提供「提交任务 / 查询 / 取片」服务。

启动：
  export COMFYTV_API_TOKEN=$(cat /root/.comfytv_token)
  python3 remote_api.py --host 0.0.0.0 --port 8001

安全：
- 所有业务接口要求 X-API-Key 或 Authorization: Bearer <token>
- 会话隔离：请求带 X-Session-Id；上传资产、任务状态、成片下载均按 session 隔离
- 任务串行排队执行（同一时刻只跑一个 pipeline，避免工作目录互相污染）
"""
import argparse
import hmac
import json
import os
import queue
import re
import shutil
import subprocess
import sys
import threading
import time
import urllib.request
import uuid

from fastapi import Body, FastAPI, File, Form, Header, HTTPException, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = HERE
ASSETS = os.path.join(ROOT, "assets")
WORK = os.path.join(ROOT, "work")
REMOTE = os.path.join(WORK, "remote")
JOBS_DIR = os.path.join(REMOTE, "jobs")
RESULTS_DIR = os.path.join(REMOTE, "results")
SESSIONS_DIR = os.path.join(REMOTE, "sessions")
COMFY = "http://127.0.0.1:6006"
SESSION_RE = re.compile(r"^[A-Za-z0-9_-]{6,64}$")

os.makedirs(JOBS_DIR, exist_ok=True)
os.makedirs(RESULTS_DIR, exist_ok=True)
os.makedirs(SESSIONS_DIR, exist_ok=True)

app = FastAPI(title="ComfyTV Remote GPU API", version="1.1")
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=False,
    allow_methods=["*"],
    allow_headers=["*"],
)

JOBS = {}
_LOCK = threading.Lock()
_QUEUE = queue.Queue()


def _load_json(path, default=None):
    if not os.path.exists(path):
        return default if default is not None else {}
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def _save_json(path, obj):
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(obj, f, ensure_ascii=False, indent=1)
    os.replace(tmp, path)


def _job_path(jid):
    return os.path.join(JOBS_DIR, jid + ".json")


def _save_job(job):
    _save_json(_job_path(job["id"]), job)


def _token_ok(x_api_key, authorization):
    expected = os.environ.get("COMFYTV_API_TOKEN", "")
    if not expected:
        return False
    got = (x_api_key or "").strip()
    if not got and authorization and authorization.lower().startswith("bearer "):
        got = authorization[7:].strip()
    return bool(got) and hmac.compare_digest(got, expected)


def _auth(x_api_key, authorization):
    if not _token_ok(x_api_key, authorization):
        raise HTTPException(status_code=401, detail="invalid or missing API token")


def _sid(x_session_id):
    sid = (x_session_id or "").strip()
    if not sid:
        return "anon"
    if not SESSION_RE.match(sid):
        raise HTTPException(status_code=400, detail="invalid session id")
    return sid


def _comfy_ok():
    try:
        req = urllib.request.Request(COMFY + "/", method="GET")
        with urllib.request.urlopen(req, timeout=2) as r:
            return r.status == 200
    except Exception:
        return False


def _registry():
    return _load_json(os.path.join(ASSETS, "registry.json"))


def _session_dir(sid):
    p = os.path.join(SESSIONS_DIR, sid)
    os.makedirs(p, exist_ok=True)
    return p


def _session_reg_path(sid):
    return os.path.join(_session_dir(sid), "registry.json")


def _session_registry(sid):
    return _load_json(_session_reg_path(sid), {"person": {}, "product": {}})


def _save_session_registry(sid, reg):
    _save_json(_session_reg_path(sid), reg)


def _assets_payload(sid="anon"):
    reg = _registry()
    out = {"person": [], "product": [], "scene": [], "voice": [], "captions": []}
    for kind in ("person", "product", "scene", "captions"):
        for k, v in (reg.get(kind) or {}).items():
            out[kind].append({"id": k, "label": v.get("label") or k})
    for k, v in (reg.get("voice") or {}).items():
        out["voice"].append({"id": k, "label": v.get("label") or k})
    # 当前会话上传的资产（只对该会话可见）
    sreg = _session_registry(sid)
    for kind in ("person", "product"):
        for k, v in (sreg.get(kind) or {}).items():
            out[kind].append({"id": k, "label": (v.get("label") or k) + "（本会话上传）"})
    return out


def _resolve_asset_ref(sid, kind, val, reg=None):
    """返回 resolve_assets 可接受的引用：全局资产用 id，会话上传资产用绝对路径"""
    reg = reg if reg is not None else _registry()
    if val in (reg.get(kind) or {}):
        return val
    sreg = _session_registry(sid)
    if kind in ("person", "product") and val in (sreg.get(kind) or {}):
        fp = sreg[kind][val].get("file")
        if fp and os.path.exists(fp):
            return fp
    raise HTTPException(status_code=400, detail="unknown %s: %s" % (kind, val))


def _build_config(payload, jid, sid):
    base = _load_json(os.path.join(ROOT, "shots.example.json"))
    base["name"] = "remote_%s" % jid
    base["source"] = payload.get("source") or ""
    base["assets"] = {
        "person": payload.get("person") or "",
        "product": payload.get("product") or "",
        "scene": payload.get("scene") or "",
    }
    base["voice"] = payload.get("voice") or ""
    caps = payload.get("captions") or ""
    base.setdefault("captions", {})
    base["captions"]["asset"] = caps
    base["captions"]["enabled"] = bool(caps)
    base["captions"]["texts_file"] = os.path.join(ASSETS, "captions", caps + ".json") if caps else ""
    flags = payload.get("flags") or {}
    base["delivery"] = {
        "render_mode": payload.get("render_mode") or "cloud_final",
        "flags": {
            "needs_editable": bool(flags.get("needs_editable")),
            "needs_effects": bool(flags.get("needs_effects")),
            "needs_manual_subs": bool(flags.get("needs_manual_subs")),
            "batch": False,
            "want_preview": bool(flags.get("want_preview", True)),
        },
        "bgm": payload.get("bgm") or "",
        "sfx": payload.get("sfx") or "",
        "lut": payload.get("lut") or "",
        "template": payload.get("template") or "福字挂饰卖点",
    }
    # 清掉旧版遗留字段，避免 resolve_assets 沿用示例里的默认人物/产品/音频
    for k in ("person", "product", "audio"):
        base.pop(k, None)
    cfg_path = os.path.join(_session_dir(sid), "cfg_%s.json" % jid)
    _save_json(cfg_path, base)
    return cfg_path


def _pick_result(started=0.0):
    cands = [
        os.path.join(WORK, "assemble", "final_cloud.mp4"),
        os.path.join(WORK, "assemble", "final_1080.mp4"),
        os.path.join(WORK, "assemble", "final_av.mp4"),
        os.path.join(WORK, "lipsync", "synced_av.mp4"),
        "/root/ComfyUI/output/final_1080.mp4",
    ]
    existing = []
    for p in cands:
        if os.path.exists(p) and os.path.getsize(p) > 0:
            mt = os.path.getmtime(p)
            if mt >= started - 2:
                existing.append((mt, p))
    if not existing:
        return ""
    existing.sort(reverse=True)
    return existing[0][1]


def _run_job(jid):
    job = JOBS.get(jid)
    if not job:
        return
    job["status"] = "running"
    job["started"] = time.time()
    _save_job(job)
    cfg_path = job["config"]
    skip = job.get("skip") or ""
    plate_mode = job.get("plate_mode") or "auto"
    cmd = [sys.executable, os.path.join(ROOT, "pipeline.py"), "--config", cfg_path,
           "--plate-mode", plate_mode]
    if skip:
        cmd += ["--skip", skip]
    log = job["log"]
    os.makedirs(os.path.dirname(log), exist_ok=True)
    try:
        with open(log, "w", encoding="utf-8") as f:
            p = subprocess.Popen(cmd, cwd=ROOT, stdout=f, stderr=subprocess.STDOUT)
            job["pid"] = p.pid
            _save_job(job)
            rc = p.wait()
        job["finished"] = time.time()
        job["returncode"] = rc
        if rc == 0:
            src = _pick_result(job.get("started", 0.0))
            if src:
                ext = os.path.splitext(src)[1] or ".mp4"
                dst = os.path.join(RESULTS_DIR, jid + ext)
                shutil.copy2(src, dst)
                job["result"] = dst
            job["status"] = "done"
        else:
            job["status"] = "failed"
            job["error"] = "pipeline exit code %s" % rc
    except Exception as e:
        job["status"] = "failed"
        job["error"] = "%s: %s" % (type(e).__name__, e)
        job["finished"] = time.time()
    _save_job(job)


def _worker():
    while True:
        jid = _QUEUE.get()
        try:
            _run_job(jid)
        except Exception:
            pass
        finally:
            _QUEUE.task_done()


threading.Thread(target=_worker, daemon=True, name="comfytv-remote-worker").start()


@app.get("/health")
def health():
    return {"ok": True, "comfyui": _comfy_ok(), "jobs_queued": _QUEUE.qsize(),
            "jobs_running": sum(1 for j in JOBS.values() if j.get("status") == "running")}


@app.get("/assets")
def assets(x_api_key: str = Header(default="", alias="X-API-Key"),
           authorization: str = Header(default=""),
           x_session_id: str = Header(default="", alias="X-Session-Id")):
    _auth(x_api_key, authorization)
    return _assets_payload(_sid(x_session_id))


@app.post("/assets/upload")
async def upload_asset(file: UploadFile = File(...), kind: str = Form(...),
                       name: str = Form(...),
                       x_api_key: str = Header(default="", alias="X-API-Key"),
                       authorization: str = Header(default=""),
                       x_session_id: str = Header(default="", alias="X-Session-Id")):
    _auth(x_api_key, authorization)
    sid = _sid(x_session_id)
    if kind not in ("person", "product"):
        raise HTTPException(status_code=400, detail="kind must be person or product")
    safe = re.sub(r"[^A-Za-z0-9_\-]", "_", (name or "").strip())
    if not safe:
        raise HTTPException(status_code=400, detail="invalid name")
    ext = os.path.splitext(file.filename or "")[1] or ".png"
    if ext.lower() not in (".png", ".jpg", ".jpeg", ".webp"):
        ext = ".png"
    dst_dir = os.path.join(_session_dir(sid), "uploads", kind)
    os.makedirs(dst_dir, exist_ok=True)
    dst = os.path.join(dst_dir, "%s_%s%s" % (sid[:8], safe, ext))
    with open(dst, "wb") as f:
        shutil.copyfileobj(file.file, f)
    sreg = _session_registry(sid)
    sreg.setdefault(kind, {})["s_" + safe] = {
        "file": dst, "label": safe, "created": time.strftime("%Y-%m-%d")}
    _save_session_registry(sid, sreg)
    return {"ok": True, "id": "s_" + safe, "file": dst}


@app.post("/source/upload")
async def upload_source(file: UploadFile = File(...),
                        x_api_key: str = Header(default="", alias="X-API-Key"),
                        authorization: str = Header(default=""),
                        x_session_id: str = Header(default="", alias="X-Session-Id")):
    _auth(x_api_key, authorization)
    sid = _sid(x_session_id)
    dst_dir = os.path.join(_session_dir(sid), "uploads", "source")
    os.makedirs(dst_dir, exist_ok=True)
    ext = os.path.splitext(file.filename or "")[1] or ".mp4"
    if ext.lower() not in (".mp4", ".mov", ".mkv", ".webm", ".avi"):
        ext = ".mp4"
    dst = os.path.join(dst_dir, "source_%s_%s%s" % (
        time.strftime("%Y%m%d_%H%M%S"), uuid.uuid4().hex[:4], ext))
    with open(dst, "wb") as f:
        shutil.copyfileobj(file.file, f)
    return {"ok": True, "path": dst}


@app.post("/jobs")
def submit_job(payload: dict = Body(...),
               x_api_key: str = Header(default="", alias="X-API-Key"),
               authorization: str = Header(default=""),
               x_session_id: str = Header(default="", alias="X-Session-Id")):
    _auth(x_api_key, authorization)
    sid = _sid(x_session_id)
    reg = _registry()
    person_ref = _resolve_asset_ref(sid, "person", payload.get("person") or "", reg)
    product_ref = _resolve_asset_ref(sid, "product", payload.get("product") or "", reg)
    scene_val = payload.get("scene") or ""
    if scene_val not in (reg.get("scene") or {}):
        raise HTTPException(status_code=400, detail="unknown scene: %s" % scene_val)
    voice = payload.get("voice") or ""
    if voice and voice not in (reg.get("voice") or {}):
        raise HTTPException(status_code=400, detail="unknown voice: %s" % voice)
    caps = payload.get("captions") or ""
    if caps and caps not in (reg.get("captions") or {}):
        raise HTTPException(status_code=400, detail="unknown captions: %s" % caps)
    p2 = dict(payload)
    p2["person"], p2["product"], p2["scene"] = person_ref, product_ref, scene_val
    jid = uuid.uuid4().hex[:10]
    cfg_path = _build_config(p2, jid, sid)
    log = os.path.join(WORK, "logs", "remote_%s.log" % jid)
    skip = payload.get("skip") or ""
    # 多用户模式下默认禁用 skip，避免复用上一个任务的 work 中间产物
    if skip and os.environ.get("COMFYTV_ALLOW_SKIP", "") != "1":
        skip = ""
    job = {
        "id": jid, "status": "queued", "created": time.time(), "session": sid,
        "config": cfg_path, "log": log, "skip": skip,
        "plate_mode": payload.get("plate_mode") or "auto",
        "render_mode": payload.get("render_mode") or "cloud_final",
        "result": "", "error": "",
    }
    with _LOCK:
        JOBS[jid] = job
        _save_job(job)
    _QUEUE.put(jid)
    return {"job_id": jid, "log": log, "config": cfg_path, "status": "queued"}


def _get_job_for_session(jid, sid):
    job = JOBS.get(jid) or _load_json(_job_path(jid), None)
    if not job:
        raise HTTPException(status_code=404, detail="job not found")
    if job.get("session", "anon") != sid:
        raise HTTPException(status_code=404, detail="job not found")
    return job


@app.get("/jobs/{jid}")
def job_status(jid: str,
               x_api_key: str = Header(default="", alias="X-API-Key"),
               authorization: str = Header(default=""),
               x_session_id: str = Header(default="", alias="X-Session-Id")):
    _auth(x_api_key, authorization)
    sid = _sid(x_session_id)
    job = _get_job_for_session(jid, sid)
    tail = ""
    p = job.get("log", "")
    if p and os.path.exists(p):
        try:
            with open(p, encoding="utf-8", errors="ignore") as f:
                tail = f.read()[-4000:]
        except Exception:
            tail = ""
    return {"job": job, "log_tail": tail}


@app.get("/jobs/{jid}/result")
def job_result(jid: str,
               x_api_key: str = Header(default="", alias="X-API-Key"),
               authorization: str = Header(default=""),
               x_session_id: str = Header(default="", alias="X-Session-Id")):
    _auth(x_api_key, authorization)
    sid = _sid(x_session_id)
    job = _get_job_for_session(jid, sid)
    res = job.get("result") or ""
    if not res or not os.path.exists(res):
        raise HTTPException(status_code=404, detail="result not ready")
    return FileResponse(res, media_type="video/mp4", filename="comfytv_%s.mp4" % jid)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--host", default="0.0.0.0")
    ap.add_argument("--port", type=int, default=8001)
    a = ap.parse_args()
    import uvicorn
    uvicorn.run(app, host=a.host, port=a.port)


if __name__ == "__main__":
    main()
