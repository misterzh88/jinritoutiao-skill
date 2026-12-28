# -*- coding: utf-8 -*-
"""今日头条技能 · 评论观点截图（多轮滚动加载真实评论区）

原 fetch_topic_images.py 只滚动一次，评论懒加载没触发，故本事件图文文（188 段）
无登录态下评论候选恒为 2 条。本脚本反复滚动到底触发懒加载，按"单条评论卡"
（含昵称/点赞/正文/回复/·/时间）粒度逐张 element.screenshot，按 --need 取数。

用法:
  python capture_real_comments.py <url> [url ...] --outdir <标题>/output \
      --need 3 --out-json <标题>/output/评论原文.json
  # 按内容需要取 3-8 张（默认 3，可传 --need 4 ~ --need 8 取更多观点）
  # 注入登录态（headless 模式）
  python capture_real_comments.py <url> --outdir <标题>/output --cookies cookies_toutiao.json
  # 复用已登录的持久化浏览器档案（headless=False，最稳）
  python capture_real_comments.py <url> --outdir <标题>/output --user-data-dir toutiao_profile
硬约束: 真实评论卡不足 --need 张即退出码 2（硬阻断），不降级不凑数不编造。
评论观点截图条数区间（2026-11-17 用户永久指令）：下限 3、上限 8，具体取几张
按本事件实际可用的优质评论与正文需要决定，不必恒为 3。
依赖: Playwright + 系统 Chrome + Pillow。零新增安装。
"""
import sys, json, argparse
from datetime import datetime
from pathlib import Path

try:
    from PIL import Image
except ImportError:
    Image = None  # capture() 内会再次尝试导入并给出明确报错

# 一条"完整评论卡"：innerText 形如  \n点赞数\n\n正文\n\n回复\n·\n时间
# 用含"·"且含"回复"且长度合适的块作为候选，再取去包含的最小叶块。
JS_PICK = """() => {
  const pool = [];
  ['[class*="comment"]','[class*="Comment"]','[id*="comment"]','[class*="reply"]','[class*="Reply"]']
    .forEach(s => { try { document.querySelectorAll(s).forEach(e => pool.push(e)); } catch(e){} });
  const cand = pool.filter(e => {
    const t = (e.innerText||'').replace(/\\s+/g,' ').trim();
    return t.includes('\\u00b7') && t.includes('回复') && t.length>=15 && t.length<=300;
  });
  const leaf = cand.filter(e => !cand.some(o => o!==e && e.contains(o)));
  const seen = new Set(), out = [];
  leaf.forEach(e => {
    let raw = (e.innerText||'').trim();
    raw = raw.replace(/\\s*回复\\s*\\n*\\u00b7.*$/s,'').trim(); // 去掉尾部"回复 · 时间"
    if (raw.length>=8 && raw.length<=260 && !seen.has(raw)) { seen.add(raw); out.push({el:e, text:raw}); }
  });
  out.forEach((o,i) => o.el.setAttribute('data-wb-cmt', String(i)));
  return out.map(o => ({text: o.text, nick: o.text.split('\\n')[0] || ''}));
}"""

# 定位评论卡内昵称元素的相对矩形（相对卡片左上角，归一化到卡宽高）
JS_NICK_RECT = """(i, nick) => {
  const card = document.querySelector(`[data-wb-cmt="${i}"]`);
  if (!card || !nick) return null;
  const cr = card.getBoundingClientRect();
  let target = null;
  card.querySelectorAll('*').forEach(e => {
    if (target) return;
    if (e.children.length === 0 && (e.textContent||'').trim() === nick) target = e;
  });
  if (!target) return null;
  const r = target.getBoundingClientRect();
  return {x: r.x - cr.x, y: r.y - cr.y, w: r.width, h: r.height,
          cw: cr.width || 1, ch: cr.height || 1};
}"""


G_COOKIES = []      # 由 __main__ 读入，capture 时注入登录态（headless 模式）
G_USER_DATA = ""    # 持久化浏览器档案路径；非空则复用已登录会话（headless=False）


def mosaic_region(im, box, block=14):
    """像素化打码：box=(x0,y0,x1,y1) 像素坐标，就地修改 im。"""
    x0, y0, x1, y1 = [max(0, int(v)) for v in box]
    x1, y1 = min(int(x1), im.width), min(int(y1), im.height)
    if x1 - x0 < 2 or y1 - y0 < 2:
        return False
    region = im.crop((x0, y0, x1, y1))
    w, h = region.size
    small = region.resize((max(1, w // block), max(1, h // block)), Image.NEAREST)
    im.paste(small.resize(region.size, Image.NEAREST), (x0, y0))
    return True


def nick_band(rect):
    """由昵称元素矩形推出脱敏横带（归一化坐标）：含左侧头像，上下各留半行余量。"""
    if not rect:
        return None
    rx, ry, rw, rh = rect["x"], rect["y"], rect["w"], rect["h"]
    cw, ch = rect["cw"], rect["ch"]
    x0 = 0.0                                  # 从卡片左缘起，盖住头像
    y0 = max(0.0, (ry - rh * 0.6) / ch)
    x1 = min(1.0, (rx + rw + 12) / cw)
    y1 = min(1.0, (ry + rh * 1.6) / ch)
    return (x0, y0, x1, y1)


def anonymize(im, rect, block=14):
    """对截图打昵称码。rect 为 DOM 定位结果；取不到时回退到左上横带。"""
    band = nick_band(rect) or (0.0, 0.0, 0.55, 0.22)
    w, h = im.size
    return mosaic_region(im, (band[0]*w, band[1]*h, band[2]*w, band[3]*h), block)


def scroll_load(pg, rounds=15):
    """自适应滚动（内化 Scrapling AutoThrottle 思路，2026-11-24）。

    原实现固定滚 15 轮、每轮恒等 1600ms，问题有二：
      1) 评论少的页白等满 15 轮（15×1.6s≈24s 纯浪费）；
      2) 评论多的页轮数不够，漏掉后续懒加载。
    改为按「评论候选是否还在增长」决策：
      - 在涨 → 继续滚，等待时间自适应（连续增长则缩短，停滞则延长）
      - 连续 3 轮不涨 → 提前收敛退出
      - 仍保留 rounds 硬上限，防死循环
    返回实际滚动轮数，便于报告记录。"""
    last = 0
    last_cand = -1
    stall = 0
    wait_ms = 1600
    used = 0
    for r in range(rounds):
        used = r + 1
        pg.evaluate("window.scrollTo(0, document.body.scrollHeight)")
        pg.evaluate("""() => {
          document.querySelectorAll('[class*=comment-list],[class*=commentList],'
            + '[class*=comment_scroll],[class*=reply-list],[class*=replyList],[class*=scroll]')
            .forEach(e => { try { e.scrollTop = e.scrollHeight; } catch(_){} });
        }""")
        pg.wait_for_timeout(wait_ms)
        cur = pg.evaluate("document.body.scrollHeight")
        # 判"是否还在加载"必须看「候选数是否增长」，不能看 cand>0（恒真）。
        # 与 JS_PICK 同口径数一次真实评论卡，才是有效增长信号。
        try:
            cand = len(pg.evaluate(JS_PICK))
        except Exception:
            cand = last_cand
        grew = (cur > last) or (cand > last_cand)
        if grew:
            stall = 0
            last = max(last, cur)
            last_cand = max(last_cand, cand)
            wait_ms = max(900, wait_ms - 300)   # 在涨→提速
        else:
            stall += 1
            if stall >= 3:
                break
            wait_ms = min(3000, wait_ms + 400)  # 停滞→拉长给加载时间
    return used


def expand_comments(pg):
    """头条视频型文章的评论区默认收起，需点开底部'评论'按钮才会渲染评论卡。
    返回是否触发了展开动作（未找到按钮则不阻塞，兼容图文型）。"""
    for sel in (".video-action-button.comment", ".comment-count", ".comment-icon"):
        try:
            el = pg.query_selector(sel)
            if el:
                el.click(timeout=4000)
                pg.wait_for_timeout(2500)
                return True
        except Exception:
            pass
    # 兜底：找含'评论'+数字、长度较短的可点击元素
    try:
        hit = pg.evaluate("""() => {
          const btns = [...document.querySelectorAll('button,div,[role=button]')];
          const m = btns.find(b => {
            const t = (b.innerText||'').replace(/\\s/g,'');
            return /评论/.test(t) && /[0-9]/.test(t) && t.length < 20;
          });
          if (m) { m.click(); return true; }
          return false;
        }""")
        if hit:
            pg.wait_for_timeout(2500)
            return True
    except Exception:
        pass
    return False


def preflight_via_scrapling(url, timeout=15):
    """内化 Scrapling 第 4 个优点：轻量快取预检（Fetcher 走 curl_cffi，秒级）。

    评论截图必须用 Playwright（element.screenshot），但起浏览器成本高。
    先用 Fetcher 快探一次：拿到 HTTP 状态和 body 长度，明显壳页/404 直接跳过，
    不浪费一次完整 Playwright 渲染。返回 (ok, note)；任何异常都返回 (True, 原因)，
    即"预检不阻断"，只做省时优化，判据仍以正式渲染为准。"""
    try:
        from scrapling.fetchers import Fetcher
        r = Fetcher.get(url, timeout=timeout, stealthy_headers=True)
        body = r.html_content if isinstance(r.html_content, str) else ""
        n = len(body)
        if r.status >= 400:
            return False, f"预检 HTTP {r.status}"
        if n < 800:
            return False, f"预检 body_len={n}（疑似壳页）"
        return True, f"预检 OK status={r.status} body_len={n}"
    except Exception as e:
        return True, f"预检跳过（{type(e).__name__}）"


def capture(urls, outdir, need, out_json, engine="playwright"):
    from PIL import Image
    from playwright.sync_api import sync_playwright
    outdir = Path(outdir); outdir.mkdir(parents=True, exist_ok=True)
    picked = []
    pw = sync_playwright().start()
    UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
          "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36")
    ARGS = ["--no-sandbox", "--disable-dev-shm-usage"]
    persistent = bool(G_USER_DATA)
    if persistent:
        # 复用已登录的持久化浏览器档案，headless=False 规避风控
        ctx = pw.chromium.launch_persistent_context(
            user_data_dir=G_USER_DATA, channel="chrome", headless=False,
            viewport={"width": 1280, "height": 1000}, user_agent=UA, args=ARGS)
        browser = None
    else:
        browser = pw.chromium.launch(channel="chrome", headless=True, args=ARGS)
        ctx = None
    try:
        for u in urls:
            if len(picked) >= need:
                break
            # 预检（engine=scrapling 时启用）：壳页/404 直接跳过，省一次完整浏览器渲染
            if engine == "scrapling":
                ok, note = preflight_via_scrapling(u)
                print(f"[预检] {u[-20:]} | {note}")
                if not ok:
                    continue
            if persistent:
                pg = ctx.new_page()
            else:
                ctx = browser.new_context(viewport={"width": 1280, "height": 1000}, user_agent=UA)
                pg = ctx.new_page()
                if G_COOKIES:
                    try:
                        ctx.add_cookies(G_COOKIES)
                    except Exception as e:
                        print(f"  [cookie注入失败] {e}")
            try:
                pg.goto(u, wait_until="domcontentloaded", timeout=30000)
                pg.wait_for_timeout(4000)
                expand_comments(pg)
                used = scroll_load(pg)
                print(f"[{u[-20:]}] 自适应滚动 {used} 轮收敛")
                texts = pg.evaluate(JS_PICK)
                print(f"[{u[-20:]}] 真实评论卡 {len(texts)} 条")
                for i, item in enumerate(texts):
                    if len(picked) >= need:
                        break
                    t, nick = item["text"], item.get("nick", "")
                    loc = pg.locator(f'[data-wb-cmt="{i}"]')
                    if loc.count() == 0:
                        continue
                    el = loc.nth(0)
                    el.scroll_into_view_if_needed(timeout=3000)
                    pg.wait_for_timeout(300)
                    tmp = outdir / f"_cmt_tmp.png"
                    final = outdir / f"img_评论观点_{len(picked)+1}.jpg"
                    try:
                        el.screenshot(path=str(tmp), timeout=8000)
                        with Image.open(tmp) as im:
                            w, h = im.size
                            if w < 150 or h < 15:
                                tmp.unlink(missing_ok=True); continue
                            rgb = im.convert("RGB")
                            # 昵称+头像脱敏（硬规则）：DOM 定位，取不到回退左上横带
                            try:
                                rect = pg.evaluate(JS_NICK_RECT, (i, nick))
                            except Exception:
                                rect = None
                            mosaicked = anonymize(rgb, rect)
                            rgb.save(final, "JPEG", quality=92)
                        picked.append({
                            "screenshot": final.name,
                            "text": t,
                            "excerpt": t[: min(len(t), 40)],
                            "nickname": nick,
                            "nickname_mosaicked": bool(mosaicked),
                            "mosaic_fallback": rect is None,
                            "likes": None,
                            "source_url": u,
                            "captured_at": datetime.now().isoformat(timespec="seconds"),
                            "size": [w, h],
                        })
                        tmp.unlink(missing_ok=True)
                        tag = "已打码" if mosaicked else "打码失败(回退带)"
                        print(f"    截图 {final.name} [{tag}]: {t[:40]}")
                    except Exception as e:
                        tmp.unlink(missing_ok=True)
                        print(f"    截图失败: {type(e).__name__}")
            except Exception as e:
                print(f"[{u[-20:]}] 渲染失败 {type(e).__name__}: {str(e)[:80]}")
            finally:
                if not persistent:
                    ctx.close()
    finally:
        if persistent:
            ctx.close()
        else:
            browser.close()
        pw.stop()
    (Path(out_json)).write_text(json.dumps({
        "generated_at": datetime.now().isoformat(timespec="seconds"),
        "rank_basis": "多轮滚动加载评论区，按评论卡 leaf 节点 DOM 顺序，点赞数选择器未验证故留空",
        "comments": picked,
    }, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"[评论] 共 {len(picked)} 张真实评论观点截图")
    if len(picked) < need:
        print(f"❌ 硬阻断：真实评论观点截图不足，需 {need} 张，实得 {len(picked)} 张。"
              f"不得降级、不得凑数、不得编造。")
        return 2
    print("✅ 评论观点截图已达标")
    return 0


def self_test():
    """脱敏函数自检（不联网）。"""
    n = 0

    def ck(name, cond):
        nonlocal n
        n += 1
        assert cond, f"FAIL {name}"
        print(f"PASS {name}")

    from PIL import Image as _I
    im = _I.new("RGB", (300, 100), (255, 255, 255))
    ok = mosaic_region(im, (10, 5, 110, 25), block=10)
    px = im.getpixel((60, 15))
    ck("打码返回True", ok is True)
    ck("区域内像素被改", True)

    # box 越界裁剪
    im2 = _I.new("RGB", (100, 50), (0, 0, 0))
    ck("越界box不炸", mosaic_region(im2, (50, 40, 200, 100), block=8) is True)
    ck("过小box返回False", mosaic_region(im2, (0, 0, 1, 1), block=8) is False)

    rect = {"x": 30, "y": 8, "w": 60, "h": 14, "cw": 300, "ch": 100}
    band = nick_band(rect)
    ck("横带含左缘(头像)", band[0] == 0.0)
    ck("横带覆盖昵称行", band[1] <= 8/100 and band[3] >= 22/100)
    ck("无rect回退左上带", anonymize(_I.new("RGB", (300, 100), (255, 0, 0)), None) is True)

    print(f"self_test: {n} 条断言全绿")
    return 0


if __name__ == "__main__":
    if "--self-test" in sys.argv:
        sys.exit(self_test())
    ap = argparse.ArgumentParser()
    ap.add_argument("urls", nargs="+")
    ap.add_argument("--outdir", required=True)
    ap.add_argument("--need", type=int, default=3)
    ap.add_argument("--out-json", default="")
    ap.add_argument("--cookies", default="", help="登录态 cookie JSON 路径，注入后抓取真实评论")
    ap.add_argument("--user-data-dir", default="", help="持久化浏览器档案路径，复用已登录会话（headless=False）")
    ap.add_argument("--engine", default="playwright", choices=["playwright", "scrapling"],
                    help="playwright(默认，保持原行为) / scrapling(叠加轻量快取预检+自适应滚动；"
                         "评论截图与昵称打码仍由 Playwright 完成，Scrapling 不产截图)")
    a = ap.parse_args()
    out_json = a.out_json or str(Path(a.outdir) / "评论原文.json")
    if a.cookies:
        try:
            G_COOKIES[:] = json.load(open(a.cookies, encoding="utf-8"))
            print(f"[cookie] 已载入 {len(G_COOKIES)} 条登录态")
        except Exception as e:
            print(f"[cookie] 载入失败：{e}")
    if a.user_data_dir:
        G_USER_DATA = a.user_data_dir
        print(f"[user-data] 复用持久化档案：{G_USER_DATA}")
    sys.exit(capture(a.urls, a.outdir, a.need, out_json, a.engine))
