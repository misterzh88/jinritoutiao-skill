# -*- coding: utf-8 -*-
"""P1 重抓 5 张不同源图，跳过与 img_同题_02 重复的 index 3（c5a401d1... 重复）。
取 index: 1,2,4,5,6
"""
import urllib.request, hashlib
from pathlib import Path
from PIL import Image
from io import BytesIO
from playwright.sync_api import sync_playwright

BASE = Path(r"D:/DateStorage/WorkBuddy/JRTT/P1_郧西中学演出服退货/output")

# 直接用已知 URL 列表，跳过重复的 index 3
URLS = [
    "https://p3-sign.toutiaoimg.com/tos-cn-i-tjoges91tu/5e56f764c328327edbe01f816b9bd",   # idx 1
    "https://p3-sign.toutiaoimg.com/tos-cn-i-jcdsk5yqko/c5a401d19e3948e38853ed757345c",   # idx 2
    "https://p3-sign.toutiaoimg.com/tos-cn-i-6w9my0ksvp/d3ffe3745db44eaf9f6f5c4398b02",   # idx 4
    "https://p3-sign.toutiaoimg.com/tos-cn-i-tjoges91tu/ba416cb7e0b5d07eaf9c4c0867eea",   # idx 5
    "https://p3-sign.toutiaoimg.com/tos-cn-i-6w9my0ksvp/61fbd7725e6b47bfb8972ef765251",   # idx 6
]

opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
for i, u in enumerate(URLS, 1):
    out = BASE / f"img_同题_{i:02d}.jpg"
    try:
        r = opener.open(u, timeout=15)
        data = r.read()
        im = Image.open(BytesIO(data)).convert("RGB")
        im.save(out, "JPEG", quality=90)
        print(f"  img_同题_{i:02d}.jpg | {im.size[0]}x{im.size[1]} | md5={hashlib.md5(data).hexdigest()[:12]}")
    except Exception as e:
        print(f"  img_同题_{i:02d}.jpg FAIL: {e}")

# 去重
files = sorted(BASE.glob("img_同题_*.jpg"))
md5s, dups = {}, []
for f in files:
    m = hashlib.md5(f.read_bytes()).hexdigest()[:12]
    if m in md5s: dups.append(f.name)
    md5s[m] = f.name
print(f"\n去重: {len(files)}张, 重复: {len(dups)} {dups}")
