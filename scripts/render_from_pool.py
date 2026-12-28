#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""render_from_pool.py -- 从 jrtt_hot_search 拉的池 JSON 里筛同事件候选，渲染法取图。
用法: python render_from_pool.py <pool.json> "词1|词2" --outdir <标题>/output [--max-down 12]
       [--fallback 10]   # 筛出候选为0时，退化为取热度前 N 篇仍渲染（宁多勿漏，回读再甄别）
内部：读 pool raw[].response.{list|data|...}，取 url，按 title+keywords 命中任一特征词筛，
调 render_topic_imgs.collect 渲染下载。
"""
import json, sys, re
from pathlib import Path
sys.path.insert(0, str(Path(__file__).parent))
import render_topic_imgs as rt

pool = Path(sys.argv[1]).read_text(encoding="utf-8")
kws = sys.argv[2].split("|") if len(sys.argv) > 2 and sys.argv[2] else []
rest = sys.argv[3:]
import argparse
ap = argparse.ArgumentParser()
ap.add_argument("--outdir", required=True)
ap.add_argument("--max-down", type=int, default=12)
ap.add_argument("--fallback", type=int, default=10)
ap.add_argument("--report", default="")
a = ap.parse_args(rest)

raw = json.loads(pool)
items = []
for pg in raw:
    resp = pg.get("response") or {}
    for k in ("list", "data", "items", "records"):
        if isinstance(resp.get(k), list):
            items += resp[k]
            break

def feat(it):
    t = str(it.get("title") or "")
    kw = it.get("keywords")
    if isinstance(kw, list):
        kw = " ".join(str(x) for x in kw)
    return (t + " " + str(kw)).replace("<em>", "").replace("</em>", "")

def heat(it):
    return int(it.get("readCnt") or 0) * 1 + int(it.get("commentCnt") or 0) * 5

hit = [it for it in items if any(k in feat(it) for k in kws)] if kws else []
used = hit if hit else sorted(items, key=heat, reverse=True)[:a.fallback]
urls = []
seen = set()
for it in used:
    u = str(it.get("url") or "")
    if u and u not in seen:
        seen.add(u); urls.append(u)
urls = urls[:a.max_down]
print(f"池 {len(items)} 条 | 特征命中 {len(hit)} | 渲染 {len(urls)} 篇（{'命中' if hit else '退化热度前'+str(a.fallback)}）")
for u in urls:
    print("  url:", u)
if not urls:
    print("❌ 池为空，无候选可渲染")
    sys.exit(3)
rep = rt.collect(urls, a.outdir, "img_同题", 8, 600, a.max_down)
if a.report:
    Path(a.report).write_text(json.dumps(rep, ensure_ascii=False, indent=2), encoding="utf-8")
print(f"[汇总] 下载 {rep['total_downloaded']} 张，跳过 {len(rep['skipped'])}，失败 {len(rep['failed'])}")
for d in rep["downloaded"]:
    print(f"  + {d['file']} ({d['w']}x{d['h']})")
sys.exit(0 if rep["total_downloaded"] > 0 else 2)
