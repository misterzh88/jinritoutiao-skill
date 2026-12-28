# 探测：检查接口原始返回里是否存在任何能区分内容类型的字段（逐字段唯一值统计）。
# 只读。目的：确认「无类型字段」这个结论在最新数据上仍成立，而不是沿用旧结论。
import json
import sys
from collections import Counter, defaultdict
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import top10 as t10  # noqa: E402

now = t10.datetime.now()
st = (now - t10.timedelta(days=t10.DAYS)).strftime(t10.TIME_FMT)
et = now.strftime(t10.TIME_FMT)
items = t10.collect(t10.DEFAULT_CATEGORIES, 3, 30, st, et)
print(f"样本 {len(items)} 条\n")

# 1) 全部出现过的字段名
keys = Counter()
for it in items:
    keys.update(it.keys())
print("字段清单（出现次数）：")
for k, c in keys.most_common():
    print(f"  {k:>16}  {c}")

print("\n字段取值分布（唯一值 <= 6 的字段，这类才可能当分类器）：")
for k in keys:
    vals = {json.dumps(it.get(k), ensure_ascii=False) for it in items}
    if len(vals) <= 6:
        print(f"  {k:>16}  唯一值={len(vals)}  {sorted(vals)[:6]}")

# 2) url 前缀/形态统计
print("\nurl 路径形态：")
shape = Counter()
for it in items:
    u = str(it.get("url") or "")
    parts = u.split("/")
    shape["/".join(parts[3:5]) if len(parts) > 4 else u] += 1
for s, c in shape.most_common():
    print(f"  {s:>24}  {c}")

# 3) 同一作者多篇：看作者维度是否有类型倾向
print("\n作者篇数 top5：")
for a, c in Counter(str(it.get("authorName")) for it in items).most_common(5):
    print(f"  {a}  {c} 篇")
