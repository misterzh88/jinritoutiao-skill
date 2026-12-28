#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""结构病闸：检测「每段末尾下小结论」与「整齐的结尾」。

为什么单独做一个闸（不并入现有评分）
  现有评分（小红书 AI 味指数、头条五维、公众号朱雀七维）都在查词与句长。
  结构病是「段落级」病灶，改了总分会让历史数据失去可比性。
  故仿照 今日头条/scripts/ctr_gate.py 的做法：新增与现有评分正交的结构闸，
  输出独立一行结论，不动任何现有阈值。

为什么只报不改
  删掉一条结论等于替作者改观点判断。三个技能都明确避开这条线
  （shuorenhua 把「作者的评价与批评」列进不可删清单）。
  所以本闸只输出命中位置，由人判断留不留。

三判据（任一命中记为疑似收束句）
  1. 收束标记词命中（这说明 / 这才是 / 可见 / 所以说 / 归根到底 / 就是这么简单 等）
  2. 短句 + 无承载（长度低于该段平均句长 0.75，且不含数字、引号、专有名词）
  3. 与前句命题重述（字符重合度 > 0.5）

结构病判定
  连续 3 段各命中至少 1 处，判 STRUCTURE_SICK。
  命中 2 段判 SUSPECT（交人工）。
  命中 0 至 1 段判 CLEAN。

误报优先于漏报
  中文短句本身近似重述的概率高。本闸刻意把阈值设保守，
  宁可漏报不要误报：一次误报会让人不再信任这个闸，一旦不信等于没有。

用法
    python structure_scan.py 文章.md
    python structure_scan.py --text "第一段...\n\n第二段..."
    python structure_scan.py --selftest          # 跑内置正负样本断言

退出码
    0  CLEAN 或 SUSPECT（不阻断，SUSPECT 需人工看）
    1  STRUCTURE_SICK（建议人工改结构）
    2  自检失败或输入错误
"""
import re
import sys

CLOSER_MARKERS = [
    "这才是", "这才是真正的", "这就是", "这就是为什么", "这说明", "这正说明",
    "这是关键", "这很关键", "这最重要", "这恰恰是",
    "可见", "由此可见", "所以说", "说到底", "归根到底", "归根结底",
    "关键在于", "重点在于", "本质上是", "讲到底", "说穿了",
    "就是这么简单", "就这么简单", "答案很清楚", "道理很简单",
    "值得记住", "记住这一点", "请记住", "别忘了",
]

# 承载信息的标记：出现任一个，该句视为承载句，不判短句无承载
CARRY_MARKERS = re.compile(r"[0-9０-９]|[\"'“”‘’「」『』]|元|块|天|月|年|小时|分钟|%|％")

# 判别「专有名词」的粗判据：连续 2 至 6 个拉丁字母，或中文书名号、引号内内容
LATIN_WORD = re.compile(r"[A-Za-z]{2,}")
QUOTED = re.compile(r"[「『“\"][^」』”\"]{1,30}[」』”\"]")

# 抽象评价词。短句里是具体动作、情绪、提问时属人味，不属收束句；
# 短句里是抽象概括时才是「下结论」。
ABSTRACT_WORDS = [
    "真正", "本质", "关键", "核心", "根本", "重要", "意义", "价值",
    "答案", "道理", "症结", "所在", "所在之处", "问题在于", "重点",
]

# 疑问与感叹句式：提问是互动引导，属人味，不判收束。
QUESTION_END = re.compile(r"[？?]\s*$")

OVERLAP_THRESHOLD = 0.50
SHORT_RATIO = 0.75
SICK_MIN_PARAS = 3
SUSPECT_MIN_PARAS = 2


# 图注与引文块不是作者下的结论，是被引用内容的说明，必须排除在段落判定之外。
# 依据（2026-11-19 对拍实测）：头条已发布稿 C11 命中 3 段、C12 命中 3 段，
# 逐条核对全部是以「*图源：」开头的图注行；图注天然复述图片内容，
# 「与前句重述」判据在图注上必然命中，属结构性误报。
# 不排除会造成两篇已发布稿被误判 STRUCTURE_SICK，闸的可信度一次性归零。
CAPTION_PREFIX = re.compile(
    r"^\s*[*_>]?\s*(图源|图片来源|图片来自|摄影|截图|配图|上图为|下图为|原文|原话|引文|背景)")
CAPTION_MD_IMAGE = re.compile(r"^\s*!\[")


def split_paragraphs(text):
    parts = re.split(r"\n\s*\n", text)
    out = []
    for p in parts:
        p = p.strip()
        if not p:
            continue
        # 整段是图注、图片引用或引文块的，整段跳过
        if CAPTION_PREFIX.match(p) or CAPTION_MD_IMAGE.match(p):
            continue
        out.append(p)
    return out


def split_sentences(para):
    # 保留标点，按中英文句末标点切
    sents = re.split(r"(?<=[。！？!?；;])", para)
    return [s.strip() for s in sents if s.strip()]


def zh_len(s):
    return len(re.findall(r"[\u4e00-\u9fa5]", s))


def char_overlap(a, b):
    """字符集合重合度，用较长句的字符集作分母。"""
    sa = set(re.findall(r"[\u4e00-\u9fa5]", a))
    sb = set(re.findall(r"[\u4e00-\u9fa5]", b))
    if not sa or not sb:
        return 0.0
    inter = sa & sb
    return len(inter) / max(len(sa), len(sb))


def has_carry(sent):
    """是否承载可核查信息。"""
    if CARRY_MARKERS.search(sent):
        return True
    if LATIN_WORD.search(sent):
        return True
    if QUOTED.search(sent):
        return True
    return False


def is_abstract(sent):
    """短句是否为抽象概括。具体动作、情绪、提问不算。"""
    if QUESTION_END.search(sent):
        return False
    for w in ABSTRACT_WORDS:
        if w in sent:
            return True
    return False


def judge_last_sentence(para):
    """返回 (是否疑似收束句, 命中原因列表, 末句文本)"""
    sents = split_sentences(para)
    if len(sents) < 2:
        return False, [], sents[-1] if sents else ""
    last = sents[-1]
    reasons = []

    for m in CLOSER_MARKERS:
        if m in last:
            reasons.append(f"收束标记「{m}」")
            break

    lens = [zh_len(s) for s in sents if zh_len(s) > 0]
    mean_len = sum(lens) / len(lens) if lens else 0
    if (mean_len > 0 and zh_len(last) < mean_len * SHORT_RATIO
            and not has_carry(last) and is_abstract(last)):
        reasons.append(f"短句且抽象概括（{zh_len(last)} 字，段均 {mean_len:.1f} 字）")

    ov = char_overlap(last, sents[-2])
    # 承载可核查信息的末句不判重述：它带来新事实，重述只是表面字符重合。
    if ov > OVERLAP_THRESHOLD and not has_carry(last):
        reasons.append(f"与前句重述（重合度 {ov:.2f}）")

    return bool(reasons), reasons, last


def scan(text):
    paras = split_paragraphs(text)
    hits = []
    for i, p in enumerate(paras, 1):
        sick, reasons, last = judge_last_sentence(p)
        if sick:
            hits.append({"para": i, "sentence": last, "reasons": reasons})

    n = len(hits)
    if n >= SICK_MIN_PARAS:
        verdict = "STRUCTURE_SICK"
    elif n >= SUSPECT_MIN_PARAS:
        verdict = "SUSPECT"
    else:
        verdict = "CLEAN"
    return {"verdict": verdict, "paragraphs": len(paras), "hits": hits}


def report(result, verbose=True):
    print("=== 结构病闸（与现有评分正交，只报不改） ===")
    print(f"段落数 {result['paragraphs']}　命中段数 {len(result['hits'])}　"
          f"判定 {result['verdict']}")
    if result["hits"] and verbose:
        for h in result["hits"]:
            print(f"  第 {h['para']} 段末句：{h['sentence']}")
            for r in h["reasons"]:
                print(f"    - {r}")
    if result["verdict"] == "STRUCTURE_SICK":
        print("建议：至少 3 段都是「先讲再下结论」的同构节奏。")
        print("交人工判断删哪几处收束句。本闸不改稿，避免替作者改观点。")
    elif result["verdict"] == "SUSPECT":
        print("提示：2 段同构，可能是文风习惯也可能是有意排比。人工看一眼再决定。")
    else:
        print("通过。")
    return 0 if result["verdict"] != "STRUCTURE_SICK" else 1


# ---------------- 内置正负样本（断言必须能失败） ----------------

POSITIVE_SICK = """猫砂盆放错位置，异味会翻倍。说到底，位置才是关键。

阳台看着通风，其实潮气散不掉。这才是真正的痛点。

卫生间更糟，人猫共用一扇门。这就是问题的根子。"""

POSITIVE_SICK2 = """第一个问题在盆的大小。猫转身要空间，小了就不肯用。这才是关键。

第二个问题在猫砂深度。太浅盖不住，太深猫嫌弃。这才是关键。

第三个问题在清理频率。三天一清已经晚了。这才是关键。"""

NEGATIVE_CLEAN = """猫砂盆放阳台，异味少一半。省了 40 块清洁剂钱。

我问过卖家，他说了句「那你别买了」。我当时还挺意外。

卫生间放了一周，猫直接不进。你说这算不算坑？"""

NEGATIVE_SHORT = """今天换了新猫砂。

猫闻了两下就走了。

我坐那儿看了十分钟。"""

# 边界样本：只有 2 段同构，按设计判 SUSPECT，不判病。
# 依据是「2 段可能只是文风习惯，3 段才是结构性节奏」。
BORDERLINE = """猫砂盆放阳台，异味少一半。这才是关键。

卫生间放了一周，猫直接不进。这才是关键。

我问过卖家，他说了句「那你别买了」。我当时还挺意外。"""

# 图注样本（2026-11-19 对拍实测沉淀）：头条已发布稿里图注行天然复述图片内容，
# 「与前句重述」判据必然命中。若不排除，两篇已发布稿会被误判 STRUCTURE_SICK。
# 本组固定为 CLEAN，改了排除规则就必须变红。
NEGATIVE_CAPTION = """猫砂盆放阳台，异味少一半。省了 40 块清洁剂钱。

猫砂盆挪到阳台后，屋里确实闻不到了。我拿鼻子贴近盆口才闻到一点。

![图源：某家居号。阳台角落的猫砂盆，旁边开着窗](output/img_01.jpg)
*图源：图源：某家居号。阳台角落的猫砂盆，旁边开着窗*

*图片来源：某测评号。猫砂盆内砂面平整，未见结团*


"""


def selftest():
    """每组都要能判对，任一组判错即整体失败。"""
    cases = [
        ("POSITIVE_SICK", POSITIVE_SICK, "STRUCTURE_SICK"),
        ("POSITIVE_SICK2", POSITIVE_SICK2, "STRUCTURE_SICK"),
        ("NEGATIVE_CLEAN", NEGATIVE_CLEAN, "CLEAN"),
        ("NEGATIVE_SHORT", NEGATIVE_SHORT, "CLEAN"),
        ("NEGATIVE_CAPTION", NEGATIVE_CAPTION, "CLEAN"),
        ("BORDERLINE", BORDERLINE, "SUSPECT"),
    ]
    ok = True
    print("=== 结构病闸自检 ===")
    for name, text, expect in cases:
        r = scan(text)
        got = r["verdict"]
        flag = "PASS" if got == expect else "FAIL"
        if got != expect:
            ok = False
        print(f"  {flag}  {name:18s} 期望 {expect:15s} 实际 {got:15s} 命中 {len(r['hits'])} 段")
    if not ok:
        print("自检失败：判据需要调整，闸不可用。")
        return 2
    print(f"自检通过：{len(cases)} 组样本全部判对，闸可用。")
    return 0


def main(argv):
    if not argv:
        print(__doc__)
        return 2
    if argv[0] == "--selftest":
        return selftest()
    if argv[0] == "--text":
        text = " ".join(argv[1:]).replace("\\n", "\n")
        return report(scan(text))
    path = argv[0]
    try:
        with open(path, encoding="utf-8") as f:
            text = f.read()
    except OSError as e:
        print(f"读文件失败：{e}")
        return 2
    # 只扫正文，跳过代码块
    text = re.sub(r"```.*?```", "", text, flags=re.S)
    return report(scan(text))


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
