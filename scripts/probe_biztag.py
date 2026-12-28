# 探测：对池子里每条 gid 调头条移动端 info 接口，统计 biz_tag 分布。
# 目的：找出「文章 / 视频 / 微头条」在 biz_tag 上的确切取值，作为真实类型判据。
# 只读。用法：python probe_biztag.py [--pages 5]
import argparse
import json
import sys
import time
import urllib.request
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import top10 as t10  # noqa: E402

MUA = ("Mozilla/5.0 (iPhone; CPU iPhone OS 16_0 like Mac OS X) "
       "AppleWebKit/605.1.15 (KHTML, like Gecko) Version/16.0 Mobile/15E148 Safari/604.1")


def info(gid, retry=2):
    u = f"https://m.toutiao.com/i{gid}/info/"
    for k in range(retry + 1):
        try:
            req = urllib.request.Request(u, headers={"User-Agent": MUA})
            with urllib.request.urlopen(req, timeout=12) as r:
                return json.loads(r.read().decode("utf-8", "ignore")).get("data") or {}
        except Exception as e:
            if k == retry:
                return {"_err": f"{type(e).__name__}"}
            time.sleep(0.5)


ap = argparse.ArgumentParser()
ap.add_argument("--pages", type=int, default=5)
ap.add_argument("--workers", type=int, default=6)
args = ap.parse_args()

now = t10.datetime.now()
st = (now - t10.timedelta(days=t10.DAYS)).strftime(t10.TIME_FMT)
et = now.strftime(t10.TIME_FMT)
items = t10.collect(t10.DEFAULT_CATEGORIES, args.pages, 30, st, et)
print(f"池子 {len(items)} 条，开始探测 biz_tag\n")

with ThreadPoolExecutor(max_workers=args.workers) as ex:
    infos = list(ex.map(lambda it: info(str(it.get("gid") or "")), items))

tag = Counter()
err = Counter()
groups = defaultdict(list)
for it, d in zip(items, infos):
    if "_err" in d:
        err[d["_err"]] += 1
        tag["<抓取失败>"] += 1
        continue
    b = d.get("biz_tag") or "<空>"
    tag[b] += 1
    groups[b].append((t10.clean(it.get("title")), d))

print("biz_tag 分布：")
for k, c in tag.most_common():
    print(f"  {k:>10}  {c}")
if err:
    print("抓取错误：", dict(err))

print("\n各 biz_tag 下的标题样例（每类最多 12 条）：")
for k, lst in groups.items():
    print(f"\n—— {k}（{len(lst)} 条）")
    for t, d in lst[:12]:
        vlen = len(d.get("content") or "")
        vid = "有video" if d.get("video_id") else "无video"
        print(f"   [{vid} 正文{vlen:>5}] {t[:48]}")

Path(HERE / "probe_biztag_out.json").write_text(
    json.dumps([{"gid": it.get("gid"), "title": t10.clean(it.get("title")),
                 "biz_tag": d.get("biz_tag"), "video_id": d.get("video_id"),
                 "content_len": len(d.get("content") or ""),
                 "guess": t10.content_type(it), "err": d.get("_err")}
                for it, d in zip(items, infos)],
               ensure_ascii=False, indent=2), encoding="utf-8")
print("\n明细已写 probe_biztag_out.json")
