# 探测：扩大池子看图文占比，估算需要多少页才能凑到 30 条真文章。
# 只读。用法：python probe_pool.py [--pages 20]
import argparse
import sys
import urllib.error
from collections import Counter
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import top10 as t10  # noqa: E402

ap = argparse.ArgumentParser()
ap.add_argument("--pages", type=int, default=20)
ap.add_argument("--days", type=int, default=2)
args = ap.parse_args()

now = t10.datetime.now()
st = (now - t10.timedelta(days=args.days)).strftime(t10.TIME_FMT)
et = now.strftime(t10.TIME_FMT)
items = t10.collect(t10.DEFAULT_CATEGORIES, args.pages, 30, st, et)
print(f"池子原始 {len(items)} 条（{args.pages} 页 × 30）")

t10.verify_many(items, workers=8)
tag = Counter(it.get("_biz_tag") or "<空>" for it in items)
kind = Counter(it.get("_kind") or "<空>" for it in items)
print("\nbiz_tag:", dict(tag))
print("kind   :", dict(kind))

art = [it for it in items if it.get("_kind") == "article"]
print(f"\n真图文 {len(art)} 条 / 池 {len(items)} 条 = {len(art)/max(len(items),1)*100:.1f}%")

# 其中还要过涉政/低质闸
kept = [it for it in art if not t10.is_excluded(it)]
print(f"过完涉政/低质闸 {len(kept)} 条")
print("\n真图文明细（按阅读降序）：")
for it in sorted(art, key=lambda x: -(t10.num(x.get("readCnt")) or 0)):
    exc = t10.is_excluded(it)
    mark = f"  排除[{exc}]" if exc else "  ★可用"
    print(f"{mark} {(t10.num(it.get('readCnt')) or 0):>9,} 读 | {t10.clean(it.get('title'))[:50]}")
