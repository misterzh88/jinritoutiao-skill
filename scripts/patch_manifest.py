# -*- coding: utf-8 -*-
"""patch_manifest.py - 对 manifest.json 做增量补丁，不整块重打正文（省 token）

用法:
  python patch_manifest.py <manifest.json> --check
  python patch_manifest.py <manifest.json> --match "回到广场" --text "新段落全文"
  python patch_manifest.py <manifest.json> --view img_评论观点_3.jpg --text "新 my_view"
  python patch_manifest.py <manifest.json> --wt --text "新微头条"
  python patch_manifest.py <manifest.json> --add-after "锚点段落" --text "要插入的新段落"
  python patch_manifest.py <manifest.json> --del --match "首句"
说明:
  --match 命中首个包含该子串的正文段落（p/h2 均可）；找不到即报错退出，不猜。
  每次补丁后自动打印: 正文字数、各条 my_view 汉字数、excerpt 是否落在正文、微头条字数、ASCII 标点告警。
"""
import argparse
import json
import os
import re
import sys


def zh(s):
    return len(re.findall(r"[\u4e00-\u9fff]", s or ""))


def body_text(m):
    return "\n".join(b.get("text", "") for b in m.get("blocks", []) if b.get("text"))


def report(m, changed=None):
    bt = body_text(m)
    print("正文汉字 %d%s" % (zh(bt), ("（本次改动: %s）" % changed) if changed else ""))
    for v in m.get("comment_views", []):
        ex = v.get("excerpt", "")
        print("  %s my_view %d 字 | excerpt 在正文 %s" % (
            v.get("screenshot"), zh(v.get("my_view")), "是" if ex and ex in bt else ("否" if ex else "未填")))
    wt = m.get("weitoutiao", "")
    print("微头条汉字 %d" % zh(wt))


def ascii_punct(s):
    return sorted(set(ch for ch in (s or "") if ch in ',.?!;:"\'()'))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("manifest")
    ap.add_argument("--check", action="store_true")
    ap.add_argument("--match")
    ap.add_argument("--add-after")
    ap.add_argument("--del", dest="delete", action="store_true")
    ap.add_argument("--view")
    ap.add_argument("--wt", action="store_true")
    ap.add_argument("--text", default="")
    args = ap.parse_args()

    m = json.load(open(args.manifest, encoding="utf-8"))
    blocks = m.setdefault("blocks", [])
    changed = None

    if args.check:
        report(m)
        return

    if args.view:
        hit = [v for v in m.get("comment_views", []) if v.get("screenshot") == args.view]
        if not hit:
            sys.exit("未找到 comment_views[].screenshot = %s" % args.view)
        hit[0]["my_view"] = args.text
        changed = "my_view:%s" % args.view
    elif args.wt:
        m["weitoutiao"] = args.text
        changed = "weitoutiao"
    elif args.match:
        idx = next((i for i, b in enumerate(blocks) if args.match in b.get("text", "")), None)
        if idx is None:
            sys.exit("未找到包含「%s」的段落，未改动" % args.match)
        if args.delete:
            blocks.pop(idx)
            changed = "删除第%d块" % (idx + 1)
        elif args.text:
            blocks[idx]["text"] = args.text
            changed = "替换第%d块" % (idx + 1)
        else:
            sys.exit("需要 --text 或 --del")
    elif args.add_after:
        idx = next((i for i, b in enumerate(blocks) if args.add_after in b.get("text", "")), None)
        if idx is None:
            sys.exit("未找到锚点「%s」，未改动" % args.add_after)
        if not args.text:
            sys.exit("需要 --text")
        blocks.insert(idx + 1, {"type": "p", "text": args.text})
        changed = "插入到第%d块后" % (idx + 1)
    else:
        sys.exit("需要 --check / --view / --wt / --match / --add-after 之一")

    bad = ascii_punct(args.text)
    if bad:
        print("WARN 新文本含 ASCII 标点 %s，按约定应改中文标点" % "".join(bad))
    json.dump(m, open(args.manifest, "w", encoding="utf-8"), ensure_ascii=False, indent=2)
    report(m, changed)


if __name__ == "__main__":
    main()
