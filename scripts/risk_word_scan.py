#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""risk_word_scan.py  -  今日头条技能 · 正文风险词预检（2026-12-19 新增，build_article.py 第十道硬闸）

判据来源：2026-12-19 用户批准方案 2。技能已有信用分扣分规则（造谣 70 / 不实 20 /
失实 5-20）与 7.3 人工 6 问，但没有可重复执行的正文词表扫描。本脚本只做标记，
禁止自动改稿；命中由作者人工改写后重跑。

四类词表（纯字符串命中，与模型无关）：
  FAIL 广告法极限词        绝对化用语与销量排名承诺
  FAIL 导流与诱导互动      加微信/私信/扫码/关注公众号类站外导流
  FAIL 金融医疗承诺        稳赚/保本/治愈/无副作用类效果承诺
  WARN 公权力定性词        负反馈安全线，提示改成「有待厘清」类克制表述

豁免（不得改判）：
  1. 引号内原话整段剔除（保真约束要求原话不改字）
  2. 以「免责声明」「【推荐发布时间】」开头的段落整段豁免
  3. 只扫正文 p/h2/quote + 微头条 + 标题，不扫 img caption（评论截图图注不判）

用法：
  python risk_word_scan.py <manifest.json> [--selftest]
"""
import sys
import re
import json

FAIL_AD = [
    "全网最低", "史上最", "史上第一", "世界第一", "全国第一", "行业第一", "销量第一",
    "第一品牌", "领导品牌", "顶级品质", "国家级产品", "百分百有效", "100%有效",
    "绝对安全", "绝对有效", "永久有效", "彻底根治", "包治百病", "药到病除", "万能神器",
    "唯一选择", "绝无仅有",
]
FAIL_TRAFFIC = [
    "加微信", "加我微信", "加vx", "加VX", "加v信", "加V信", "私信我", "私信领取",
    "扫码领取", "扫码关注", "关注公众号", "免费领取", "点击链接", "下方链接",
    "进群", "拉你进群", "一手资源", "内部渠道", "内幕消息", "带你上车",
]
FAIL_FIN_MED = [
    "稳赚不赔", "保本保收益", "保本高息", "高额回报", "躺赚", "只涨不跌", "包赚",
    "治愈率", "无副作用", "疗效显著", "彻底治愈", "保证治愈", "药到病除",
]
WARN_POWER = [
    "黑幕", "官商勾结", "懒政", "滥用职权", "利益输送", "猫腻", "丧尽天良",
    "禽兽不如", "无法无天", "人血馒头", "吃了人血馒头",
]
# 2026-12-26 新增：官方标题党例举词（来源：头条信用分百科 + 2026-05-28《信用分-标题党相关规则优化公告》，
# 三档扣分 70/20/10）。这些词在正文里常是对新闻的复述，判 WARN 提示人工判断；
# 命中标题时输出中单独标注「命中标题」，作者优先核对题文一致。
WARN_TITLEBAIT = [
    "震惊", "重磅", "惊呆了", "惊出一身冷汗", "不看后悔", "不看可惜", "不看白来",
    "不得不看", "删前速看", "速看", "竟然是", "竟是这样", "万万没想到",
    "全世界都", "全国都传疯", "疯传", "逆天", "根治", "99%的人不知道",
    "99%的人都", "跪求", "膝盖已跪",
]

TABLES = [
    ("FAIL", "广告法极限词", FAIL_AD),
    ("FAIL", "导流与诱导互动", FAIL_TRAFFIC),
    ("FAIL", "金融医疗承诺", FAIL_FIN_MED),
    ("WARN", "公权力定性词", WARN_POWER),
    ("WARN", "官方标题党例举词", WARN_TITLEBAIT),
]

_QUOTE_RE = re.compile(r"「([^」]{1,400})」|『([^』]{1,400})』|“([^”]{1,400})”|\"([^\"]{1,400})\"")


def _exempt_para(t):
    s = str(t).lstrip()
    return s.startswith("免责声明") or s.startswith("【推荐发布时间】")


def strip_quotes(text):
    return _QUOTE_RE.sub("", str(text))


def fields(manifest):
    """产出 (字段名, 文本) 列表，只含正文 p/h2/quote、微头条、标题。"""
    out = [("标题", str(manifest.get("title", "")))]
    idx = 0
    for b in manifest.get("blocks", []) or []:
        if not isinstance(b, dict):
            continue
        if b.get("type") in ("p", "h2", "quote"):
            idx += 1
            t = str(b.get("text", ""))
            if _exempt_para(t):
                continue
            out.append((f"第{idx}段" if b.get("type") == "p" else f"第{idx}块", t))
    wt = str(manifest.get("weitoutiao", "") or "")
    if wt:
        for line in wt.split("\n"):
            if line.strip() and not _exempt_para(line):
                out.append(("微头条", line))
    return out


def scan(manifest):
    """返回 (fails, warns, lines)。fails 非空即禁止出稿。"""
    fails, warns = [], []
    hits = []
    for fname, text in fields(manifest):
        clean = strip_quotes(text)
        for level, cat, words in TABLES:
            for w in words:
                if w in clean:
                    hits.append((level, cat, w, fname))
    for level, cat, w, fname in hits:
        tail = "（命中标题，优先核对题文一致）" if fname == "标题" else ""
        msg = f"{fname} 命中{cat}「{w}」{tail}，按 SKILL.md 7.3 合规红线改写后再跑。"
        (fails if level == "FAIL" else warns).append(msg)
    lines = [f"正文风险词预检：命中 {len(hits)} 处 "
             f"（FAIL {len(fails)} / WARN {len(warns)}），只标记不自动改稿。"]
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


def selftest():
    checks = []

    def ck(name, cond):
        checks.append((name, bool(cond)))

    def man(t):
        return {"title": "普通标题", "blocks": [{"type": "p", "text": t}], "weitoutiao": ""}

    f, w, _ = scan(man("这家店号称全网最低价，买回去绝对值。"))
    ck("极限词必 FAIL", bool(f) and any("极限" in x for x in f))

    f, w, _ = scan(man("想要资料的加微信，私信我发你。"))
    ck("导流词必 FAIL", bool(f) and any("导流" in x for x in f))

    f, w, _ = scan(man("跟着操作稳赚不赔，保本保收益。"))
    ck("金融承诺必 FAIL", bool(f) and any("金融" in x for x in f))

    f, w, _ = scan(man("有网友留言说：“你们自己加的微信，别赖别人，全网最低也是你们说的。”"))
    ck("引号内原话豁免不 FAIL", (not f) and (not w))

    f, w, _ = scan(man("这事办得实在像懒政，背后有没有利益输送得等调查。"))
    ck("公权力定性词只 WARN 不 FAIL", (not f) and any("定性" in x for x in w))

    f, w, _ = scan(man("现场监控拍下全过程，警方已介入调查，通报称双方均已到案。"))
    ck("干净稿全绿", (not f) and (not w))

    f, w, _ = scan(man("围观群众都惊呆了，称现场十分震撼。"))
    ck("官方标题党词正文只 WARN", (not f) and any("标题党" in x for x in w))

    m2 = {"title": "震惊！这事不看后悔", "blocks": [{"type": "p", "text": "正文平平无奇。"}], "weitoutiao": ""}
    f, w, _ = scan(m2)
    ck("官方标题党词命中标题标注", (not f) and any("命中标题" in x for x in w))

    ok = all(p for _, p in checks)
    for n, p in checks:
        print(f"  {'PASS' if p else 'FAIL'}  {n}")
    print("SELF_TEST_ALL_PASS =", ok)
    return 0 if ok else 1


def main():
    import argparse
    ap = argparse.ArgumentParser(description="正文风险词预检（只标记不改稿）")
    ap.add_argument("manifest", nargs="?")
    ap.add_argument("--selftest", "--self-test", dest="selftest", action="store_true")
    args = ap.parse_args()
    if args.selftest:
        return selftest()
    if not args.manifest:
        print("用法: python risk_word_scan.py <manifest.json> | --selftest")
        return 1
    data = json.loads(open(args.manifest, encoding="utf-8").read())
    fails, warns, lines = scan(data)
    print(fmt_report(fails, warns, lines))
    return 1 if fails else 0


if __name__ == "__main__":
    sys.exit(main())
