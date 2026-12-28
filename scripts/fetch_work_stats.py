#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""fetch_work_stats.py — 已发布作品数据回流（2026-12-26 新增，P1-6）。

打开头条号后台「内容管理」页，监听页面加载时的 /agw/ 数据接口响应，提取最近作品
（标题/发布时间/阅读量/评论量），自动追加到 数据复盘台账.md 的表格。

前置：跑 `python fetch_activities.py --login` 完成一次扫码（共用 .toutiao_state.json）。
用法：
  python fetch_work_stats.py [--limit 10] [--ledger <复盘台账路径>]
  默认台账：D:/DateStorage/WorkBuddy/JRTT/数据复盘台账.md
退出码：0 成功；1 登录态失效或未捕获到数据。
"""
import argparse
import json
import os
import sys
from datetime import datetime

STATE = os.path.join(os.path.dirname(os.path.abspath(__file__)), ".toutiao_state.json")
DEFAULT_LEDGER = r"D:/DateStorage/WorkBuddy/JRTT/数据复盘台账.md"


def main():
    ap = argparse.ArgumentParser(description="头条作品数据回流")
    ap.add_argument("--limit", type=int, default=10)
    ap.add_argument("--ledger", default=DEFAULT_LEDGER)
    a = ap.parse_args()
    if not os.path.exists(STATE):
        print("缺登录态：先跑 `python fetch_activities.py --login` 扫码一次。")
        return 1
    try:
        from playwright.sync_api import sync_playwright
    except ImportError:
        print("ERROR: 需安装 playwright")
        return 1

    captured = []

    def on_response(resp):
        try:
            if "/agw/" not in resp.url:
                return
            ct = resp.headers.get("content-type", "")
            if "json" not in ct:
                return
            d = resp.json()
        except Exception:
            return
        # 在任意 agw 响应里递归找「含标题+阅读/评论计数的列表」
        found = _harvest(d)
        for it in found:
            if it.get("title") and it not in captured:
                captured.append(it)

    def _harvest(node):
        """递归收集含 title 且带阅读/评论类计数的 dict 列表。"""
        out = []
        if isinstance(node, dict):
            if ("title" in node or "item_title" in node or "media_name" in node) and any(
                    k in node for k in ("read_count", "go_detail_count", "comment_count",
                                        "show_count", "impression_count")):
                out.append(node)
            for v in node.values():
                out.extend(_harvest(v))
        elif isinstance(node, list):
            for v in node:
                out.extend(_harvest(v))
        return out

    with sync_playwright() as p:
        b = p.chromium.launch(headless=True, args=["--no-sandbox"])
        ctx = b.new_context(storage_state=STATE)
        pg = ctx.new_page()
        pg.on("response", on_response)
        pg.goto("https://mp.toutiao.com/profile_v4/graphs/basics", timeout=60000,
                wait_until="domcontentloaded")
        pg.wait_for_timeout(5000)
        # 内容管理页补一轮
        try:
            pg.goto("https://mp.toutiao.com/profile_v4/manage/content/all",
                    timeout=60000, wait_until="domcontentloaded")
            pg.wait_for_timeout(5000)
            for _ in range(2):
                pg.mouse.wheel(0, 2000)
                pg.wait_for_timeout(1500)
        except Exception:
            pass
        b.close()

    if not captured:
        print("未捕获到作品数据接口：可能登录态失效（重跑 fetch_activities.py --login）或后台改版。")
        return 1

    rows = []
    for it in captured[:a.limit]:
        title = str(it.get("title") or it.get("item_title") or "")[:60]
        if not title:
            continue
        rows.append({
            "title": title,
            "publish_time": str(it.get("publish_time") or it.get("create_time") or ""),
            "read": it.get("go_detail_count") or it.get("read_count") or 0,
            "comment": it.get("comment_count") or 0,
        })
    rows = rows[:a.limit]
    ts = datetime.now().strftime("%Y-%m-%d %H:%M")
    lines = ["", f"## 数据回流 {ts}（来源：头条号后台接口）", "",
             "| 标题 | 发布时间 | 阅读 | 评论 |", "|---|---|---|---|"]
    for r in rows:
        lines.append(f"| {r['title']} | {r['publish_time']} | {r['read']} | {r['comment']} |")
    ledger = os.path.abspath(a.ledger)
    os.makedirs(os.path.dirname(ledger), exist_ok=True)
    with open(ledger, "a", encoding="utf-8") as f:
        f.write("\n".join(lines) + "\n")
    json.dump(rows, open(os.path.join(os.path.dirname(os.path.abspath(__file__)),
                                      "work_stats_latest.json"), "w", encoding="utf-8"),
              ensure_ascii=False, indent=2)
    print(f"OK 回流 {len(rows)} 条 → {ledger}")
    for r in rows[:5]:
        print(f"  阅{r['read']} 评{r['comment']}  {r['title'][:30]}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
