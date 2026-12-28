# -*- coding: utf-8 -*-
"""诊断 fetch_topic_images 为何 event_terms 不命中：直接渲染主文页拿 page_text。
用法：python _diag2.py <url> <term1> <term2> ...
逐条报告命中，输出前 800 字 page_text。
"""
import sys
from playwright.sync_api import sync_playwright

url = sys.argv[1]
terms = sys.argv[2:]
pw = sync_playwright().start()
b = pw.chromium.launch(channel="chrome", headless=True, args=["--no-sandbox"])
pg = b.new_page()
pg.goto(url, wait_until="domcontentloaded", timeout=25000)
pg.wait_for_timeout(5000)
pg.evaluate("window.scrollTo(0, document.body.scrollHeight)")
pg.wait_for_timeout(2000)
d = pg.evaluate("""() => {
    const t = document.body.innerText || '';
    const h = document.title || '';
    return {body_len: t.length, page_text: h + ' ' + t.slice(0, 800)};
}""")
b.close()
pw.stop()
pt = d["page_text"]
print("body_len:", d["body_len"])
for t in terms:
    print("term:", repr(t), "->", t in pt)
print("page_text[:800]:")
print(pt[:800].replace("\n", " | "))
