#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""body_readability.py — 正文可读性闸（2026-11-20 新增）

为什么单独做一个闸
  标题侧的「读不懂」已有 title_readability.py 拦。正文侧此前完全没有对应闸：
  - selfcheck_viral.py 的 V5 查的是数字密度**下限**（≥0.5/百字），鼓励多塞数字；
  - selfcheck_images.py 查图与评论；
  - structure_scan.py 只查段末收束句（抽象概括），不查句子本身能不能读。
  结果是「越往后塞数字越容易过 V5」，句子被数字和从句塞满也无人拦。
  2026-11-20 实测三篇成品：超 45 字长句 20 句（A11）、单句 8 个数字（A6）、
  「死亡，3人。」这种数字悬空残句（A11），三道闸全绿照样进了稿。

四类病灶
  P 段落臃肿：手机屏 3-5 行约 80-120 字。>120 WARN，>200 FAIL。
  S 句子过长：单句 >60 字 WARN，>90 字 FAIL。引号内原话不改字，豁免。
  N 数字悬空：单句 ≥4 个数字（时间戳已折叠）WARN，读者记不住主证据。
  F 数字断尾：句末「，3人。」这类孤立数量短语，读者不知发生了什么。FAIL。

为什么引号内豁免
  guidelines 第27条与「评论是素材」条款要求评论原话「不改字、不润色」。
  给原话判长句病，会逼模型去改原话，等于用可读性闸破坏保真约束。
  故引号内不计长句，仅单独统计「引用过长」条数供人工看。

用法
    python body_readability.py manifest.json
    python body_readability.py --selftest
退出码
    0  无 FAIL（WARN 可放行，报告可见）
    1  存在 FAIL
    2  自检失败
"""
import json
import re
import sys

# ---------------------------------------------------------------------------
# 阈值
# ---------------------------------------------------------------------------
PARA_WARN = 120
PARA_FAIL = 200
SENT_WARN = 60
SENT_FAIL = 90
NUM_WARN = 4

# 时间戳与日期：折叠成一个占位，不算「数字堆砌」的证据
TIME_PATTERNS = [
    re.compile(r"\d{1,2}\s*点\s*\d{1,2}\s*分\s*\d{1,2}\s*秒"),
    re.compile(r"\d{1,2}\s*点\s*\d{1,2}\s*分"),
    re.compile(r"\d{1,2}:\d{2}:\d{2}"),
    re.compile(r"\d{1,2}:\d{2}"),
    re.compile(r"\d{4}\s*年\s*\d{1,2}\s*月\s*\d{1,2}\s*日"),
    re.compile(r"\d{4}\s*年\s*\d{1,2}\s*月"),
    re.compile(r"\d{4}\s*年"),
]
TIME_TOKEN = "<t>"

# 引号内内容：原话豁免长句判据
QUOTE_PATTERNS = [
    re.compile(r"「[^」]{0,400}」"),
    re.compile(r"『[^』]{0,400}』"),
    re.compile(r"“[^”]{0,400}”"),
    re.compile(r"\"[^\"]{0,400}\""),
]

# 数字断尾：句末孤立数量短语（「，3人。」「，2名。」）
TAIL_DANGLING = re.compile(r"[，,]\s*[0-9一二三四五六七八九十百千万两]+\s*(?:人|名|个|辆|起|次|天|年)\s*$")

# 同一称呼在文中被安到两个不同角色上（「市民王某报警」+「嫌疑人王某」）。
# 头条通报类稿件里「王某」「李某」是媒体化名，极易撞名；
# 读者读到第二处会以为还是前一个人，指代就断了。
# 判据：X某 首次出现时前后文带「报警/受害/市民/伤者」等受害侧词，
# 且同文中另一处 X某 前后文带「嫌疑人/被告/肇事/作案」等施害侧词。
SURNAME_ALIAS = re.compile(r"[\u4e00-\u9fa5]某(?![\u4e00-\u9fa5]某)")
VICTIM_CUES = ["报警", "报案", "市民", "受害", "伤者", "死者", "被撞", "被骗", "被坑", "原告", "家属"]
OFFENDER_CUES = ["嫌疑人", "被告", "肇事", "作案", "嫌犯", "被刑拘", "抓获", "非法", "骗保", "碰瓷"]
CUE_WINDOW = 30
# 已点明「同一人」的提示语。出现任一个，说明作者自己交代了关系，
# 读者不会被误导，此时不再判同名歧义（否则会把改好的稿再判一次红）。
SAME_PERSON_CUES = ["这名", "同一人", "就是", "也就是", "本人", "该名", "此人"]

SENT_SPLIT = re.compile(r"[。！？]+")
WS = re.compile(r"\s+")

# 固定文案豁免：免责声明与发布信息由生成器按标准文案渲染，
# 模型无权改写（SKILL 步骤4「唯一性与标准文案」定则）。
# 给它判长句病，等于逼模型去改一条不许改的句子，闸会失去可执行性。
FIXED_PREFIXES = ("免责声明", "【推荐发布时间】")

# 引号内容短于该长度时不算「引用」：术语、标语、法规短语（如
# 「先通风、再检测、后作业」）本身就是正文的一部分，不享长句豁免。
# 只有真正的转述/评论原话（≥QUOTE_EXEMPT_MIN）才豁免。
QUOTE_EXEMPT_MIN = 30

# ---------------------------------------------------------------------------
# T 术语/生硬表达闸（2026-11-24 用户「有些术语让人看不懂」驱动新增）
# ---------------------------------------------------------------------------
# 病灶：公文腔、公安/政策术语、方言词，普通头条读者（尤其非当事地区）会卡住，
# 读不懂就跳走。词表按真实稿件命中收敛，宁缺毋滥，避免把常用词误伤成红。
#   FAIL_TERMS  确凿看不懂，硬拦（如「先于问话」「冷得邪乎」「三有保护名录」）
#   WARN_TERMS  偏公文/政策术语，提示改大白话，不拦（如「接警」「顺延」「资质」）
# 注意 1：H2 标题里的倒装术语同样让人卡，故 T 类单独扫 h2+p+微头条，
#         不能只走只取 type=p 的 get_paras。
# 注意 2（判据反向铁律）：生动口语词（撂/扒完/搁/唠 等）不在词表——它们本是人味，
#         判硬会逼模型把口语改成书面腔（「撂一句」改成「留下一句」反而更文），方向反。
#         只列真正「读不懂/公文腔」的术语，不列「读得懂但偏文」的生动词。
FAIL_TERMS = [
    "先于", "邪乎", "三有",
]
WARN_TERMS = [
    "初破", "学名", "接警", "顺延", "合规", "核查", "资质",
    "临时救助", "应急救助",
]

# ---------------------------------------------------------------------------
# W 偏文言/书面腔闸（2026-11-24 用户「偏文言文，不是口语化」驱动新增）
# ---------------------------------------------------------------------------
# 病灶：词读得懂，但「端着」——公文腔/半文言/成语，不像真人说话。
# 典型是模型改稿时把方言口语换成书面词（「撂一句」→「留下一句」），方向反。
#   WARN_WRITTEN  偏文言词表：命中提示改成大白话，不硬拦（风格建议，避免误伤）
#   WRITTEN_FAIL_THRESHOLD  单篇（正文+微头条）命中 >=3 处 => FAIL（整体端着）
# 判据反向铁律：词表只收「明显端着」的词，不收「读得懂且口语」的生动词
#   （撂/扒完/搁/唠/压根 等），否则会把好稿逼成书面腔。
#   且 W 类只提风格建议、默认不 FAIL，与 T 类（术语看不懂）分工：
#   T 管「读不懂」，W 管「读得懂但不像人话」。
WARN_WRITTEN = [
    "往往", "眼下", "宽限", "讨生活", "身无分文", "核了一",
    "尽了责", "尽责任", "无端", "殊不知", "岂料", "从不是",
]
WRITTEN_FAIL_THRESHOLD = 3  # 单篇命中 >=3 处书面腔 => FAIL


def zh_len(s):
    """去空白后的字数，与平台计数口径一致（标点各计 1）。"""
    return len(WS.sub("", s))


def get_paras(manifest):
    """返回正文段落列表，只取 type=p。"""
    return [str(b.get("text", "")).strip() for b in manifest.get("blocks", [])
            if b.get("type") == "p" and str(b.get("text", "")).strip()]


def mask_quotes(text):
    """把引号内容替换成等长占位，返回 (masked, quote_spans)。

    等长替换是为了不扰动句子切分位置。
    只掩掉 ≥QUOTE_EXEMPT_MIN 字的引语；短术语留着，照常计入句长。
    """
    spans = []
    masked = text
    for pat in QUOTE_PATTERNS:
        for m in pat.finditer(masked):
            if zh_len(m.group(0)) >= QUOTE_EXEMPT_MIN:
                spans.append((m.start(), m.end()))
    if not spans:
        return text, []
    spans.sort()
    merged = []
    for a, b in spans:
        if merged and a <= merged[-1][1]:
            merged[-1] = (merged[-1][0], max(merged[-1][1], b))
        else:
            merged.append((a, b))
    chars = list(masked)
    for a, b in merged:
        for i in range(a, b):
            chars[i] = "Q"
    return "".join(chars), merged


def strip_time(text):
    """时间戳折叠，供数字密度判定。"""
    out = text
    for pat in TIME_PATTERNS:
        out = pat.sub(TIME_TOKEN, out)
    return out


def split_sents(para):
    """切句。

    关键：引号内的句号不能当句界。评论原话里几乎每句都有「。」，
    若按原文切，一段引语会被切成七八个碎片，每片引号都不闭合，
    于是引号豁免失效、长句判据误报（2026-11-20 自检实测）。
    做法：mask_quotes 是等长替换，先在掩码串上找句界下标，
    再拿同一批下标回原文切片，句界仍落在真句号上。
    """
    masked, spans = mask_quotes(para)
    if not spans:
        return [s.strip() for s in SENT_SPLIT.split(para) if s.strip()]
    starts = [0]
    for m in SENT_SPLIT.finditer(masked):
        starts.append(m.end())
    starts.append(len(para))
    out = []
    for a, b in zip(starts, starts[1:]):
        seg = para[a:b].strip()
        if seg:
            out.append(seg)
    return out


def check_alias_conflict(paras):
    """D 同名歧义：同一个「X某」在正文里同时被安到受害侧与施害侧。

    返回 [(段号, 说明)]。
    只在同文里同一称呼两侧都命中时才报，不同称呼各归一边不算冲突。
    """
    hits = {}
    for pi, para in enumerate(paras):
        for m in SURNAME_ALIAS.finditer(para):
            name = m.group(0)
            a = max(0, m.start() - CUE_WINDOW)
            b = min(len(para), m.end() + CUE_WINDOW)
            ctx = para[a:b]
            v = [w for w in VICTIM_CUES if w in ctx]
            o = [w for w in OFFENDER_CUES if w in ctx]
            rec = hits.setdefault(name, {"victim": [], "offender": []})
            if v and not rec["victim"]:
                rec["victim"] = [pi, v[0]]
            if o and not rec["offender"]:
                rec["offender"] = [pi, o[0]]
    out = []
    for name, rec in hits.items():
        if not (rec["victim"] and rec["offender"]):
            continue
        pv, wv = rec["victim"]
        po, wo = rec["offender"]
        # 受害侧那处若已点明身份关系（「报警的这名王某」），读者不会混淆，放行
        if _has_same_person_cue(paras, pv, name):
            continue
        out.append((pv, "D 同名歧义",
                    f"「{name}」在段{pv}是「{wv}」一侧，段{po}却是「{wo}」一侧，"
                    f"读者会当成两个人，须改成不同称呼或点明是同一人"))
    return out


def _has_same_person_cue(paras, pi, name):
    """该称呼附近是否已点明「同一人」。

    注意：提示语常出现在下一段（先「报警的人叫王某」，再「报警的这名王某」），
    所以要看当前段与前后各一段，只看单段会漏掉这种最自然的写法。
    """
    for k in (pi, pi + 1, pi - 1):
        if not (0 <= k < len(paras)):
            continue
        para = paras[k]
        for m in SURNAME_ALIAS.finditer(para):
            if m.group(0) != name:
                continue
            a = max(0, m.start() - CUE_WINDOW)
            b = min(len(para), m.end() + CUE_WINDOW)
            if any(c in para[a:b] for c in SAME_PERSON_CUES):
                return True
    return False


def scan_paras(paras, tag=""):
    """扫一组段落文本，返回 (fails, warns, notes)。每条为 (段号, 类型, 说明)。

    tag 用于报告里区分来源（"正文" / "微头条"）。
    """
    fails, warns, notes = [], [], []

    def _wrap(kind):
        return kind if not tag else f"[{tag}] {kind}"

    for pi, para in enumerate(paras):
        n_para = zh_len(para)

        # 固定文案整段豁免（免责声明 / 推荐发布时间）
        if para.startswith(FIXED_PREFIXES):
            continue

        # P 段落臃肿
        if n_para > PARA_FAIL:
            fails.append((pi, _wrap("P 段落臃肿"),
                          f"{n_para} 字，超 {PARA_FAIL} 字硬线（手机屏 8 行以上），须拆段"))
        elif n_para > PARA_WARN:
            warns.append((pi, _wrap("P 段落臃肿"),
                          f"{n_para} 字，超 3-5 行建议线（{PARA_WARN} 字），读者易划走"))

        for sent in split_sents(para):
            sent_masked, sent_spans = mask_quotes(sent)
            n_raw = zh_len(sent)
            n_no_quote = zh_len(re.sub(r"Q+", "", sent_masked))

            # S 句子过长（引号内字数不计入）
            if n_no_quote > SENT_FAIL:
                fails.append((pi, _wrap("S 句子过长"),
                              f"{n_no_quote} 字（已扣引号）超 {SENT_FAIL} 字，一口气读不完：{sent[:32]}…"))
            elif n_no_quote > SENT_WARN:
                warns.append((pi, _wrap("S 句子过长"),
                              f"{n_no_quote} 字（已扣引号）超 {SENT_WARN} 字，须断句：{sent[:32]}…"))

            if sent_spans and n_raw > SENT_WARN:
                notes.append((pi, _wrap("引用过长"),
                              f"{n_raw} 字原话（不改字豁免，但读者可能跳读）：{sent[:26]}…"))

            # N 数字悬空
            body_for_num = re.sub(r"Q+", "", sent_masked)
            body_for_num = strip_time(body_for_num)
            nums = re.findall(r"\d+(?:\.\d+)?", body_for_num)
            if len(nums) >= NUM_WARN:
                warns.append((pi, _wrap("N 数字悬空"),
                              f"单句 {len(nums)} 个数字 {nums[:6]}，读者记不住主证据：{sent[:30]}…"))

            # F 数字断尾
            stripped = sent.rstrip()
            if TAIL_DANGLING.search(stripped):
                fails.append((pi, _wrap("F 数字断尾"),
                              f"句末是孤立数量短语，读者不知发生了什么：…{stripped[-14:]}"))

    # D 同名歧义（跨段判，单段走不出结论）
    for pi, kind, why in check_alias_conflict(paras):
        fails.append((pi, _wrap(kind), why))

    return fails, warns, notes


def get_weitoutiao(manifest):
    """取微头条段落。

    微头条此前完全漏检：只扫 blocks 的 type=p，而微头条在顶层 weitoutiao 字段。
    微头条规定「段落手机屏 3-5 行、开头直击核心」，同样会犯长句与挤段病。
    """
    wt = str(manifest.get("weitoutiao", "")).strip()
    if not wt:
        return []
    return [line.strip() for line in wt.split("\n") if line.strip()]


def scan_manifest(manifest):
    """返回 (fails, warns, notes)，同时覆盖正文与微头条。"""
    paras = get_paras(manifest)
    fails, warns, notes = scan_paras(paras, tag="")

    wt_paras = get_weitoutiao(manifest)
    if wt_paras:
        f2, w2, n2 = scan_paras(wt_paras, tag="微头条")
        fails += f2
        warns += w2
        notes += n2

    # T 术语/生硬表达：扫 h2+p+微头条（H2 标题里的倒装术语同样让人卡）
    tf, tw, tn = scan_terms(manifest)
    fails += tf
    warns += tw
    notes += tn

    # W 偏文言/书面腔：管「读得懂但不像人话」（与 T「读不懂」分工）
    wf, ww, wn = scan_written(manifest)
    fails += wf
    warns += ww
    notes += wn

    return fails, warns, notes


def scan_terms(manifest):
    """T 术语/生硬表达闸。

    扫 h2 标题、正文 p 段、微头条三条面上的 FAIL_TERMS（硬拦）与
    WARN_TERMS（提示改大白话）。返回 (fails, warns, notes)，每条为
    (段号, 类型, 说明)。段号沿用 p 段 0 起 + h2 单独标注，便于定位回改。

    词表按真实稿件命中收敛：FAIL 只放确凿看不懂、普通读者会卡住的
    （先于/邪乎/三有）；公文/方言偏术语放 WARN 提示不拦；常用口语
    （整/搁/立案/批捕/查封）不入表，避免误伤把干净稿判红。
    """
    fails, warns, notes = [], [], []
    # 收集带标签的文本面：(标签, 文本)。段号：p 段用真实下标，h2/wt 用文字标签。
    blocks = manifest.get("blocks", [])
    p_idx = -1
    for b in blocks:
        if b.get("type") == "p":
            p_idx += 1
            txt = str(b.get("text", "")).strip()
            if txt:
                _term_scan(p_idx, "T", txt, fails, warns, notes)
        elif b.get("type") == "h2":
            txt = str(b.get("text", "")).strip()
            if txt:
                _term_scan("H2", "T", txt, fails, warns, notes)
    wt = str(manifest.get("weitoutiao", "")).strip()
    if wt:
        _term_scan("微头条", "T", wt, fails, warns, notes)
    return fails, warns, notes


def _term_scan(label, kind, text, fails, warns, notes):
    """对一段文本跑 T 类词表，命中按 FAIL/WARN 分档追加。"""
    hit_fail = [w for w in FAIL_TERMS if w in text]
    if hit_fail:
        why = "、".join(hit_fail)
        fails.append((label, f"{kind} 术语看不懂",
                      f"「{why}」普通读者看不懂，改成大白话：如先于→比…先/早于、"
                      f"邪乎→冷得吓人、三有→有保护价值（或写清全称）"))
    hit_warn = [w for w in WARN_TERMS if w in text]
    if hit_warn:
        why = "、".join(hit_warn)
        warns.append((label, f"{kind} 术语偏硬",
                      f"「{why}」偏公文/方言，建议改成读者一眼懂的说法"
                      f"（接警→接电话的/值班、顺延→往后拖、合规→合规定/讲规矩等）"))


def scan_written(manifest):
    """W 偏文言/书面腔闸。

    扫 h2+p+微头条，命中 WARN_WRITTEN 词表。词读得懂但「端着」——
    公文腔/半文言/成语，不像真人说话。与 T 类分工：T 管读不懂，
    W 管读得懂但不像人话。

    分档（判据反向铁律，宁松勿严）：
      单篇命中 < WRITTEN_FAIL_THRESHOLD  => 逐条 WARN（风格建议，不拦）
      单篇命中 >= WRITTEN_FAIL_THRESHOLD  => 1 条 FAIL（整体端着，须回改口语）
    词表只收「明显端着」的词，不收读得懂且口语的生动词
    （撂/扒完/搁/唠/压根），避免把好稿逼成书面腔。
    """
    fails, warns, notes = [], [], []
    # 先收集全篇命中（带标签），再按总数决定 WARN/FAIL 分档
    per_block = []   # (标签, 命中词列表)
    total = 0
    blocks = manifest.get("blocks", [])
    p_idx = -1
    for b in blocks:
        if b.get("type") == "p":
            p_idx += 1
            txt = str(b.get("text", "")).strip()
            hits = [w for w in WARN_WRITTEN if w in txt]
            if hits:
                per_block.append((p_idx, hits))
                total += len(hits)
        elif b.get("type") == "h2":
            txt = str(b.get("text", "")).strip()
            hits = [w for w in WARN_WRITTEN if w in txt]
            if hits:
                per_block.append(("H2", hits))
                total += len(hits)
    wt = str(manifest.get("weitoutiao", "")).strip()
    wt_hits = [w for w in WARN_WRITTEN if w in wt]
    if wt_hits:
        per_block.append(("微头条", wt_hits))
        total += len(wt_hits)

    if total == 0:
        return fails, warns, notes

    if total >= WRITTEN_FAIL_THRESHOLD:
        fails.append(("全篇", "W 书面腔过多",
                      f"命中 {total} 处偏文言/端着词"
                      f"（{'、'.join(sorted(set(w for _, hs in per_block for w in hs)))}），"
                      f"不像真人说话，逐处改成大白话（往往→多半/大多、眼下→现在、"
                      f"宽限→缓一缓、讨生活→找活儿干、身无分文→兜里一个子儿没有等）"))
        # FAIL 时不再逐条 WARN，避免刷屏
        return fails, warns, notes

    for label, hits in per_block:
        warns.append((label, "W 书面腔",
                      f"「{'、'.join(hits)}」偏文言/端着，建议改成口语大白话"))
    return fails, warns, notes


def report(fails, warns, notes, para_total, wt_total=0):
    scope = f"{para_total} 段"
    if wt_total:
        scope += f" + 微头条 {wt_total} 段"
    lines = ["=" * 66,
             f"正文可读性闸（{scope}）",
             "=" * 66]
    if not fails and not warns and not notes:
        lines.append("✅ 全部通过：无臃肿段落/超长句/数字悬空/数字断尾")
        return lines
    if fails:
        lines.append(f"❌ FAIL {len(fails)} 项（须改）")
        for pi, kind, why in fails:
            lines.append(f"   段{pi} {kind}｜{why}")
    if warns:
        lines.append(f"⚠️ WARN {len(warns)} 项（建议改）")
        for pi, kind, why in warns:
            lines.append(f"   段{pi} {kind}｜{why}")
    if notes:
        lines.append(f"ℹ️ 说明 {len(notes)} 项（豁免，供人工判断）")
        for pi, kind, why in notes:
            lines.append(f"   段{pi} {kind}｜{why}")
    lines.append("")
    lines.append(f"VERDICT = {'FAIL' if fails else 'PASS'}"
                 f"（FAIL {len(fails)} / WARN {len(warns)} / 说明 {len(notes)}）")
    return lines


# ---------------------------------------------------------------------------
# 自检：每条断言都要能红
# ---------------------------------------------------------------------------
def _mk(paras):
    return {"blocks": [{"type": "p", "text": t} for t in paras]}


POSITIVE = [
    ("F 数字断尾",
     "2022年1月11日，安徽一家洗车店清洗槽罐车，驾驶员和2名工作人员窒息死亡，3人。"),
    ("P 段落臃肿",
     "他" * 210),
    ("S 句子过长",
     "这辆车前一天刚从污水处理厂卸完三十二吨碳源，报告里写检测机构对残留液体做了分析主要易挥发成分是二甲醚乙醇甲基二甲氧基硅烷容易形成混合蒸汽调查组又做了一次模拟把同样的货物取样放在模拟环境里发酵三十小时再检测一氧化碳二氧化氮甲醛苯甲苯二甲苯六种有毒有害气体全部超过标准限值。"),
    ("S 短术语引号不享豁免（仍须计入句长）",
     "报告写明作业人员违反\"先通风、再检测、后作业\"要求，未佩戴专用防护装备擅自进罐，事故发生后现场人员违反应急处置要求盲目施救，导致后果扩大，这一句本身就足够长到必须断句。"),
]

# D 同名歧义是跨段判据，需单独用多段样本测
D_POSITIVE = (
    "D 同名歧义",
    ["民警在后续梳理警情时发现，市民王某在上海全市涉及的交通事故警情有260余起，绝大部分被认定为无责方。",
     "嫌疑人王某因涉嫌诈骗罪被依法刑事拘留。"]
)
D_NEGATIVE = (
    "不同称呼不算冲突",
    ["民警在后续梳理警情时发现，市民张三在上海全市涉及的交通事故警情有260余起，绝大部分被认定为无责方。",
     "嫌疑人李某因涉嫌诈骗罪被依法刑事拘留。"]
)
D_SAME_PERSON = (
    "已点明是同一人应放行",
    ["10月17日，派出所接到一起报警。报警的人叫王某，他说在路口发生了两车相撞。",
     "但民警梳理警情时发现，报警的这名王某，在全市涉及的交通事故警情有260余起。",
     "嫌疑人王某因涉嫌诈骗罪被依法刑事拘留。"]
)

# 微头条此前完全漏检，须证明它现在会被扫到
WT_POSITIVE = (
    "微头条也应被扫到",
    {"blocks": [{"type": "p", "text": "正文这一段没有问题。"}],
     "weitoutiao": "2022年1月11日，一家洗车店清洗槽罐车，驾驶员和店里的两名工作人员窒息死亡，3人。"}
)
NEGATIVE = [
    ("清晰的短段落",
     "18点54分40秒，一个49岁的女人从罐车顶部的人孔钻了进去。"),
    ("引号内长原话应豁免",
     "一位网友写：「自己亲身经历，拉的纯苯，老板让洗车的给冲洗一下，洗车师傅和我上罐顶，师傅还带上防毒面具从前口下去了，就一分钟的工夫我看到师傅在罐里转一圈，看着不正常，我赶紧喊上来，没反应，我赶紧爬在罐口憋住气，伸手把后衣服抓住一把把人给提上来了。」"),
    ("固定免责文案应整段豁免",
     "免责声明：本文内容依据公开权威媒体报道整理，仅供信息分享与风险提示。若内容涉及侵权或影响相关个人、组织的合法权益，请联系本账号，将第一时间删除或更正；文中人物均为媒体化名与涉嫌表述，最终定性以司法机关认定为准。"),
]
TIME_NEGATIVE = (
    "时间戳密集不应误判数字悬空",
    "19点23分30秒，母亲发现没动静；19点33分58秒女儿赶到；19点38分20秒女婿送风；19点39分打110；20点22分救出；21点50分宣布死亡。",
)


def self_test():
    ok = True
    lines = ["=" * 66,
             "body_readability self-test（断言必须能红：病灶判 FAIL/WARN，干净样本放行）",
             "=" * 66]

    for want_kind, text in POSITIVE:
        f, w, n = scan_manifest(_mk([text]))
        kinds = [k for _, k, _ in f] + [k for _, k, _ in w]
        hit = any(want_kind.split(" ")[0] == k.split(" ")[0] for k in kinds)
        ok = ok and hit
        lines.append(f"[{'PASS' if hit else 'RED '}] 应命中「{want_kind}」→ 实得 {kinds or '无'}")
        if not hit:
            lines.append("        RED：病灶未被拦，判据失效")

    for label, text in NEGATIVE:
        f, w, n = scan_manifest(_mk([text]))
        allkinds = [k for _, k, _ in f] + [k for _, k, _ in w]
        clean = len(f) == 0
        ok = ok and clean
        lines.append(f"[{'PASS' if clean else 'RED '}] 应放行「{label}」→ 实得 FAIL {len(f)} WARN {len(w)}")
        if not clean:
            lines.append(f"        RED：干净样本被判红 {allkinds}，阈值太严")

    label, text = TIME_NEGATIVE
    f, w, n = scan_manifest(_mk([text]))
    no_num = not any(k.startswith("N ") for _, k, _ in w)
    ok = ok and no_num
    lines.append(f"[{'PASS' if no_num else 'RED '}] 应放行「{label}」→ 数字悬空命中={not no_num}")
    if not no_num:
        lines.append("        RED：时间戳未折叠，误判为数字悬空")

    want_kind, paras = D_POSITIVE
    f, w, n = scan_manifest(_mk(paras))
    hit = any(k.startswith("D ") for _, k, _ in f)
    ok = ok and hit
    lines.append(f"[{'PASS' if hit else 'RED '}] 应命中「{want_kind}」→ 实得 {[k for _, k, _ in f] or '无'}")
    if not hit:
        lines.append("        RED：同一称呼两侧角色未被拦，读者会读成两个人")

    label, paras = D_NEGATIVE
    f, w, n = scan_manifest(_mk(paras))
    clean = not any(k.startswith("D ") for _, k, _ in f)
    ok = ok and clean
    lines.append(f"[{'PASS' if clean else 'RED '}] 应放行「{label}」→ D 命中={not clean}")
    if not clean:
        lines.append("        RED：不同称呼被误判同名，词表太严")

    label, paras = D_SAME_PERSON
    f, w, n = scan_manifest(_mk(paras))
    clean = not any(k.startswith("D ") for _, k, _ in f)
    ok = ok and clean
    lines.append(f"[{'PASS' if clean else 'RED '}] 应放行「{label}」→ D 命中={not clean}")
    if not clean:
        lines.append("        RED：已点明同一人仍被判歧义，会让改好的稿反复变红")

    label, manifest = WT_POSITIVE
    f, w, n = scan_manifest(manifest)
    hit = any("[微头条]" in k for _, k, _ in f)
    ok = ok and hit
    lines.append(f"[{'PASS' if hit else 'RED '}] 应命中「{label}」→ 实得 {[k for _, k, _ in f] or '无'}")
    if not hit:
        lines.append("        RED：微头条未被扫描，残句会带病发布")

    # T 术语/生硬表达：H2 标题里的倒装术语也要拦（用户圈的正是标题「一碗热饭，先于问话」）
    f, w, n = scan_manifest({"blocks": [{"type": "h2", "text": "一碗热饭，先于问话"}]})
    hit = any(k.startswith("T") for _, k, _ in f)
    ok = ok and hit
    lines.append(f"[{'PASS' if hit else 'RED '}] 应命中「T H2标题术语看不懂(先于)」→ 实得 {[k for _, k, _ in f] or '无'}")
    if not hit:
        lines.append("        RED：H2 标题里的倒装术语没被拦，读者会读不懂小标题")

    # T 方言词看不懂（邪乎）
    f, w, n = scan_manifest(_mk(["立冬那阵冷得邪乎，吹得人脖子发紧。"]))
    hit = any(k.startswith("T") for _, k, _ in f)
    ok = ok and hit
    lines.append(f"[{'PASS' if hit else 'RED '}] 应命中「T 方言词看不懂(邪乎)」→ 实得 {[k for _, k, _ in f] or '无'}")

    # T 专业缩写看不懂（三有）
    f, w, n = scan_manifest(_mk(["都在国家'三有'保护名录里。"]))
    hit = any(k.startswith("T") for _, k, _ in f)
    ok = ok and hit
    lines.append(f"[{'PASS' if hit else 'RED '}] 应命中「T 专业缩写看不懂(三有)」→ 实得 {[k for _, k, _ in f] or '无'}")

    # T 公安术语提示（初破 只 WARN 不 FAIL）
    f, w, n = scan_manifest(_mk(["当地公安初破了系列非法狩猎案。"]))
    t_warn = any(k.startswith("T") for _, k, _ in w)
    t_fail = any(k.startswith("T") for _, k, _ in f)
    ok = ok and t_warn and not t_fail
    lines.append(f"[{'PASS' if (t_warn and not t_fail) else 'RED '}] 应「T 公安术语提示(初破)仅WARN不FAIL」→ WARN={t_warn} FAIL={t_fail}")

    # T 常用词不误伤：整/搁/立案/查封/批捕 不入表，干净稿不得因 T 变红
    f, w, n = scan_manifest(_mk(["整件事没谁是坏人。警方立案后，依法查封了涉案店铺，主谋被批捕。"]))
    t_clean = not any(k.startswith("T") for _, k, _ in f)
    ok = ok and t_clean
    lines.append(f"[{'PASS' if t_clean else 'RED '}] 应放行「T 常用词不误伤」→ T命中={not t_clean}")
    if not t_clean:
        lines.append("        RED：常用口语词被误判，词表太宽会反复变红")

    # W 偏文言/书面腔：偶发 1 处 => 仅 WARN（风格建议，不拦）
    f, w, n = scan_manifest(_mk(["眼下这家厂刚稳住，房租却先催到眼前。"]))
    w_warn = any(k.startswith("W") for _, k, _ in w)
    w_fail = any(k.startswith("W") for _, k, _ in f)
    ok = ok and w_warn and not w_fail
    lines.append(f"[{'PASS' if (w_warn and not w_fail) else 'RED '}] 应「W 偶发书面腔仅WARN不FAIL」→ WARN={w_warn} FAIL={w_fail}")

    # W 整体端着：单篇命中 >=3 处 => FAIL
    f, w, n = scan_manifest(_mk([
        "眼下这家厂刚稳住，房东宽限几天。",
        "民警尽了责，姑娘也还在讨生活。",
        "往往压垮人的，就是这些不起眼的事。"]))
    w_fail3 = any(k.startswith("W") for _, k, _ in f)
    ok = ok and w_fail3
    lines.append(f"[{'PASS' if w_fail3 else 'RED '}] 应命中「W 单篇3处书面腔判FAIL」→ FAIL={w_fail3}")
    if not w_fail3:
        lines.append("        RED：整体端着未被拦，阈值失效")

    # W 生动口语词不误伤：撂/扒完/压根 不入表，好稿不得因 W 变红
    f, w, n = scan_manifest(_mk(["他撂下一句，再难也得按时吃。等人家把饭扒完、手不抖了才讲。压根没急着追问。"]))
    w_clean = not any(k.startswith("W") for _, k, _ in f + w)
    ok = ok and w_clean
    lines.append(f"[{'PASS' if w_clean else 'RED '}] 应放行「W 生动口语词不误伤(撂/扒完/压根)」→ W命中={not w_clean}")
    if not w_clean:
        lines.append("        RED：生动口语被误判书面腔，词表反向，会逼好稿变文")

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
        f, w, n = scan_manifest(m)
        paras = get_paras(m)
        wt = get_weitoutiao(m)
        print("\n".join(report(f, w, n, len(paras), len(wt))))
        if f:
            worst = 1
    sys.exit(worst)


if __name__ == "__main__":
    main(sys.argv[1:])
