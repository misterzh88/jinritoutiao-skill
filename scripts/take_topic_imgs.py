# -*- coding: utf-8 -*-
"""从高评论本事件 188 段文取正文监控图（排除推荐流），补齐同题图。"""
import sys, json, io, argparse
from pathlib import Path
import urllib.request
from PIL import Image

UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36")

JS_IMG = """() => {
  const out = [];
  const bad = /(avatar|logo|icon|emoji|placeholder|qrcode|banner|\\.(gif))/i;
  // 正文监控图通常在 article 正文容器内，排除推荐流(feed/recommend/flow)容器
  document.querySelectorAll('img').forEach(e => {
    const u = e.currentSrc || e.src || '';
    if (!/^https?:/.test(u) || bad.test(u)) return;
    const r = e.getBoundingClientRect();
    // 推荐流图特征：很宽很矮的卡片图 / 头像
    if (r.width < 120 || r.height < 120) return;
    // 取正文监控截图（竖图为主，宽>=300）
    out.push({u:u, w:r.width, h:r.height});
  });
  return out;
}"""


def fetch(urls, outdir, start_no, want):
    outdir = Path(outdir); outdir.mkdir(parents=True, exist_ok=True)
    from playwright.sync_api import sync_playwright
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    pw = sync_playwright().start()
    browser = pw.chromium.launch(channel="chrome", headless=True,
                                 args=["--no-sandbox","--disable-dev-shm-usage"])
    got = []
    for u in urls:
        if len(got) >= want:
            break
        ctx = browser.new_context(viewport={"width":1280,"height":1000}, user_agent=UA)
        pg = ctx.new_page()
        try:
            pg.goto(u, wait_until="domcontentloaded", timeout=30000)
            pg.wait_for_timeout(4000)
            for _ in range(12):
                pg.evaluate("window.scrollTo(0, document.body.scrollHeight)")
                pg.wait_for_timeout(1200)
            imgs = pg.evaluate(JS_IMG)
            # 优先正文监控图（竖图/近方图，宽高比 < 1.3，避开推荐流横卡片）
            imgs = [i for i in imgs if i["w"] >= 300 and (i["h"] > 0 and i["w"] / i["h"] < 1.35)]
            for i in imgs:
                if len(got) >= want:
                    break
                no = start_no + len(got)
                fname = outdir / f"img_同题_{no}.jpg"
                try:
                    req = urllib.request.Request(i["u"], headers={"User-Agent": UA, "Referer": "https://www.toutiao.com/"})
                    raw = opener.open(req, timeout=15).read()
                    im = Image.open(io.BytesIO(raw)).convert("RGB")
                    w, h = im.size
                    if w < 300:
                        continue
                    im.save(fname, "JPEG", quality=90)
                    got.append({"file": fname.name, "size": [w, h], "src": i["u"][:60], "from_url": u})
                    print(f"取图 {fname.name} {w}x{h} <- {u[-18:]}")
                except Exception as e:
                    print(f"下载失败 {type(e).__name__}")
        except Exception as e:
            print(f"[{u[-18:]}] 渲染失败 {type(e).__name__}")
        finally:
            ctx.close()
    browser.close(); pw.stop()
    Path(outdir / "同题图_补充.json").write_text(
        json.dumps(got, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"共补 {len(got)} 张同题图")
    return 0 if len(got) >= want else 2


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("urls", nargs="+")
    ap.add_argument("--outdir", required=True)
    ap.add_argument("--start", type=int, default=4)
    ap.add_argument("--want", type=int, default=2)
    a = ap.parse_args()
    sys.exit(fetch(a.urls, a.outdir, a.start, a.want))
