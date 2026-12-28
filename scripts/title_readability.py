#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""title_readability.py — 标题可读性闸（2026-11-20 新增）

为什么单独做一个闸
  现有 ctr_gate.py 查的是「能不能拦住拇指」（唤醒/反差/缺陷），
  selfcheck_viral.py 查的是「有没有爆点要素」。两者都只看「有没有料」，
  没有任何一条查「读者读不读得懂」。
  实测后果：为凑 30 字，模型会往标题里塞互相冲突的主语、并列三个数字、
  把因果压成一句，标题在闸门里全绿，读者读两遍仍不知道说的是谁。

三类病灶（都不是文采问题，是结构问题）
  A. 指代冲突：同一标题里主语换了人，读者不知道「他」是谁。
     判据：「车主…他/她」这类前段专有身份 + 后段另一主语同时出现；
     或同一人称指代前后语义方向相反（被撞 / 撞人）。
  B. 数字过载：标题里 ≥3 个不同数量级数字，读者记不住哪个是主证据。
     判据：去重后不同数字 ≥3 个，且分属「金额/数量/时间」≥2 类。
  C. 关系压缩：把两层因果或让步压进一个短句，缺连接词。
     判据：出现「竟/居然」但缺「却/但/反而」类转折提示，且分句 ≤2，
     读者无法判断反差是「预期落空」还是「事实相悖」。

为什么判 WARN 不判废
  可读性有主观成分。硬判废会误杀「坑！他被人撞了200多次，居然全是他自己撞上去的」
  这类看似跳跃实则成立的标题。故本闸输出 WARN + 具体病灶位置，
  由人（或模型的改写回合）判断改不改；但同一批里 WARN 过半须强制回改。

用法
    python title_readability.py "标题1" "标题2" ...
    python title_readability.py --selftest
退出码
    0  无 WARN 或 WARN 未过半
    1  WARN 过半（须回改）
    2  自检失败
"""
import re
import sys
import json
import io

# ---------------------------------------------------------------------------
# A. 指代冲突：前段一个身份，后段换主语
# ---------------------------------------------------------------------------
# 身份词分两类。同类重复不算冲突，跨类才算。
SUBJ_PERSON = ["车主", "司机", "老板娘", "老板", "店主", "丈夫", "妻子", "夫妻",
               "老人", "大爷", "大妈", "女子", "男子", "小伙", "姑娘",
               "民警", "交警", "保安", "医生", "老师", "校长", "店员", "顾客"]
SUBJ_PRONOUN = ["他", "她", "他们", "她们"]

# 语义方向相反的动词对：同一标题里同时出现，指代极易混淆
DIRECTION_PAIRS = [
    (["被撞", "撞上他", "被他撞"], ["撞人", "撞上去", "撞别人", "撞上来"]),
    (["被罚", "被罚款"], ["罚款", "开罚单"]),
    (["被骗", "被坑"], ["骗了", "坑了"]),
]

# ---------------------------------------------------------------------------
# B. 数字过载
# ---------------------------------------------------------------------------
NUM_RE = re.compile(r"[0-9]+(?:\.[0-9]+)?|[一二三四五六七八九十百千万两]+")
# 中文金额口语串（8块3毛7、两块八）应视为一个数字，不能拆成 8/3/7
SPOKEN_MONEY = re.compile(r"[0-9一二三四五六七八九十]+\s*块\s*[0-9一二三四五六七八九十]+\s*毛\s*[0-9一二三四五六七八九十]*")
SPOKEN_MONEY2 = re.compile(r"[0-9]+\s*块\s*[0-9]+\s*毛\s*[0-9]+")
# 数字单位分类：金额 / 数量 / 时间 / 比例
UNIT_MONEY = re.compile(r"[0-9.]+\s*(?:元|块|万|亿|毛|角)")
UNIT_COUNT = re.compile(r"[0-9.]+\s*(?:次|起|个|人|辆|单|件|名|处|条)")
UNIT_TIME = re.compile(r"[0-9.]+\s*(?:年|月|日|天|小时|分钟|秒|分)")
UNIT_RATIO = re.compile(r"[0-9.]+\s*(?:%|％|成|倍)|[一二三四五六七八九十半]\s*成")
MAX_NUMS = 3
MAX_UNIT_KINDS = 3

# ---------------------------------------------------------------------------
# C. 关系压缩
# ---------------------------------------------------------------------------
CONTRAST_WORDS = ["却", "但", "反而", "竟然", "结果", "没想到", "不料", "原来"]
CLASH_WORDS = ["竟", "居然"]


def split_clauses(title):
    """按标点切分句，过滤空串。"""
    return [c for c in re.split(r"[，,、！!？?：:；;]", title) if c.strip()]


def check_referent(title):
    """A. 指代冲突。返回 (是否可疑, 说明)。"""
    head = title[:14]
    tail = title[14:]
    if not tail:
        return False, ""
    # 前段有具体身份词，后段出现代词 → 代词指向需读者自己推断
    head_has_person = [w for w in SUBJ_PERSON if w in head]
    tail_has_pron = [w for w in SUBJ_PRONOUN if w in tail]
    # 反向：前段代词、后段具体身份
    head_has_pron = [w for w in SUBJ_PRONOUN if w in head]
    tail_has_person = [w for w in SUBJ_PERSON if w in tail]

    # 语义方向相反且两类人称都出现 → 高危
    for negs, poss in DIRECTION_PAIRS:
        hit_neg = any(w in title for w in negs)
        hit_pos = any(w in title for w in poss)
        if hit_neg and hit_pos:
            # 若靠「被」字明确被动，且后段有明确施动者，可接受
            has_passive = "被" in title
            has_agent = any(w in title for w in ("他自己", "自己", "对方", "另一"))
            if not (has_passive and has_agent):
                return True, f"方向冲突：同句出现「{'/'.join(negs)}」与「{'/'.join(poss)}」，读者难判谁撞谁"

    if head_has_person and tail_has_pron:
        return True, f"指代推断：前段「{head_has_person[0]}」后段换「{tail_has_pron[0]}」，读者要自己猜是否同一人"
    if head_has_pron and tail_has_person:
        return True, f"指代推断：前段「{head_has_pron[0]}」后段换「{tail_has_person[0]}」，读者要自己猜是否同一人"
    return False, ""


def check_numbers(title):
    """B. 数字过载。返回 (是否可疑, 说明)。

    注意：「8块3毛7」「两块八」是中文口语金额串，应算 1 个数字。
    若不先剔除，8/3/7 会被当成三个数字，误判过载。
    """
    # 先把口语金额串整体替换成一个占位 token，避免被 NUM_RE 拆开
    normalized = title
    for pat in (SPOKEN_MONEY2, SPOKEN_MONEY):
        normalized = pat.sub(" <money> ", normalized)

    raw = NUM_RE.findall(normalized)
    nums = [n for n in raw if n not in ("一", "两", "三", "十", "二")]
    uniq = list(dict.fromkeys(nums))

    # 统计金额串是否作为一个整体存在
    money_spans = max(len(SPOKEN_MONEY2.findall(title)), len(SPOKEN_MONEY.findall(title)))

    kinds = []
    if UNIT_MONEY.search(title) or money_spans:
        kinds.append("金额")
    if UNIT_COUNT.search(title):
        kinds.append("数量")
    if UNIT_TIME.search(title):
        kinds.append("时间")
    if UNIT_RATIO.search(title):
        kinds.append("比例")

    total_nums = len(uniq) + (1 if money_spans else 0)
    if total_nums >= MAX_NUMS + 1:
        shown = uniq[:5] + (["口语金额串"] if money_spans else [])
        return True, f"数字过载：{total_nums} 个不同数字（{'/'.join(shown)}），超过 {MAX_NUMS} 个即失焦"
    if total_nums >= MAX_NUMS and len(kinds) >= MAX_UNIT_KINDS:
        return True, f"数字过载：{total_nums} 个数字跨 {'+'.join(kinds)} 三类，读者记不住主证据"
    # 嵌套比例：同一句里既有绝对金额又有比例，读者要自己算一遍才懂
    # 典型病灶「8块3毛7里，1.52元竟占了整整三成」，两个数都要心算除一遍
    if total_nums >= 2 and "比例" in kinds and "金额" in kinds:
        return True, f"嵌套比例：同句混装绝对金额与比例（{'/'.join(kinds)}），读者得先心算一遍才懂主张"
    return False, ""


def check_relation(title):
    """C. 关系压缩。返回 (是否可疑, 说明)。"""
    has_clash = any(w in title for w in CLASH_WORDS)
    has_contrast = any(w in title for w in CONTRAST_WORDS)
    clauses = split_clauses(title)
    if has_clash and not has_contrast and len(clauses) <= 2:
        return True, "关系压缩：用了「竟/居然」但无「却/但/反而」提示，读者分不清是预期落空还是事实相悖"
    return False, ""


CHECKS = [
    ("A 指代冲突", check_referent),
    ("B 数字过载", check_numbers),
    ("C 关系压缩", check_relation),
]


def scan(title):
    """扫一条标题，返回 (warn 列表, 是否通过)。"""
    warns = []
    for name, fn in CHECKS:
        bad, why = fn(title)
        if bad:
            warns.append(f"{name}｜{why}")
    return warns, len(warns) == 0


def scan_batch(titles):
    """扫一批，WARN 过半判 RED。返回 (ok, 行列表)。"""
    lines = ["=" * 62, f"标题可读性闸（{len(titles)} 条）", "=" * 62]
    warn_rows = 0
    for i, t in enumerate(titles, 1):
        warns, ok = scan(t)
        if not ok:
            warn_rows += 1
        tag = "✅" if ok else "⚠️"
        lines.append(f"{i}. {tag} {t}")
        for w in warns:
            lines.append(f"     - {w}")
    lines.append("")
    if warn_rows == 0:
        lines.append("✅ 全部可读：无指代冲突/数字过载/关系压缩")
        return True, lines
    if warn_rows * 2 > len(titles):
        lines.append(f"❌ WARN 过半（{warn_rows}/{len(titles)}），读者需要的推断步骤太多，须回改主语或删冗余数字")
        return False, lines
    lines.append(f"⚠️ WARN {warn_rows}/{len(titles)}，未过半，可交人工判断；建议优先改前两条的指代")
    return True, lines


# ---------------------------------------------------------------------------
# 内置正负样本（必须能红）
# ---------------------------------------------------------------------------
POSITIVE_CASES = [
    # 应判 WARN：指代冲突（前段车主，后段「他」拿胶带挣你钱，读者不知谁是谁）
    ("坑！车主撞上200多次没赔过？居然是他用胶带缠车头挣走19万", True),
    # 应判 WARN：数字过载（8块3毛7 / 1.52 / 三成，跨金额+比例）
    ("坑！你扫码付款的8块3毛7里，1.52元消费税竟占了整整三成", True),
]
NEGATIVE_CASES = [
    # 应判 OK：一个主语贯穿，语义清晰
    ("坑！他被人撞了200多次，居然全是他自己撞上去的", False),
    # 应判 OK：主语一贯 + 反差有提示
    ("居然！老板娘钻罐后，丈夫和司机跟着下去，5分43秒全都没上来", False),
    # 应判 OK：短、单一事实
    ("刑拘！他撞了200多次", False),
]


def self_test():
    ok = True
    lines = ["=" * 62,
             "title_readability self-test（断言必须能红：啰嗦/歧义判WARN，清晰判OK）",
             "=" * 62]
    for t, want in POSITIVE_CASES:
        warns, got = scan(t)
        # want=True 表示期望「有 WARN」，即 not got
        good = (not got) == want
        ok = ok and good
        lines.append(f"[{'PASS' if good else 'RED '}] 应WARN={want} 实得{len(warns)}项 | {t[:30]}")
        for w in warns:
            lines.append(f"        {w}")
        if not good:
            lines.append("        RED：可读性判据与预期不符，词表或阈值需校准")

    for t, want in NEGATIVE_CASES:
        warns, got = scan(t)
        good = (not got) == want
        ok = ok and good
        lines.append(f"[{'PASS' if good else 'RED '}] 应WARN={want} 实得{len(warns)}项 | {t[:30]}")
        for w in warns:
            lines.append(f"        {w}")
        if not good:
            lines.append("        RED：清晰标题被误判 WARN，词表太严")

    lines.append("=" * 62)
    lines.append(f"ALL_PASS = {ok}")
    print("\n".join(lines))
    return ok


def main(argv):
    if "--selftest" in argv or "--self-test" in argv:
        sys.exit(0 if self_test() else 2)
    titles = [a for a in argv if not a.startswith("--")]
    if not titles:
        print(__doc__)
        sys.exit(0)
    ok, lines = scan_batch(titles)
    print("\n".join(lines))
    # 单条也输出机器可读判定
    if len(titles) == 1:
        warns, passed = scan(titles[0])
        print(f"\nREADABLE = {passed}")
    sys.exit(0 if ok else 1)


if __name__ == "__main__":
    main(sys.argv[1:])
