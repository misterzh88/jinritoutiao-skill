# -*- coding: utf-8 -*-
import sys
from playwright.sync_api import sync_playwright
url = sys.argv[1]
pw = sync_playwright().start()
try:
    b = pw.chromium.launch(channel="chrome", headless=True, args=["--no-sandbox"])
    pg = b.new_page()
    pg.goto(url, wait_until="domcontentloaded", timeout=25000)
    pg.wait_for_timeout(5000)
    pg.evaluate("window.scrollTo(0, document.body.scrollHeight)")
    pg.wait_for_timeout(2000)
    d = pg.evaluate("""() => {
        const t = document.body.innerText || '';
        const h = document.title || '';
        const imgs = Array.from(document.images).map(e=>e.currentSrc||e.src||'').filter(u=>/^https?:/.test(u)).filter(u=>!/avatar|comment|user-avatar|emoji|logo|icon|placeholder/i.test(u));
        return {body_len: t.length, title: h, page_text: h + ' ' + t.slice(0,500), img_count: imgs.length};
    }""")
    print("chrome channel body_len:", d["body_len"], "| title:", d["title"][:50])
    print("page_text:", d["page_text"][:200].replace("\n", " | "))
    b.close()
except Exception as e:
    print("LAUNCH FAIL:", type(e).__name__, str(e)[:150])
pw.stop()
