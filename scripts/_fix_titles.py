# -*- coding: utf-8 -*-
"""5 篇 manifest 标题批量修复：用 hook_gate 逐条验证后写回 manifest。
"""
import json, subprocess, re
from pathlib import Path

BASE = Path(r"D:/DateStorage/WorkBuddy/JRTT")
SCRIPTS = Path(r"C:/Users/lenovo/.workbuddy/skills/今日头条/scripts")

# 候选标题（按 hook_gate 通过组合）
CANDIDATES = {
    "P1_郧西中学演出服退货": [
        "郧西13名学生买演出服，4人用完就退，商家快撑不住了",
        "郧西13名学生买演出服，4人穿完就退，商家快撑不住了",
        "郧西13名学生买演出服，4人用完就退，商家快撑不住了，凭啥",
        "郧西13名学生买演出服，4人用完就退，商家快撑不住了，凭啥没人管",
    ],
    "P2_荆州丹水河偷排": [
        "丹水河边一条黑河，600吨污水一年没管住，凭啥没人管",
    ],
    "P3_杭州电车起火": [
        "杭州电车193秒炸了7次，女子面部烧伤，你咋看",
    ],
    "P4_南京地铁偷拍": [
        "南京地铁女子怀疑大爷偷拍，推搡后大爷反问一句，你站哪边",
        "南京地铁女子怀疑大爷偷拍，推搡后大爷反问一句，凭啥",
        "南京地铁女子怀疑大爷偷拍，推搡后大爷反问一句，凭啥没人管",
        "南京地铁女子怀疑大爷偷拍，推搡后大爷反问一句，这事你站哪边",
    ],
    "P5_长春救命药被偷": [
        "长春救命药被偷，民警扛着140斤女子下楼送医，你站哪边",
        "长春救命药被偷，民警扛着140斤女子下楼送医，凭啥没人管",
        "长春救命药被偷，民警扛着140斤女子下楼送医，这事你站哪边",
        "长春救命药被偷，民警扛着140斤女子下楼送医，凭啥",
    ],
}

def hook_ok(title):
    r = subprocess.run(
        ["python", "hook_gate.py", title],
        cwd=SCRIPTS, capture_output=True, text=True
    )
    return "✅" in r.stdout and "❌" not in [l for l in r.stdout.split("\n") if "G" in l and "❌" in l]

def ctr_len_ok(title):
    """26-30 字最佳，>30 FAIL"""
    n = len(title)
    return 26 <= n <= 30, n

for name, cands in CANDIDATES.items():
    manifest_path = BASE / name / "manifest.json"
    m = json.loads(manifest_path.read_text(encoding="utf-8"))
    old_title = m.get("title", "")

    chosen = None
    for c in cands:
        ok, n = ctr_len_ok(c)
        if not ok:
            print(f"{name} | SKIP(len={n}): {c}")
            continue
        if hook_ok(c):
            chosen = c
            break
        else:
            print(f"{name} | SKIP(hook): {c}")

    if chosen:
        m["title"] = chosen
        manifest_path.write_text(json.dumps(m, ensure_ascii=False, indent=2), encoding="utf-8")
        print(f"✅ {name} | {old_title} → {chosen} ({len(chosen)}字)")
    else:
        print(f"❌ {name} | 无候选通过，保留原标题 {old_title}")
