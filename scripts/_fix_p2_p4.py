# -*- coding: utf-8 -*-
"""P4 修 hook_gate + P2/P4 口语密度。
"""
import json, subprocess, re
from pathlib import Path

SCRIPTS = Path(r"C:/Users/lenovo/.workbuddy/skills/今日头条/scripts")
BASE = Path(r"D:/DateStorage/WorkBuddy/JRTT")

# P4 标题
P4_TITLE = "南京地铁女子怀疑大爷偷拍，推搡后大爷反问一句，没人管你站哪边"
r = subprocess.run(["python", "hook_gate.py", P4_TITLE],
                   cwd=SCRIPTS, capture_output=True, text=True)
print("P4 hook:", "PASS" if "✅" in r.stdout else "FAIL")
print(r.stdout.strip().split("\n")[-1])

# 写 P4
p4 = "P4_南京地铁偷拍"
m4 = json.loads((BASE / p4 / "manifest.json").read_text(encoding="utf-8"))
m4["title"] = P4_TITLE
(BASE / p4 / "manifest.json").write_text(json.dumps(m4, ensure_ascii=False, indent=2), encoding="utf-8")
print(f"P4 标题 → {P4_TITLE}")

# P2 口语密度：找 AI 书面语
import sys
sys.path.insert(0, str(SCRIPTS))
import ai_flavor_scan as af
for p in ["P2_荆州丹水河偷排", "P4_南京地铁偷拍"]:
    mpath = BASE / p / "manifest.json"
    m = json.loads(mpath.read_text(encoding="utf-8"))
    fails, warns, lines = af.scan(m)
    for f in fails:
        print(f"{p} AI 书面语: {f[:100]}")
    # 修「闭环」
    fixed = 0
    for b in m["blocks"]:
        if b.get("type") == "p":
            b["text"] = b["text"].replace("要么没闭环", "要么没结果")
            b["text"] = b["text"].replace("闭环", "结果")
        if b.get("type") == "h2":
            pass
    # 修微头条
    if "闭环" in m.get("weitoutiao", ""):
        m["weitoutiao"] = m["weitoutiao"].replace("闭环", "结果")
    # 修 comment_views
    for v in m.get("comment_views", []):
        if "闭环" in str(v.get("my_view", "")):
            v["my_view"] = v["my_view"].replace("闭环", "结果")
    mpath.write_text(json.dumps(m, ensure_ascii=False, indent=2), encoding="utf-8")
    # 重新检查
    m2 = json.loads(mpath.read_text(encoding="utf-8"))
    fails2, _, _ = af.scan(m2)
    print(f"{p} 修复后 FAIL: {len(fails2)} {[f[:50] for f in fails2]}")

# 跑 build_article
for p in ["P2_荆州丹水河偷排", "P4_南京地铁偷拍"]:
    mpath = str(BASE / p / "manifest.json")
    outdir = str(BASE / p / "output") + "/"
    r = subprocess.run(
        ["python", "build_article.py", mpath, outdir],
        cwd=SCRIPTS, capture_output=True, text=True
    )
    lines = r.stdout.strip().split("\n")
    in_sum = False
    for line in lines:
        if "闸门汇总" in line:
            in_sum = True
        if in_sum:
            print(line.strip())
        if "=" * 50 in line and in_sum:
            break
    if "DOCX:" in r.stdout:
        print(f"  ✅ {p} 出稿成功")
    else:
        print(f"  ❌ {p} 未出稿")
