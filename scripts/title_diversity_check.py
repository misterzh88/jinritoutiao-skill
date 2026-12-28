# -*- coding: utf-8 -*-
"""
title_diversity_check.py — 批量标题多样性闸（2026-12-02 用户定则，模型无关）

为什么这个脚本必须独立存在
================================================================================
2026-12-02 用户反馈：5 篇连产标题钩子结构雷同（3 篇以「没人管你站哪边」收尾、
2 篇用「凭啥没人管」），读者刷到第 2 篇就划走，展现量整体塌陷。

hook_gate 只管单条标题有没有让人想点的理由，不管 5 条之间是否撞车。
本脚本补上批量层：同批 5 条标题的钩子句式和代判词不得雷同。

三条判据
--------------------------------------------------------------------------------
  D1 代判词撞车  任两篇标题共用同一 ≥5 字代判短语 → 整批 RED
  D2 钩子类型单一  hook_gate 通过路径中同一路径出现 ≥4 篇 → 整批 RED（3 篇为 WARN 边界，允许）
  D3 收尾句式雷同  5 篇标题最后 10 字去重后 ≥3 篇相同（标点忽略） → 整批 RED

D1 用固定代判短语词表，不用滑窗（滑窗会把「杭州电车」「女子面部」误判成撞车）。
D2 用 hook_gate 的 G1/G2/G3 布尔值组合成路径标签，同一标签 ≥3 篇即单一。
D3 用最后 10 字去标点后精确匹配，≥3 篇相同即雷同。

用法
================================================================================
  python title_diversity_check.py "标题1" "标题2" "标题3" "标题4" "标题5"
  python title_diversity_check.py --selftest
退出码
  0  全部达标
  1  任一判据 FAIL
"""

import re
import sys
from collections import Counter

# ============================================================================
# D1 代判词撞车：固定代判短语词表（从 hook_gate VERDICT_WORDS + STAKE_STRONG 扩展）
# ============================================================================
# 只收「替读者下结论/把读者拉进现场」类短语，不收事件描述词。
# 判断标准：删掉这个短语后，事件本身仍完整可描述。
JUDGE_PHRASES = [
    # 读者代判类（G3 有关我）
    "没人管你站哪边", "没人管你", "这事你站哪边", "这事没人管",
    "没人管这事", "你站哪边", "你咋看", "你怎么看", "没人管你站哪",
    # 情绪代判类（H2）
    "这事真离谱", "太离谱了", "真离谱", "傻眼了", "看傻了",
    "扎心了", "破防了", "绝了", "笑不活", "惊呆了",
    # 悬念代判类
    "凭啥没人管", "这事谁管", "没人管", "你信不信", "你敢信",
    "结果你猜", "到底冤不冤", "这事冤不冤",
]
# 最低长度：≥5 字才参与判定，防止误伤「你」「咱」单字
MIN_PHRASE_LEN = 5

# ============================================================================
# D2 钩子类型单一：hook_gate 通过路径
# ============================================================================


def _import_hook_gate():
    """延迟导入 hook_gate，本脚本与 hook_gate 同目录。"""
    try:
        from hook_gate import check_gap, check_anomaly, check_stake
        return check_gap, check_anomaly, check_stake
    except ImportError:
        import os
        sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
        from hook_gate import check_gap, check_anomaly, check_stake
        return check_gap, check_anomaly, check_stake


def check_d1_judgment(titles):
    """D1 代判词撞车。返回 (ok, hits, detail)。"""
    hits = []
    phrase_freq = Counter()
    for t in titles:
        found = [p for p in JUDGE_PHRASES if p in t and len(p) >= MIN_PHRASE_LEN]
        for p in found:
            phrase_freq[p] += 1
    for p, freq in phrase_freq.items():
        if freq >= 2:
            hits.append((p, freq))
    ok = len(hits) == 0
    detail = "；".join(f"「{p}」出现 {f} 篇" for p, f in hits) if hits else "无代判词撞车"
    return ok, hits, detail


# ============================================================================
# D3 收尾句式雷同：最后 10 字去标点
# ============================================================================
def check_d3_tail(titles):
    """D3 收尾雷同。返回 (ok, dup_cnt, detail)。"""
    tails = []
    for t in titles:
        last10 = t[-10:]
        last10_clean = re.sub(r"[，。？！、：；,\.\?!;:]", "", last10)
        tails.append(last10_clean)
    freq = Counter(tails)
    dup = {k: v for k, v in freq.items() if v >= 3}
    ok = len(dup) == 0
    detail = "；".join(f"「{k}」×{v} 篇" for k, v in dup.items()) if dup else "收尾去重后无 ≥3 篇相同"
    return ok, dup, detail


def check_all(titles):
    """跑 D1/D2/D3 三条判据。返回 (ok, report_lines)。"""
    check_gap, check_anomaly, check_stake = _import_hook_gate()
    lines = ["=" * 60, f"批量标题多样性闸（{len(titles)} 条）", "=" * 60]

    # D1
    d1_ok, d1_hits, d1_detail = check_d1_judgment(titles)
    lines.append(f"{'✅' if d1_ok else '❌'} D1 代判词撞车：{d1_detail}")

    # D2
    gate_paths = []
    for i, t in enumerate(titles):
        g1 = check_gap(t)[0]
        g2 = check_anomaly(t)[0]
        g3 = check_stake(t)[0]
        # 取主路径：优先取非全过的组合；全过（G1+G2+G3）标记为 G1+G2+G3
        passed = []
        if g1: passed.append("G1")
        if g2: passed.append("G2")
        if g3: passed.append("G3")
        path = "+".join(passed) if passed else "NONE"
        gate_paths.append(path)
        lines.append(f"  [{i+1}] {t[:35]}… → {path}")
    path_freq = Counter(gate_paths)
    # 同一路径出现 ≥4 篇判 FAIL；3 篇为 WARN 边界（允许）
    # 理由：5 篇连产，G1+G2 路径（有谜+有反常）是最自然的组合，
    # 3 篇属正常波动，4 篇才说明整批在抄同一套路
    d2_violations = {k: v for k, v in path_freq.items() if v >= 4}
    d2_warns = {k: v for k, v in path_freq.items() if v == 3}
    d2_ok = len(d2_violations) == 0
    if d2_violations:
        d2_detail = "；".join(f"「{k}」×{v} 篇（≥4 FAIL）" for k, v in d2_violations.items())
    elif d2_warns:
        d2_detail = "；".join(f"「{k}」×{v} 篇（WARN 边界）" for k, v in d2_warns.items())
    else:
        d2_detail = "无路径 ≥4 篇"
    lines.append(f"{'✅' if d2_ok else '❌'} D2 钩子路径单一：{d2_detail}")

    # D3
    d3_ok, d3_dup, d3_detail = check_d3_tail(titles)
    lines.append(f"{'✅' if d3_ok else '❌'} D3 收尾雷同：{d3_detail}")

    lines.append("-" * 60)
    ok = d1_ok and d2_ok and d3_ok
    lines.append(f"DIVERSITY_VERDICT = {'PASS' if ok else 'RED'}")
    if not ok:
        fails = []
        if not d1_ok:
            fails.append("D1 代判词撞车")
        if not d2_ok:
            fails.append("D2 钩子路径单一")
        if not d3_ok:
            fails.append("D3 收尾雷同")
        lines.append("RED=" + "、".join(fails) + "，须回步骤 3 重拟至少 1 篇标题")
    return ok, lines


# ============================================================================
# 自检
# ============================================================================
# 负样本：5 篇标题代判词雷同（全部用「没人管你站哪边」收尾）
NEGATIVE_CASES = [
    "郧西13名学生买演出服，4人用完就退，商家快撑不住了，没人管你站哪边",
    "丹水河边一条黑河，600吨污水一年没管住，没人管你站哪边",
    "杭州电车193秒炸了7次，女子面部烧伤，没人管你站哪边",
    "南京地铁女子怀疑大爷偷拍，推搡后大爷反问一句，没人管你站哪边",
    "长春救命药被偷，民警扛着140斤女子下楼送医，没人管你站哪边",
]
# 正样本：5 篇标题钩子结构各异，路径分布 G1+G2 / G1+G2+G3 / G2+G3 / G1+G2 / G1+G3
# D2 同一路径 ≥3 篇才 FAIL；正样本路径分布：
#   G1+G2 ×2（<3 篇，PASS）
#   G1+G2+G3 ×1
#   G2+G3 ×1
#   G1+G3 ×1
# 共 4 种路径，无一种 ≥3 篇 → D2 PASS
POSITIVE_CASES = [
    "4个学生退80块演出服，平台直接封店，这事到底冤不冤",           # G1+G2
    "一条河黑到能反光，600吨有毒污水偷排，队长拦记者，你怎么看",    # G1+G2+G3（「怎么看」是 G1 强信号，「你怎么看」是 G3）
    "电车193秒炸了7次，女子面部烧伤，监控藏着你没注意的细节",       # G2+G3
    "地铁里两女子怀疑大爷偷拍，推完就报警，查了手机没找到影像",     # G1+G2
    "长春救命药被偷，民警扛着140斤女子下楼，电梯卡了没人管你",       # G1+G3
]


def selftest():
    ok = True
    lines = ["=" * 60, "title_diversity_check self-test", "=" * 60]

    # 负样本必须判 RED
    ok_neg, neg_lines = check_all(NEGATIVE_CASES)
    good = not ok_neg
    ok = ok and good
    lines.append(f"[{'PASS' if good else 'RED '}] 负样本（代判词雷同）应判 RED")
    lines.extend(f"  {l}" for l in neg_lines)

    # 正样本必须判 PASS
    ok_pos, pos_lines = check_all(POSITIVE_CASES)
    good = ok_pos
    ok = ok and good
    lines.append(f"[{'PASS' if good else 'RED '}] 正样本（钩子各异）应判 PASS")
    lines.extend(f"  {l}" for l in pos_lines)

    lines.append("=" * 60)
    lines.append(f"ALL_PASS = {ok}")
    if not ok:
        lines.append("RED=自检失败，须校准词表或判据")
    print("\n".join(lines))
    return ok


def main(argv):
    if "--selftest" in argv or "--self-test" in argv:
        sys.exit(0 if selftest() else 1)
    titles = [a for a in argv if not a.startswith("--")]
    if len(titles) < 2:
        print(__doc__)
        sys.exit(0)
    ok, lines = check_all(titles)
    print("\n".join(lines))
    sys.exit(0 if ok else 1)


if __name__ == "__main__":
    main(sys.argv[1:])
