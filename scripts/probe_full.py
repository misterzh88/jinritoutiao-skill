# 探测：打印池子全部条目的完整标题与当前判定，用于人工标注 + 标定判据。
# 只读。用法：python probe_full.py [--pages 5] [--only-article]
import argparse
import re
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import top10 as t10  # noqa: E402

ap = argparse.ArgumentParser()
ap.add_argument("--pages", type=int, default=5)
ap.add_argument("--only-article", action="store_true", help="只打印当前判为文章的")
args = ap.parse_args()

now = t10.datetime.now()
st = (now - t10.timedelta(days=t10.DAYS)).strftime(t10.TIME_FMT)
et = now.strftime(t10.TIME_FMT)
items = t10.collect(t10.DEFAULT_CATEGORIES, args.pages, 30, st, et)
print(f"池子 {len(items)} 条")

n = 0
for i, it in enumerate(items, 1):
    t = t10.clean(it.get("title"))
    exc = t10.is_excluded(it)
    if args.only_article and exc:
        continue
    n += 1
    flag = f"排除[{exc}]" if exc else "★文章"
    print(f"{n:>3}. {flag} {len(re.sub(r'[^一-龥]', '', t))}字 | {t}")
print(f"\n命中 {n} 条")
