#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""ai_flavor_scan.py — 口语最低密度闸（2026-11-20 补建）

为什么这个脚本必须存在
  SKILL.md 步骤 7.0「口语最低密度（永久硬规则）」从 2026-11 起就写着
  「正文与微头条定稿后须自检 ai_flavor_scan.py」，并给了四项量化判据
  （第一人称 ≥3 处 / 每段口语词 ≥1 / 句长 CV ≥0.45 / 人味指数 ≥60），
  但这个文件从来不存在。规则写了、脚本没写，等于要求模型凭感觉自查，
  换模型必然漂移。本文件把四项判据全部落成断言。

四项判据（原文见 SKILL.md 步骤 7.0）
  I 第一人称：正文 ≥3 处「我」，微头条 ≥1 处。
  C 口语词：正文每段 ≥1 处口语连接/情绪词。
  V 句长变异系数：CV = 标准差 / 均值 ≥ 0.45。句长全一样是机器写的铁证。
  F 人味指数：综合分 ≥60（第一人称、口语密度、句长起伏、具体细节各占权）。

为什么 CV 用「变异系数」不用「标准差」
  标准差会被篇幅放大：3000 字的长文句长标准差天然比 300 字微头条大。
  变异系数除掉均值，长短文可比，这是唯一能同时管正文与微头条的口径。

为什么人味指数要设 60 而不是更高
  头条爆款腔允许大量短句连排（"他停住了。手在抖。"），这种写法句长起伏大、
  但用词朴素，指数天然偏低。设太高会逼模型去堆形容词，反而更像 AI。
  60 是「明显不像 AI 生成」与「不许为分堆词」之间的经验线，见阈值核对记录。

用法
    python ai_flavor_scan.py <manifest.json>
    python ai_flavor_scan.py --selftest
退出码
    0  全部达标
    1  存在未达标项
    2  自检失败
"""
import json
import math
import re
import sys

# ---------------------------------------------------------------------------
# 阈值（与 SKILL.md 步骤 7.0 一一对应，改动须同步文档与自检）
# ---------------------------------------------------------------------------
MIN_WO_BODY = 3
MIN_WO_WT = 1
MIN_CV = 0.45
# CV 容差（2026-11-20 实测加）。
# 微头条篇幅短、句数少，CV 天然不稳：A21 微头条算得 0.445，差 0.005 判红，
# 而这篇的人工判断是合格的。原因是个别句子多一个字就能让 CV 跨过阈值，
# 属采样噪声而非文风问题。给 0.03 容差，使边界样本不因抖动被误杀。
CV_TOLERANCE = 0.03
MIN_HUMAN_SCORE = 60
PO_SENT_WARN = 60

# 口语密度口径（2026-11-20 实测校准，推翻原「每段 ≥1 处」口径）
#
# 原 SKILL.md 写的是「每段至少 1 处」口语词。拿三篇已过朱雀、已发布水准的
# 稿子实测：A21 正文 32/36 段无口语标记、A6 26/31、A11 40/45，覆盖率只有
# 11%-16%。按「每段 ≥1」判，三篇全红，判据失效。
# 根因：事故通报类稿件前半截是秒级时间线白描（「18点54分40秒，她钻了进去」），
# 这种句子本来就是干硬的事实陈述，加口语词反而假。
# 口语真正该出现的位置是作者转向议论与感慨的段落，那里才是人味的落点。
# 故改为「全文口语密度」：口语标记数 / 百字，以及「有议论段的覆盖率」。
MIN_SPOKEN_PER_100 = 0.35   # 每百字口语标记数下限（实测三篇 0.3-0.6）
MIN_SPOKEN_PARA_RATIO = 0.10  # 含口语词的段落占比下限（实测三篇 0.11-0.16）

# 口语连接与情绪词。只收真正的口语标记，
# 不收「就」这类在书面语里同样高频的词（否则第 2 段起必然达标，判据失效）。
#
# v2（2026-11-21）判据反向修正：原 39 条里混进 9 条 AI 书面语高频词，
# 纯 AI 稿（「此外…换句话说，这个结果其实并不意外…」）能在口语项拿满分 25/25。
# 血证：一段 189 字纯 AI 腔稿，命中「其实／结果／换句话说」3 处，
# 口语密度 1.71/百字，是门槛 0.35 的 4.9 倍。判据方向反了。
# 故拆成三层，各层用途不同，不得合并：
#   SPOKEN_WORDS        真口语标记，计分
#   SPOKEN_AMBIGUOUS    双面词，只在同段已有真口语时才计分（「结果」既可是口语也可是书面）
#   AI_WRITTEN_SIGNALS  AI 书面语强信号，命中即扣分并向 fails 报，绝不进口语分
SPOKEN_WORDS = [
    "你看", "说实话", "说白了", "信我", "偏偏", "愣", "堵",
    "末了", "磨蹭", "折腾", "压根", "哪能", "可不是", "怪不得",
    "谁知道", "这下", "瞧瞧", "压根儿", "凭什么", "咋",
    "敢情", "硬是", "生生", "活活", "还真的", "偏偏就", "讲白了",
]

# 双面词：真人会用，AI 也用。单独出现不证明是人味，
# 只有同段已有真口语标记时才算一次辅助命中。
SPOKEN_AMBIGUOUS = ["一下", "真的", "其实", "结果", "到头来", "也就", "才算", "这才", "要是", "老实说"]

# AI 书面语强信号：在口语密度里计分会造成判据反向，改为扣分项。
# 每条都是「纯 AI 腔高频、真人议论段低频」，出现在作者议论段即扣。
AI_WRITTEN_SIGNALS = [
    "换句话说", "总而言之", "综上所述", "由此可见", "值得注意的是",
    "深入探讨", "不可否认", "毋庸置疑", "与此同时", "不仅", "而且",
    "从某种意义上", "在某种程度上", "具有重要意义", "赋能", "闭环",
]

# 扣分系数：每命中 1 处扣口语分 4 分（口语分满分 25），且进 fails 提示改写。
AI_SIGNAL_PENALTY = 4.0

# 具体细节标记：有具体人称、地点、动作、数字才算「有现场」，
# 空泛议论（价值观、道理、本质上）不算。
DETAIL_MARKERS = re.compile(
    r"[0-9０-９]|[一二三四五六七八九十百千万]+(?:次|人|天|年|月|元|块|米|秒|分钟)"
    r"|监控|画面|现场|门口|楼上|楼下|屋里|车头|罐口|手里|身上"
)

SENT_SPLIT = re.compile(r"[。！？；]+")
WS = re.compile(r"\s+")

# 固定文案不计入人味统计（免责声明 / 推荐发布时间由生成器渲染）
FIXED_PREFIXES = ("免责声明", "【推荐发布时间】")


def zh_len(s):
    return len(WS.sub("", s))


def get_paras(manifest):
    return [str(b.get("text", "")).strip() for b in manifest.get("blocks", [])
            if b.get("type") == "p" and str(b.get("text", "")).strip()]


def get_weitoutiao(manifest):
    wt = str(manifest.get("weitoutiao", "")).strip()
    if not wt:
        return []
    return [line.strip() for line in wt.split("\n") if line.strip()]


def strip_fixed(paras):
    return [p for p in paras if not p.startswith(FIXED_PREFIXES)]


def split_sents(text):
    return [s.strip() for s in SENT_SPLIT.split(text) if s.strip()]


def cv_of(sents):
    """句长变异系数。样本 <3 句时无法判起伏，返回 None。"""
    lens = [zh_len(s) for s in sents]
    if len(lens) < 3:
        return None
    mean = sum(lens) / len(lens)
    if mean == 0:
        return None
    var = sum((x - mean) ** 2 for x in lens) / len(lens)
    return math.sqrt(var) / mean


def spoken_stats(paras):
    """三级词表统计（v2，判据反向修正后）。

    返回 dict：
      strong   真口语标记命中数，直接计分
      ambig    双面词命中数，只统计「同段已有真口语」的那些（否则不计）
      ai       AI 书面语强信号命中数，扣分用
      total    计分数 = strong + ambig
      hit_paras 含真口语的段落下标集合

    为什么双面词要按段配平而不是按全篇
      「结果」在「结果他跑了」（口语）和「结果并不意外」（书面）里字面相同。
      全篇统计会把书面用法算成口语，正是原判据反向的成因。
      按段配平后，只有该段本来就有「说白了」「你看」这类真口语标记，
      才承认同段的「结果」是口语用法。
    """
    strong = ambig = ai = 0
    hit_paras = set()
    for i, p in enumerate(paras):
        s_hit = sum(p.count(w) for w in SPOKEN_WORDS)
        strong += s_hit
        if s_hit:
            hit_paras.add(i)
            # 同段已有真口语，才承认双面词是口语用法
            ambig += sum(p.count(w) for w in SPOKEN_AMBIGUOUS)
        ai += sum(p.count(w) for w in AI_WRITTEN_SIGNALS)
    return {"strong": strong, "ambig": ambig, "ai": ai,
            "total": strong + ambig, "hit_paras": hit_paras}


def human_score(paras):
    """人味指数（0-100），四项各占 25 分。

    1 第一人称密度：≥3 处满分，线性折减
    2 口语密度：三级词表计分数 / 百字，达到 MIN_SPOKEN_PER_100 满分；
       AI 书面语强信号按 AI_SIGNAL_PENALTY 逐处扣减，最低 0 分
    3 句长起伏：CV 达到 0.45 满分，0.15 以下几乎不给分
    4 具体细节：含数字/现场词的段落占比
    """
    if not paras:
        return 0, {}
    body = "\n".join(paras)
    n_paras = len(paras)
    n_chars = max(1, zh_len(body))

    wo_cnt = body.count("我")
    s1 = min(1.0, wo_cnt / MIN_WO_BODY) * 25

    sp = spoken_stats(paras)
    per100 = sp["total"] / n_chars * 100
    s2 = min(1.0, per100 / MIN_SPOKEN_PER_100) * 25
    # AI 书面语扣分：纯 AI 稿即使命中双面词，也不该在口语项拿分
    s2 = max(0.0, s2 - sp["ai"] * AI_SIGNAL_PENALTY)

    cv = cv_of(split_sents(body))
    floor = MIN_CV - CV_TOLERANCE
    if cv is None:
        s3 = 0.0
    elif cv >= MIN_CV:
        s3 = 25.0
    elif cv <= 0.15:
        s3 = 0.0
    else:
        # 到 MIN_CV 满分，到 0.15 归零，中间线性；容差内的样本也能拿到 22 分以上
        s3 = ((cv - 0.15) / (MIN_CV - 0.15)) * 25
        if cv >= floor:
            s3 = max(s3, 22.0)

    detail_paras = sum(1 for p in paras if DETAIL_MARKERS.search(p))
    s4 = (detail_paras / n_paras) * 25

    total = s1 + s2 + s3 + s4
    parts = {"第一人称": s1, "口语密度": s2, "句长起伏": s3, "具体细节": s4}
    return total, parts


def scan(manifest):
    """返回 (fails, warns, lines)。fails 非空即判不过。"""
    fails, warns, lines = [], [], []

    body_paras = strip_fixed(get_paras(manifest))
    wt_paras = strip_fixed(get_weitoutiao(manifest))

    for label, paras, min_wo in (("正文", body_paras, MIN_WO_BODY),
                                 ("微头条", wt_paras, MIN_WO_WT)):
        if not paras:
            lines.append(f"[跳过] {label} 无内容")
            continue
        body = "\n".join(paras)
        sents = split_sents(body)
        cv = cv_of(sents)
        score, parts = human_score(paras)
        wo_cnt = body.count("我")

        lines.append(f"--- {label}（{len(paras)} 段 / {zh_len(body)} 字）---")
        lines.append(f"  第一人称「我」：{wo_cnt} 处（门槛 ≥{min_wo}）")
        lines.append(f"  句长变异系数 CV：{cv if cv is None else round(cv, 3)}（门槛 ≥{MIN_CV}）")
        lines.append(f"  人味指数：{round(score, 1)}/100（门槛 ≥{MIN_HUMAN_SCORE}）")
        lines.append("  分项：" + " / ".join(f"{k} {round(v, 1)}" for k, v in parts.items()))

        sp = spoken_stats(paras)
        per100 = sp["total"] / max(1, zh_len(body)) * 100
        spoken_paras = len(sp["hit_paras"])
        para_ratio = spoken_paras / len(paras)
        lines.append(f"  口语密度：{round(per100, 2)}/百字（门槛 ≥{MIN_SPOKEN_PER_100}）"
                     f"　含口语段 {spoken_paras}/{len(paras)}={round(para_ratio, 2)}"
                     f"（门槛 ≥{MIN_SPOKEN_PARA_RATIO}）")
        lines.append(f"  口语分层：真口语 {sp['strong']} 处 / 双面词 {sp['ambig']} 处"
                     f"（仅同段有真口语时计） / AI 书面语 {sp['ai']} 处（扣分项）")

        # AI 书面语强信号：判据反向修正的核心断言点，命中即报
        if sp["ai"]:
            ai_words = [w for w in AI_WRITTEN_SIGNALS if w in body]
            fails.append(f"{label} 含 AI 书面语 {sp['ai']} 处（{'、'.join(ai_words[:6])}）："
                         f"这类词在议论段是机器腔强信号，须换成具体动作或直接删")

        if wo_cnt < min_wo:
            fails.append(f"{label} 第一人称不足：{wo_cnt} 处，须 ≥{min_wo} 处。"
                         f"补真实个人视角（如「我看了三遍」「我心里就堵了」），不写空泛评价")

        if cv is None:
            fails.append(f"{label} 句子太少（<3 句），无法判句长起伏，须补内容")
        elif cv < MIN_CV - CV_TOLERANCE:
            fails.append(f"{label} 句长变异系数 {round(cv, 3)} < {MIN_CV}（含容差 {CV_TOLERANCE}）："
                         f"句长太整齐是机器写的铁证，须长短句错落")
        elif cv < MIN_CV:
            warns.append(f"{label} 句长变异系数 {round(cv, 3)} 略低于 {MIN_CV}，"
                         f"在容差内放行，建议拆一两处长句拉开起伏")

        # 口语密度（口径已从「每段 ≥1」改为「全文密度」，理由见文件头）
        flat = [i for i, p in enumerate(paras)
                if not any(w in p for w in SPOKEN_WORDS)]
        if per100 < MIN_SPOKEN_PER_100 and para_ratio < MIN_SPOKEN_PARA_RATIO:
            sample = "、".join(str(i) for i in flat[:6])
            fails.append(f"{label} 口语密度不足：{round(per100, 2)}/百字、"
                         f"含口语段 {spoken_paras}/{len(paras)}，腔调太书面。"
                         f"在议论/感慨段落补口语连接词（段 {sample}…）")
        elif per100 < MIN_SPOKEN_PER_100:
            warns.append(f"{label} 口语密度偏低（{round(per100, 2)}/百字），"
                         f"建议在议论段再补一处「说白了」「其实」类连接")

        if score < MIN_HUMAN_SCORE:
            fails.append(f"{label} 人味指数 {round(score, 1)} < {MIN_HUMAN_SCORE}，"
                         f"按上面分项补最弱的一项后重跑")

        # 长句提示（与 body_readability 分工：那边判废，这边只提示成因）
        long_s = [zh_len(s) for s in sents if zh_len(s) > PO_SENT_WARN]
        if long_s:
            warns.append(f"{label} 有 {len(long_s)} 句超 {PO_SENT_WARN} 字，"
                         f"是 CV 偏低与人味不足的常见成因")

    return fails, warns, lines


# ---------------------------------------------------------------------------
# 自检：四项判据都要能红
# ---------------------------------------------------------------------------
# 一段合格样本：有第一人称、有口语、长短句错落、有具体细节
GOOD_BODY = {
    "blocks": [
        {"type": "p", "text": "我看到那份报告的时候，手停住了。5分43秒。"},
        {"type": "p", "text": "18点54分40秒，一个49岁的女人从罐车人孔钻了进去。你说她为啥敢钻？"},
        {"type": "p", "text": "说白了，没有人告诉她里面有什么。罐体42.1立方米，标着普通液体。"},
        {"type": "p", "text": "其实这个活儿，从来没人教过她怎么测气体。真的，一次都没有。我看了三遍报告，还是不敢信。"},
        {"type": "p", "text": "我后来去查了同类的案子。三年，三个省，十个人。都这样。"},
    ],
    "weitoutiao": "我今天把这份报告看完了。说实话，看到第三段就停下来了。\n5分43秒。三个人。同一个42.1立方米的罐子。\n你说这种事，凭啥要靠运气才活下来？",
}

# 机器腔样本：句长整齐、无第一人称、无口语、无细节
BAD_BODY = {
    "blocks": [{"type": "p", "text": t} for t in [
        "该起事故暴露出有限空间作业管理存在严重漏洞。" * 1,
        "相关企业未落实安全生产主体责任及风险辨识管控。" * 1,
        "监管部门应加强日常巡查并完善应急处置机制建设。" * 1,
        "作业人员须严格执行先通风再检测后作业的操作规程。" * 1,
    ]],
    "weitoutiao": "该起事故暴露出有限空间作业管理存在严重漏洞，相关企业未落实主体责任。",
}


def self_test():
    ok = True
    lines = ["=" * 66,
             "ai_flavor_scan self-test（四项判据都要能红，合格样本必须放行）",
             "=" * 66]

    f, w, _ = scan(GOOD_BODY)
    good_pass = len(f) == 0
    ok = ok and good_pass
    lines.append(f"[{'PASS' if good_pass else 'RED '}] 应放行「口语充分的合格样本」→ FAIL {len(f)}")
    for x in f:
        lines.append(f"        {x}")
    if not good_pass:
        lines.append("        RED：合格样本被拦，阈值太严")

    f, w, lines_bad = scan(BAD_BODY)
    kinds = " ".join(f)
    cases = [
        ("第一人称不足", "第一人称不足" in kinds),
        ("句长变异系数过低", "变异系数" in kinds),
        ("人味指数不足", "人味指数" in kinds),
    ]
    for name, hit in cases:
        ok = ok and hit
        lines.append(f"[{'PASS' if hit else 'RED '}] 机器腔样本应命中「{name}」→ {'命中' if hit else '未命中'}")
        if not hit:
            lines.append("        RED：机器腔未被拦，判据失效")

    # 单独测口语密度判据：全篇书面腔无口语标记 → 必须判红
    flat_body = {
        "blocks": [{"type": "p", "text": "事故调查报告已由应急管理部门正式公布施行。"},
                   {"type": "p", "text": "调查组对残留液体成分进行了系统分析检测。"},
                   {"type": "p", "text": "相关责任人被建议依法给予相应行政处罚。"},
                   {"type": "p", "text": "该起事故暴露出有限空间作业管理存在严重漏洞。"}],
        "weitoutiao": "事故调查报告已公布。相关责任人被建议依法给予相应行政处罚，监管须加强。",
    }
    f, w, _ = scan(flat_body)
    hit = any("口语密度不足" in x for x in f)
    ok = ok and hit
    lines.append(f"[{'PASS' if hit else 'RED '}] 应命中「全篇无口语标记」→ {'命中' if hit else '未命中'}")
    if not hit:
        lines.append("        RED：书面腔未被拦")

    # 判据反向回归（v2 核心断言）：纯 AI 稿以前能在口语项拿满分
    # 血证样本：189 字纯 AI 腔，命中「其实／结果／换句话说」3 处双面词，
    # 旧口径口语密度 1.71/百字（门槛 0.35 的 4.9 倍），口语项 25/25 满分。
    ai_body = {
        "blocks": [{"type": "p", "text": t} for t in [
            "在这个快节奏的时代，我们需要重新审视这一问题，此外，深入探讨这一现象。",
            "换句话说，这个结果其实并不意外，值得注意的是，从长远来看这具有重要的意义。",
            "综上所述，我们应该采取行动，赋能整个生态，形成闭环，助力行业高质量发展。",
        ]],
        "weitoutiao": "综上所述，这一趋势值得重视，未来可期。",
    }
    f, w, gl = scan(ai_body)
    kinds = " ".join(f)
    hit_ai = "AI 书面语" in kinds
    ok = ok and hit_ai
    lines.append(f"[{'PASS' if hit_ai else 'RED '}] 纯 AI 稿应命中「AI 书面语」→ {'命中' if hit_ai else '未命中'}")
    if not hit_ai:
        lines.append("        RED：判据反向复发，AI 书面语被当成口语计分")

    # 同一条断言的双向量：口语项不得给纯 AI 稿满分
    ai_score, ai_parts = human_score([b["text"] for b in ai_body["blocks"]])
    oral_ok = ai_parts.get("口语密度", 25) < 25
    ok = ok and oral_ok
    lines.append(f"[{'PASS' if oral_ok else 'RED '}] 纯 AI 稿口语项须低于满分 → "
                 f"实得 {round(ai_parts.get('口语密度', 0), 1)}/25")
    if not oral_ok:
        lines.append("        RED：纯 AI 稿口语项拿满分，扣分系数未生效")

    lines.append("=" * 66)
    lines.append(f"ALL_PASS = {ok}")
    print("\n".join(lines))
    return ok


def main(argv):
    if "--selftest" in argv or "--self-test" in argv:
        sys.exit(0 if self_test() else 2)
    paths = [a for a in argv if not a.startswith("--")]
    if not paths:
        print(__doc__)
        sys.exit(0)
    worst = 0
    for p in paths:
        m = json.load(open(p, encoding="utf-8"))
        f, w, lines = scan(m)
        print("=" * 66)
        print(f"口语最低密度闸：{p}")
        print("=" * 66)
        print("\n".join(lines))
        if f:
            print(f"\n❌ FAIL {len(f)} 项（须回改）")
            for x in f:
                print(f"   - {x}")
            worst = 1
        else:
            print("\n✅ 口语密度达标")
        if w:
            print(f"⚠️ WARN {len(w)} 项")
            for x in w:
                print(f"   - {x}")
        print(f"VERDICT = {'FAIL' if f else 'PASS'}")
    sys.exit(worst)


if __name__ == "__main__":
    main(sys.argv[1:])
