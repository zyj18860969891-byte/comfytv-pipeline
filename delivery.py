#!/usr/bin/env python3
"""delivery.py — 交付方式决策

规则:
  1. 显式 render_mode（cloud_final / local_draft / both）优先
  2. 否则按 flags 自动判断（needs_editable / needs_effects / needs_manual_subs）
  3. 批量任务默认 cloud_final

函数:
  decide(cfg) -> {"mode": "cloud_final"|"local_draft"|"both", "reasons": [...]}
"""
import json


def decide(cfg):
    d = cfg.get("delivery", {}) or {}
    mode = d.get("render_mode", "auto")
    flags = d.get("flags", {}) or {}
    reasons = []

    if mode in ("cloud_final", "local_draft", "both"):
        return {"mode": mode, "reasons": ["显式指定"]}

    auto_local = False
    if flags.get("needs_editable"):
        auto_local = True
        reasons.append("需要可编辑工程")
    if flags.get("needs_effects"):
        auto_local = True
        reasons.append("需要花字/复杂转场")
    if flags.get("needs_manual_subs"):
        auto_local = True
        reasons.append("需要人工精修字幕")

    if flags.get("batch") and not auto_local:
        reasons.append("批量任务")
        return {"mode": "cloud_final", "reasons": reasons}

    if auto_local:
        if flags.get("want_preview", True):
            reasons.append("同时出云端预览片")
            return {"mode": "both", "reasons": reasons}
        return {"mode": "local_draft", "reasons": reasons}

    reasons.append("默认：快速出片")
    return {"mode": "cloud_final", "reasons": reasons}


if __name__ == "__main__":
    import sys
    cfg = json.load(open(sys.argv[1], encoding="utf-8"))
    print(json.dumps(decide(cfg), ensure_ascii=False, indent=1))
