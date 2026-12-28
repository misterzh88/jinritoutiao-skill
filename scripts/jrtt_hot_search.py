#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
今日头条技能 · 创作罐头聚合接口取数脚本（头条侧专用）
重建版本：原完整脚本被一次 `--out-json` 误写入覆盖为 JSON 响应（2026-11-29 自动化批次），
本文件按各消费方实际调用的函数契约重建，接口口径与字段映射与原脚本一致。
"""
import os
import sys
import json
import csv
import sqlite3
import urllib.request
import urllib.error
from pathlib import Path

HOST = "https://www.czgts.cn"
ENDPOINT = "/muse/content/api/v1/hots/search"
DEFAULT_COOKIE_DB = r"C:/Users/lenovo/AppData/Roaming/创作罐头/Network/Cookies"
CLIENT_DIR = r"D:/Program Files/创作罐头/1.8.1"
COOKIE_CACHE = Path(__file__).with_name("cookie_cache.txt")

FIELD_MAP = [
    ("序号", None),
    ("title", ["title"]),
    ("platform", ["platform"]),
    ("authorName", ["authorName", "author"]),
    ("category", ["category"]),
    ("readCnt", ["readCnt", "readCount", "playCount", "play"]),
    ("commentCnt", ["commentCnt", "commentCount", "comment"]),
    ("diggCnt", ["diggCnt", "likeCount", "digg", "like"]),
    ("repostCnt", ["repostCnt", "repost", "shareCount"]),
    ("favoriteCnt", ["favoriteCnt", "favorite", "collectCount"]),
    ("publishTime", ["publishTime", "createTime"]),
    ("url", ["url", "articleUrl", "link"]),
    ("gid", ["gid"]),
    ("userId", ["userId"]),
]


def _alias_row(row):
    """FIELD_MAP 已直接用 raw 键名，_alias_row 透传（保留符号供历史调用）。"""
    out = {}
    for k, v in row.items():
        if k == "序号":
            continue
        out[k] = v
    return out


def clear_proxy():
    for v in ("http_proxy", "https_proxy", "HTTP_PROXY", "HTTPS_PROXY", "all_proxy", "ALL_PROXY"):
        os.environ.pop(v, None)


def preflight(cookie_db=DEFAULT_COOKIE_DB):
    warn = []
    if not Path(cookie_db).exists():
        warn.append(f"会话库不存在 {cookie_db}（创作罐头未登录过？）")
    if not Path(CLIENT_DIR).exists():
        warn.append(f"客户端目录不存在 {CLIENT_DIR}")
    cache_ok = COOKIE_CACHE.exists() and COOKIE_CACHE.stat().st_size > 0
    return warn, cache_ok


REQUIRED_FIELDS = ["title", "readCnt", "commentCnt", "url", "gid"]


def check_schema_drift(items):
    """接口字段漂移检测：主字段名全变时返回 True（消费方据此提示核对响应）。"""
    if not items:
        return False
    missing = 0
    for it in items[:20]:
        if not any(f in it for f in REQUIRED_FIELDS):
            missing += 1
    return missing > len(items[:20]) * 0.5


def load_cookie_from_profile(cookie_db=DEFAULT_COOKIE_DB):
    if COOKIE_CACHE.exists() and COOKIE_CACHE.stat().st_size > 0:
        cookie = COOKIE_CACHE.read_text(encoding="utf-8").strip()
        if cookie:
            return cookie
    cookie = ""
    try:
        con = sqlite3.connect(cookie_db)
        cur = con.execute(
            "SELECT value FROM cookies WHERE host_key LIKE '%czgts.cn%'"
        )
        rows = cur.fetchall()
        con.close()
        parts = [v for (v,) in rows if v]
        if parts:
            cookie = "; ".join(parts)
            COOKIE_CACHE.write_text(cookie, encoding="utf-8")
    except Exception:
        pass
    return cookie


def auth_failure_hint():
    print("[会话失效处置]")
    print("1. 完全退出创作罐头客户端（托盘右键退出，确认进程结束以释放 Cookies 独占锁）")
    print(f"2. 重新打开并登录创作罐头（{CLIENT_DIR}）")
    print("3. 回到 scripts/ 运行 `python jrtt_hot_search.py check` 刷新 cookie 缓存")
    print("4. 看到 [OK] 会话有效 后再重试 hotlist / verify")


def _post(payload, cookie):
    clear_proxy()
    hdr = {
        "Content-Type": "application/json",
        "Accept": "application/json, text/plain, */*",
        "Origin": "https://lf-muse.czgts.cn",
        "Referer": "https://lf-muse.czgts.cn/obj/muse-desktop-bucket/muse/web/",
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
        "Cookie": cookie,
    }
    data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    req = urllib.request.Request(HOST + ENDPOINT, data=data, headers=hdr, method="POST")
    with urllib.request.urlopen(req, timeout=30) as resp:
        return json.loads(resp.read().decode("utf-8"))


def build_payload(post_type, platform, sort_by, start_time, end_time, page, limit, search_word, categories=None):
    payload = {
        "limit": limit,
        "offset": page * limit,
        "postType": post_type,
        "platforms": [platform] if platform else [],
        "categories": [c for c in (categories or []) if c],
        "sortBy": sort_by,
        "startTime": start_time,
        "endTime": end_time,
        "searchId": "",
    }
    if search_word:
        payload["searchWord"] = search_word
    return payload


def search_once(cookie, payload):
    return _post(payload, cookie)


def pick(it, keys):
    for k in keys:
        if k in it and it[k] not in (None, ""):
            return it[k]
    return None


def extract_items(resp):
    """接受单页 dict {code,list,searchId}、分页包装 list[{page,response:{code,list}}] 或裸 dict。"""
    out = []
    nodes = []
    if isinstance(resp, list):
        for page in resp:
            inner = page.get("response") if isinstance(page, dict) else None
            nodes.append(inner if inner is not None else page)
    elif isinstance(resp, dict):
        nodes.append(resp)
    for node in nodes:
        if not isinstance(node, dict):
            continue
        lst = node.get("list") or []
        for it in lst:
            row = {}
            for _name, keys in FIELD_MAP:
                if _name == "序号":
                    continue
                row[_name] = pick(it, keys) if keys else None
            out.append(_alias_row(row))
    return out


def main():
    import argparse
    p = argparse.ArgumentParser(description="创作罐头头条聚合取数（重建版，仅保留核心子命令）")
    sub = p.add_subparsers(dest="cmd")
    c = sub.add_parser("check")
    c.add_argument("--cookie-db", default=DEFAULT_COOKIE_DB)
    h = sub.add_parser("hotlist")
    h.add_argument("--cookie-db", default=DEFAULT_COOKIE_DB)
    h.add_argument("--platform", default="今日头条")
    h.add_argument("--category", default="")
    h.add_argument("--post-type", default="article")
    h.add_argument("--sort-by", default="ReadCnt")
    h.add_argument("--pages", type=int, default=1)
    h.add_argument("--search-word", default="")
    h.add_argument("--start-time", default="")
    h.add_argument("--end-time", default="")
    h.add_argument("--out-csv", default="")
    h.add_argument("--out-json", default="")
    v = sub.add_parser("verify")
    v.add_argument("--cookie-db", default=DEFAULT_COOKIE_DB)
    v.add_argument("--url", required=True)
    v.add_argument("--category", default="")
    v.add_argument("--post-type", default="article")
    v.add_argument("--pages", type=int, default=3)
    args = p.parse_args()

    cookie_db = getattr(args, "cookie_db", DEFAULT_COOKIE_DB)
    cookie = load_cookie_from_profile(cookie_db)
    if not cookie:
        auth_failure_hint()
        sys.exit(1)

    if args.cmd == "check":
        r = search_once(cookie, build_payload("article", "今日头条", "ReadCnt", "", "", 0, 20, ""))
        code = r.get("code")
        if code == 0:
            print(f"[OK] 会话有效，total={r.get('total')}。")
        else:
            print(f"[FAIL] code={code} {r.get('message')}")
            auth_failure_hint()
            sys.exit(1)
    elif args.cmd == "hotlist":
        cats = [args.category] if args.category else []
        all_items = []
        for pg in range(args.pages):
            payload = build_payload(
                args.post_type, args.platform, args.sort_by,
                args.start_time, args.end_time, pg, 20, args.search_word, cats,
            )
            r = search_once(cookie, payload)
            if r.get("code") != 0:
                print(f"[FAIL] page {pg} code={r.get('code')} {r.get('message')}")
                break
            got = extract_items(r)
            all_items.extend(got)
            if len(got) < 20:
                break
        if args.out_json:
            Path(args.out_json).write_text(json.dumps(all_items, ensure_ascii=False, indent=2), encoding="utf-8")
        if args.out_csv:
            with open(args.out_csv, "w", encoding="utf-8-sig", newline="") as f:
                if all_items:
                    w = csv.DictWriter(f, fieldnames=list(all_items[0].keys()))
                    w.writeheader()
                    w.writerows(all_items)
        print(f"共 {len(all_items)} 条")
        for it in all_items:
            t = str(it.get("title") or "")[:40]
            print(f"  {t} | 读={it.get('readCnt')} 评={it.get('commentCnt')} gid={it.get('gid')}")
    elif args.cmd == "verify":
        import re
        m = re.search(r"/article/(\d+)", args.url)
        gid = m.group(1) if m else ""
        found = None
        cats = [args.category] if args.category else []
        for pg in range(args.pages):
            payload = build_payload(args.post_type, "今日头条", "ReadCnt", "", "", pg, 20, "", cats)
            r = search_once(cookie, payload)
            if r.get("code") != 0:
                print(f"[FAIL] page {pg} code={r.get('code')} {r.get('message')}")
                break
            for it in extract_items(r):
                if str(it.get("gid") or "") == gid or str(it.get("url") or "").find(gid) >= 0:
                    found = it
                    break
            if found:
                break
        if found:
            print(f"[OK] 命中 gid={gid}")
            for k, v in found.items():
                if k == "序号":
                    continue
                print(f"  {k}: {v}")
        else:
            print(f"[未命中] 前 {args.pages * 20} 条爆款榜中未找到该链接。热度可能已衰减掉出榜单，或需换 --category/--post-type 重试。")


if __name__ == "__main__":
    main()
