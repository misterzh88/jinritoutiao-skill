# 同事件去重阈值标定工具（只读，不产出榜单）
# 用真实榜单标题算「稀有 bigram 加权重叠度」矩阵，找出合适的分组阈值。
# 用法：python probe_event.py [--json TOP30_xxx.json] [--pairs]
import argparse
import json
import math
import re
from pathlib import Path

DEFAULT_JSON = "D:/DateStorage/WorkBuddy/JRTT/topics/TOP30_latest.json"


def bigrams(t):
    s = re.sub(r"[^\u4e00-\u9fff]", "", t)
    return {s[i:i + 2] for i in range(len(s) - 1)}


def weighted_overlap(a, b, idf):
    if not a or not b:
        return 0.0
    wa = sum(idf.get(g, 0) for g in a)
    wb = sum(idf.get(g, 0) for g in b)
    if not wa or not wb:
        return 0.0
    inter = sum(idf.get(g, 0) for g in (a & b))
    return inter / min(wa, wb)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--json", default=DEFAULT_JSON)
    ap.add_argument("--pairs", action="store_true", help="打印所有相似度超过 0.30 的条目对")
    ap.add_argument("--threshold", type=float, default=0.0)
    args = ap.parse_args()

    d = json.loads(Path(args.json).read_text(encoding="utf-8"))
    titles = [r["标题"] for r in d["main"]]
    labels = [r["编号"] for r in d["main"]]
    sets = [bigrams(t) for t in titles]
    n = len(sets)
    df = {}
    for s in sets:
        for g in s:
            df[g] = df.get(g, 0) + 1
    idf = {g: math.log((n + 1) / (c + 0.5)) for g, c in df.items()}

    pairs = []
    for i in range(n):
        for j in range(i + 1, n):
            v = weighted_overlap(sets[i], sets[j], idf)
            pairs.append((v, i, j))
    pairs.sort(reverse=True)

    if args.threshold:
        # 并查集分组预览
        parent = list(range(n))

        def find(x):
            while parent[x] != x:
                parent[x] = parent[parent[x]]
                x = parent[x]
            return x

        for v, i, j in pairs:
            if v < args.threshold:
                break
            a, b = find(i), find(j)
            if a != b:
                parent[b] = a
        groups = {}
        for i in range(n):
            groups.setdefault(find(i), []).append(i)
        print(f"=== 阈值 {args.threshold} 分组 ===")
        for g in sorted(groups.values(), key=lambda x: -len(x)):
            if len(g) < 2:
                continue
            print(f"  [{len(g)} 条]")
            for i in g:
                print(f"     {labels[i]}  {titles[i][:56]}")
        print()
        print("=== 高相似对（>= 阈值）===")
        for v, i, j in pairs:
            if v < args.threshold:
                break
            print(f"  {v:.3f}  {labels[i]} / {labels[j]} | {titles[i][:30]} || {titles[j][:30]}")
        return

    print("=== 最相似 40 对 ===")
    for v, i, j in pairs[:40]:
        flag = "  <<<" if v >= 0.50 else ""
        print(f"  {v:.3f}  {labels[i]:>4}/{labels[j]:<4} | {titles[i][:36]} || {titles[j][:36]}{flag}")
    if args.pairs:
        print()
        print("=== 全部 >= 0.30 的对 ===")
        for v, i, j in pairs:
            if v < 0.30:
                break
            print(f"  {v:.3f}  {labels[i]}/{labels[j]}")
    print()
    print("总对数", len(pairs), " >=0.50 的对数", sum(1 for v, _, _ in pairs if v >= 0.50))


if __name__ == "__main__":
    main()
