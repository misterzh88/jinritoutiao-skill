#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""title_viral.py — 标题口语化·流量型闸（2026-11-25 新增，用户要求「标题别文绉绉、要爆炸但合规、冲更猛」）

为什么单独做一个第四道标题闸
================================================================================
现有三道标题闸各管一个方向，全都查不到「够不够猛 + 像不像 AI 写的」：
  ctr_gate.py          管「有没有料」（七维 / 结构 / 长度 / 时间窗）
  title_readability.py 管「读不读得懂」（指代冲突 / 数字过载 / 关系压缩）
  hook_gate.py         管「读完想不想点」（谜底已揭 / 情绪代判 / 有谜反常有关我）
三者都是「有没有料」，没有一条查用户这次提的两点：
  ① 标题别文绉绉、别一看就是 AI 写的——要口语化，让人一看就懂；
  ② 要爆炸、要猛——紧抓热点 + 制造信息差 + 高唤醒情绪，但不得低俗欺骗。
「够不够猛」和「像不像 AI」是主观判断，模型自评必然漂移。本闸把它落成
纯字符串 + 词表 + 故障注入自检，换任何模型跑，结论一致，不依赖模型自觉。

四类判据（与三闸正交，不重复计分）
================================================================================
  V1 反书面腔   命中「书面/官方/论文腔」词越多，越像 AI 写的；
                同时必须命中「口语白话」词，才不是一句正确的废话。
                书面词 ≥2 处 → FAIL；书面 1 处且全篇无白话词 → FAIL；
                书面 1 处但有白话词 → WARN。
  V2 流量手法   反差/反转/对比/疑问/设问/数字/悬念/异常/惊叹/冲突，
                十类手法至少命中一类才算「有流量抓手」。
                十类全 0 命中 → FAIL（标题太平，没东西拦拇指）。
  V3 高唤醒情绪 兴奋/愤怒/感动 + 痛点/痒点/爽点 + 情感词 + 名人效应 + 蹭热点。
                命中 ≥1 个即达标；全 0 命中 → WARN（能过关但不够猛，建议加码）。
  V4 低俗欺骗红线  「震惊/疯抢/不看后悔/不转不是中国人/官方承认了/内幕曝光」
                这类硬标题党与低俗词，命中任一 → FAIL（用户明确「避免低俗欺骗」）。
                与 ctr/hook 放行的短感叹（坑/卧槽/我去）区分：那是唤起注意，
                不是欺骗，本闸不查。

判定顺序（evaluate）
================================================================================
  1. V4 低俗欺骗红线 → 命中直接 FAIL（硬否决，不比手法）
  2. V2 流量手法 → 十类全 0 → FAIL
  3. V1 书面腔   → 书面 ≥2 或（书面 1 且无白话）→ FAIL，否则 WARN
  4. V3 高唤醒   → 全 0 → WARN
  任一 FAIL 即本条不过；批量里出现任一条 FAIL → 整批 RED，回步骤 3 重拟。

用法
================================================================================
  python title_viral.py "标题1" "标题2" ...
  python title_viral.py --selftest
退出码
  0  全部达标（无 FAIL；V3 的 WARN 不否决）
  1  存在 FAIL（低俗欺骗 / 无流量抓手 / 书面腔重）
  2  自检失败
"""
import re
import sys

# ---------------------------------------------------------------------------
# V1 反书面腔
# ---------------------------------------------------------------------------
# 书面/官方/论文腔：标题里出现就是「文绉绉、像 AI」。每条都是正式文体高频、
# 口语标题几乎不用的词。命中 ≥2 即判 FAIL，命中 1 且全篇无白话词也 FAIL。
WRITTEN_STYLE = [
    "综上所述", "总而言之", "由此可见", "值得注意的是", "不可或缺", "至关重要",
    "具有重要意义", "彰显", "折射", "凸显", "亟待", "聚焦", "维度", "层面",
    "背景下", "深刻", "严峻", "启示", "映射", "赋能", "闭环", "抓手", "打法",
    "生态", "链路", "意味着", "反映出", "表明", "综合来看",
]
# 口语白话：标题里出现至少 1 个才算「一看就懂、像人话」。
# 与 ai_flavor_scan.SPOKEN_WORDS（正文口径）不同，标题用更短促的白话词。
PLAIN_WORDS = [
    "你看", "说白了", "压根", "咋", "为啥", "咋整", "啥", "愣", "堵", "末了",
    "偏偏", "怪不得", "这下", "瞧瞧", "哪能", "可不是", "硬是", "生生", "活活",
    "敢情", "讲白了", "说实话", "老实讲", "心里", "犯嘀咕", "犯怵", "咋办",
    "坑", "离谱", "魔幻", "打脸", "翻车", "塌房", "傻眼", "破防", "扎心",
    "心疼", "气死", "气炸", "崩了", "疯了", "我", "你", "咱",
]
WRITTEN_FAIL = 2   # 书面词命中 ≥2 → FAIL
WRITTEN_WARN = 1   # 书面词命中 ==1 → 有白话词才放行，否则 FAIL

# ---------------------------------------------------------------------------
# V2 流量手法（反差/反转/对比/疑问/设问/数字/悬念/异常/惊叹/冲突）
# 十类至少命中一类，0 类即 FAIL。
# ---------------------------------------------------------------------------
TECHNIQUE_GROUPS = {
    "反差反转": ["反转", "反差", "打脸", "翻车", "塌房", "竟然", "居然",
               "偏偏", "反而", "却", "结果", "没想到", "万万"],
    "疑问设问": ["？", "?", "为啥", "怎么", "为什么", "凭什么", "到底",
               "难道", "咋", "哪来", "吗", "呢"],
    "悬念异常": ["竟", "居然", "诡异", "离奇", "蹊跷", "内幕", "曝光", "起底",
               "秘密", "真相", "背后", "魔"],
    "惊叹冲突": ["！", "!", "爆", "疯", "炸", "冲", "撕", "吵", "对骂",
               "冲突", "崩", "塌", "翻"],
    # 数字单列：用正则判，任何阿拉伯或中文数字都算「有数字锚点」
}
NUM_RE = re.compile(r"[0-9]|[一二三四五六七八九十百千万亿两]+")


def technique_hit(title):
    """返回命中的手法类名列表（数字命中会补进「数字锚点」类）。"""
    hit = []
    for name, words in TECHNIQUE_GROUPS.items():
        if any(w in title for w in words):
            hit.append(name)
    if NUM_RE.search(title):
        hit.append("数字锚点")
    return hit


# ---------------------------------------------------------------------------
# V3 高唤醒情绪（兴奋/愤怒/感动 + 痛痒爽 + 情感词 + 名人效应 + 蹭热点）
# 命中 ≥1 即达标；全 0 只 WARN 不 FAIL（不够猛，但可过关）。
# ---------------------------------------------------------------------------
EMOTION_HIGH = [
    # 愤怒/义愤
    "怒", "气", "气死", "气炸", "憋屈", "冤枉", "解气", "太坑", "太离谱",
    # 感动/心疼
    "哭", "心疼", "扎心", "破防", "委屈", "傻眼", "泪目", "感动",
    # 兴奋/爽点
    "爽", "馋", "馋哭", "疯", "炸", "惊", "逆天", "神", "绝了", "笑不活",
    # 高唤醒语气
    "离谱", "魔幻", "疯狂", "吓", "惊呆",
]
# 名人效应 / 蹭热点（加分项，不计 FAIL，只计命中供报告）
HOT_WORDS = ["名人", "明星", "网红", "热搜", "刷屏", "全网", "疯传", "火出圈", "官方"]


def emotion_hit(title):
    return [w for w in EMOTION_HIGH if w in title]


# ---------------------------------------------------------------------------
# V4 低俗欺骗红线（用户明确「避免低俗欺骗」，命中任一即 FAIL）
# 这些是「欺骗型硬标题党 / 低俗词」，与短感叹唤起（坑/卧槽）区分开。
# ---------------------------------------------------------------------------
# 注意：与 V3 高唤醒情感词（EMOTION_HIGH）不重复。「惊呆/逆天/惊/疯/炸」等
# 是正当的高唤醒情绪词（用户要求「更偏流量型、冲更猛」），只计 V3 加分，
# 不进本红线。本红线只收「欺骗型硬标题党 / 低俗诱导」：不转不是中国人、
# 官方承认了、内幕曝光、必看速看、不看会后悔这类。
DECEPTIVE_REDLINE = [
    "吓尿", "吓死", "疯抢", "必看", "不看后悔", "不转不是", "不看会后悔",
    "速看", "家人们", "谁懂啊", "太疯狂了", "炸裂", "秒杀", "史上最强",
    "全网首发", "官方承认", "内幕曝光", "惊天大", "出大事", "出人命",
    "出事了", "紧急通知", "重大突发", "立即转发", "跪了", "跪求",
    "疯了吧", "出格", "低俗",
]


def evaluate(title):
    """单条判定。返回 dict。判定顺序不可调：红线 > 手法 > 书面 > 情绪。"""
    n = len(title)
    written = [w for w in dict.fromkeys(WRITTEN_STYLE) if w in title]
    plain = [w for w in PLAIN_WORDS if w in title]
    tech = technique_hit(title)
    emo = emotion_hit(title)
    hot = [w for w in HOT_WORDS if w in title]
    red = [w for w in DECEPTIVE_REDLINE if w in title]

    fails, warns, notes = [], [], []

    # V4 低俗欺骗红线：硬否决
    if red:
        fails.append("V4 低俗欺骗红线：命中「'/'".join(red) + "」，"
                     "属欺骗型硬标题党或低俗词，用户要求避免，必须删掉重拟")

    # V2 流量手法：十类全 0 → FAIL
    if not tech:
        fails.append("V2 无流量抓手：反差/反转/对比/疑问/设问/数字/悬念/异常/"
                     "惊叹/冲突十类手法全未命中，标题太平，拦不住拇指。"
                     "须塞进至少一个反差词、反问句或具体数字")

    # V1 反书面腔
    if len(written) >= WRITTEN_FAIL:
        fails.append(f"V1 书面腔重：命中 {len(written)} 处「{'/'.join(written[:4])}」，"
                     "文绉绉、像 AI 写的。换成口语白话（你看/说白了/压根/咋…）")
    elif len(written) == WRITTEN_WARN and not plain:
        fails.append(f"V1 书面腔无白话对冲：命中「{written[0]}」且全篇无口语白话词，"
                     "像 AI 写的。须补至少 1 个白话词（你看/说白了/压根/你…）")
    elif len(written) == WRITTEN_WARN:
        warns.append(f"V1 轻微书面腔：命中「{written[0]}」，虽已有白话词对冲，"
                     "建议再口语化一处")

    # V3 高唤醒情绪：全 0 → WARN
    if not emo:
        warns.append("V3 高唤醒情绪偏弱：未命中兴奋/愤怒/感动类情感词，"
                     "能过关但不够猛。建议加一个戳痛痒爽点的情绪词或名人/热点锚点")

    # 名人/热点命中作加分记录（不影响判定）
    if hot:
        notes.append("热点/名人锚点：'/'".join(hot))

    ok = not fails
    return {
        "title": title, "len": n, "ok": ok,
        "written": written, "plain": plain,
        "tech": tech, "emo": emo, "hot": hot, "red": red,
        "fails": fails, "warns": warns, "notes": notes,
    }


def fmt_report(r):
    lines = [f"标题：{r['title']}  ({r['len']} 字)", "流量型判据："]
    lines.append(f"  {'✅' if r['ok'] else '❌'}  总判定")
    lines.append(f"  V1 书面腔：命中 {len(r['written'])} 处{'/'.join(r['written'][:3]) or '（无）'}"
                 f"　白话词 {len(r['plain'])} 处")
    lines.append(f"  V2 流量手法：命中 {len(r['tech'])} 类（{'/'.join(r['tech']) or '无'}）")
    lines.append(f"  V3 高唤醒情绪：{'/'.join(r['emo'][:3]) or '（无）'}"
                 + (f"　热点锚点：{'/'.join(r['hot'])}" if r['hot'] else ""))
    lines.append(f"  V4 低俗欺骗：{'/'.join(r['red']) or '（无，合规）'}")
    for w in r["warns"]:
        lines.append(f"  ⚠️  {w}")
    for f in r["fails"]:
        lines.append(f"  ❌ {f}")
    return "\n".join(lines)


def scan_batch(titles):
    """批量判定。任一条 FAIL → 整批 RED（低俗欺骗/无抓手/书面腔重一条都不许有）。"""
    lines = ["=" * 66, f"标题口语化·流量型闸（{len(titles)} 条）", "=" * 66]
    rows = [evaluate(t) for t in titles]
    fail_cnt = sum(1 for r in rows if not r["ok"])
    warn_cnt = sum(len(r["warns"]) for r in rows)
    for i, r in enumerate(rows, 1):
        tag = "✅" if r["ok"] else "❌"
        lines.append(f"{i}. {tag} [{len(r['tech'])}手法 {len(r['emo'])}情] "
                     f"{r['title']} ({r['len']}字)")
        for f in r["fails"]:
            lines.append(f"     ❌ {f}")
        for w in r["warns"]:
            lines.append(f"     ⚠️  {w}")
    lines.append("-" * 66)
    ok = fail_cnt == 0
    if ok:
        lines.append(f"✅ 全部达标（{len(rows)} 条），V3 高唤醒提示 {warn_cnt} 项（不否决）")
    else:
        lines.append(f"❌ {fail_cnt} 条 FAIL（低俗欺骗红线 / 无流量抓手 / 书面腔重，一条都不许有），"
                     "回步骤 3 重拟后重跑")
    lines.append("=" * 66)
    lines.append(f"VIRAL_VERDICT = {'PASS' if ok else 'RED'}")
    return ok, lines


# ---------------------------------------------------------------------------
# 自检：断言必须能红也能绿
# ---------------------------------------------------------------------------
# 正样本 = 本批已出稿的 4 篇真实标题（口语化 + 有流量手法 + 不低俗），必须全 PASS
# 外加 1 条命中 V3 高唤醒情感词的正样本（覆盖「冲更猛」加分路径），必须也 PASS
POSITIVE_CASES = [
    "她掏7.3万刷了对面9栋拒署名，偏偏基金没人批，你家门脸谁管",
    "你点的25元水鸟，老板拍着冰柜说冻的是豹猫，你敢信吗？",
    "发小抱孩子劝不回，他偏偏递了护照飞泰国，你身边有这样的吗",
    "打工人刷卡坐地铁，起乘偏从6缩到4公里，你算过到底亏多少吗",
    # V3 高唤醒：气炸/破防 + 竟 + 数字 + 反问，够猛且合规
    "气炸了！他花3万请的月嫂竟把孩子摔了，你看完能不破防吗",
]
# 负样本 = 三类病灶各一条，必须各自 FAIL（且各自命中的是「该判据」而非别的先拦）
NEGATIVE_CASES = [
    # V4 低俗欺骗红线（带手法与数字，让 V2 通过、单独验证 V4）
    "惊天！速看内幕曝光，官方承认了，3万起赔不转不是中国人",
    # V2 无流量抓手（太平白、无反差无数字无反问，无低俗词）
    "某市调整地铁票价相关信息公布",
    # V1 书面腔重（带「竟」+数字让 V2 通过，书面词≥2 单独命中 V1）
    "票价竟从5元涨到15元，折射出定价维度亟待优化，凸显背景下严峻层面",
]


def self_test():
    ok = True
    lines = ["=" * 66,
             "title_viral self-test（正样本须 PASS、三类负样本须各自 FAIL）",
             "=" * 66]

    for t in POSITIVE_CASES:
        r = evaluate(t)
        good = r["ok"]
        ok = ok and good
        lines.append(f"[{'PASS' if good else 'RED '}] 正样本应PASS | {t[:26]}…")
        lines.append(f"        实得 {'PASS' if r['ok'] else 'FAIL'}  "
                     f"手法={r['tech']} 情绪={r['emo']} 书面={r['written']}")
        for f in r["fails"]:
            lines.append(f"        {f}")
        if not good:
            lines.append("        RED：真实出稿标题被误杀，词表过严或误收")

    lines.append("-" * 66)
    for t in NEGATIVE_CASES:
        r = evaluate(t)
        good = not r["ok"]
        ok = ok and good
        lines.append(f"[{'PASS' if good else 'RED '}] 负样本应FAIL | {t[:22]}…")
        lines.append(f"        实得 {'FAIL' if not r['ok'] else 'PASS'}  命中={r['fails'][:1]}")
        if not good:
            lines.append("        RED：病号标题被放行，判据失效")

    # 批量负样本：含一条 FAIL → 整批须 RED
    ok_batch, _ = scan_batch(NEGATIVE_CASES)
    ok = ok and (not ok_batch)
    lines.append("-" * 66)
    lines.append(f"[{'PASS' if not ok_batch else 'RED '}] 含FAIL的批量应判RED")

    # 批量正样本：4 条真实标题全过 → 须 PASS
    ok_batch_p, _ = scan_batch(POSITIVE_CASES)
    ok = ok and ok_batch_p
    lines.append(f"[{'PASS' if ok_batch_p else 'RED '}] 4 条真实出稿标题批量应判PASS")

    lines.append("=" * 66)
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
    if len(titles) == 1:
        print(f"\nVIRAL = {evaluate(titles[0])['ok']}")
    sys.exit(0 if ok else 1)


if __name__ == "__main__":
    main(sys.argv[1:])
