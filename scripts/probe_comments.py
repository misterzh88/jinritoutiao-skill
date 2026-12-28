# -*- coding: utf-8 -*-
"""独立 context 逐 URL 探测评论懒加载，更稳。"""
import sys, json, time
from pathlib import Path

JS_DUMP = """() => {
  const out = { body_len: (document.body.innerText||'').length,
                comment_count: 0, comment_texts: [] };
  const sel = ['[class*="comment"]','[class*="Comment"]','[id*="comment"]','[class*="reply"]'];
  let pool = [];
  for (const s of sel) { try { document.querySelectorAll(s).forEach(e => pool.push(e)); } catch(e){} }
  const seen = new Set();
  pool.forEach(e => {
    const t = (e.innerText||'').trim();
    if (t.length>=12 && t.length<=300 && !seen.has(t) && !/^\\d+$/.test(t) && !/^[回复\\s·0-9年月日]+$/.test(t)) {
      seen.add(t);
    }
  });
  out.comment_count = seen.size;
  out.comment_texts = Array.from(seen);
  return out;
}"""

def probe_one(url, out_json):
    from playwright.sync_api import sync_playwright
    pw = sync_playwright().start()
    browser = pw.chromium.launch(channel="chrome", headless=True, args=["--no-sandbox","--disable-dev-shm-usage"])
    ctx = browser.new_context(viewport={"width":1280,"height":1000}, user_agent="Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36")
    pg = ctx.new_page()
    try:
        pg.goto(url, wait_until="domcontentloaded", timeout=30000)
        pg.wait_for_timeout(4000)
        # 反复滚动到底并多轮，触发评论懒加载
        last = 0
        for rnd in range(15):
            cur = pg.evaluate("document.body.scrollHeight")
            pg.evaluate("window.scrollTo(0, document.body.scrollHeight)")
            pg.wait_for_timeout(1800)
            new = pg.evaluate("document.body.scrollHeight")
            if new == last and last > 0:
                break
            last = new
        d = pg.evaluate(JS_DUMP)
        print(f"body_len={d['body_len']} 评论候选={d['comment_count']}")
        for i,t in enumerate(d['comment_texts'][:15]):
            print(f"  评{i+1}: {t[:60].replace(chr(10),' / ')}")
        Path(out_json).write_text(json.dumps({"url":url,**d}, ensure_ascii=False, indent=2), encoding="utf-8")
        print("报告 ->", out_json)
    except Exception as e:
        print("ERR", type(e).__name__, str(e)[:120])
    finally:
        try: browser.close()
        except: pass
        pw.stop()

if __name__ == "__main__":
    probe_one(sys.argv[1], sys.argv[2])
