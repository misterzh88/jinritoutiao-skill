#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
jrtt_push_draft.py — 今日头条技能 · 自动推「创作罐头」草稿箱（2026-11-25 用户要求）

把 5 篇自动生产的文章推送到本机创作罐头的草稿箱，免去手动复制粘贴。
复用 jrtt_hot_search.py 的会话 Cookie 加载逻辑（同一份客户端明文会话，免 Key），
POST 到创作罐头私有写接口 draft/save（已在 asar 里确认存在，实测最小载荷
{title, content, platform} 即返回 code:0 并生成草稿 id）。

设计原则（与主流程一致，确定性、可降级、不阻断）：
  1. 会话失效 / 接口异常 / 字段改版 一律降级：打印处置指令，保留 发布包_<标题>.txt，
     不阻断本技能出稿（草稿箱是增强项，不是硬闸门）。
  2. 推成功后回读草稿 id 打印，供用户去草稿箱核对。
  3. 一次进程推多篇（5 篇同一会话），不逐篇起进程。

用法（在 技能/scripts 目录）：
  # 从单篇 manifest 推（自动取 manifest 的 title + 发布包正文）
  python jrtt_push_draft.py --manifest "<标题>/manifest.json" \
      --pack "<标题>/发布包_<标题>.txt" --title "<标题>"

  # 一批 5 篇（JSON 数组：[{title, content, cover}...]）
  python jrtt_push_draft.py --batch push_batch.json

  # 只校验会话
  python jrtt_push_draft.py check

平台取值：创作罐头账号维度按「今日头条」传（与 jrtt_hot_search 的 categories 口径一致）；
若该账号绑定的是其它头条系账号，可 --platform 覆盖。
"""
import os
import sys
import json
import argparse
import urllib.request

# 复用同目录 jrtt_hot_search.py 的会话加载与请求基建
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
try:
    import jrtt_hot_search as jrs
except Exception as _e:  # 会话基建缺失时降级而非崩溃
    jrs = None

DRAFT_SAVE = "/muse/content/api/v1/draft/save"
DRAFT_LIST = "/muse/content/api/v1/draft/list"
DEFAULT_PLATFORM = "今日头条"


def _post(path, payload, cookie):
    url = jrs.HOST + path
    hdr = {
        "Content-Type": "application/json",
        "Accept": "application/json, text/plain, */*",
        "Origin": "https://lf-muse.czgts.cn",
        "Referer": "https://lf-muse.czgts.cn/obj/muse-desktop-bucket/muse/web/",
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                      "(KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
        "Cookie": cookie,
    }
    data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    req = urllib.request.Request(url, data=data, headers=hdr, method="POST")
    with urllib.request.urlopen(req, timeout=30) as resp:
        return json.loads(resp.read().decode("utf-8"))


def _get(path, cookie):
    url = jrs.HOST + path
    hdr = {
        "Accept": "application/json, text/plain, */*",
        "Origin": "https://lf-muse.czgts.cn",
        "Referer": "https://lf-muse.czgts.cn/obj/muse-desktop-bucket/muse/web/",
        "Cookie": cookie,
    }
    req = urllib.request.Request(url, headers=hdr, method="GET")
    with urllib.request.urlopen(req, timeout=30) as resp:
        return json.loads(resp.read().decode("utf-8"))


def load_cookie():
    jrs.clear_proxy()
    warn, cache_ok = jrs.preflight(jrs.DEFAULT_COOKIE_DB)
    for w in warn:
        print("[预检] %s" % w)
    cookie = jrs.load_cookie_from_profile(jrs.DEFAULT_COOKIE_DB)
    if not cookie:
        print("⚠️ 没找到可用会话（客户端未登录或缓存失效）。")
        jrs.auth_failure_hint()
    return cookie


def push_one(cookie, title, content, platform=DEFAULT_PLATFORM, cover=""):
    payload = {"title": (title or "").strip(), "content": (content or "").strip(),
               "platform": platform}
    if cover:
        payload["coverUrl"] = cover
    r = _post(DRAFT_SAVE, payload, cookie)
    ok = (r.get("code") == 0)
    did = r.get("id") or r.get("draftId") or ""
    return ok, did, r


def cmd_check(cookie):
    # 用一个最小载荷探 draft/save 是否可达（返回 code:0 即会话与写接口正常）
    try:
        r = _post(DRAFT_SAVE, {"title": "会话探活", "content": "x", "platform": DEFAULT_PLATFORM}, cookie)
        print("[OK] 会话有效，draft/save 可达，code=%s" % r.get("code"))
        if r.get("code") == 0 and r.get("id"):
            # 探活也建了草稿，顺手删掉，避免污染草稿箱
            try:
                _post("/muse/content/api/v1/draft/delete", {"id": r.get("id")}, cookie)
                print("     探活草稿 id=%s 已清理。" % r.get("id"))
            except Exception as e:
                print("     探活草稿清理失败（下游偶发 995，不影响正式推送）：%s" % e)
        return 0
    except Exception as e:
        print("❌ 会话失效或写接口不可达：%s" % e)
        jrs.auth_failure_hint()
        return 1


def read_pack(pack_path):
    """发布包 txt：第一段标题，第二段正文（纯文本）。返回 (title, content)。"""
    txt = open(pack_path, encoding="utf-8").read().strip()
    lines = [l for l in txt.splitlines()]
    # 发布包结构：标题 / 正文 / 微头条 / 配图清单；取第一段做标题，其余正文段做 content
    title = ""
    body_parts = []
    for i, l in enumerate(lines):
        s = l.strip()
        if not s:
            continue
        if i == 0 or (not title and len(s) <= 40 and not s.startswith(("【", "图", "免责"))):
            if not title:
                title = s
            else:
                body_parts.append(s)
        else:
            body_parts.append(s)
    return title, "\n".join(body_parts).strip()


def build_payloads(args):
    payloads = []  # list of dict(title, content, cover)
    if args.batch:
        arr = json.load(open(args.batch, encoding="utf-8"))
        if not isinstance(arr, list):
            arr = [arr]
        for it in arr:
            payloads.append({
                "title": it.get("title", ""),
                "content": it.get("content", ""),
                "cover": it.get("cover", ""),
                "platform": it.get("platform", args.platform),
            })
    elif args.manifest:
        mani = json.load(open(args.manifest, encoding="utf-8"))
        title = args.title or mani.get("title", "")
        content = ""
        # 优先用发布包正文（已剥离内部策划段）；缺则拼 h2+p blocks
        if args.pack and os.path.exists(args.pack):
            _, content = read_pack(args.pack)
        else:
            parts = [b.get("text", "") for b in mani.get("blocks", [])
                     if isinstance(b, dict) and b.get("type") in ("h2", "p")]
            content = "\n".join(p for p in parts if p)
        payloads.append({"title": title, "content": content,
                         "cover": args.cover or "", "platform": args.platform})
    else:
        print("必须提供 --batch 或 --manifest（+--title）")
        return None
    return payloads


def main():
    ap = argparse.ArgumentParser(description="今日头条技能 · 自动推创作罐头草稿箱")
    ap.add_argument("--manifest", default="")
    ap.add_argument("--title", default="")
    ap.add_argument("--pack", default="")
    ap.add_argument("--cover", default="")
    ap.add_argument("--batch", default="")
    ap.add_argument("--platform", default=DEFAULT_PLATFORM)
    ap.add_argument("cmd_noreq", nargs="?", default="")
    args = ap.parse_args()

    cmd = args.cmd_noreq or ("check" if not (args.manifest or args.batch) else "push")
    cookie = load_cookie()
    if not cookie:
        # 会话不可用：降级，不阻断
        print("\n[降级] 创作罐头会话不可用，草稿箱推送跳过；发布包文件保留，可手动复制进头条后台。")
        return 0

    if cmd == "check":
        sys.exit(cmd_check(cookie))

    payloads = build_payloads(args)
    if not payloads:
        sys.exit(2)

    ok_n, fail_n = 0, 0
    for p in payloads:
        if not p.get("title") or not p.get("content"):
            print("⚠️ 跳过无标题或无正文的条目：%s" % p.get("title"))
            fail_n += 1
            continue
        try:
            ok, did, raw = push_one(cookie, p["title"], p["content"], p.get("platform"), p.get("cover"))
            if ok:
                ok_n += 1
                print("[已推草稿箱] 「%s」 草稿 id=%s" % (p["title"][:24], did))
            else:
                fail_n += 1
                print("[推送失败] 「%s」 响应：%s" % (p["title"][:24], json.dumps(raw, ensure_ascii=False)[:200]))
                print("        处置：核对接口字段 / 关客户端重跑 check 刷缓存；发布包文件保留可手动复制。")
        except Exception as e:
            fail_n += 1
            print("[推送异常] 「%s」 %s" % (p["title"][:24], e))
            print("        草稿箱是增强项，不阻断出稿；发布包文件保留，可手动复制进头条后台。")
    print("\n汇总：成功 %d / 失败 %d（共 %d 篇）" % (ok_n, fail_n, len(payloads)))
    if fail_n and not ok_n:
        print("全部失败属降级态：保留各篇 发布包_<标题>.txt，手动复制进头条后台即可，不影响交付。")
    sys.exit(0)


if __name__ == "__main__":
    main()
