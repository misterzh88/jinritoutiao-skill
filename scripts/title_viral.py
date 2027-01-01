#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""title_viral.py — 标题口语化·流量型闸（2026-11-25 新增；2027-01-01 升级：合规标题党边界 + 钩子硬闸 + 反模板 / 去 AI 腔）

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

2027-01-01 用户反馈「标题太规矩、AI 味重」后升级为五判据
================================================================================
  病根不在词表缺词，在「标题写法模板化」：五条候选全是「事实陈述 + 你敢吗 / 你舍得吗 /
  你咋看」同一副骨架，字面合规却一眼假。同时把「平台允许的标题党」与「平台红线」分层：
    · 平台允许（今日头条内容审核规范 / 社区规范 明示不纳入标题党）：
      正常设问反问修辞、真实罕见事件用词强烈、悬念留白（留原因 / 后果 / 细节，
      但标题须亮出「谁 + 做了啥」核心事实）。
    · 平台红线（信用分 2026-05-28 标题党三档：严重 70 / 标题党 20 / 轻微 10）：
      夸张式（震惊 / 惊爆 / 传疯 / 吓掉半条命 / 全世界 / 99% / 根治）、
      隐藏关键性信息制造空壳悬念、强迫式（不转不是 / 速看 / 必看）、
      题文不符、无中生有、歧义、滥用标点。
    · 平台降权（2025Q2 实测）：震惊体、竟然体等疲劳词流量权重下调约 30%。

五类判据（与三闸正交，不重复计分）
================================================================================
  V1 反书面腔 / 去 AI 腔   命中「书面 / 通稿 / AI 腔」词越多越像 AI。
                          书面词 ≥2 处 → FAIL；1 处且无白话词 → FAIL；1 处有白话 → WARN。
  V2 流量手法             反差反转 / 疑问设问 / 悬念异常 / 惊叹冲突 / 数字锚点 /
                          代价利害 / 身份错配 / 时间画面，八类至少命中一类。
                          全 0 → FAIL（标题太平，没东西拦拇指）。
  V3 高唤醒情绪 + 钩子    情绪词（兴奋 / 愤怒 / 感动 + 痛痒爽）全 0 → WARN（不够猛）。
                          钩子三闸（G1 缺口 / G2 反常 / G3 关我利害）全 0 → FAIL
                          （有热闹没钩子，读者没有必须点开的理由）。
  V4 低俗欺骗红线         平台点名夸张词 + 欺骗型硬标题党（震惊 / 惊爆 / 传疯 /
                          吓掉半条命 / 不转不是 / 官方承认 / 内幕曝光 / 必看速看 /
                          全世界 / 99% / 根治 …）命中任一 → FAIL。
                          边界：真实事件用「死 / 伤 / 炸 / 拘 / 判」等陈述事实不算红线，
                          红线只收「夸大感受 / 无依据范围 / 欺骗承诺」。
  V5 反模板 / 批内同质    单条：模板问句收尾（你敢吗 / 你舍得吗 / 你咋看 / 换成你 /
                          你身边有 / 你算过 …）记 WARN，不否决。
                          批量（≥3 条）：① 同批 ≥2 条共用同一模板族 → FAIL；
                          ② 问句收尾条数 ≥开方(0.8n) → FAIL（整批一个句式）；
                          ③ 收尾 6 字去重 <min(3, n) → FAIL（收尾撞车）。

判定顺序（evaluate）
================================================================================
  1. V4 低俗欺骗红线 → 命中直接 FAIL（硬否决，不比手法）
  2. V2 流量手法 → 八类全 0 → FAIL
  3. V3 钩子 → G1/G2/G3 全 0 → FAIL；情绪词全 0 → WARN
  4. V1 书面腔 → 书面 ≥2 或（书面 1 且无白话）→ FAIL，否则 WARN
  5. V5 单条模板收尾 → WARN
  任一 FAIL 即本条不过；批量再加 V5 三条批检，任一命中即整批 RED，回步骤 3 重拟。

用法
================================================================================
  python title_viral.py "标题1" "标题2" ...
  python title_viral.py --selftest
退出码
  0  全部达标（无 FAIL；WARN 不否决）
  1  存在 FAIL（低俗欺骗 / 无流量抓手 / 无钩子 / 书面腔重 / 批内模板撞车）
  2  自检失败
"""
import math
import re
import sys

# ---------------------------------------------------------------------------
# V1 反书面腔 / 去 AI 腔
# 书面 / 官方 / 论文 / 通稿 / AI 腔：标题里出现就是「文绉绉、像 AI」。每条都是
# 正式文体或 AI 生成高频、口语标题几乎不用的词。命中 ≥2 即判 FAIL，命中 1 且
# 全篇无白话词也 FAIL。
# ---------------------------------------------------------------------------
WRITTEN_STYLE = [
    "综上所述", "总而言之", "由此可见", "值得注意的是", "不可或缺", "至关重要",
    "具有重要意义", "彰显", "折射", "凸显", "亟待", "聚焦", "维度", "层面",
    "背景下", "深刻", "严峻", "启示", "映射", "赋能", "闭环", "抓手", "打法",
    "生态", "链路", "意味着", "反映出", "表明", "综合来看",
    # 2027-01-01 去 AI 腔 / 通稿腔扩充
    "值得关注", "引发热议", "引发关注", "引发网友", "网友们", "网友纷纷表示",
    "纷纷", "直呼", "令人唏嘘", "令人深思", "令人震惊", "令人发指", "令人感慨",
    "堪称", "不得不说", "一文看懂", "一文读懂", "盘点", "速览", "梳理",
    "值得一提", "此外", "与此同时", "不容忽视", "发人深省", "耐人寻味",
    "评论区炸了", "彻底火了", "刷屏了", "爆上热搜",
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
# V2 流量手法（反差 / 反转 / 疑问 / 设问 / 悬念 / 异常 / 惊叹 / 冲突 / 数字 /
# 代价利害 / 身份错配 / 时间画面）至少命中一类，0 类即 FAIL。
# ---------------------------------------------------------------------------
TECHNIQUE_GROUPS = {
    "反差反转": ["反转", "反差", "打脸", "翻车", "塌房", "竟然", "居然",
               "偏偏", "反而", "却", "结果", "没想到", "万万", "偏把", "偏要"],
    "疑问设问": ["？", "?", "为啥", "怎么", "为什么", "凭什么", "到底",
               "难道", "咋", "哪来", "吗", "呢"],
    "悬念异常": ["竟", "居然", "诡异", "离奇", "蹊跷", "内幕", "曝光", "起底",
               "秘密", "真相", "背后", "魔"],
    "惊叹冲突": ["！", "!", "爆", "疯", "炸", "冲", "撕", "吵", "对骂",
               "冲突", "崩", "塌", "翻"],
    # 数字单列：用正则判，任何阿拉伯或中文数字都算「有数字锚点」
}
NUM_RE = re.compile(r"[0-9]|[一二三四五六七八九十百千万亿两]+")
# 代价利害（钱 / 罚 / 伤 / 判 / 亏 / 时间成本）
COST_RE = re.compile(
    r"(赔|罚|拘|判|亏|白干|多掏|被坑|被罚|被拘|判了|退钱|血亏|伤|死|炸|"
    r"掏|刷|付|扣|省|赚|丢|[0-9一二三四五六七八九十百千万]+(元|块|万|千|斤|天|年|个月|岁|单|次|分钟|小时|公里))"
)
# 身份错配（身份词 + 反常动作共现）
IDENTITY_WORDS = ["老板", "老板娘", "店主", "司机", "车主", "保安", "老人", "老太",
                  "奶奶", "爷爷", "孩子", "学生", "医生", "老师", "警察", "月嫂",
                  "环卫", "骑手", "外卖", "租客", "房东", "夫妻", "女孩", "小伙",
                  "男子", "女子", "顾客", "游客", "邻居", "工人"]
MISMATCH_ACTIONS = ["摔", "扔", "砸", "骂", "抢", "偷", "跑路", "注销", "捐", "送",
                    "转", "打", "卷走", "撕", "踹", "哭", "下跪", "搬空", "塞",
                    "拦", "堵", "锁", "拆", "割", "抛"]
# 时间 / 画面锚点
TIME_CUES = ["凌晨", "深夜", "半夜", "当晚", "当天", "第二天", "早上", "清晨", "刚刚",
             "不到", "整整", "半年", "当场", "监控", "拍下", "镜头", "画面"]


def technique_hit(title):
    """返回命中的手法类名列表。"""
    hit = []
    for name, words in TECHNIQUE_GROUPS.items():
        if any(w in title for w in words):
            hit.append(name)
    if NUM_RE.search(title):
        hit.append("数字锚点")
    if COST_RE.search(title):
        hit.append("代价利害")
    if any(w in title for w in IDENTITY_WORDS) and any(w in title for w in MISMATCH_ACTIONS):
        hit.append("身份错配")
    if any(w in title for w in TIME_CUES):
        hit.append("时间画面")
    return hit


# ---------------------------------------------------------------------------
# V3 高唤醒情绪 + 钩子三闸（G1 缺口 / G2 反常 / G3 关我利害）
# 情绪全 0 只 WARN；钩子三闸全 0 判 FAIL（用户要求「要有钩子」）。
# 钩子口径与 hook_gate.py 对齐，但独立成表防单点失效。
# ---------------------------------------------------------------------------
EMOTION_HIGH = [
    # 愤怒/义愤
    "怒", "气", "气死", "气炸", "憋屈", "冤枉", "解气", "太坑", "太离谱",
    # 感动/心疼
    "哭", "心疼", "扎心", "破防", "委屈", "傻眼", "泪目", "感动",
    # 兴奋/爽点
    "爽", "馋", "馋哭", "疯", "炸", "惊", "逆天", "神", "绝了", "笑不活",
    # 高唤醒语气
    "离谱", "魔幻", "疯狂", "吓", "急疯", "急死",
]
# 名人效应 / 蹭热点（加分项，不计 FAIL，只计命中供报告）
HOT_WORDS = ["名人", "明星", "网红", "热搜", "刷屏", "全网", "疯传", "火出圈", "官方"]

HOOK_GAP = ["？", "?", "为什么", "为啥", "凭啥", "到底", "后来", "结果", "怎么",
            "咋", "谁", "多少", "多大", "几个", "敢吗", "敢信", "你敢", "你猜",
            "你算", "难道", "还能", "是不是", "会不会", "没拿回", "没了", "凭什么"]
HOOK_ANOMALY = ["竟", "居然", "偏偏", "反而", "却", "原来", "没想到", "反差",
                "反转", "硬是", "偏把", "偏要", "反倒", "不对劲", "离奇", "诡异"]
HOOK_STAKE = ["你", "咱", "我们", "你家", "咱家", "多少人", "每家", "身边",
              "轮到你", "换你", "多掏", "亏", "省", "赔", "罚", "白干", "自己"]


def hook_hit(title):
    """返回命中的钩子闸名列表：G1 缺口 / G2 反常 / G3 关我。"""
    hooks = []
    if any(w in title for w in HOOK_GAP):
        hooks.append("G1 缺口")
    if any(w in title for w in HOOK_ANOMALY):
        hooks.append("G2 反常")
    if any(w in title for w in HOOK_STAKE):
        hooks.append("G3 关我")
    return hooks


def emotion_hit(title):
    return [w for w in EMOTION_HIGH if w in title]


# ---------------------------------------------------------------------------
# V4 低俗欺骗红线 + 平台点名夸张词（命中任一即 FAIL）
# 来源：《今日头条社区规范》《头条号内容审核规范》标题夸张词（震惊 / 惊爆 /
# 传疯 / 吓掉半条命 / 全世界 / 99% / 根治 等）+ 信用分 2026-05-28 标题党三档。
# 边界：真实事件陈述「死 / 伤 / 炸 / 拘 / 判」是事实，不进本表；本表只收
# 「夸大感受 / 无依据范围 / 欺骗承诺 / 强迫诱导」。
# ---------------------------------------------------------------------------
DECEPTIVE_REDLINE = [
    # 平台点名夸张式（官方举例）
    "震惊", "惊爆", "传疯", "疯传", "吓掉半条命", "全世界", "99%", "所有人",
    "所有男人", "所有女人", "每个人", "没有一个人", "没一个人", "根治", "包治",
    "绝对有效", "绝对", "一招见效", "不得不看",
    # 欺骗型 / 强迫式标题党
    "吓尿", "吓死", "疯抢", "必看", "不看后悔", "不转不是", "不看会后悔",
    "速看", "赶紧看", "家人们", "谁懂啊", "太疯狂了", "炸裂", "秒杀", "史上最强",
    "全网首发", "官方承认", "内幕曝光", "惊天大", "出大事", "出人命",
    "出事了", "紧急通知", "重大突发", "立即转发", "跪了", "跪求",
    "疯了吧", "出格", "低俗",
]

# ---------------------------------------------------------------------------
# V5 反模板 / 反 AI 腔
# 模板问句尾（AI 与模板号最爱的收尾骨架）。单条命中只 WARN；同批撞族 ≥2 条
# → 整批 FAIL；同批问句收尾 ≥80% → 整批 FAIL；收尾 6 字去重 <3 种 → 整批 FAIL。
# ---------------------------------------------------------------------------
TEMPLATE_FAMILY = {
    "换你敢": ["换成你", "换你", "你敢吗", "你敢信", "你敢管吗", "你敢信吗",
             "你敢不敢", "你舍得吗", "你舍得"],
    "你咋看": ["你咋看", "你怎么看", "你怎么想", "你怎么看这事", "你咋看这"],
    "你身边": ["你身边有", "你见过吗"],
    "你算过": ["你算过"],
    "你也能": ["你能忍吗", "你会怎么做", "你支持吗", "你能不", "你会不会"],
    "谁负责": ["谁来管", "谁负责", "凭什么", "凭什么管"],
}


def template_hits(title):
    """返回命中的模板族名列表（去重）。"""
    hit = []
    tail = title[-16:]
    for fam, words in TEMPLATE_FAMILY.items():
        if any(w in tail for w in words):
            hit.append(fam)
    return hit


def _is_question_tail(title):
    t = title.rstrip()
    if t.endswith(("？", "?")):
        return True
    core = re.sub(r"[？?！!。;；，,\s]+$", "", t)
    return core.endswith(("吗", "呢"))


def _tail6(title):
    return re.sub(r"[^\w\u4e00-\u9fff]", "", title)[-6:]


def evaluate(title):
    """单条判定。返回 dict。判定顺序不可调：红线 > 手法 > 钩子 > 书面 > 模板提示。"""
    n = len(title)
    written = [w for w in dict.fromkeys(WRITTEN_STYLE) if w in title]
    plain = [w for w in PLAIN_WORDS if w in title]
    tech = technique_hit(title)
    emo = emotion_hit(title)
    hot = [w for w in HOT_WORDS if w in title]
    red = [w for w in DECEPTIVE_REDLINE if w in title]
    hooks = hook_hit(title)
    tpl = template_hits(title)

    fails, warns, notes = [], [], []

    # V4 低俗欺骗红线：硬否决
    if red:
        fails.append("V4 低俗欺骗红线：命中「" + "、".join(red) + "」，"
                     "属平台点名夸张词或欺骗型标题党，必须删掉重拟")

    # V2 流量手法：八类全 0 → FAIL
    if not tech:
        fails.append("V2 无流量抓手：反差/反转/疑问/设问/数字/代价/身份错配/时间画面"
                     "八类全未命中，标题太平，拦不住拇指")

    # V3 钩子：G1/G2/G3 全 0 → FAIL
    if not hooks:
        fails.append("V3 钩子缺位：提问缺口(G1)/反常反差(G2)/关我利害(G3)一条不占，"
                     "读者没有必须点开的理由。补疑问收尾、反差事实或「你/你家/多掏/亏」")

    # V1 反书面腔 / 去 AI 腔
    if len(written) >= WRITTEN_FAIL:
        fails.append(f"V1 书面/通稿/AI 腔重：命中 {len(written)} 处「{'/'.join(written[:4])}」，"
                     "像 AI 写的。换成口语白话（你看/说白了/压根/咋…）")
    elif len(written) == WRITTEN_WARN and not plain:
        fails.append(f"V1 书面腔无白话对冲：命中「{written[0]}」且全篇无口语白话词，"
                     "像 AI 写的。须补至少 1 个白话词（你看/说白了/压根/你…）")
    elif len(written) == WRITTEN_WARN:
        warns.append(f"V1 轻微书面/通稿腔：命中「{written[0]}」，虽已有白话词对冲，"
                     "建议再口语化一处")

    # V3 情绪火力：全 0 → WARN（不否决）
    if not emo:
        warns.append("V3 高唤醒情绪偏弱：未命中兴奋/愤怒/感动类情感词，"
                     "能过关但不够猛。建议加一个戳痛痒爽点的情绪词或名人/热点锚点")

    # V5 单条：模板问句收尾 → WARN
    if tpl:
        warns.append(f"V5 模板问句收尾：命中「{'/'.join(tpl)}」族。单条只提示，"
                     "同批两条同族即判整批撞车，建议换陈述尾或数字代价尾")

    # 名人/热点命中作加分记录（不影响判定）
    if hot:
        notes.append("热点/名人锚点：'/'".join(hot))

    ok = not fails
    return {
        "title": title, "len": n, "ok": ok,
        "written": written, "plain": plain,
        "tech": tech, "emo": emo, "hot": hot, "red": red,
        "hooks": hooks, "tpl": tpl,
        "fails": fails, "warns": warns, "notes": notes,
    }


def fmt_report(r):
    lines = [f"标题：{r['title']}  ({r['len']} 字)", "流量型判据："]
    lines.append(f"  {'✅' if r['ok'] else '❌'}  总判定")
    lines.append(f"  V1 书面/AI腔：命中 {len(r['written'])} 处{'/'.join(r['written'][:3]) or '（无）'}"
                 f"　白话词 {len(r['plain'])} 处")
    lines.append(f"  V2 流量手法：命中 {len(r['tech'])} 类（{'/'.join(r['tech']) or '无'}）")
    lines.append(f"  V3 钩子：{'/'.join(r['hooks']) or '（无，FAIL）'}"
                 f"　情绪：{'/'.join(r['emo'][:3]) or '（无）'}"
                 + (f"　热点锚点：{'/'.join(r['hot'])}" if r['hot'] else ""))
    lines.append(f"  V4 低俗欺骗：{'/'.join(r['red']) or '（无，合规）'}")
    lines.append(f"  V5 模板尾：{'/'.join(r['tpl']) or '（无）'}")
    for w in r["warns"]:
        lines.append(f"  ⚠️  {w}")
    for f in r["fails"]:
        lines.append(f"  ❌ {f}")
    return "\n".join(lines)


def scan_batch(titles):
    """批量判定。单条任一 FAIL 或批内模板撞车/句式单一/收尾雷同 → 整批 RED。"""
    lines = ["=" * 66, f"标题口语化·流量型闸（{len(titles)} 条）", "=" * 66]
    rows = [evaluate(t) for t in titles]
    fail_cnt = sum(1 for r in rows if not r["ok"])
    warn_cnt = sum(len(r["warns"]) for r in rows)
    for i, r in enumerate(rows, 1):
        tag = "✅" if r["ok"] else "❌"
        lines.append(f"{i}. {tag} [{len(r['tech'])}手法 {len(r['hooks'])}钩子 "
                     f"{len(r['emo'])}情] {r['title']} ({r['len']}字)")
        for f in r["fails"]:
            lines.append(f"     ❌ {f}")
        for w in r["warns"]:
            lines.append(f"     ⚠️  {w}")

    # ---- V5 批内同质（n ≥ 3 才判）----
    batch_fails = []
    n = len(titles)
    if n >= 3:
        fam_cnt = {}
        for r in rows:
            for f in r["tpl"]:
                fam_cnt[f] = fam_cnt.get(f, 0) + 1
        dup = {k: v for k, v in fam_cnt.items() if v >= 2}
        if dup:
            batch_fails.append("V5 模板撞车：同批 " + "、".join(
                f"「{k}」族×{v}" for k, v in dup.items()) + "，同一副问句骨架 ≥2 条，"
                "回步骤 3 换至少 1 条收尾（改陈述尾 / 数字代价尾 / 画面尾）")
        q_cnt = sum(1 for t in titles if _is_question_tail(t))
        if q_cnt >= math.ceil(0.8 * n):
            batch_fails.append(f"V5 句式单一：{q_cnt}/{n} 条问句收尾（≥80%），"
                               "整批一个骨架，至少 2 条改陈述句或感叹句收尾")
        tail_set = {_tail6(t) for t in titles}
        if len(tail_set) < min(3, n):
            batch_fails.append(f"V5 收尾雷同：最后 6 字去重后只有 {len(tail_set)} 种，"
                               "至少 3 种不同收尾")

    lines.append("-" * 66)
    for bf in batch_fails:
        lines.append(f"❌ {bf}")
    ok = (fail_cnt == 0) and (not batch_fails)
    if ok:
        lines.append(f"✅ 全部达标（{len(rows)} 条），WARN {warn_cnt} 项（不否决）")
    else:
        lines.append(f"❌ 单条 FAIL {fail_cnt} 条 / 批检 FAIL {len(batch_fails)} 条，"
                     "回步骤 3 重拟后重跑")
    lines.append("=" * 66)
    lines.append(f"VIRAL_VERDICT = {'PASS' if ok else 'RED'}")
    return ok, lines


# ---------------------------------------------------------------------------
# 自检：断言必须能红也能绿
# ---------------------------------------------------------------------------
# 正样本 = 已出稿真实标题（口语化 + 有钩子 + 不低俗），单条必须全 PASS
POSITIVE_CASES = [
    "她掏7.3万刷了对面9栋拒署名，偏偏基金没人批，你家门脸谁管",
    "你点的25元水鸟，老板拍着冰柜说冻的是豹猫，你敢信吗？",
    "发小抱孩子劝不回，他偏偏递了护照飞泰国，你身边有这样的吗",
    "打工人刷卡坐地铁，起乘偏从6缩到4公里，你算过到底亏多少吗",
    # V3 高唤醒：气炸/破防 + 竟 + 数字 + 反问，够猛且合规
    "气炸了！他花3万请的月嫂竟把孩子摔了，你看完能不破防吗",
]
# 批量正样本：3 条句式互异（1 问句 + 2 陈述），不得触发 V5 批检
POSITIVE_BATCH = [
    "她掏7.3万刷了对面9栋拒署名，偏偏基金没人批，你家门脸谁管",
    "发小抱孩子劝不回，他偏偏递了护照飞泰国，全家急疯了",
    "打工人刷卡坐地铁，起乘偏从6缩到4公里，每月多掏几十块",
]
# 负样本 = 病灶各一条，必须各自 FAIL（且命中的是「该判据」而非别的先拦）
NEGATIVE_CASES = [
    # V4 低俗欺骗红线（带手法与数字，让 V2 通过、单独验证 V4）
    "惊天！速看内幕曝光，官方承认了，3万起赔不转不是中国人",
    # V2 无流量抓手（太平白、无反差无数字无反问，无低俗词）
    "某市调整地铁票价相关信息公布",
    # V1 书面腔重（带「竟」+数字让 V2 通过，书面词≥2 单独命中 V1）
    "票价竟从5元涨到15元，折射出定价维度亟待优化，凸显背景下严峻层面",
    # V3 钩子缺位（有数字无缺口/反差/关我）
    "今年全市新增三处停车场",
]
# V5 批内模板撞车负样本：三条同族「换成你 / 你舍得」
TEMPLATE_CLASH_CASES = [
    "淄博夫妻3800斤苹果塞给女孩，后来没拿回一分，换成你敢吗",
    "71岁老太听见女厕动静冲进门，男子举起铁棍砸下，换成你敢管吗",
    "女孩双亲重病摆摊，淄博夫妻送完3800斤苹果，换你舍得吗？",
]


def self_test():
    ok = True
    lines = ["=" * 66,
             "title_viral self-test（正样本须 PASS、负样本须各自 FAIL、批检须能红能绿）",
             "=" * 66]

    for t in POSITIVE_CASES:
        r = evaluate(t)
        good = r["ok"]
        ok = ok and good
        lines.append(f"[{'PASS' if good else 'RED '}] 正样本应PASS | {t[:26]}…")
        lines.append(f"        实得 {'PASS' if r['ok'] else 'FAIL'}  "
                     f"手法={r['tech']} 钩子={r['hooks']} 情绪={r['emo']} 书面={r['written']}")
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

    # 批量正样本：句式互异 3 条 → 须 PASS
    ok_batch_p, _ = scan_batch(POSITIVE_BATCH)
    ok = ok and ok_batch_p
    lines.append(f"[{'PASS' if ok_batch_p else 'RED '}] 句式互异3条批量应判PASS")

    # 批量模板撞车：三条同族 → 须 RED（且单条各 PASS 仅 WARN）
    single_ok = all(evaluate(t)["ok"] for t in TEMPLATE_CLASH_CASES)
    ok_batch_c, _ = scan_batch(TEMPLATE_CLASH_CASES)
    clash_good = single_ok and (not ok_batch_c)
    ok = ok and clash_good
    lines.append(f"[{'PASS' if clash_good else 'RED '}] 模板撞车3条：单条PASS={single_ok} "
                 f"批量RED={not ok_batch_c}")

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
