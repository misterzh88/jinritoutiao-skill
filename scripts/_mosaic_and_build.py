# -*- coding: utf-8 -*-
"""5 篇跑 mosaic_eyes.py 打码（P2）+ 朱雀实测（P4），然后 build_article。
"""
import subprocess, json, glob, os
from pathlib import Path

SCRIPTS = Path(r"C:/Users/lenovo/.workbuddy/skills/今日头条/scripts")
BASE = Path(r"D:/DateStorage/WorkBuddy/JRTT")
ARTICLES = [
    "P1_郧西中学演出服退货",
    "P2_荆州丹水河偷排",
    "P3_杭州电车起火",
    "P4_南京地铁偷拍",
    "P5_长春救命药被偷",
]

for p in ARTICLES:
    outdir = BASE / p / "output"
    same_imgs = sorted(glob.glob(str(outdir / "img_同题_*.jpg")))
    if not same_imgs:
        print(f"{p}: 无同题图，跳过打码")
        continue

    print(f"\n=== {p} 打码 {len(same_imgs)} 张 ===")
    r = subprocess.run(
        ["python", "mosaic_eyes.py"] + same_imgs + ["--inplace"],
        cwd=SCRIPTS, capture_output=True, text=True
    )
    if r.returncode != 0:
        print(f"  mosaic FAIL: {r.stderr[:200]}")
    else:
        for line in r.stdout.strip().split("\n"):
            if line.strip():
                print(f"  {line}")

    # 朱雀实测
    mpath = str(BASE / p / "manifest.json")
    print(f"  朱雀实测...")
    r2 = subprocess.run(
        ["python", "zhuque_measure.py", "--manifest", mpath],
        cwd=SCRIPTS, capture_output=True, text=True
    )
    print(f"  朱雀: rc={r2.returncode} {r2.stdout.strip()[:100]}")

print("\n=== build_article ===")
for p in ARTICLES:
    mpath = str(BASE / p / "manifest.json")
    outdir = str(BASE / p / "output") + "/"
    print(f"\n--- {p} ---")
    r = subprocess.run(
        ["python", "build_article.py", mpath, outdir],
        cwd=SCRIPTS, capture_output=True, text=True
    )
    verdict = "PASS" if "VERDICT = PASS" in r.stdout else "FAIL"
    print(f"  出稿: {verdict}")
    # 提取需修项
    for line in r.stdout.strip().split("\n"):
        if "FAIL" in line and "需修" not in line and "ERROR" not in line:
            print(f"  {line.strip()[:100]}")
