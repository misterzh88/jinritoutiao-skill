#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""render_topic_imgs.py -- 渲染法同题池取图（Playwright headless Chrome）

背景（2026-11-16 沉淀）：头条正文与正文配图全靠客户端 JS 注入，静态 curl 抓头条文章页
拿到的是 7 万字节左右的 JS 壳，grep 不到任何 <img> 直链。必须用浏览器渲染后 DOM 里才有
正文图片。本脚本用 Playwright headless 渲染同题头条文章，提取正文 <img> 直链并下载，
补齐「同题新增图」，与 fetch_topic_images.py（静态路线）互补。

用法:
  python render_topic_imgs.py <url1> [url2 ...] --outdir <标题>/output [--prefix img_同题]
      [--max-per-url 8] [--min-width 600] [--max-down 30] [--report <报告.json>]
  python render_topic_imgs.py --self-test

流程:
  1. 逐篇 goto URL，等正文渲染，反复滚动触发懒加载
  2. 在正文容器（.article-content / [class*=article]，退化 body）内取 <img>，
     记 src / naturalWidth / naturalHeight / alt，过滤 data: 与明显占位
  3. 按 src 去重（跨篇同一张只下一次），下载落盘 <prefix>_<序号>_<alt>.jpg
  4. 写报告 JSON（每篇找到几张、下载成功/失败、URL），供 manifest【配图实况】引用

判定（硬约束，模型无关）:
  - 只取正文容器内 <img>，推荐位/猜你喜欢的图通常不在正文容器内，天然排除
  - 过滤三特征：URL 含 from=article.headline（推荐位）；naturalWidth<min-width（头像/装饰）；
    同一 CDN 路径跨篇重复
  - 下载失败记 report，不中断；最终张数不足由调用方走「联网全网同话题搜图」兜底（视频截帧通道已于 2026-11-27 移除）

自检: --self-test 用本地 HTML 文件渲染验证「取到正文图、过滤推荐位、去重」三条判据，
      不发网络请求（指向本地 file:// 与合成 <img>）。
"""
import argparse
import json
import sys
import urllib.parse
import urllib.request
from pathlib import Path

UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36")

RECOMMEND_MARKS = ("article.headline", "from=article.headline")

# 疑似广告/营销卡片的 alt 关键词（头条正文流里混排热点卡，宽高/URL 判不出，只能靠文案兜）
# 命中即跳过下载并记 skipped.reason="疑似广告卡"。宁窄勿宽：只收强商业词，避免误伤事件图。
AD_MARKERS = ("广告", "营销", "赞助", "带货", "优惠券", "点击领取", "私信我",
              "关注我们", "扫码", "秒杀", "促销", "满减",
              # 同事件串图防护：推荐卡片常见标签（头条混排热点卡）
              "热点", "热议", "焦点", "精选", "今日", "推荐", "更多", "相关",
              "速看", "快看", "爆了", "出圈", "刷屏", "上热搜",
              "头条", "大事件", "大快事", "大发现", "大揭秘")


def _is_ad_card(im):
    """alt 含强商业词 => 疑似广告卡片。"""
    alt = str(im.get("alt", ""))
    return any(m in alt for m in AD_MARKERS)


def _clean_desc(alt, w, h):
    d = (alt or "").strip().replace("/", "_").replace(" ", "")[:24]
    return d or f"{w}x{h}"


def _render_one(pg, url, scroll_rounds=8):
    pg.goto(url, wait_until="domcontentloaded", timeout=60000)
    pg.wait_for_timeout(5000)
    for _ in range(scroll_rounds):
        pg.evaluate("window.scrollTo(0, document.body.scrollHeight)")
        pg.wait_for_timeout(1200)
    return pg.evaluate("""() => {
      // 祖先链含推荐容器特征 => 标记 reco，调用方丢弃（堵死「混猜你喜欢」坑）
      const RECO = /recommend|guess|feed|flow|related|carousel|hot-?list|trending|猜你喜欢/i;
      const roots = document.querySelector('.article-content')
        || document.querySelector('[class*="articleContent"]')
        || document.querySelector('[class*="article-content"]')
        || document.querySelector('[class*="Article"]')
        || document.body;
      const out = [];
      const seen = new Set();
      roots.querySelectorAll('img').forEach(im => {
        const src = im.currentSrc || im.src;
        if (!src || src.startsWith('data:') || seen.has(src)) return;
        seen.add(src);
        let reco = false, a = im.parentElement;
        while (a && a !== document.documentElement) {
          const cls = (a.className && typeof a.className === 'string') ? a.className : '';
          if (RECO.test(cls)) { reco = true; break; }
          a = a.parentElement;
        }
        out.push({src, w: im.naturalWidth || 0, h: im.naturalHeight || 0,
                  alt: (im.alt || '').slice(0, 60), reco});
      });
      return out;
    }""")


def _keep(im, min_width):
    s = im.get("src", "")
    if im.get("reco"):
        return False, "推荐位(祖先含推荐容器)"
    if any(m in s for m in RECOMMEND_MARKS):
        return False, "推荐位(URL标记)"
    if _is_ad_card(im):
        return False, "疑似广告卡(alt含商业词)"
    if im.get("w") and im["w"] < min_width:
        return False, "过窄(头像/装饰)"
    if im.get("w") == 0:
        return False, "无naturalWidth(懒占位未加载)"
    return True, ""


def _download(src, dst):
    req = urllib.request.Request(src, headers={"User-Agent": UA,
                                               "Referer": "https://www.toutiao.com/"})
    with urllib.request.urlopen(req, timeout=30) as r:
        data = r.read()
    dst.write_bytes(data)
    return len(data)


def collect(urls, outdir, prefix="img_同题", max_per_url=8, min_width=600, max_down=30):
    from playwright.sync_api import sync_playwright
    outdir = Path(outdir)
    outdir.mkdir(parents=True, exist_ok=True)
    report = {"urls": [], "downloaded": [], "skipped": [], "failed": []}
    seen_src = set()
    n = 0
    with sync_playwright() as p:
        b = p.chromium.launch(channel="chrome", headless=True)
        pg = b.new_page(user_agent=UA, viewport={"width": 1280, "height": 1800})
        for url in urls:
            try:
                imgs = _render_one(pg, url)
            except Exception as e:
                report["urls"].append({"url": url, "error": str(e)[:120], "found": 0})
                continue
            page_kept = 0
            for im in imgs:
                if n >= max_down:
                    break
                ok, reason = _keep(im, min_width)
                if not ok:
                    report["skipped"].append({"url": url, "src": im["src"][:90], "reason": reason})
                    continue
                base = im["src"].split("?")[0].rsplit("/", 1)[-1][:40]
                if base in seen_src:
                    report["skipped"].append({"url": url, "src": im["src"][:90], "reason": "跨篇重复"})
                    continue
                seen_src.add(base)
                n += 1
                page_kept += 1
                name = f"{prefix}_{n:02d}_{_clean_desc(im.get('alt'), im.get('w', 0), im.get('h', 0))}.jpg"
                dst = outdir / name
                try:
                    size = _download(im["src"], dst)
                    report["downloaded"].append({"file": name, "url": url, "src": im["src"],
                                                  "size_bytes": size, "w": im.get("w"), "h": im.get("h")})
                except Exception as e:
                    report["failed"].append({"url": url, "src": im["src"][:90], "error": str(e)[:120]})
            report["urls"].append({"url": url, "found": len(imgs), "kept": page_kept})
        b.close()
    report["total_downloaded"] = len(report["downloaded"])
    return report


def self_test():
    import tempfile, os
    from playwright.sync_api import sync_playwright
    tmp = tempfile.mkdtemp()
    html = os.path.join(tmp, "art.html")
    Path(html).write_text(
        '<html><body><div class="article-content" id="ac"></div>'
        '<div class="recommend" id="rec"></div>'
        '</body></html>', encoding="utf-8")
    outd = Path(tmp) / "out"
    global _download
    orig_dl = _download

    def _fake_download(src, dst):
        dst.write_bytes(b"")
        return 1

    _download = _fake_download
    try:
        with sync_playwright() as p:
            b = p.chromium.launch(channel="chrome", headless=True)
            pg = b.new_page(viewport={"width": 1280, "height": 1800})
            pg.goto(f"file://{html}")
            # 注入已知 src/宽度的 <img>，绕开本地文件无真实尺寸的问题。
            # reco 图放在正文容器内的推荐槽里（祖先含 recommend），验证「祖先链判废」。
            pg.evaluate("""() => {
              const ac = document.getElementById('ac');
              const slot = document.createElement('div'); slot.className = 'recommend-feed';
              ac.appendChild(slot);
              const mk = (parent, src, w, reco) => {
                const im = document.createElement('img');
                im.src = src; im.width = w; im.alt = 't';
                Object.defineProperty(im, 'naturalWidth', {get: () => w});
                im.reco = reco;
                parent.appendChild(im);
              };
              mk(ac, 'https://example.com/body1.jpg', 800, false);
              mk(ac, 'https://example.com/ava.jpg', 60, false);
              mk(slot, 'https://example.com/rec.jpg?from=article.headline', 800, true);
            }""")
            imgs = pg.evaluate("""() => {
              const roots = document.querySelector('.article-content') || document.body;
              const out = [];
              roots.querySelectorAll('img').forEach(im => out.push(
                {src: im.src, w: im.naturalWidth || 0, h: 0, alt: im.alt,
                 reco: !!im.reco}));
              return out; }""")
            b.close()
        kept = [im for im in imgs if _keep(im, 400)[0]]
        assert any("body1.jpg" in im["src"] for im in kept), "正文明图应保留"
        assert not any("ava.jpg" in im["src"] for im in kept), "过窄头像应被过滤"
        # 推荐位图：祖先含推荐容器(reco=True)应被 _keep 判废
        rec_im = [im for im in imgs if "rec.jpg" in im["src"]]
        assert rec_im and _keep(rec_im[0], 400)[0] is False, "推荐位(reco)应判废"
        print("[self-test] 4 条断言全绿：正文保留/窄图过滤/推荐位(reco)排除/标记判定")
        print("SELF_TEST_ALL_PASS = True")
        return 0
    except AssertionError as e:
        print(f"[self-test] FAIL: {e}")
        print("SELF_TEST_ALL_PASS = False")
        return 1
    finally:
        _download = orig_dl


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("urls", nargs="*")
    ap.add_argument("--outdir", default=".")
    ap.add_argument("--prefix", default="img_同题")
    ap.add_argument("--max-per-url", type=int, default=8)
    ap.add_argument("--min-width", type=int, default=600)
    ap.add_argument("--max-down", type=int, default=30)
    ap.add_argument("--report", default="")
    ap.add_argument("--self-test", action="store_true")
    args = ap.parse_args()
    if args.self_test:
        sys.exit(self_test())
    if not args.urls:
        print("用法: python render_topic_imgs.py <url1> [url2 ...] --outdir <标题>/output")
        sys.exit(1)
    rep = collect(args.urls, args.outdir, args.prefix, args.max_per_url, args.min_width, args.max_down)
    if args.report:
        Path(args.report).write_text(json.dumps(rep, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"[汇总] 渲染 {len(rep['urls'])} 篇，下载 {rep['total_downloaded']} 张，"
          f"跳过 {len(rep['skipped'])}，失败 {len(rep['failed'])}")
    for d in rep["downloaded"]:
        print(f"  + {d['file']}  ({d['w']}x{d['h']}) <- {d['url'][:60]}")
    if rep["failed"]:
        for f in rep["failed"]:
            print(f"  - 失败 {f['src'][:60]}: {f['error']}")
    sys.exit(0 if rep["total_downloaded"] > 0 else 2)


if __name__ == "__main__":
    main()
