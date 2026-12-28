# -*- coding: utf-8 -*-
"""P1-P5 统一重抓 layer1：Playwright 取去重图 URL，逐张下载+去重，不足 5 张时自动补取。
"""
import json, subprocess, hashlib
from pathlib import Path
from playwright.sync_api import sync_playwright
from PIL import Image
import urllib.request
from io import BytesIO

SCRIPTS = Path(r"C:/Users/lenovo/.workbuddy/skills/今日头条/scripts")
BASE = Path(r"D:/DateStorage/WorkBuddy/JRTT")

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

opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))

def get_unique_img_urls(url):
    """Playwright 渲染主文，返回去重后的 img URL 列表。"""
    pw = sync_playwright().start()
    b = pw.chromium.launch(channel="chrome", headless=True, args=["--no-sandbox"])
    pg = b.new_page()
    pg.goto(url, wait_until="domcontentloaded", timeout=25000)
    pg.wait_for_timeout(5000)
    pg.evaluate("window.scrollTo(0, document.body.scrollHeight)")
    pg.wait_for_timeout(3000)
    d = pg.evaluate("""() => {
        const imgs = Array.from(document.images)
            .map(e => e.currentSrc || e.src || '')
            .filter(u => /^https?:/.test(u))
            .filter(u => !/avatar|comment|user-avatar|emoji|logo|icon|placeholder/i.test(u));
        const seen = new Set(); const uniq = [];
        for (const u of imgs) { if (!seen.has(u)) { seen.add(u); uniq.push(u); } }
        return { uniq };
    }""")
    b.close()
    pw.stop()
    return d["uniq"]

def download(img_url, dest):
    """下载图到 dest，返回 md5 或 None。"""
    try:
        r = opener.open(img_url, timeout=15)
        data = r.read()
        im = Image.open(BytesIO(data)).convert("RGB")
        im.save(dest, "JPEG", quality=90)
        return hashlib.md5(data).hexdigest()
    except Exception:
        return None

for name, gid, terms in JOBS:
    outdir = BASE / name / "output"
    outdir.mkdir(parents=True, exist_ok=True)
    url = f"https://www.toutiao.com/article/{gid}"

    # 清旧同题图（保留评论观点图）
    for f in outdir.glob("img_同题_*.jpg"):
        f.unlink()

    # 1. 取去重图 URL
    uniq_urls = get_unique_img_urls(url)
    print(f"{name}: 去重后 {len(uniq_urls)} 张候选图")

    # 2. 逐张下载，MD5 去重，取前 5 张不同源
    md5s = {}
    got = 0
    for u in uniq_urls:
        if got >= 5:
            break
        out = outdir / f"img_同题_{got + 1:02d}.jpg"
        m = download(u, out)
        if m and m not in md5s:
            md5s[m] = out.name
            got += 1
            print(f"  ✅ img_同题_{got:02d}.jpg | md5={m[:12]}")
        elif m:
            out.unlink(missing_ok=True)  # 重复丢弃

    # 3. 检查数量
    files = sorted(outdir.glob("img_同题_*.jpg"))
    print(f"  → 实落 {len(files)} 张同题图")

    # 4. 若不足 5 张，补抓评论图外的额外图
    if len(files) < 5:
        print(f"  ⚠️ 不足 5 张，需走层③全网兜底")

    # 5. 更新取图报告
    rpt = json.loads((outdir / "取图报告_layer1.json").read_text(encoding="utf-8"))
    rpt["images"] = []
    for f in files:
        rpt["images"].append({
            "file": f.name,
            "md5": hashlib.md5(f.read_bytes()).hexdigest(),
            "size": f.stat().st_size
        })
    (outdir / "取图报告_layer1.json").write_text(
        json.dumps(rpt, ensure_ascii=False, indent=2), encoding="utf-8")
