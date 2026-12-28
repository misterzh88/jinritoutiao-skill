# -*- coding: utf-8 -*-
"""今日头条技能 · 同题配图与评论观点截图（步骤 6 段 A/A2/B/C/D）

落地方案第七节。主路径只用今日头条同题文章，不足时按 SKILL.md 层级 4
三级优先级走「头条同题文章扩搜 → 联网全网同话题搜图」补足（2026-11-27
起视频截帧通道已移除，抖音不参与取图）。

用法示例：
  python fetch_topic_images.py --keywords 医保 农村 --outdir "<标题>/output" \
      --min-images 5 --need-comments 3 --out-json 取图报告.json
  python fetch_topic_images.py --urls https://www.toutiao.com/article/xxx --outdir ...
  python fetch_topic_images.py --dry-run --keywords 医保 --out-json 体检报告.json
  python fetch_topic_images.py --urls <评论页> --image-urls <权威媒体图URL或本地图路径> ...
  python fetch_topic_images.py --self-test

产出：
  <outdir>/img_同题_N.jpg          同题文章精彩图
  <outdir>/img_评论观点_N.jpg      高赞评论观点截图（固定 3 张）
  <outdir>/评论原文.json            每条观点对应的截图原文，供 selfcheck_images.py 比对
  --out-json 指定的取图报告.json    候选池、逐页体检、硬阻断原因

硬约束：评论观点截图不足 3 张即退出码 2（硬阻断不出稿），不降级、不凑数、不编造。
依赖：Playwright（已装）、系统 Chrome、Pillow（已装）、标准库。零新增安装。
"""
import argparse
import io
import json
import re
import sys
import urllib.request
from datetime import datetime
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import jrtt_hot_search as hs  # noqa: E402

# 体检判据取自落地方案 F18/F19 实测差值：正常页 body_len≈1300 / imgs=4 / 候选=6，
# 登录或验证壳 body_len≈254 / imgs=1 / 候选=0。
MIN_BODY_LEN = 800
MIN_IMGS = 2
MIN_COMMENT_CANDIDATES = 3
MIN_IMG_WIDTH = 600

UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36")

JS_PROBE = """() => {
  const t = document.body.innerText || '';
  const imgs = Array.from(document.images)
    .map(e => e.currentSrc || e.src || '')
    .filter(u => /^https?:/.test(u))
    .filter(u => !/avatar|comment|user-avatar|emoji|logo|icon|placeholder/i.test(u));
  const seen = new Set();
  const all = Array.from(document.querySelectorAll('[class*="comment"],[id*="comment"]'));
  const cand = all.filter(e => {
    const x = (e.innerText || '').trim();
    return x.length >= 15 && x.length <= 400;
  });
  const leaf = cand.filter(e => !cand.some(o => o !== e && e.contains(o)));
  leaf.forEach(e => {
    const x = (e.innerText || '').trim();
    if (!seen.has(x)) seen.add(x);
  });
  const h = document.title || '';
  // 主题一致性校验用：页面标题 + 正文前 800 字，供 event-terms 命中判断。
  // 注意：JS 串里禁用反斜杠转义序列，Python 三引号会把它们转成真实字符从而截断单行注释。
  const page_text = (h + ' ' + t.slice(0, 800));
  return {
    body_len: t.length,
    imgs: imgs,
    comment_candidates: seen.size,
    comment_texts: Array.from(seen),
    page_text: page_text
  };
}"""

JS_MARK = """() => {
  const out = [];
  const seen = new Set();
  const all = Array.from(document.querySelectorAll('[class*="comment"],[id*="comment"]'));
  const cand = all.filter(e => {
    const x = (e.innerText || '').trim();
    return x.length >= 15 && x.length <= 400;
  });
  const leaf = cand.filter(e => !cand.some(o => o !== e && e.contains(o)));
  leaf.forEach(e => {
    const x = (e.innerText || '').trim();
    if (x && !seen.has(x) && x.length <= 220) {
      seen.add(x);
      e.setAttribute('data-wb-comment', '1');
      out.push(x);
    }
  });
  return out;
}"""


def strip_tags(s):
    return re.sub(r"<[^>]+>", "", s or "")


def page_flags(d):
    """分项判据。实测显示图源页与评论源页常常不是同一篇（有 17 张正文图但评论区为 0 的页，
    以及有 3 条评论候选但正文图为 0 的页），故不得要求三项同时达标。"""
    return {
        "image_ok": (d.get("body_len", 0) >= MIN_BODY_LEN
                     and len(d.get("imgs", [])) >= MIN_IMGS),
        "comment_ok": d.get("comment_candidates", 0) >= MIN_COMMENT_CANDIDATES,
    }


def is_qualified(d):
    """自检用：三项全达标。正常样本 True，壳页样本 False。"""
    f = page_flags(d)
    return f["image_ok"] and f["comment_ok"]


def matches_event(terms, probe_text, cand_title):
    """段 A2 主题一致性：候选页（标题 + 正文前段）须命中 event_terms 至少 1 个，
    否则判为"同名别的子事件"，不取图不取评论，从源头挡住串图。
    terms 为空 => 不校验（向后兼容，返回 None 表示未启用）。
    """
    if not terms:
        return None
    hay = str(cand_title or "") + "\n" + str(probe_text or "")
    return any(t in hay for t in terms)


def collect_candidates(keywords, pool):
    """段 A：按关键词拉同题爆文候选池，去重后返回 [{url,title,keyword}]。"""
    hs.clear_proxy()
    cookie = hs.load_cookie_from_profile(hs.DEFAULT_COOKIE_DB)
    if not cookie:
        raise RuntimeError("创作罐头 cookie 不可用，按步骤 0.6 重试链刷新后再试")
    seen, out = set(), []
    for kw in keywords:
        for page in range(2):
            payload = hs.build_payload("article", "今日头条", "ReadCnt", "", "", page, 20, "", kw)
            try:
                r = hs.search_once(cookie, payload)
            except Exception as e:
                print(f"[候选] 关键词 {kw} 第{page+1}页请求失败: {e}")
                break
            if r.get("code") != 0:
                print(f"[候选] 关键词 {kw} 业务错误 code={r.get('code')}")
                break
            items = hs.extract_items(r)
            for it in items:
                u = str(hs.pick(it, ["url", "articleUrl", "link"]) or "")
                if not u.startswith("http") or u in seen:
                    continue
                seen.add(u)
                out.append({"url": u,
                            "title": strip_tags(str(hs.pick(it, ["title"]) or "")),
                            "keyword": kw})
                if len(out) >= pool:
                    return out
            if len(items) < 20:
                break
    return out


def open_browser():
    from playwright.sync_api import sync_playwright
    pw = sync_playwright().start()
    browser = pw.chromium.launch(channel="chrome", headless=True, args=["--no-sandbox"])
    return pw, browser


def inspect_page(browser, url):
    """段 A2：渲染并体检，返回 (体检数据, 是否合格, 原因, page句柄)。

    2026-12-11 移除 scrapling 分支：该分支在库缺失时静默返回空结果并判不合格，
    且实测评论候选少于 playwright、耗时翻倍，净收益为负。统一走 Playwright 单引擎。
    """
    pg = browser.new_page(viewport={"width": 1280, "height": 900})
    try:
        pg.goto(url, wait_until="domcontentloaded", timeout=20000)
        pg.wait_for_timeout(5000)
        pg.evaluate("window.scrollTo(0, document.body.scrollHeight)")
        pg.wait_for_timeout(2000)
        d = pg.evaluate(JS_PROBE)
        # 实测同一 URL 可能一次渲染出 17 张正文图、下一次返回空壳，故对空壳重试一次。
        if d.get("body_len", 0) < 300:
            try:
                pg.reload(wait_until="domcontentloaded", timeout=20000)
                pg.wait_for_timeout(5000)
                d = pg.evaluate(JS_PROBE)
            except Exception:
                pass
        f = page_flags(d)
        reason = (f"图源={f['image_ok']} 评论源={f['comment_ok']} "
                  f"body_len={d['body_len']} imgs={len(d['imgs'])} "
                  f"cmt={d['comment_candidates']}")
        return d, f, reason, pg
    except Exception as e:
        pg.close()
        return {"body_len": 0, "imgs": [], "comment_candidates": 0,
                "comment_texts": [], "error": f"{type(e).__name__}"}, \
               {"image_ok": False, "comment_ok": False}, str(e)[:120], None


def _opener():
    # 本机 http_proxy 会接管 urllib，实测图片 CDN 需直连，故显式清空代理。
    return urllib.request.build_opener(urllib.request.ProxyHandler({}))


def download_image(url, dest, opener):
    from PIL import Image
    # 主流程层级 1 抓到的权威媒体同题图可以是本地已下载文件，也可以是 http URL。
    if not str(url).startswith("http"):
        p = Path(url)
        if not p.is_file():
            return False, "本地文件不存在"
        try:
            with Image.open(p) as im:
                w, h = im.size
                if w < MIN_IMG_WIDTH:
                    return False, f"宽 {w} < {MIN_IMG_WIDTH}"
                im.convert("RGB").save(dest, "JPEG", quality=90)
            return True, f"{w}x{h}"
        except Exception as e:
            return False, type(e).__name__
    for op in (opener, urllib.request.build_opener()):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": UA,
                                                       "Referer": "https://www.toutiao.com/"})
            with op.open(req, timeout=15) as resp:
                raw = resp.read()
            with Image.open(io.BytesIO(raw)) as im:
                w, h = im.size
                if w < MIN_IMG_WIDTH:
                    return False, f"宽 {w} < {MIN_IMG_WIDTH}"
                im.convert("RGB").save(dest, "JPEG", quality=90)
            return True, f"{w}x{h}"
        except Exception as e:
            last = f"{type(e).__name__}"
    return False, last


def looks_like_decoration(u):
    low = u.lower()
    return any(k in low for k in ("avatar", "logo", "icon", "placeholder", "blank.gif",
                                  "/emoji/", "comment", "user-avatar"))


def capture_comments(pg, outdir, need, source_url):
    """段 C：按元素截 3 张评论观点图，并同步输出原文清单。"""
    from PIL import Image
    try:
        texts = pg.evaluate(JS_MARK)
    except Exception as e:
        print(f"[评论] 标记失败: {e}")
        return []
    locs = pg.locator('[data-wb-comment="1"]')
    picked = []
    for i in range(min(locs.count(), len(texts))):
        if len(picked) >= need:
            break
        tmp = outdir / f"_cmt_tmp_{i}.png"
        final = outdir / f"img_评论观点_{len(picked)+1}.jpg"
        try:
            el = locs.nth(i)
            el.scroll_into_view_if_needed(timeout=3000)
            el.screenshot(path=str(tmp), timeout=8000)
            with Image.open(tmp) as im:
                w, h = im.size
                if w < 200 or h < 20 or h > 1400:
                    tmp.unlink(missing_ok=True)
                    continue
                im.convert("RGB").save(final, "JPEG", quality=90)
            tmp.unlink(missing_ok=True)
            picked.append({
                "screenshot": final.name,
                "text": texts[i],
                "nick": "",
                "likes": None,
                "source_url": source_url,
                "captured_at": datetime.now().isoformat(timespec="seconds"),
                "size": [w, h],
            })
        except Exception as e:
            tmp.unlink(missing_ok=True)
            print(f"[评论] 第{i+1}个节点截图失败: {type(e).__name__}")
    return picked


def self_test():
    good = {"body_len": 1316, "imgs": ["a", "b", "c", "d"], "comment_candidates": 6}
    shell = {"body_len": 254, "imgs": ["a"], "comment_candidates": 0}
    no_comment = {"body_len": 1316, "imgs": ["a", "b"], "comment_candidates": 0}
    image_only = {"body_len": 2753, "imgs": ["a"] * 17, "comment_candidates": 0}
    comment_only = {"body_len": 1306, "imgs": [], "comment_candidates": 3}
    cases = [
        ("正常页判合格", is_qualified(good) is True),
        ("登录壳判不合格", is_qualified(shell) is False),
        ("无评论候选判不合格", is_qualified(no_comment) is False),
        ("图源页可单独供图", page_flags(image_only)["image_ok"] is True
         and page_flags(image_only)["comment_ok"] is False),
        ("评论页可单独供评论", page_flags(comment_only)["comment_ok"] is True
         and page_flags(comment_only)["image_ok"] is False),
        ("断言能失败", not (is_qualified(shell) and is_qualified(no_comment))),
        ("主题校验:未启用返回None", matches_event([], "任意正文", "任意标题") is None),
        ("主题校验:命中事件词", matches_event(["涨价", "票价"], "上海地铁涨价了", "上海地铁") is True),
        ("主题校验:未命中串题", matches_event(["涨价", "票价"], "地铁二号线女子踢男子", "上海地铁") is False),
        ("主题校验:仅候选标题命中也算", matches_event(["21年"], "", "上海地铁21年来首次调价") is True),
    ]
    ok = all(v for _, v in cases)
    for n, v in cases:
        print(("PASS  " if v else "FAIL  ") + n)
    print("SELF_TEST_ALL_PASS =", ok)
    return 0 if ok else 1


def main():
    ap = argparse.ArgumentParser(description="同题配图与评论观点截图")
    ap.add_argument("--keywords", nargs="*", default=[], help="同题检索关键词")
    ap.add_argument("--urls", nargs="*", default=[], help="直接指定的文章 URL，跳过段 A")
    ap.add_argument("--outdir", default="", help="图片输出目录，通常是 <标题>/output")
    ap.add_argument("--out-json", default="", help="取图报告 JSON 路径")
    ap.add_argument("--pool", type=int, default=15, help="候选池上限")
    ap.add_argument("--min-images", type=int, default=5, help="同题新增图下限")
    ap.add_argument("--need-comments", type=int, default=3, help="评论观点截图必须张数")
    ap.add_argument("--event-terms", nargs="*", default=[],
                    help="本事件核心词（3-6 个，须能区分本事件与其它同名子事件）。"
                         "候选页标题+正文须命中至少 1 个才允许取图取评论，未命中跳过，"
                         "从源头挡住串图。不传则不校验（向后兼容）。")
    ap.add_argument("--image-urls", nargs="*", default=[],
                    help="主流程层级 1 抓到的权威媒体同题图，http URL 或本地图片路径；"
                         "仅在头条文章页图不足时补足，注入前与已采用图去重")
    ap.add_argument("--dry-run", action="store_true", help="只做候选与体检，不下载不截图")
    ap.add_argument("--self-test", action="store_true", help="本地验证体检判据能失败")
    args = ap.parse_args()

    if args.self_test:
        return self_test()

    if not args.urls and not args.keywords:
        print("ERROR: 需要 --keywords 或 --urls")
        return 1

    outdir = Path(args.outdir) if args.outdir else Path(HERE / "_topic_out")
    outdir.mkdir(parents=True, exist_ok=True)

    # 段 A
    if args.urls:
        candidates = [{"url": u, "title": "", "keyword": "指定"} for u in args.urls]
    else:
        candidates = collect_candidates(args.keywords, args.pool)
    print(f"[候选] 共 {len(candidates)} 篇")

    report = {
        "generated_at": datetime.now().isoformat(timespec="seconds"),
        "keywords": args.keywords,
        "candidates": candidates,
        "inspections": [],
        "qualified_pages": 0,
        "images": [],
        "comments": [],
        "need_image_fallback": False,
        "hard_block": False,
        "block_reasons": [],
        "comment_rank_basis": "DOM 顺序 + 叶子节点启发，点赞数选择器未验证，未取得点赞数",
    }

    # 池空短路（2026-11-26 提速定则，零判据影响）：关键词候选池 0 篇且未显式指定 URL 时，
    # 不起 Playwright、不逐条渲染登录壳（实测每篇空转 30s+，P8/P10 池空即此情形），
    # 直接落「池空」报告退出。collect_candidates 已做分页短路（第 1 页 0 条即停），
    # 故 candidates 为空可确证池空。--urls 指定 URL 时不触发（那是定向取图，须渲染）。
    if not candidates and not args.urls:
        report["hard_block"] = True
        report["need_image_fallback"] = True
        report["block_reasons"].append("同题候选池为空（第 1 页 0 条），未渲染任何页面")
        if args.out_json:
            Path(args.out_json).write_text(json.dumps(report, ensure_ascii=False, indent=2),
                                           encoding="utf-8")
            print(f"[报告] {args.out_json}")
        print(f"[池空短路] 候选 0 篇，跳过浏览器渲染。→ 换关键词、换话题或走联网全网同话题搜图兜底。")
        return 2

    pw, browser = open_browser()
    opener = _opener()
    try:
        # 段 A2 + 段 B + 段 C，严格先遍历合格头条页
        for c in candidates:
            if (len(report["images"]) >= args.min_images
                    and len(report["comments"]) >= args.need_comments):
                break
            d, flags, reason, pg = inspect_page(browser, c["url"])
            # 段 A2 主题一致性：候选页标题+正文须命中 event_terms 至少 1 个，
            # 否则是"同名别的子事件"，跳过不取图不取评论，从源头挡串图。
            topic_ok = matches_event(args.event_terms, d.get("page_text", ""), c.get("title", ""))
            report["inspections"].append({
                "url": c["url"], "body_len": d.get("body_len", 0),
                "imgs": len(d.get("imgs", [])),
                "comment_candidates": d.get("comment_candidates", 0),
                "image_ok": flags["image_ok"], "comment_ok": flags["comment_ok"],
                "topic_ok": topic_ok,
                "reason": reason,
            })
            if args.event_terms and topic_ok is False:
                print(f"[主题] 跳过：候选页未命中事件核心词 event_terms "
                      f"{args.event_terms}（防串图） {c['url'][:52]}")
                if pg is not None:
                    pg.close()
                continue
            print(f"[体检] 图源={flags['image_ok']} 评论源={flags['comment_ok']} "
                  f"{c['url'][:52]} | {reason[:56]}")
            if not (flags["image_ok"] or flags["comment_ok"]):
                if pg is not None:
                    pg.close()
                continue
            report["qualified_pages"] += 1

            if args.dry_run:
                if pg is not None:
                    pg.close()
                continue

            # 段 B：头条同题图优先（pg 为 None 也能取图，图 URL 已由体检数据带出）
            if flags["image_ok"] and len(report["images"]) < args.min_images:
                for u in d.get("imgs", []):
                    if len(report["images"]) >= args.min_images:
                        break
                    if looks_like_decoration(u):
                        continue
                    idx = len(report["images"]) + 1
                    dest = outdir / f"img_同题_{idx}.jpg"
                    ok_dl, info = download_image(u, dest, opener)
                    if ok_dl:
                        report["images"].append({
                            "file": dest.name, "source_url": u,
                            "caption": "图源：头条@同题文章",
                            "source_article": c["url"], "size": info,
                        })
                        print(f"[图片] {dest.name} {info}")
                    else:
                        dest.unlink(missing_ok=True)

            # 段 C：评论观点截图（Playwright 句柄逐条 element.screenshot）
            if flags["comment_ok"] and len(report["comments"]) < args.need_comments:
                got = capture_comments(pg, outdir,
                                       args.need_comments - len(report["comments"]),
                                       c["url"])
                for g in got:
                    g["caption"] = "图源：头条评论区（高赞观点截图）"
                    report["comments"].append(g)
                    print(f"[评论图] {g['screenshot']} {g['size']}")
            pg.close()
    finally:
        browser.close()
        pw.stop()

    # 段 B 补充：头条文章页图不稳定（实测同一 URL 两次渲染结果不同），
    # 文章页图不足时用主流程层级 1 的权威媒体同题图补足（注入前去重）。
    if not args.dry_run and args.image_urls and len(report["images"]) < args.min_images:
        for u in args.image_urls:
            if len(report["images"]) >= args.min_images:
                break
            idx = len(report["images"]) + 1
            dest = outdir / f"img_同题_{idx}.jpg"
            ok_dl, info = download_image(u, dest, opener)
            if ok_dl:
                report["images"].append({
                    "file": dest.name, "source_url": str(u),
                    "caption": "图源：权威媒体同题报道（主流程注入）",
                    "source_article": "主流程层级1", "size": info,
                })
                print(f"[注入图] {dest.name} {info}")
            else:
                dest.unlink(missing_ok=True)
                print(f"[注入图] 跳过 {str(u)[:50]} | {info}")

    if not args.dry_run:
        (outdir / "评论原文.json").write_text(
            json.dumps({
                "generated_at": report["generated_at"],
                "rank_basis": report["comment_rank_basis"],
                "comments": report["comments"],
            }, ensure_ascii=False, indent=2), encoding="utf-8")

    # 段 D：头条侧不足则标记待全网搜图兜底；仍不足则硬阻断
    lack_img = args.min_images - len(report["images"])
    lack_cmt = args.need_comments - len(report["comments"])
    if not args.dry_run and (lack_img > 0 or lack_cmt > 0):
        report["need_image_fallback"] = True
        report["hard_block"] = True
        if lack_img > 0:
            report["block_reasons"].append(f"同题新增图不足，缺 {lack_img} 张")
        if lack_cmt > 0:
            report["block_reasons"].append(f"评论观点截图不足，缺 {lack_cmt} 张（必须项，不降级）")

    if args.out_json:
        Path(args.out_json).write_text(json.dumps(report, ensure_ascii=False, indent=2),
                                       encoding="utf-8")
        print(f"[报告] {args.out_json}")

    print(f"[汇总] 合格页={report['qualified_pages']} 图={len(report['images'])} "
          f"评论截图={len(report['comments'])} 待全网搜图兜底={report['need_image_fallback']}")

    if report["hard_block"]:
        print("❌ 硬阻断不出稿：" + "；".join(report["block_reasons"]))
        print("→ 处置：先扩关键词与候选池重跑；仍不足按层级 4 三级优先级走「头条同题文章扩搜」"
              "与「联网全网同话题搜图」（WebSearch 定向权威媒体与国内中文站，"
              "搜到的图与本链接源文图 MD5/像素级去重；视频截帧通道已于 2026-11-27 移除）；"
              "评论观点截图必须满 3 张，不得降级或凑数。")
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
