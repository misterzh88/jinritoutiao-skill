import requests, json, re, sys, os
cookie = open('cookie_cache.txt', encoding='utf-8').read().strip()
UA = {'User-Agent':'Mozilla/5.0 (iPhone; CPU iPhone OS 16_6 like Mac OS X) AppleWebKit/605.1.15','Cookie':cookie}
gid = sys.argv[1]; tag = sys.argv[2]
r = requests.get(f'https://m.toutiao.com/i{gid}/info/', headers=UA, timeout=20)
d = r.json()
data = d.get('data', d)
title = data.get('title','')
biz = data.get('biz_tag','')
content = data.get('content','')
pub = data.get('publish_time','')
# strip html -> text
text = re.sub(r'<[^>]+>', '', content)
text = text.replace('&nbsp;',' ').replace('&amp;','&').replace('&lt;','<').replace('&gt;','>')
out = f'm{tag}.txt'
open(out,'w',encoding='utf-8').write(f"gid={gid}\nbiz_tag={biz}\npublish_time={pub}\ntitle={title}\n\n{text}\n")
print(f"[{tag}] biz={biz} len={len(text)} title={title[:40]}")
if biz!='图文':
    print(f"[{tag}] 警告: biz_tag={biz}, 非图文放行检查"); sys.exit(2)
