# -*- coding: utf-8 -*-
"""title_batch.py - 标题四闸一次跑完，只出一张表（省 token）。取代旧 _batch_titles.py（已删，硬编码 POOL 版）。

用法:
  python title_batch.py "标题1" "标题2" ...
  python title_batch.py --file titles.txt     # 每行一条，# 开头为注释

输出:
  一张表: 序 | 字数 | CTR总分 | 角度 | 硬缺陷数 | 可读 | 钩子 | 流量 | 结论
  之后: 批量结构校验的摘要行（角度互异/留白/硬缺陷/自利害/长度）+ 未过闸条目的一行原因。
"""
import argparse
import io
import os
import sys

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8", errors="replace")
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import ctr_gate  # noqa: E402
import title_readability  # noqa: E402
import hook_gate  # noqa: E402
import title_viral  # noqa: E402


def _short(x, n=46):
    s = str(x).replace("\n", " ")
    return s if len(s) <= n else s[: n - 1] + "…"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("titles", nargs="*")
    ap.add_argument("--file")
    args = ap.parse_args()
    titles = list(args.titles)
    if args.file:
        for line in open(args.file, encoding="utf-8"):
            line = line.strip()
            if line and not line.startswith("#"):
                titles.append(line)
    if not titles:
        ap.error("没有标题")

    rows = []
    details = []
    for i, t in enumerate(titles, 1):
        c = ctr_gate.score_title(t)
        ang = ctr_gate.detect_angle(t)
        defect = ctr_gate.check_defects(t)
        if isinstance(defect, tuple):
            defect = list(defect)
        rd = title_readability.scan(t)
        rd_ok = bool(rd[1]) if isinstance(rd, (tuple, list)) else bool(rd)
        rd_issues = rd[0] if isinstance(rd, (tuple, list)) and len(rd) > 1 and isinstance(rd[0], list) else []
        hk = hook_gate.evaluate(t)
        vl = title_viral.evaluate(t)
        hk_ok = bool(hk.get("ok"))
        vl_ok = bool(vl.get("ok"))
        hard = len([d for d in (defect or []) if "（软）" not in str(d) and "软缺陷" not in str(d)])
        ok = bool(c.get("verdict")) and hk_ok and vl_ok and rd_ok and (hard == 0)
        rows.append((i, len(t), c.get("total"), ang if isinstance(ang, str) else str(ang),
                     hard, rd_ok, hk_ok, vl_ok, ok))
        reasons = []
        if not c.get("verdict"):
            reasons += list(c.get("reasons") or [])[:2]
        reasons += list(defect or [])
        reasons += list(rd_issues)[:2]
        reasons += list(hk.get("fails") or [])[:2]
        reasons += list(vl.get("fails") or [])[:2]
        if reasons:
            details.append((i, reasons))

    hdr = "序 字数 CTR 角度     缺陷 可读 钩子 流量 结论"
    print(hdr)
    for r in rows:
        print("%-2d %-3d %-3s %-8s %-3d %-4s %-4s %-4s %s" % (
            r[0], r[1], r[2], r[3], r[4],
            "Y" if r[5] else "N", "Y" if r[6] else "N", "Y" if r[7] else "N",
            "PASS" if r[8] else "RED"))
    for i, rs in details:
        print("  #%d 未过: %s" % (i, "；".join(_short(x) for x in rs[:6])))
    if len(titles) >= 3:
        b = ctr_gate.score_batch(titles)
        ok = bool(b[0]) if isinstance(b, (tuple, list)) else bool(b)
        lines = b[1] if isinstance(b, (tuple, list)) and len(b) > 1 and isinstance(b[1], list) else []
        print("批量结论: %s" % ("PASS" if ok else "RED"))
        for ln in lines:
            s = str(ln).strip()
            if s[:1] in ("✅", "❌"):
                print("  " + _short(s, 70))
    else:
        print("批量结论: 跳过（候选不足 3 条，无法验角度互异）")


if __name__ == "__main__":
    main()
