# -*- coding: utf-8 -*-
"""zhuque_probe.py - 逐段朱雀探测（带缓存，只打印异常段，省 token）

用法:
  python zhuque_probe.py --manifest <manifest.json> [--dir <缓存目录>] [--bad 0.30] [--top 8]
  python zhuque_probe.py --file <段落列表.json | 纯文本.txt> [--dir <缓存目录>]
  python zhuque_probe.py --manifest <m.json> --refresh   # 忽略缓存强制重测

输出:
  第一行: 段落总数 / 缓存命中 / 新请求 / （manifest 模式）整篇合并 AI 率
  其后: 只列 ai_rate >= --bad 的段落（按分值降序，截断 --top 条），每条一行。
缓存文件默认落在输入文件同目录的 zhuque_cache.json，键 = 段落 sha1。
"""
import argparse
import datetime as _dt
import hashlib
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import zhuque_measure as zm  # noqa: E402


def load_cache(path):
    if os.path.exists(path):
        try:
            return json.load(open(path, encoding="utf-8"))
        except Exception:
            return {}
    return {}


def save_cache(path, cache):
    try:
        json.dump(cache, open(path, "w", encoding="utf-8"), ensure_ascii=False)
    except Exception as e:
        print("WARN 缓存写入失败: %s" % e)


def collect(args):
    paras = []
    whole = None
    if args.manifest:
        m = json.load(open(args.manifest, encoding="utf-8"))
        for b in m.get("blocks", []):
            if b.get("type") == "p" and b.get("text"):
                paras.append(b["text"])
        whole = m
    elif args.file:
        p = args.file
        if p.lower().endswith(".json"):
            paras = [str(x) for x in json.load(open(p, encoding="utf-8"))]
        else:
            paras = [l.strip() for l in open(p, encoding="utf-8") if l.strip()]
    return paras, whole


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--manifest")
    ap.add_argument("--file")
    ap.add_argument("--dir")
    ap.add_argument("--bad", type=float, default=0.30)
    ap.add_argument("--top", type=int, default=8)
    ap.add_argument("--refresh", action="store_true")
    ap.add_argument("--no-merge", action="store_true")
    args = ap.parse_args()
    if not args.manifest and not args.file:
        ap.error("需要 --manifest 或 --file")

    paras, whole = collect(args)
    base_dir = args.dir or os.path.dirname(os.path.abspath(args.manifest or args.file))
    cache_path = os.path.join(base_dir, "zhuque_cache.json")
    cache = {} if args.refresh else load_cache(cache_path)
    api_key = zm.read_key()
    if not api_key:
        print("FAIL 未找到朱雀 API key: %s" % zm.KEY_FILE)
        sys.exit(2)

    hits = 0
    calls = 0
    scored = []
    for i, t in enumerate(paras, 1):
        k = hashlib.sha1(t.encode("utf-8")).hexdigest()
        if k in cache:
            rate = cache[k]
            hits += 1
        else:
            try:
                r = zm.measure(t, api_key, no_merge=args.no_merge)
                rate = r.get("ai_rate")
                if rate is None:
                    rate = 1.0
                rate = float(rate)
            except Exception as e:
                print("WARN 第%d段探测失败: %s" % (i, repr(e)[:80]))
                continue
            cache[k] = rate
            calls += 1
        scored.append((i, rate, t))

    if calls:
        save_cache(cache_path, cache)

    head = "段落 %d | 缓存命中 %d | 新请求 %d" % (len(paras), hits, calls)
    if whole is not None:
        full = "\n\n".join(paras)
        try:
            m = zm.measure(full, api_key, no_merge=args.no_merge)
            head += " | 整篇合并AI率 %.3f" % m.get("ai_rate", -1)
            whole["zhuque"] = {
                "ai_rate": m.get("ai_rate"),
                "max_fragment_aigc": m.get("max_fragment_aigc"),
                "human_fragment_ratio": m.get("human_fragment_ratio"),
                "n_fragments": m.get("n_fragments"),
                "raw_labels_ratio": m.get("raw_labels_ratio"),
                "status": m.get("status"),
                "surface": "可发布正文(h2+p blocks)，朱雀 labels_ratio 人工/疑似/AI，含疑似计 AI率",
                "tool": "zhuque_probe.py",
                "measured_at": _dt.datetime.now().strftime("%Y-%m-%dT%H:%M:%S"),
            }
            json.dump(whole, open(args.manifest, "w", encoding="utf-8"), ensure_ascii=False, indent=2)
            head += " (已回填 manifest.zhuque)"
        except Exception as e:
            head += " | 整篇合并测量失败: %s" % repr(e)[:60]
    print(head)

    bad = sorted([x for x in scored if x[1] >= args.bad], key=lambda x: -x[1])
    print("达到 %.2f 的段落 %d 条%s" % (args.bad, len(bad), ("，仅列前 %d 条" % args.top) if len(bad) > args.top else ""))
    for i, rate, t in bad[: args.top]:
        print("#%-3d %.3f %s…" % (i, rate, t[:22]))


if __name__ == "__main__":
    main()
