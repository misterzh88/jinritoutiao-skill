#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""originality_gate.py  -  今日头条技能 · 原创度与源文相似度闸（2026-12-19 新增，build_article.py 第九道硬闸）

判据来源：2026-12-19 用户批准方案 1。技能原有「原创度≥80%」只写在 SKILL.md，
实跑只测朱雀 AIGC 率，没有脚本量成稿与源文的文字重合。本脚本把该口径落成
三条确定性字符串断言，换任何模型结论一致。

源文定位（任一即可）：
  1. manifest 同目录的 source_article.txt（步骤 1 抓源文后落盘）
  2. manifest["source_path"]（绝对路径或相对 manifest 目录）
  都缺时降级为 WARN，不阻断历史稿兼容。

三条判据（成稿=blocks 里 p/h2/quote 文本 + 微头条）：
  O1 字符 5-gram 重合率 ≥ 25%  FAIL
  O2 最长公共子串 ≥ 30 字        FAIL
  O3 近似句（difflib ratio≥0.80）占比 ≥ 15%  WARN

两条豁免（与 body_readability 同口径，不得改判）：
  1. 引号内 ≥30 字原话不计入成稿一侧（保真约束要求原话不改字）
  2. 以「免责声明」「【推荐发布时间】」「图源」开头的段落整段豁免

定位说明：O1/O2/O3 均为文本重合代理指标，与平台原创度检测不等价，
输出须标注「代理指标」，禁止当作平台判定的替身引用。

用法：
  python originality_gate.py <manifest.json> [--source <源文.txt>] [--selftest]
"""
import sys
import os
import re
import json
import difflib

N_GRAM = 5
O1_FAIL = 0.25
O2_FAIL = 30
O3_WARN = 0.15
QUOTE_EXEMPT_MIN = 30

_QUOTE_RE = re.compile(r"「([^」]{1,400})」|『([^』]{1,400})』|“([^”]{1,400})”|\"([^\"]{1,400})\"")
_KEEP_RE = re.compile(r"[\u4e00-\u9fffA-Za-z0-9]")


def _exempt_para(t):
    s = str(t).lstrip()
    return (s.startswith("免责声明") or s.startswith("【推荐发布时间】")
            or s.startswith("图源") or s.startswith("图源："))


def strip_exempt(text):
    """剔除豁免内容：整段豁免 + 引号内 ≥30 字原话。"""
    paras = [p for p in re.split(r"\n+", str(text)) if not _exempt_para(p)]

    def _repl(m):
        inner = next((g for g in m.groups() if g is not None), "")
        return "" if len(inner) >= QUOTE_EXEMPT_MIN else m.group(0)

    return _QUOTE_RE.sub(_repl, "\n".join(paras))


def norm(s):
    """只保留中文、字母、数字，英文转小写。"""
    return "".join(_KEEP_RE.findall(str(s))).lower()


def grams(s, n=N_GRAM):
    return {s[i:i + n] for i in range(max(0, len(s) - n + 1))}


def longest_common_sub(a, b, floor=O2_FAIL):
    """返回成稿与源文的最长公共子串长度（二分窗口，仅返回 ≥floor 的结果）。"""
    lo, hi = floor, min(len(a), len(b))
    if hi < floor:
        return 0
    best = 0
    while lo <= hi:
        mid = (lo + hi) // 2
        hit = any(a[i:i + mid] in b for i in range(len(a) - mid + 1))
        if hit:
            best = mid
            lo = mid + 1
        else:
            hi = mid - 1
    return best


def split_sentences(s):
    return [x for x in re.split(r"[。！？!?\n；;]", str(s)) if len(x.strip()) >= 8]


def approx_sentence_ratio(art, src):
    src_sents = split_sentences(src)
    art_sents = split_sentences(art)
    if not art_sents or not src_sents:
        return 0.0, 0
    hit = 0
    for a in art_sents:
        na = norm(a)
        if len(na) < 8:
            continue
        for b in src_sents:
            nb = norm(b)
            if not nb:
                continue
            if difflib.SequenceMatcher(None, na, nb).ratio() >= 0.80:
                hit += 1
                break
    return hit / len(art_sents), hit


def collect_article(manifest):
    parts = [str(manifest.get("title", ""))]
    for b in manifest.get("blocks", []) or []:
        if not isinstance(b, dict):
            continue
        if b.get("type") in ("p", "h2", "quote"):
            parts.append(str(b.get("text", "")))
    parts.append(str(manifest.get("weitoutiao", "")))
    return "\n".join(parts)


def resolve_source(manifest, manifest_path=None, source=None):
    if source and os.path.isfile(source):
        return source
    sp = str(manifest.get("source_path") or "").strip()
    base = os.path.dirname(os.path.abspath(manifest_path)) if manifest_path else ""
    if sp:
        cand = sp if os.path.isabs(sp) else os.path.join(base, sp)
        if os.path.isfile(cand):
            return cand
    if base:
        cand = os.path.join(base, "source_article.txt")
        if os.path.isfile(cand):
            return cand
    return ""


def scan(manifest, manifest_path=None, source=None):
    """返回 (fails, warns, lines)。源文缺失只 WARN 不 FAIL。"""
    fails, warns, lines = [], [], []
    src_file = resolve_source(manifest, manifest_path, source)
    art_raw = strip_exempt(collect_article(manifest))
    art = norm(art_raw)
    lines.append("原创度与源文相似度闸（代理指标，不等于平台原创度检测）")
    if not src_file:
        warns.append("未找到源文（source_article.txt 或 manifest.source_path），"
                     "原创度闸降级跳过。步骤 1 抓源文后请落盘 source_article.txt。")
        lines.append("VERDICT = WARN")
        return fails, warns, lines
    src_raw = ""
    with open(src_file, "r", encoding="utf-8", errors="ignore") as f:
        src_raw = f.read()
    src = norm(src_raw)
    if len(art) < 150 or len(src) < 120:
        warns.append(f"成稿或源文过短（成稿 {len(art)} 字 / 源文 {len(src)} 字），样本不足不判。")
        lines.append("VERDICT = WARN")
        return fails, warns, lines

    ga, gs = grams(art), grams(src)
    overlap = len(ga & gs) / len(ga) if ga else 0.0
    lcs = longest_common_sub(art, src)
    ar, ahit = approx_sentence_ratio(art_raw, src_raw)

    lines.append(f"源文：{src_file}")
    lines.append(f"O1 字符{N_GRAM}-gram 重合率 {overlap*100:.1f}%（线 {O1_FAIL*100:.0f}%）")
    lines.append(f"O2 最长公共子串 {lcs} 字（线 {O2_FAIL} 字）")
    lines.append(f"O3 近似句占比 {ar*100:.1f}%（{ahit} 句，线 {O3_WARN*100:.0f}%）")

    if overlap >= O1_FAIL:
        fails.append(f"O1 字符{N_GRAM}-gram 重合率 {overlap*100:.1f}% ≥ {O1_FAIL*100:.0f}%，"
                     "成稿与源文文字重合过高，须重写表达并补信息增量。")
    if lcs >= O2_FAIL:
        fails.append(f"O2 与源文存在 {lcs} 字连续相同片段（线 {O2_FAIL} 字），"
                     "整段搬运须改写；确属原话的请加引号（≥30 字引号豁免）。")
    if ar >= O3_WARN:
        warns.append(f"O3 近似句占比 {ar*100:.1f}% ≥ {O3_WARN*100:.0f}%，"
                     "多句与源文高度相似，建议换句式与叙述顺序。")

    if fails:
        lines.append("VERDICT = FAIL")
    elif warns:
        lines.append("VERDICT = WARN")
    else:
        lines.append("VERDICT = PASS")
    return fails, warns, lines


def fmt_report(fails, warns, lines):
    out = list(lines)
    for w in warns:
        out.append("WARN  " + w)
    for f in fails:
        out.append("FAIL  " + f)
    return "\n".join(out)


SRC_DEMO = (
    "11月28日上午，江苏南京一名女子在商场内与保安发生争执。据现场目击者介绍，"
    "该女子因携带宠物进入商场被拦下，双方沟通不畅后发生推搡。商场方面回应称，"
    "事发现场没有人员受伤，目前正在配合警方调查处理。当地派出所工作人员表示，"
    "已经接到报警，具体情况以官方通报为准，后续会依法依规处理此事。"
    "记者注意到，该商场入口处设有明显的禁止携带宠物标识，此前也曾发生过类似纠纷。"
    "据了解，该女子当天下午两点左右进入商场一层，随身携带一只小型犬。保安发现后上前劝阻，"
    "双方在扶梯口附近僵持了十多分钟，围观顾客逐渐增多，有人用手机拍下全过程并上传到网络。"
)
GOOD_DEMO = (
    "你逛商场带过狗吗？11月28日南京一家商场门口就为这事闹起来了。"
    "女子牵狗往里走，保安伸手拦，三句话没说完两人就推搡上了。"
    "我翻了下现场视频，入口那块牌子写得清清楚楚，宠物免进。"
    "商场后来给的说法挺克制，没人受伤，正配合警方。派出所那边也只回了一句，等通报。"
    "说白了，一根绳拴不住的事，最后都得民警来收场。"
    "评论区也吵翻了天，一边说规矩摆在那谁都得守，一边说保安那张嘴先不客气。"
    "要我说，狗可以不带，话得好好讲，两边各让半步哪有这么多事。"
)
QUOTE_DEMO = GOOD_DEMO + (
    "\n她后来的原话是这样的：“我带着狗进来的时候根本没人告诉我不能进，"
    "到了里面才被拦下来，我觉得他们处理方式有问题，希望给个说法。”"
)


def selftest():
    import tempfile
    import shutil
    from pathlib import Path

    tmp = Path(tempfile.mkdtemp(prefix="orig_gate_"))
    checks = []

    def ck(name, cond):
        checks.append((name, bool(cond)))

    def mk(text, name="source_article.txt"):
        p = tmp / name
        p.write_text(text, encoding="utf-8")
        return p

    def man(body, wt=""):
        return {"title": "南京女子带宠物进商场被拦争执",
                "blocks": [{"type": "p", "text": body}], "weitoutiao": wt}

    try:
        sp = mk(SRC_DEMO)
        mp = str(tmp / "manifest.json")

        f, w, _ = scan(man(GOOD_DEMO), mp, source=str(sp))
        ck("改写稿全绿", not f)

        copied = [{"type": "p", "text": p} for p in SRC_DEMO.split("。") if p.strip()]
        f, w, _ = scan({"title": "南京商场争执", "blocks": copied, "weitoutiao": ""}, mp, source=str(sp))
        ck("逐句搬运必 FAIL（O1）", bool(f) and any("O1" in x for x in f))

        f, w, _ = scan(man(GOOD_DEMO + "另外提醒一句，来源里那段“" +
                           SRC_DEMO[:40] + "”我原样引了一句。"), mp, source=str(sp))
        ck("引号内≥30字原话豁免不 FAIL", not f, )

        f, w, _ = scan(man(GOOD_DEMO + SRC_DEMO[40:90]), mp, source=str(sp))
        ck("裸抄30字以上必 FAIL（O2）", bool(f) and any("O2" in x for x in f))

        f, w, _ = scan(man(GOOD_DEMO + "\n免责声明：本文内容依据公开权威媒体报道整理，"
                                        + SRC_DEMO[:60]), mp, source=str(sp))
        ck("免责段整段豁免", not f)

        empty_dir = tmp / "empty_case"
        empty_dir.mkdir(exist_ok=True)
        f, w, _ = scan(man(GOOD_DEMO), str(empty_dir / "none.json"))
        ck("缺源文降级 WARN 不 FAIL", (not f) and bool(w))
    finally:
        shutil.rmtree(tmp, ignore_errors=True)

    ok = all(p for _, p in checks)
    for n, p in checks:
        print(f"  {'PASS' if p else 'FAIL'}  {n}")
    print("SELF_TEST_ALL_PASS =", ok)
    return 0 if ok else 1


def main():
    import argparse
    ap = argparse.ArgumentParser(description="原创度与源文相似度闸（代理指标）")
    ap.add_argument("manifest", nargs="?")
    ap.add_argument("--source", default=None)
    ap.add_argument("--selftest", "--self-test", dest="selftest", action="store_true")
    args = ap.parse_args()
    if args.selftest:
        return selftest()
    if not args.manifest:
        print("用法: python originality_gate.py <manifest.json> [--source <源文.txt>] | --selftest")
        return 1
    data = json.loads(open(args.manifest, encoding="utf-8").read())
    fails, warns, lines = scan(data, args.manifest, source=args.source)
    print(fmt_report(fails, warns, lines))
    return 1 if fails else 0


if __name__ == "__main__":
    sys.exit(main())
