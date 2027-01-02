# -*- coding: utf-8 -*-
"""quick_check.py - 补丁后一键体检，只打印指标与失败项

用法:
  python quick_check.py <manifest.json>
输出:
  正文汉字、CV、口语密度、人味、第一人称计数、ai_flavor FAIL 列表；微头条字数；各 my_view 字数与 excerpt 是否在正文。
"""
import io
import json
import os
import re
import sys

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8", errors="replace")
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import ai_flavor_scan as af  # noqa: E402
import comment_gate as cg  # noqa: E402

KEEP = re.compile(r"CV|口语|人味|第一人称|钩子|平均句长|短句|空行|段落|emoji|感叹|问号")


def main():
    path = sys.argv[1]
    m = json.load(open(path, encoding="utf-8"))
    paras = af.strip_fixed(af.get_paras(m))
    wt = af.strip_fixed(af.get_weitoutiao(m))
    body = "\n".join(paras)
    print("正文汉字 %d | 段数 %d" % (cg.zh_len(body), len(paras)))
    groups = [("正文", {"blocks": [{"type": "p", "text": t} for t in paras], "weitoutiao": ""}),
              ("微头条", {"blocks": [], "weitoutiao": "\n".join(wt)})]
    all_fails = []
    for label, payload in groups:
        try:
            f, w, lines = af.scan(payload)
        except Exception as e:
            print("  %s 扫描异常: %s" % (label, repr(e)[:60]))
            continue
        print("[%s]" % label)
        for ln in lines:
            st = str(ln)
            if KEEP.search(st):
                print("  " + st.strip()[:110])
        all_fails += list(f or [])
    fails = all_fails
    print("ai_flavor FAIL %d 条%s" % (len(fails), ("：" + " | ".join(str(x)[:60] for x in fails[:6])) if fails else ""))
    btxt = "\n".join(b.get("text", "") for b in m.get("blocks", []) if b.get("text"))
    for v in m.get("comment_views", []):
        ex = v.get("excerpt", "")
        print("  %s my_view %d 字 | excerpt 在正文 %s" % (
            v.get("screenshot"), cg.zh_len(v.get("my_view")),
            "是" if ex and ex in btxt else ("否" if ex else "未填")))
    print("微头条汉字 %d" % cg.zh_len(m.get("weitoutiao", "")))


if __name__ == "__main__":
    main()
