#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""comment_api_fetch.py — 头条评论接口结构化采集（2026-12-26 新增，P0-1）。

解决 capture_real_comments.py 的「点赞数选择器未验证」短板：直接在文章页上下文内
fetch 头条评论接口，拿结构化 like_count / reply_count / comment_id，不再靠 DOM 猜。
截图仍走 capture_real_comments.py（红椭圆 C2 闸需要截图本体），两者互补：
  本脚本 → 评论原文_api.json（结构化数据，排序/筛选可信）
  capture_real_comments.py → img_评论观点_*.jpg（截图证据）

接口：GET /article/v2/tab_comments/（文章页同源，带页面 cookie 免登录）
输出：comments_api.json，字段 text / like_count / reply_count / comment_id / user_id
用法：
  python comment_api_fetch.py <文章URL或gid> [--count 30] [--out 评论原文_api.json]
退出码：0 成功；1 抓取失败或 0 条。
"""
import argparse
import json
import re
import sys


def extract_gid(url_or_gid):
    s = str(url_or_gid)
    m = re.search(r"group_id=(\d+)", s) or re.search(r"/article/(\d+)", s) or re.search(r"/i(\d+)/", s) or re.search(r"/w/(\d+)", s)
    if m:
        return m.group(1)
    if s.isdigit():
        return s
    return None


def fetch_via_page(pg, gid, count):
    """在文章页上下文内 fetch 评论接口（带页面 cookie）。"""
    url = (
        "https://www.toutiao.com/article/v2/tab_comments/"
        f"?aid=24&app_name=toutiao_web&channel_id=0&group_id={gid}"
        f"&item_id={gid}&count={count}&rank_type=1&tab_index=0"
    )
    resp = pg.request.get(url, timeout=30000)
    if resp.status != 200:
        raise RuntimeError(f"http {resp.status}")
    return resp.json()


def parse(payload):
    out = []
    data = payload.get("data") or []
    if isinstance(data, dict):
        data = data.get("comments") or data.get("data") or []
    for c in data or []:
        if not isinstance(c, dict):
            continue
        # tab_comments 新结构：{comment: {...}, cell_type: ...}，评论体在 comment 键内
        body = c.get("comment") if isinstance(c.get("comment"), dict) else c
        text = str(body.get("text", "") or "").strip()
        if not text:
            continue
        user = body.get("user") or {}
        out.append({
            "comment_id": str(body.get("comment_id", "") or ""),
            "user_id": str(body.get("user_id", "") or user.get("user_id", "")),
            "nick": str(user.get("name", "") or user.get("uname", "") or ""),
            "text": text,
            "like_count": int(body.get("like_count", 0) or body.get("digg_count", 0) or 0),
            "reply_count": int(body.get("reply_count", 0) or 0),
            "read_count": body.get("read_count"),
        })
    out.sort(key=lambda x: x["like_count"], reverse=True)
    return out


def main():
    ap = argparse.ArgumentParser(description="头条评论接口结构化采集")
    ap.add_argument("url", help="文章 URL 或 gid")
    ap.add_argument("--count", type=int, default=30)
    ap.add_argument("--out", default="评论原文_api.json")
    a = ap.parse_args()
    gid = extract_gid(a.url)
    if not gid:
        print("ERROR: 无法从输入解析 gid")
        return 1
    try:
        from playwright.sync_api import sync_playwright
    except ImportError:
        print("ERROR: 需安装 playwright")
        return 1
    with sync_playwright() as p:
        b = p.chromium.launch(headless=True, args=["--no-sandbox"])
        pg = b.new_page(user_agent=(
            "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
            "Chrome/120.0.0.0 Safari/537.36"))
        pg.goto(f"https://www.toutiao.com/article/{gid}/", timeout=60000,
                wait_until="domcontentloaded")
        pg.wait_for_timeout(3000)
        payload = fetch_via_page(pg, gid, max(a.count, 20))
        b.close()
    comments = parse(payload)
    if not comments:
        print("ERROR: 接口返回 0 条评论（可能已关闭评论区或接口变更）")
        return 1
    out = {
        "source": "article/v2/tab_comments",
        "gid": gid,
        "fetched_at": __import__("datetime").datetime.now().isoformat(timespec="seconds"),
        "comments": comments,
    }
    json.dump(out, open(a.out, "w", encoding="utf-8"), ensure_ascii=False, indent=2)
    print(f"OK {a.out} 共 {len(comments)} 条，最高赞 {comments[0]['like_count']}")
    for c in comments[:5]:
        print(f"  赞{c['like_count']} 回{c['reply_count']}  {c['text'][:36]}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
