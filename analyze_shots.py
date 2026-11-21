#!/usr/bin/env python3
"""analyze_shots.py — 源片分析：切点检测 + 产品/人物轨迹 → shots 草稿

用法:
  python3 analyze_shots.py --source source.mp4 --out shots.auto.json [--max-shot 4]

输出:
  - 切点列表（帧差突变）
  - 每个镜头的产品中心轨迹 / 人物中心轨迹
  - shots 草稿（含建议时长 ≤ max_shot）
"""
import argparse
import json
import os

import cv2
import mediapipe as mp
import numpy as np

W, H = 768, 1376
POSE_MODEL = "/root/pose_landmarker_full.task"


def product_cx(img):
    hsv = cv2.cvtColor(img, cv2.COLOR_BGR2HSV)
    m = cv2.bitwise_or(cv2.inRange(hsv, (0, 110, 60), (10, 255, 255)),
                       cv2.inRange(hsv, (168, 110, 60), (180, 255, 255)))
    m = cv2.morphologyEx(m, cv2.MORPH_CLOSE, np.ones((9, 9), np.uint8))
    n, lab, stats, cents = cv2.connectedComponentsWithStats(m, 8)
    if n <= 1:
        return None
    k = max(range(1, n), key=lambda i: stats[i, 4])
    return None if stats[k, 2] / W < 0.03 else float(cents[k][0] / W)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--source", required=True)
    ap.add_argument("--out", default="shots.auto.json")
    ap.add_argument("--max-shot", type=float, default=4.0)
    a = ap.parse_args()

    lk = mp.tasks.vision.PoseLandmarker.create_from_options(
        mp.tasks.vision.PoseLandmarkerOptions(
            base_options=mp.tasks.BaseOptions(model_asset_path=POSE_MODEL),
            running_mode=mp.tasks.vision.RunningMode.IMAGE, num_poses=2,
            min_pose_detection_confidence=0.2, min_pose_presence_confidence=0.2))

    cap = cv2.VideoCapture(a.source)
    fps = cap.get(cv2.CAP_PROP_FPS) or 24
    total = int(cap.get(cv2.CAP_PROP_FRAME_COUNT))
    dur = total / fps

    prev = None
    diffs = []
    frames = []
    i = 0
    while True:
        ok, f = cap.read()
        if not ok:
            break
        small = cv2.resize(f, (W, H))
        g = cv2.cvtColor(cv2.resize(small, (96, 172)), cv2.COLOR_BGR2GRAY).astype(np.float32)
        if prev is not None:
            diffs.append((i / fps, float(np.mean(np.abs(g - prev)))))
        prev = g
        frames.append(small)
        i += 1
    cap.release()

    # 切点
    arr = np.array([d for _, d in diffs])
    thr = max(16.0, float(np.percentile(arr, 99.0)))
    cuts = []
    for j in range(1, len(diffs) - 1):
        t, d = diffs[j]
        if d > thr and d >= diffs[j - 1][1] and d >= diffs[j + 1][1]:
            if not cuts or t - cuts[-1] > 0.5:
                cuts.append(round(t, 2))
    print("切点:", cuts)

    # 轨迹（每 0.25s）
    step = max(1, int(fps * 0.25))
    traj = []
    for idx in range(0, len(frames), step):
        img = frames[idx]
        t = round(idx / fps, 2)
        r = lk.detect(mp.Image(image_format=mp.ImageFormat.SRGB,
                               data=cv2.cvtColor(img, cv2.COLOR_BGR2RGB)))
        person = None
        if r.pose_landmarks:
            xs = [p.x for p in r.pose_landmarks[0]]
            ys = [p.y for p in r.pose_landmarks[0]]
            if max(ys) - min(ys) > 0.15:
                person = round((min(xs) + max(xs)) / 2, 3)
        traj.append({"t": t, "orn_x": product_cx(img), "per_x": person})
    lk.close()

    # 镜头切分（切点 + 最大时长）
    bounds = [0.0] + cuts + [round(dur, 2)]
    shots = []
    sid = 1
    for s, e in zip(bounds[:-1], bounds[1:]):
        while e - s > a.max_shot + 0.2:
            mid = round(s + a.max_shot, 2)
            shots.append({"id": sid, "start": round(s, 2), "end": mid,
                          "depth": a.source, "anchor": "plate",
                          "anchor_time": round(s, 2),
                          "prompt": "prompts/shot%d.txt" % sid,
                          "refs": ["person", "product"], "head_trim": 0.25})
            s = mid
            sid += 1
        shots.append({"id": sid, "start": round(s, 2), "end": round(e, 2),
                      "depth": a.source, "anchor": "plate",
                      "anchor_time": round(s, 2),
                      "prompt": "prompts/shot%d.txt" % sid,
                      "refs": ["person", "product"], "head_trim": 0.25})
        sid += 1

    out = {"version": 1, "fps": round(fps, 2), "duration": round(dur, 2),
           "cuts": cuts, "trajectory": traj, "shots": shots}
    with open(a.out, "w", encoding="utf-8") as f:
        json.dump(out, f, ensure_ascii=False, indent=1)
    print("写入:", a.out, "| 镜头数:", len(shots))


if __name__ == "__main__":
    main()
