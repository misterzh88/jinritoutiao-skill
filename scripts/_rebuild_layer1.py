# -*- coding: utf-8 -*-
"""P1-P5 重跑 layer1 取图（主文 URL + event_terms 命中 page_text）。
每篇取主文 5 张同题图 + 3 张评论观点图，重命名 img_同题_01..05 / img_评论观点_1..3。
"""
import json, os, shutil, subprocess, sys
from pathlib import Path

SCRIPTS = Path(r"C:/Users/lenovo/.workbuddy/skills/今日头条/scripts")
BASE = Path(r"D:/DateStorage/WorkBuddy/JRTT")

# (gid, outdir, event_terms 列表，须命中主文 page_text 前 800 字)
JOBS = [
    ("P1_郧西中学演出服退货", "7713910959311422015",
     ["郧西县第三中学", "演出服", "退货", "13名学生", "4人退货"]),
    ("P2_荆州丹水河偷排", "7714215430671352347",
     ["丹水河", "偷排", "600吨", "荆州公安县", "何勇"]),
    ("P3_杭州电车起火", "7714128734348984870",
     ["临平", "电车", "爆炸", "烧伤"]),
    ("P4_南京地铁偷拍", "7714148103221215795",
     ["南京地铁", "5号线", "大爷", "偷拍", "推搡"]),
    ("P5_长春救命药被偷", "7713840187440251446",
     ["吉林长春", "沙女士", "救命药", "跑腿", "电梯"]),
]

def run_layer1(outdir, gid, terms):
    url = f"https://www.toutiao.com/article/{gid}"
    cmd = ["python", "fetch_topic_images.py", "--urls", url, "--event-terms"] + terms \
          + ["--outdir", str(outdir), "--out-json", str(outdir / "取图报告_layer1.json")]
    r = subprocess.run(cmd, cwd=SCRIPTS, capture_output=True, text=True)
    rpt = json.loads(Path(outdir / "取图报告_layer1.json").read_text(encoding="utf-8"))
    imgs = len(rpt.get("images", []))
    cmts = len(rpt.get("comments", []))
    qualified = rpt.get("qualified_pages", 0)
    return qualified, imgs, cmts, r.stdout

def rename_images(outdir):
    """把 fetch 产出的 img_同题_N.jpg / img_评论观点_N.jpg 重排为 01..05 / 1..3。
    保留 5 张同题图（若不足 5 则按实有）与 3 张评论图。"""
    same = sorted([f for f in outdir.glob("img_同题_*.jpg") if "评论" not in f.name])
    for i, f in enumerate(same[:5], 1):
        new = outdir / f"img_同题_{i:02d}.jpg"
        if f != new:
            if new.exists():
                new.unlink()
            f.rename(new)
    cmts = sorted([f for f in outdir.glob("img_评论观点_*.jpg")])
    for i, f in enumerate(cmts[:3], 1):
        new = outdir / f"img_评论观点_{i}.jpg"
        if f != new:
            if new.exists():
                new.unlink()
            f.rename(new)

for name, gid, terms in JOBS:
    outdir = BASE / name / "output"
    outdir.mkdir(parents=True, exist_ok=True)
    # 清旧图
    for f in outdir.glob("img_*.jpg"):
        f.unlink()
    q, imgs, cmts, so = run_layer1(outdir, gid, terms)
    rename_images(outdir)
    same_n = len(list(outdir.glob("img_同题_*.jpg")))
    cmt_n = len(list(outdir.glob("img_评论观点_*.jpg")))
    status = "✅" if (same_n >= 5 and cmt_n >= 3) else "❌"
    print(f"{status} {name} | 合格页={q} 图={imgs} 评论={cmts} → 实落 同题={same_n} 评论={cmt_n}")
    if not (same_n >= 5 and cmt_n >= 3):
        print(so[-500:])
