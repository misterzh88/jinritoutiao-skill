#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""fetch_activities.py — 头条创作奖励活动清单拉取（2026-12-26 新增，P1-4）。

复用 toutiao-auto-publisher 已验证的 4 个平台活动接口，在 mp.toutiao.com 登录态内
fetch 进行中的图文/视频奖励活动，输出 activities_latest.json 供发布包匹配。

首次使用：`python fetch_activities.py --login` 打开有头浏览器，扫码登录后回车，
会话保存到 scripts/.toutiao_state.json；之后默认无头复用。

用法：
  python fetch_activities.py --login          # 首次登录
  python fetch_activities.py                  # 拉取活动清单
输出：activities_latest.json（同目录）
退出码：0 成功；1 未登录或接口失败。
"""
import argparse
import json
import os
import sys

STATE = os.path.join(os.path.dirname(os.path.abspath(__file__)), ".toutiao_state.json")
APIS = [
    ("category", "https://mp.toutiao.com/mp/agw/activity/get_all_category/"),
    ("list_v2", "https://mp.toutiao.com/mp/agw/activity/list/v2/?page=1&page_size=30&status=2"),
    ("list_online", "https://mp.toutiao.com/mp/agw/activity/list/v2/?page=1&page_size=30&status=1"),
]


def collect(pg):
    """页面上下文内逐个 fetch，聚合活动摘要。"""
    out = {"fetched_at": __import__("datetime").datetime.now().isoformat(timespec="seconds"),
           "activities": []}
    seen = set()
    for tag, url in APIS:
        try:
            r = pg.request.get(url, timeout=30000)
            if r.status != 200:
                continue
            d = r.json()
        except Exception:
            continue
        # 兼容 {data:{list:[...]}} 与 {data:[...]} 两种结构
        data = d.get("data") or {}
        items = data.get("list") or data.get("activity_list") or (data if isinstance(data, list) else [])
        for it in items or []:
            if not isinstance(it, dict):
                continue
            aid = str(it.get("activity_id") or it.get("id") or "")
            if not aid or aid in seen:
                continue
            seen.add(aid)
            out["activities"].append({
                "activity_id": aid,
                "name": str(it.get("activity_name") or it.get("name") or ""),
                "type": str(it.get("activity_type_name") or it.get("type_name") or ""),
                "reward": str(it.get("reward_desc") or it.get("award_desc") or ""),
                "end_time": str(it.get("end_time") or it.get("finish_time") or ""),
                "content_type": str(it.get("content_type") or it.get("article_type") or ""),
            })
    return out


def main():
    ap = argparse.ArgumentParser(description="头条创作奖励活动拉取")
    ap.add_argument("--login", action="store_true", help="首次扫码登录")
    ap.add_argument("--out", default=None)
    a = ap.parse_args()
    out_path = a.out or os.path.join(os.path.dirname(os.path.abspath(__file__)), "activities_latest.json")
    try:
        from playwright.sync_api import sync_playwright
    except ImportError:
        print("ERROR: 需安装 playwright")
        return 1
    with sync_playwright() as p:
        b = p.chromium.launch(headless=not a.login, args=["--no-sandbox"])
        kw = {"storage_state": STATE} if os.path.exists(STATE) else {}
        ctx = b.new_context(**kw)
        pg = ctx.new_page()
        pg.goto("https://mp.toutiao.com/", timeout=60000, wait_until="domcontentloaded")
        pg.wait_for_timeout(4000)
        if a.login:
            print("请在浏览器中完成扫码登录，登录跳转到后台后回到此终端按回车……")
            try:
                input()
            except EOFError:
                pass
        ctx.storage_state(path=STATE)
        result = collect(pg)
        b.close()
    acts = result.get("activities", [])
    if not acts and not a.login:
        print("未取到活动清单：可能登录态失效，跑 `python fetch_activities.py --login` 重新扫码。")
        return 1
    json.dump(result, open(out_path, "w", encoding="utf-8"), ensure_ascii=False, indent=2)
    print(f"OK {out_path} 共 {len(acts)} 个活动")
    for it in acts[:8]:
        print(f"  {it['name'][:30]} | {it['type'][:12]} | {it['reward'][:20]}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
