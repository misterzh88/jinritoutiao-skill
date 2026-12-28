# -*- coding: utf-8 -*-
"""
hook_gate.py — 点击欲望闸（2026-11-21 建立，用户永久要求）

为什么这个脚本必须独立存在
================================================================================
2026-11-21 用户反馈：三篇已过 `ctr_gate.py` 全闸的标题，展现与点击率仍不合格，
「不能让人看了标题就想点击」。

回测这批标题的过闸原因，暴露的是判据方向错了，不是词表不全：

  标题 A  她傻眼了：口袋里翻出的玻璃球，竟是半年前塞的熟鸡蛋
          ctr_gate 给 23/35，首字唤醒 5 星（命中「傻眼」）、情绪强度 5 星。
          真实问题：答案已在标题给完（竟然是半年前塞的熟鸡蛋），读者读完即完成消费。

  标题 B  他4岁走丢竟已48小时，奶奶在屋后干活，他推门朝水库走去
          ctr_gate 给 30/35，具体性 5 星、后果闭环 5 星、情绪强度 5 星。
          真实问题：三个分句全在描述过程，且「他推门朝水库走去」把去向说了，
          读者没有必须点开的缺口。

  标题 C  她傻眼：1200的冰箱付成12000，店主当晚就注销跑路
          ctr_gate 给 27/35，具体性 5 星、后果闭环 5 星。
          真实问题：结局完整闭合（付错 + 跑路），读完不需要点。

三者的共性：**都满足「有料」，都不满足「非点不可」**。现有闸门全部只查前者。

--------------------------------------------------------------------------------
四条新判据（与 ctr_gate 七维、结构缺陷闸正交，不重复计分）
--------------------------------------------------------------------------------
  H1 谜底已揭（硬否决）  标题把答案交代完，读者读完即完成消费。
                        这是致命伤，命中即 FAIL，不参与三闸计数。
  H2 情绪代判            用「傻眼／扎心／破防／绝了」替读者下结论。
                        属于判据反向：这些词是作者的评价，不是读者的事实。
                        真人写法是把事实摆出来，让读者自己傻眼。
                        注意与「坑！」「卧槽」区分：短感叹是唤起注意，不是代判。
  H3 三闸至少过两条      G1 有谜（必须点开才能解答的问题）
                        G2 有反常（一个不合常理的事实）
                        G3 有关我（把读者拉进现场）
                        三选二是正向门槛，不搞扣分制。爆款靠单点极致，
                        不许靠「哪条都不算错」的平庸标题蒙混过关。
  H4 首段反常锚点        前 10 字是否给出「不合常理」的具体事实。
                        前 10 字全是常态陈述（走丢了／付错了／傻眼了），
                        信息流半秒内拦不住拇指。此项为加分项，不单独否决。

为什么必须是独立脚本而不是往 ctr_gate 里加
--------------------------------------------------------------------------------
1. ctr_gate.py 已 790 行，七维 / 结构 / 长度 / 时间窗四类职责混在一起。
2. 点击欲望与「有没有料」是两个方向的判据，混在一个总分里必然互相稀释：
   实测「傻眼」一词同时喂饱了首字唤醒与情绪强度两维，总分被抬到 23~30 分。
3. 独立脚本能被单独调用、单独自检、单独报错，换任何大模型结论一致。

用法
================================================================================
  python hook_gate.py "标题1" ["标题2" ...]     # 逐条 + 批量判定
  python hook_gate.py --selftest                # 断言必须能红也能绿
退出码
  0  全部达标
  1  存在未达标项（含任一条谜底已揭、或三闸不足两条）
"""

import re
import sys

# ============================================================================
# H1 谜底已揭：标题把答案给完了，读者读完即完成消费
# ============================================================================
# 判断「答案落在名词上」：结尾出现「竟是／原来是／是 + ……的 + 物件」结构，
# 读者读完已经知道那东西是什么，不需要点开。
# 正例（须命中）：竟是半年前塞的熟鸡蛋 / 原来是邻居家的猫
# 反例（不得命中）：6天后家被搬空 / 居然是他用胶带缠车头挣走19万
#   ——后者虽含「是他」，但落点是「挣走19万」这个后果动作，不是物件定义
ANSWER_TAIL_RE = re.compile(
    r"(?:竟是|原来是|竟然是|原来是|居然就是|就是|不过是|只是)"
    r"[^，。！？、：:]{0,12}的([^，。！？、：:]{1,8})$"
)

# 强闭合：结尾分句把「谁 + 做了什么 + 结果」全交代完，且无任何疑问与留白。
# 只在同时出现以下两组词时判定，避免误伤「把过程讲清但仍留疑」的标题。
CLOSURE_RESULT = ["注销", "跑路", "搬空", "追回", "判了", "获刑", "刑拘", "行拘",
                  "被拘", "落网", "赔了", "退回", "全断了", "没了", "清零", "上锁"]
# 显式疑问：只要出现，就说明作者有意留了问题，一律不判「谜底已揭」
OPEN_ANY = ["？", "?", "…", "怎么", "为什么", "凭什么", "到底", "谁", "多大", "几个",
            "还能", "会不会", "是不是", "要不要", "值不值", "能不能", "有没有", "哪来"]
# 疑问句收尾（2026-11-21 补，来自真实误杀现场）：
# 「1200冰箱付成12000，店主注销跑路，这钱你能要回吗」被判「结局完整闭合」，
# 但结尾明明是反问句，读者必须点开才知道能不能要回。
# 原词表只有「还能/能不能」这类显式疑问词，漏了「吗/呢」收尾这种最常见的中文反问形态。
OPEN_TAIL_RE = re.compile(r"(?:吗|呢)\s*[？?]?\s*$")


def check_answer_revealed(title):
    """H1 谜底已揭。返回 (是否命中, 说明)。命中即硬否决。

    两种命中方式，都必须满足「读者读完确实没有疑问了」这个前提：

    a. 答案落在物件上（竟是…的熟鸡蛋 / 原来是…的猫）
       读者已经知道那东西是什么，好奇心被填满。

    b. 结局完整闭合且全篇零疑问、零反常。
       **关键限定（2026-11-21 加，来自真实爆款误杀现场）**：只有当「结局」是这条标题
       唯一的信息时才成立。反例「监控实拍凌晨3点，他把26万转给陌生女人，6天后家被搬空」
       结尾有「搬空」命中闭合词，但读者真正的疑问是「为什么把 26 万转给陌生女人」，
       结局不是钩子。故凡另有钩子（极端量级/反常语气词）在位，不判 H1。
    """
    m = ANSWER_TAIL_RE.search(title)
    if m:
        return True, f"谜底已揭：结尾「{m.group(0)}」把答案落在物件上，读者读完即完成消费，没有点开的理由"
    if any(w in title for w in CLOSURE_RESULT) and not any(w in title for w in OPEN_ANY):
        # 疑问句收尾同样算「留了问题」，不判谜底已揭
        if OPEN_TAIL_RE.search(title):
            return False, ""
        other_hook = (
            bool(ANOMALY_BIG_RE.findall(title))
            or bool(ANOMALY_HIGHFREQ_RE.findall(title))
            or any(w in title for w in ("竟", "居然", "偏偏", "离奇", "诡异", "蹊跷"))
        )
        if other_hook:
            return False, ""
        clauses = [c for c in re.split(r"[，,、！!？?：:；;]", title) if c.strip()]
        if len(clauses) >= 2:
            return True, "结局完整闭合：起承转合在标题内走完，且无任何疑问、无反常钩子，读者不必点开"
    return False, ""


# ============================================================================
# H2 情绪代判：用作者的评语替代读者的判断
# ============================================================================
# 只收「描述读者反应」的词。这类词在标题里出现，等于作者替读者宣布结论。
# 明确不收：坑／卧槽／我去／绝了（单字或短感叹，是唤起注意，不是宣布结论）
VERDICT_WORDS = [
    "傻眼", "傻眼了", "看傻", "看傻了", "扎心", "扎心了", "破防", "破防了",
    "笑不活", "太离谱", "真离谱", "离谱到", "没想到吧", "惊呆", "惊呆了",
    "吓一跳", "崩溃了", "欲哭无泪", "大写的心疼",
]
# 开篇代判：前 8 字出现代判词，等于一上来就替读者下结论
VERDICT_HEAD_CHARS = 8
# 短感叹白名单：出现在首字时不算代判（唤起注意的正当用法）
INTERJECTION_OK = ["坑", "卧槽", "我去", "唉", "服了", "绝"]


def check_author_verdict(title):
    """H2 情绪代判。返回 (是否命中, 命中词列表, 说明)。"""
    hits = [w for w in VERDICT_WORDS if w in title]
    if not hits:
        return False, [], ""
    head = title[:VERDICT_HEAD_CHARS]
    head_hits = [w for w in VERDICT_WORDS if w in head]
    # 首字是合法短感叹且该感叹不是代判词本身 → 放行（如「坑！她傻眼…」仍算代判，因含傻眼）
    if head_hits:
        return True, head_hits, (
            f"情绪代判：前 {VERDICT_HEAD_CHARS} 字用「{'/'.join(head_hits)}」"
            "替读者下结论。应改为把事实摆出来，让读者自己产生这个反应"
        )
    if len(hits) >= 2:
        return True, hits, f"情绪代判：全篇出现 {len(hits)} 处作者评语「{'/'.join(hits)}」，情绪被喊完了"
    return False, hits, ""


# ============================================================================
# H3 三闸：有谜 / 有反常 / 有关我（三选二）
# ============================================================================
# G1 有谜：标题留下一个必须点开才能解答的问题
GAP_STRONG = [
    "为什么", "凭什么", "怎么会", "到底", "究竟", "怎么做到", "哪来的", "谁给",
    "谁干", "谁递", "什么来头", "怎么回事", "为何", "还能", "会不会", "是不是",
    "要不要", "值不值", "能不能", "有没有", "还会",
    # 2026-11-21 补：方位/去向类疑问。走失案标准问法是「他去哪了」「人往哪去了」，
    # 原词表只有「哪来的」，把最自然的一句谜面判掉了。
    "去哪", "往哪", "在哪", "到了哪", "哪去了", "人在哪",
]
# 疑问句尾：以「吗/呢/么」收尾或句中带问号，是最直接的谜面，单条即成立
GAP_QUESTION_RE = re.compile(r"(?:吗|呢)[？?]?$|[？?]")
# 弱信号只收「真的会让人想知道下文」的说法。
# 明确剔除「竟/居然」这类纯语气词（它们只说明有反常，不构成疑问，归 G2），
# 也剔除「走去/去了」这类方向动词（只说明去了哪，不构成未解之谜）。
GAP_WEAK = [
    "偏偏", "反而", "原来", "结果", "没想到", "不料", "却",
    "？", "?", "…", "还在", "至今", "没找到", "没回来", "还没", "不见了",
    "不见了踪影", "再没", "一直没",
]
# 否定式悬念：没＋动作/状态，天然构成「为什么没有」的疑问
# 「撞上200多次没赔过」「这东西没坏」都是这类，读者必然想问为什么
# 注意：「没坏」的「坏」是形容词，必须显式收入，否则「悖论反差」类标题会被漏判
GAP_NEGATION_RE = re.compile(
    r"没(?:赔|有|能|见|回来|找到|上|下|了|花|退|敢|人|坏|臭|烂|变|动|醒|吭声|反应|报警|还)"
)
# 反常语气词
ANOMALY_STRONG = [
    "竟", "居然", "偏偏", "反而", "没想到", "万万没想到", "离奇", "诡异", "蹊跷",
    "离谱", "魔幻", "反被", "倒赔", "白干", "一分没花", "倒贴",
]
# 物态反转：某物「不该是这样却成了这样」，是最强的一类反常
# 判据为「把 A 说成 B」的比喻结构，或「状态变得不可能」的动词
ANOMALY_STATE_RE = re.compile(
    r"(?:硬得|硬成|变成|成了|化成了|化成|变成像|跟.{1,6}一样|像.{1,6}一样"
    r"|敲得响|敲响|硬邦邦|硬如|堪比|居然能|竟然能)"
)
# 悖论式反差：违反常识的并存（没坏 / 还能吃 / 还能用 + 放了很久）
PARADOX_RE = re.compile(r"(?:没坏|还能吃|还能用|没臭|没烂|不臭).{0,8}(?:半年|一年|几个月|一个月)|"
                        r"(?:半年|一年|几个月|一个月).{0,8}(?:没坏|还能吃|还能用|没臭)")
# 极端量级：数字本身构成反常（26万转陌生人 / 200多次没赔过）
# 大额与超高频两类分开，因为「3次钻罐」这种小额高频同样反常，不能只认大数
ANOMALY_BIG_RE = re.compile(r"(?:[0-9]{2,}|[一二三四五六七八九十两]+)\s*(?:万|亿)")
ANOMALY_HIGHFREQ_RE = re.compile(
    r"(?:[0-9]+|[一二三四五六七八九十两]+)\s*(?:多|余|来)?\s*(?:次|倍|单|起|处|条|个)"
)
ANOMALY_LONGDUR_RE = re.compile(r"(?:[0-9]{2,}|[一二三四五六七八九十两]+)\s*(?:年|天|小时|个月)")
# 身份词：含泛指人物（陌生女人、大姐、老板等），身份错配判据要用它
IDENTITY_WORDS = ["老板", "老板娘", "店主", "车主", "司机", "奶奶", "爷爷", "老人",
                  "孩子", "女子", "男子", "大妈", "大爷", "丈夫", "妻子", "夫妻",
                  "工人", "民警", "医生", "老师", "校长", "保安", "保姆", "客服",
                  "陌生女人", "陌生人", "女人", "男人", "小伙", "姑娘", "大姐", "大哥",
                  "邻居", "顾客", "租客", "业主", "外卖员", "快递员", "乘客", "学生"]
MISMATCH_ACTIONS = ["注销", "跑路", "搬空", "拉黑", "删号", "卷走", "偷", "割", "拆",
                    "钻", "薅", "抛", "撒", "塞", "偷偷", "背着", "瞒着", "转给",
                    "塞给", "塞给他", "塞给她"]
# 后果落点：标题给出一个具体的损失或结果，与极端量级共现即构成反常
CONSEQUENCE_WORDS = ["搬空", "没了", "清零", "全没上来", "追不回", "拿不回", "白干",
                     "倒贴", "亏", "赔", "上锁", "断", "跑路", "注销", "失联",
                     # 2026-11-21 补：走失/搜救类的「后果落点」。
                     # 原词表全是消费维权类后果词，导致「走失48小时+抽干水库仍没找到」
                     # 这类真反常被判 G2 不成立——抽干整个水库还找不到人，本身就是反常。
                     "没找到", "找不到", "没回来", "没消息", "没踪影", "下落不明",
                     "没有下落", "仍失联", "还没找到", "一无所获"]
# G3 有关我：把读者拉进现场
# 「这类/这种」算弱代入（指向一类人）。只有当读者自己也在那一类里才成立，
# 故必须与具体事由同现（如「这类合同」「这种转账」），不能单靠一个「这种」。
STAKE_STRONG = ["你", "咱", "我们", "你家", "咱家", "多少人", "每家", "身边",
                "轮到你", "换成你", "下次", "你自己", "咱们", "你爸妈", "你孩子"]
STAKE_WEAK_RE = re.compile(r"(?:这类|这种|这样的|这一种)(?:合同|转账|付款|交易|病|人|事|套路|操作|坑)")


def check_gap(title):
    """G1 有谜。返回 (是否满足, 强信号, 天然谜面说明)。

    「有谜」的三种成立方式：
      a. 显式疑问（为什么/凭什么/到底/究竟/怎么）
      b. 至少 2 个真疑问弱信号（偏偏/反而/原来/结果/没想到/至今没找到）
      c. 天然谜面：极端数字 + 异常动作共现。
         「他把26万转给陌生女人」没有问号，但读者必然想问为什么；
         「17分钟里3次钻罐」同理。这类标题不需疑问词，谜面本身就是钩子。

    明确不算「有谜」（这三条是 2026-11-21 实测失败标题的病灶）：
      * 单纯反常语气词（竟/居然）——反常归 G2，不构成疑问
      * 方向动词（走去/去了/进了）——只说去向，读者已得到答案方向
      * 单个弱信号——一个「却」不足以形成疑问
    """
    strong = [w for w in GAP_STRONG if w in title]
    weak = [w for w in GAP_WEAK if w in title]
    neg = GAP_NEGATION_RE.findall(title)
    q = GAP_QUESTION_RE.search(title)
    if strong or len(weak) >= 2 or neg or q:
        why = ""
        if q:
            why = "疑问句收尾，读者必须点开才能得到答案"
        elif neg:
            why = f"否定式悬念「{neg[0]}」，读者必然想问为什么"
        return True, strong + neg, why

    # 天然谜面：极端数字 + 异常动作
    big = ANOMALY_BIG_RE.findall(title)
    highfreq = ANOMALY_HIGHFREQ_RE.findall(title)
    action = [w for w in MISMATCH_ACTIONS if w in title]
    extreme = big or highfreq
    if extreme and action:
        return True, [], f"天然谜面：极端量级「{extreme[0]}」配异常动作「{action[0]}」，读者必然想问为什么"
    return False, strong, ""


def check_anomaly(title):
    """G2 有反常。返回 (是否满足, 说明)。

    「反常」四种成立方式，任一成立即算：
      a. 反常语气词（竟/居然/偏偏/离奇）
      b. 大额或超高频数字（26万 / 200多次 / 400多单）
      c. 身份与行为错配 + 后果落点（陌生女人 + 转给；店主 + 跑路）
      d. 极端时长 + 后果（48小时… 需与后果词共现，防止单纯写「走丢48小时」也算）
    """
    strong = [w for w in ANOMALY_STRONG if w in title]
    state = ANOMALY_STATE_RE.findall(title)
    paradox = PARADOX_RE.findall(title)
    big = ANOMALY_BIG_RE.findall(title)
    highfreq = ANOMALY_HIGHFREQ_RE.findall(title)
    longdur = ANOMALY_LONGDUR_RE.findall(title)
    ident = [w for w in IDENTITY_WORDS if w in title]
    action = [w for w in MISMATCH_ACTIONS if w in title]
    conseq = [w for w in CONSEQUENCE_WORDS if w in title]

    mismatch = bool(ident and action and conseq)
    extreme_ok = bool(big) or bool(highfreq) or bool(longdur and conseq)
    ok = bool(strong) or bool(state) or bool(paradox) or extreme_ok or mismatch

    detail = []
    if strong:
        detail.append(f"反常词「{'/'.join(strong)}」")
    if state:
        detail.append(f"物态反转「{state[0]}」")
    if paradox:
        detail.append("悖论反差（放了很久却没坏）")
    if big:
        detail.append(f"大额「{'/'.join(big[:2])}」")
    if highfreq:
        detail.append(f"超高频「{'/'.join(highfreq[:2])}」")
    if longdur and conseq:
        detail.append(f"极端时长「{'/'.join(longdur[:2])}」")
    if mismatch:
        detail.append(f"身份行为错配「{ident[0]}+{action[0]}+{conseq[0]}」")
    return ok, "、".join(detail)


def check_stake(title):
    """G3 有关我。返回 (是否满足, 命中词)。"""
    hits = [w for w in STAKE_STRONG if w in title]
    weak = STAKE_WEAK_RE.search(title)
    if weak:
        hits.append(weak.group(0))
    return bool(hits), hits


def check_head_anomaly(title):
    """H4 首段反常锚点（加分项）。返回 (是否满足, 说明)。"""
    head = title[:10]
    strong = [w for w in ANOMALY_STRONG if w in head]
    nums = ANOMALY_BIG_RE.findall(head) + ANOMALY_HIGHFREQ_RE.findall(head)
    if strong or nums:
        return True, f"前 10 字已给出反常锚点「{(strong + nums)[0]}」"
    return False, "前 10 字全是常态陈述，信息流半秒内拦不住拇指"


# ============================================================================
# 主判定
# ============================================================================
def evaluate(title):
    """单条判定。返回 dict。

    判定顺序（顺序不可调）：
      1. H1 谜底已揭 → 直接 FAIL（硬否决，不比三闸）
      2. H3 三闸计数，<2 条 → FAIL
      3. H2 情绪代判 → 命中则 WARN（不否决，但批量过半须回改）
      4. H4 首段反常 → 仅提示
    """
    n = len(title)
    revealed, rev_why = check_answer_revealed(title)
    verdict_hit, verdict_words, verdict_why = check_author_verdict(title)
    gap_ok, gap_s, gap_why = check_gap(title)
    anom_ok, anom_why = check_anomaly(title)
    stake_ok, stake_hits = check_stake(title)
    head_ok, head_why = check_head_anomaly(title)

    gates = {"G1有谜": gap_ok, "G2有反常": anom_ok, "G3有关我": stake_ok}
    pass_cnt = sum(gates.values())
    ok = (not revealed) and pass_cnt >= 2

    fails, warns, notes = [], [], []
    if revealed:
        fails.append(rev_why)
    if pass_cnt < 2:
        missing = [k for k, v in gates.items() if not v]
        fails.append(
            f"三闸仅过 {pass_cnt}/3，缺「{'、'.join(missing)}」。"
            "爆款靠单点极致，三条里至少两条必须成立，否则就是「哪条都不算错」的平庸标题"
        )
    if verdict_hit:
        warns.append(verdict_why)
    if not head_ok:
        notes.append(head_why)

    return {
        "title": title, "len": n, "ok": ok,
        "gates": gates, "pass_cnt": pass_cnt,
        "revealed": revealed, "verdict_hit": verdict_hit, "verdict_words": verdict_words,
        "gap_strong": gap_s, "gap_why": gap_why, "anomaly": anom_why,
        "stake": stake_hits, "head_ok": head_ok,
        "fails": fails, "warns": warns, "notes": notes,
    }


def evaluate_batch(titles):
    """批量判定。返回 (ok, 报告行)。

    批量约束（任一不过判 RED）：
      1. 任一条谜底已揭 → RED（这是致命伤，一条都不许有）
      2. 三闸全过的条数须 ≥ ⌈n/2⌉
      3. 情绪代判命中的条数须 < ⌈n/2⌉（过半说明整批都在替读者下结论）
      4. 至少 1 条满足 G3 有关我（否则整批都是别人的事）
    """
    lines = ["=" * 66, f"点击欲望闸（{len(titles)} 条候选）", "=" * 66]
    rows = [evaluate(t) for t in titles]
    ok = True

    for i, r in enumerate(rows, 1):
        tag = "✅" if r["ok"] else "❌"
        g = "".join(f"{k[1]}{'✓' if v else '×'}" for k, v in r["gates"].items())
        lines.append(f"{i}. {tag} [{r['pass_cnt']}/3 {g}] {r['title']} ({r['len']}字)")
        if r["fails"]:
            for f in r["fails"]:
                lines.append(f"     ❌ {f}")
        if r["warns"]:
            for w in r["warns"]:
                lines.append(f"     ⚠️  {w}")
        if r["notes"]:
            for x in r["notes"]:
                lines.append(f"     · {x}")

    lines.append("-" * 66)
    revealed_cnt = sum(1 for r in rows if r["revealed"])
    full_cnt = sum(1 for r in rows if r["ok"])
    verdict_cnt = sum(1 for r in rows if r["verdict_hit"])
    stake_cnt = sum(1 for r in rows if r["gates"]["G3有关我"])
    need_full = max(1, (len(rows) + 1) // 2)
    need_verdict_under = max(1, (len(rows) + 1) // 2)

    if revealed_cnt:
        ok = False
        lines.append(f"❌ 谜底已揭 {revealed_cnt} 条（一条都不许有，答案是标题唯一硬否决项）")
        for r in rows:
            if r["revealed"]:
                lines.append(f"     - {r['title']}")
    else:
        lines.append("✅ 无谜底已揭：没有一条把答案讲完")

    if full_cnt < need_full:
        ok = False
        lines.append(f"❌ 三闸达标不足：仅 {full_cnt} 条过两条闸，至少需 {need_full} 条")
    else:
        lines.append(f"✅ 三闸达标：{full_cnt}/{len(rows)} 条过闸（需 ≥{need_full}）")

    if verdict_cnt >= need_verdict_under:
        ok = False
        lines.append(f"❌ 情绪代判过半：{verdict_cnt} 条（{need_verdict_under} 条起即整批都在替读者下结论）")
    else:
        lines.append(f"✅ 情绪代判可控：{verdict_cnt} 条命中（须 <{need_verdict_under}）")

    if stake_cnt < 1:
        ok = False
        lines.append("❌ 全批都是别人的事：无一条把读者拉进现场（G3 有关我）")
    else:
        lines.append(f"✅ 读者代入：{stake_cnt} 条含你/咱/这类人（需 ≥1）")

    lines.append("=" * 66)
    lines.append(f"HOOK_VERDICT = {'PASS' if ok else 'RED'}")
    if not ok:
        lines.append("RED=标题没有让人想点的理由，回步骤 3 重拟，不许带病进正文。")
    return ok, lines


def fmt_report(r):
    lines = [f"标题：{r['title']}  ({r['len']} 字)", "点击欲望判据："]
    for k, v in r["gates"].items():
        lines.append(f"  {'✅' if v else '❌'}  {k}")
    lines.append(f"  谜底已揭：{'是 ← 硬否决' if r['revealed'] else '否'}")
    lines.append(f"  情绪代判：{'是 ' + '/'.join(r['verdict_words']) if r['verdict_hit'] else '否'}")
    lines.append(f"  首段反常：{'有' if r['head_ok'] else '无'}")
    if r["gap_strong"]:
        lines.append(f"    谜面强信号：{'/'.join(r['gap_strong'])}")
    if r["gap_why"]:
        lines.append(f"    {r['gap_why']}")
    if r["anomaly"]:
        lines.append(f"    反常依据：{r['anomaly']}")
    if r["stake"]:
        lines.append(f"    代入词：{'/'.join(r['stake'])}")
    lines.append(f"  判定：{'✅ 有让人想点的理由' if r['ok'] else '❌ 没有让人想点的理由'}")
    return "\n".join(lines)


# ============================================================================
# 自检：断言必须能红也能绿
# ============================================================================
# 负样本来自 2026-11-21 用户反馈的三条已发布标题（过 ctr_gate 全闸但点击不合格）
NEGATIVE_CASES = [
    ("她傻眼了：口袋里翻出的玻璃球，竟是半年前塞的熟鸡蛋",
     "答案已在标题给完（竟是半年前塞的熟鸡蛋），读者读完即完成消费"),
    ("他4岁走丢竟已48小时，奶奶在屋后干活，他推门朝水库走去",
     "三句全在讲过程，且去向已说（朝水库走去），没有必须点开的缺口"),
    ("她傻眼：1200的冰箱付成12000，店主当晚就注销跑路",
     "结局完整闭合（付错+跑路），零疑问，读完不必点"),
]
# 正样本来自真实高 CTR 标题（references/标题-桥接.md 与 LENGTH_CASES 收录）
POSITIVE_CASES = [
    ("监控实拍凌晨3点，他把26万转给陌生女人，6天后家被搬空",
     "有谜（为什么转）+ 有反常（26万转陌生人）"),
    ("坑！车主撞上200多次没赔过？居然是他用胶带缠车头挣走19万",
     "有谜（为什么没赔过）+ 有反常（撞200多次还挣钱）"),
    ("居然！老板娘17分钟里3次钻罐，丈夫和司机跟着下去也全没上来",
     "有谜（钻罐干什么）+ 有反常（3人全没上来）"),
]
# 谜底已揭单点负样本：必须单独命中 H1，不受三闸影响
REVEAL_CASES = [
    "她翻出玻璃球，那竟是半年前塞的熟鸡蛋",
    "他找了三天的东西，原来是邻居家的猫",
]
# H1 反例（不得命中）：结局闭合 + 疑问句收尾，读者还要点开才知道答案。
# 2026-11-21 补：原判据漏「吗/呢」收尾，把 A21 改稿「这钱你能要回吗」误判为谜底已揭。
REVEAL_NOT_CASES = [
    "1200冰箱付成12000，店主注销跑路，这钱你能要回吗",
    "她付成12000，店主当晚注销账号，还能要回来吗",
]
# 情绪代判单点正样本：必须命中 H2
VERDICT_CASES = [
    "她傻眼了：1200的冰箱付成12000",
    "这事真离谱，她把车停在了警车顶上",
]
# G1 谜面三类各一条单点正样本（2026-11-21 补：三类判据都须单独能命中）
GAP_CASES = [
    ("她掏出来硬得像玻璃球，专家却说这东西没坏", "否定式悬念"),
    ("这钱还能要回吗", "疑问句收尾"),
    ("他为什么把26万转给陌生女人", "显式疑问词"),
]
# G2 反常四类各一条单点正样本
ANOMALY_CASES = [
    ("她把熟鸡蛋忘裤兜半年，掏出来硬得像玻璃球", "物态反转"),
    ("熟鸡蛋放了半年却还能吃，专家说没坏", "悖论反差"),
    ("他把26万转给陌生女人", "大额"),
    ("车主撞上200多次没赔过", "超高频"),
]


def selftest():
    ok = True
    lines = ["=" * 66, "hook_gate self-test（断言必须能红：负样本判FAIL、正样本判PASS）", "=" * 66]

    for t, why in NEGATIVE_CASES:
        r = evaluate(t)
        good = not r["ok"]
        ok = ok and good
        lines.append(f"[{'PASS' if good else 'RED '}] 负样本应判FAIL | {why}")
        lines.append(f"        {t[:26]}…")
        lines.append(f"        实得 {'PASS' if r['ok'] else 'FAIL'}  三闸 {r['pass_cnt']}/3  谜底已揭={r['revealed']}")

    lines.append("-" * 66)
    for t, why in POSITIVE_CASES:
        r = evaluate(t)
        good = r["ok"]
        ok = ok and good
        lines.append(f"[{'PASS' if good else 'RED '}] 正样本应判PASS | {why}")
        lines.append(f"        {t[:26]}…")
        lines.append(f"        实得 {'PASS' if r['ok'] else 'FAIL'}  三闸 {r['pass_cnt']}/3")

    lines.append("-" * 66)
    for t in REVEAL_CASES:
        r = evaluate(t)
        good = r["revealed"]
        ok = ok and good
        lines.append(f"[{'PASS' if good else 'RED '}] 谜底已揭须单独命中 | {t[:22]}…")
        if not good:
            lines.append("          RED：答案讲完了却没查出，H1 正则失效")

    lines.append("-" * 66)
    for t in REVEAL_NOT_CASES:
        r = evaluate(t)
        good = not r["revealed"]
        ok = ok and good
        lines.append(f"[{'PASS' if good else 'RED '}] 疑问收尾不得判谜底已揭 | {t[:22]}…")
        if not good:
            lines.append("          RED：末尾明明是反问句，却判成了谜底已揭（OPEN_TAIL_RE 失效）")

    lines.append("-" * 66)
    for t in VERDICT_CASES:
        r = evaluate(t)
        good = r["verdict_hit"]
        ok = ok and good
        lines.append(f"[{'PASS' if good else 'RED '}] 情绪代判须单独命中 | {t[:22]}…")
        if not good:
            lines.append("          RED：作者评语没查出，H2 词表失效")

    # 批量负样本：三条全是谜底已揭 / 三闸不足，批量须判 RED
    ok_batch, _ = evaluate_batch([c[0] for c in NEGATIVE_CASES])
    ok = ok and (not ok_batch)
    lines.append("-" * 66)
    lines.append(f"[{'PASS' if not ok_batch else 'RED '}] 三条失败标题批量应判RED")
    if ok_batch:
        lines.append("          RED：整批不合格却判通过，批量约束未生效")

    # G1 谜面三类须各自能单独命中（防「只认问号」或「只认否定」的单一判据）
    for t, why in GAP_CASES:
        g_ok, _, _ = check_gap(t)
        ok = ok and g_ok
        lines.append(f"[{'PASS' if g_ok else 'RED '}] G1 谜面须命中（{why}）| {t[:24]}…")
        if not g_ok:
            lines.append("          RED：该类谜面查不出，G1 判据有盲区")

    # G2 反常四类须各自能单独命中
    for t, why in ANOMALY_CASES:
        a_ok, _ = check_anomaly(t)
        ok = ok and a_ok
        lines.append(f"[{'PASS' if a_ok else 'RED '}] G2 反常须命中（{why}）| {t[:24]}…")
        if not a_ok:
            lines.append("          RED：该类反常查不出，G2 判据有盲区")

    lines.append("=" * 66)
    lines.append(f"ALL_PASS = {ok}")
    if not ok:
        lines.append("RED=断言失败：钩子闸误判，须校准词表或正则。")
    print("\n".join(lines))
    return ok


def main(argv):
    if "--selftest" in argv or "--self-test" in argv:
        sys.exit(0 if selftest() else 1)
    titles = [a for a in argv if not a.startswith("--")]
    if not titles:
        print(__doc__)
        sys.exit(0)
    batch_ok = None
    if len(titles) >= 2:
        batch_ok, batch_lines = evaluate_batch(titles)
        print("\n".join(batch_lines))
        print()
    for t in titles:
        print(fmt_report(evaluate(t)))
        print()
    if batch_ok is False:
        sys.exit(1)
    if len(titles) == 1 and not evaluate(titles[0])["ok"]:
        sys.exit(1)


if __name__ == "__main__":
    main(sys.argv[1:])
