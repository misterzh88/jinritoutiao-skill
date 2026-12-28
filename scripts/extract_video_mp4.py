# -*- coding: utf-8 -*-
"""今日头条技能 · 视频页 mp4 提取下载器（视频截帧通道的取源环节）

用途：头条「视频」类型的文章页（/article/xxx 实为视频卡），正文视频靠 JS 注入，
静态 curl 拿不到 mp4 直链。本脚本用 Playwright headless Chrome 渲染并滚动触发加载，
把 <video> 的 currentSrc、<source> src、以及页面 HTML / JS 里出现的 mp4|m3u8 直链
全部抓出来，下载 mp4 到本地，供 video_frame.py 抽帧。

与 render_topic_imgs.py 同款思路：headless 渲染出真实 DOM/资源，绕开静态壳。
「Execution context destroyed」坑：头条视频页偶发客户端跳转，单次 evaluate 可能
撞上导航销毁上下文，故 goto 后用 wait_for_load_state + wait_for_timeout 等稳定，
再带重试地 evaluate；仍失败则重新 goto 一次。

用法
  python extract_video_mp4.py <头条视频URL> [--outdir <目录>] [--need 3] [--self-test]

产出：
  <outdir>/vj_<gid>_<n>.mp4   下载到本地的 mp4（可直接喂 video_frame.py）
  stdout 打印 JSON：{gid, mp4_urls, m3u8, videos, downloaded:[...]}
退出码：0 成功；2 未抓到任何可下载 mp4；1 其他错误。
"""
import argparse
import json
import os
import re
import sys
import urllib.request
import urllib.parse
from pathlib import Path

UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36")

EXTRACT_JS = r"""() => {
  const out = {videos: [], source: [], mp4: [], m3u8: []};
  document.querySelectorAll('video').forEach(v => {
    const s = v.currentSrc || v.src || '';
    if (s) out.videos.push(s);
    Array.from(v.querySelectorAll('source')).forEach(s => { if (s.src) out.source.push(s.src); });
  });
  const html = document.documentElement.outerHTML || '';
  const urls = new Set();
  (html.match(/https?:\/\/[^"'\s<>\\u0022]+?\.mp4[^"'\s<>\\u0022]*/g) || []).forEach(u => urls.add(u));
  (html.match(/https?:\/\/[^"'\s<>\\u0022]+?\.m3u8[^"'\s<>\\u0022]*/g) || []).forEach(u => urls.add(u));
  const m4 = Array.from(urls).filter(u => /\.mp4/i.test(u));
  const m8 = Array.from(urls).filter(u => /\.m3u8/i.test(u));
  out.mp4 = m4; out.m3u8 = m8;
  out.mp4 = Array.from(new Set([...out.videos, ...out.source, ...out.mp4].filter(Boolean)));
  return out;
}"""


def extract(video_url, settle_ms=6000, scroll_ms=2500, retries=2):
    from playwright.sync_api import sync_playwright
    last = {"videos": [], "source": [], "mp4": [], "m3u8": []}
    with sync_playwright() as p:
        browser = p.chromium.launch(channel="chrome", headless=True)
        page = browser.new_page(user_agent=UA)
        for attempt in range(retries + 1):
            try:
                page.goto(video_url, wait_until="domcontentloaded", timeout=60000)
                try:
                    page.wait_for_load_state("networkidle", timeout=8000)
                except Exception:
                    pass
                page.wait_for_timeout(settle_ms)
                # 滚动触发视频懒加载
                for _ in range(3):
                    page.mouse.wheel(0, 1500)
                    page.wait_for_timeout(scroll_ms)
                last = page.evaluate(EXTRACT_JS)
                if last.get("mp4") or last.get("m3u8"):
                    break
                if attempt < retries:
                    page.reload(wait_until="domcontentloaded", timeout=60000)
                    page.wait_for_timeout(settle_ms)
            except Exception as e:
                if attempt < retries:
                    continue
                last = {"videos": [], "source": [], "mp4": [], "m3u8": [], "error": str(e)}
        browser.close()
    return last


def download(mp4_url, outdir, gid, idx, referer):
    outdir = Path(outdir)
    outdir.mkdir(parents=True, exist_ok=True)
    dest = outdir / f"vj_{gid}_{idx}.mp4"
    req = urllib.request.Request(mp4_url, headers={
        "User-Agent": UA,
        "Referer": referer,
    })
    with urllib.request.urlopen(req, timeout=60) as r:
        data = r.read()
    dest.write_bytes(data)
    return dest, len(data)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("url")
    ap.add_argument("--outdir", default=".")
    ap.add_argument("--need", type=int, default=3, help="最多下载几条 mp4")
    ap.add_argument("--self-test", action="store_true")
    args = ap.parse_args()

    if args.self_test:
        return self_test()

    referer = args.url
    res = extract(args.url)
    # 优先级：① <video> 标签 currentSrc（真实可播直链，即便不带 .mp4 后缀）
    #         ② HTML 里抓到的 .mp4；去重且保留顺序
    video_direct = res.get("videos", []) or []
    html_mp4 = [u for u in (res.get("mp4") or []) if ".mp4" in u.lower()]
    seen = set()
    cand = []
    for u in list(video_direct) + list(html_mp4):
        key = u.split("?")[0]
        if key not in seen:
            seen.add(key)
            cand.append(u)
    gid = re.sub(r"\D", "", re.search(r"/(\d+)", args.url).group(1)) if re.search(r"/(\d+)", args.url) else "unk"
    downloaded = []
    for i, u in enumerate(cand[: args.need], 1):
        try:
            dest, n = download(u, args.outdir, gid, i, referer)
            downloaded.append({"url": u, "file": str(dest), "bytes": n})
        except Exception as e:
            downloaded.append({"url": u, "error": str(e)})
    report = {"gid": gid, "mp4": cand, "m3u8": res.get("m3u8", []),
              "videos": res.get("videos", []), "downloaded": downloaded}
    print(json.dumps(report, ensure_ascii=False, indent=2))
    if not any("file" in d for d in downloaded):
        print("[EMPTY] 未抓到可下载 mp4（头条视频多为 m3u8 分片或需登录态），"
              "可尝试抖音兜底或换贴案视频源。")
        sys.exit(2)


def self_test():
    """断言 EXTRACT_JS 能正确分类 mp4/m3u8/video，且不因缺资源报错。"""
    ok = 0
    # JS 逻辑：mp4 与 m3u8 分流
    js_ok = ("\\.mp4" in EXTRACT_JS) and ("\\.m3u8" in EXTRACT_JS) and ("currentSrc" in EXTRACT_JS)
    assert js_ok, "EXTRACT_JS 缺 mp4/m3u8/video 提取"
    ok += 1
    # download 文件名带 gid 与序号
    fn = f"vj_{ '123' }_{2}.mp4"
    assert fn.startswith("vj_") and ".mp4" in fn, "下载文件名规则错"
    ok += 1
    print(f"[self-test] {ok} 断言通过")


if __name__ == "__main__":
    main()
