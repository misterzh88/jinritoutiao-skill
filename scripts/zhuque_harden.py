#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""zhuque_harden.py — 朱雀高片段硬化闸（2026-11-24 报告驱动，模型无关）

为什么新增这道闸
  2026-11-24 两份最新朱雀报告暴露同一个规律：分数不是均匀铺满全文，而是集中在
  三类可复现的高片段上。报告实测：

    A19（1.pdf）        片段1 0.4894 / 片段2 0.6578 / 片段3 0.9927
                        AIGC>=0.5 片段占 82.40%，加权均值 0.6792
    B23（朱雀AI检测助手1.pdf）片段1 0.3223 / 片段2 0.8669 / 片段3 0.9906
                        AIGC>=0.5 片段占 66.19%，加权均值 0.7005

  两篇的低分段都有密集的可核查事实（金额、时间、卡数、地点、动作）；高分段的共同点
  不是“写得不好”，而是写完后又套了一层机械的点评、图注和收束。具体五类（Z6 为
  2026-12-25 新增）：

    Z1 段末金句式收束：说到底就一句话 / 就这么简单 / 包括我 / 说穿了，就是骗
    Z2 评论点评模板：我盯着这行字看了半天 / 这句算是问到点子上了 / 我读完愣了一下
                    这类“作者反应”句在同一检测片段里出现两次以上，整齐得像模板
    Z3 图注块重复：同一图源前缀连续三次、或“网友原话，红圈标注关键句”重复多次
    Z4 口语标记堆砌：你看 / 说白了 / 凭什么 / 怪不得 等标记在同一窗口密集出现，
                    却不带数字、时间、地点、物件等可核查细节
    Z6 公文连接词指纹：此外 / 与此同时 / 值得注意的是 等书面连接词密度 ≥0.5/百字，
                    或同一连接词复读 ≥3 次，是机器节奏与低突发性的典型信号

本闸做什么，不做什么
  它不调用朱雀，也不预测 AIGC 小数。第三方检测器随版本和批次波动，任何本地代理分
  都不能冒充实测。它只把上面四类“已由真实报告证明会推高片段分”的结构写成断言，
  挂进 build_article.py 与 build_publish_pack.py 的必经路径。换任何大模型，只要走
  生成器，这四类结构都会被拦下，不依赖模型是否记得 SKILL.md。

目标口径
  用户要求 AI 率 <10%、人工特征接近 100%。落到分段报告上，判据是：
    1. 所有片段 AIGC < 0.5；
    2. 不存在 >=0.99 的 AI 特征片段；
    3. 发布前必须用朱雀实测，实测量优先于本闸 PASS。本闸 PASS 只表示
       “报告驱动的可复现触发项已清零”，不等于保证某一次检测分数。

用法
    python zhuque_harden.py --manifest <manifest.json>
    python zhuque_harden.py --text "第一段。...\n\n第二段。..."
    python zhuque_harden.py --selftest
退出码
    0  PASS（WARN 可放行，须人工看）
    1  FAIL（禁止生成 docx / 发布包）
    2  自检失败或输入错误
"""
import json
import re
import sys

# 朱雀报告片段长度实测为 231 / 241 / 278 / 546 / 838 / 1061 字。
# 取 420 字滑动窗，步长半窗，覆盖“点评模板扎堆”和“图注块扎堆”两类片段。
SEGMENT_WINDOW = 420
WINDOW_STEP = SEGMENT_WINDOW // 2

FIXED_PREFIXES = ("免责声明", "【推荐发布时间】")

# Z1：段末套话。只看段尾 50 字，防止把句中正常口语误杀。
# 每一条都出自 2026-11-24 两份报告的 >=0.65 片段。
CLOSER_HARD = [
    "就这么简单", "说到底就一句话", "一句话，", "包括我",
    "说穿了，就是骗", "这话说出来没什么意思", "谁都未必舍得放下手机",
    "真便宜。", "味道却很冷", "问到点子上了", "心里一沉",
]

# Z2：评论段的“作者反应模板”。单条有真人味，两条挤进同一片段就成了机器节奏。
REACTION_TEMPLATES = [
    re.compile(r"我盯着[^。！？]{0,20}看了半天"),
    re.compile(r"我读完愣了[^。！？]{0,8}"),
    re.compile(r"我看完[^。！？]{0,12}愣了"),
    re.compile(r"这话我看着挺扎心"),
    re.compile(r"这句算是问到点子上了"),
    re.compile(r"这话把我的目光[^。！？]{0,24}拉到了"),
    re.compile(r"最让我[^。！？]{0,16}一沉"),
    re.compile(r"还有条评论问得更直接"),
    re.compile(r"另一条评论换了个角度"),
]

# Z3：图注与截图说明的机械重复。
META_CAPTIONS = [
    "网友原话，红圈标注关键句",
    "网友原话，红圈标注关键语句",
]
MAX_META_CAPTION = 1
MAX_SAME_SOURCE_CAPTION = 2

# Z6：公文连接词指纹（2026-12-25 方案2，借鉴头条热笔连接词指纹）。
# 口语化稿件几乎不用这类「书面收束/转折」连接词；密集出现是机器节奏与
# 低突发性（句长均匀）的典型信号，朱雀与平台 AI 低质治理都盯这个。
# 判据纯字符串、密度化，跨模型一致：
#   a) 单篇连接词总命中密度 >= 0.5/百字 判 FAIL；
#   b) 同一连接词在单篇出现 >= 3 次（复读）判 FAIL。
CONNECTIVE_WORDS = [
    "此外", "与此同时", "值得注意的是", "需要指出的是", "需要说明的是",
    "不难发现", "不难看到", "换言之", "换句话说", "由此可见", "综上",
    "总的来看", "归根到底", "值得一提", "就事论事",
]
# 密度上限：每 100 字连接词命中数（不含豁免段）。超过即 FAIL。
Z6_DENSITY_MAX_PER_100 = 0.5
# 同一连接词复读上限
Z6_REPEAT_MAX = 3

# Z4：口语标记不是越多越好。报告里的高片段出现过“凭什么…怪不得…”这种
# 没有新事实支撑的连续 react。密度上限按“同窗不同标记 >=4 且无具体细节”判。
FORMULAIC_SPOKEN = [
    "你看", "说白了", "说实话", "怪不得", "凭什么", "说穿了",
    "说到底", "要我说", "可见", "一句话",
]
MAX_FORMULAIC_PER_WINDOW = 3

# 可核查细节：数字、中文数量词、时间、地点、物件动作。用于判断口语是否落在事实上。
CONCRETE_RE = re.compile(
    r"[0-9０-９]|[一二三四五六七八九十百千万两]+(?:次|人|天|年|月|元|块|米|秒|分钟|张|笔)"
    r"|武汉|北京|重庆|成都|茶楼|直播间|法院|医院|门口|卡|流水|判决|合同|主播|公安|平台"
)

WS = re.compile(r"\s+")


def zh_len(s):
    return len(WS.sub("", s))


def seq_from_manifest(manifest):
    """按正文顺序取文本行。img 块取 caption，因为朱雀送检时图注同样入片段。"""
    out = []
    for i, b in enumerate(manifest.get("blocks", [])):
        t = str(b.get("type", ""))
        if t in ("p", "h2", "quote"):
            text = str(b.get("text", "")).strip()
            if text:
                out.append((i, t, text))
        elif t == "img":
            cap = str(b.get("caption", "")).strip()
            if cap:
                out.append((i, "img", cap))
    return out


def windows(text):
    n = len(text)
    if n <= SEGMENT_WINDOW:
        return [(0, text)]
    out = []
    for start in range(0, n - SEGMENT_WINDOW + 1, WINDOW_STEP):
        out.append((start, text[start:start + SEGMENT_WINDOW]))
    if (n - SEGMENT_WINDOW) % WINDOW_STEP:
        out.append((n - SEGMENT_WINDOW, text[n - SEGMENT_WINDOW:]))
    return out


def scan(manifest):
    """返回 (fails, warns, lines)。fails 非空即判不过。"""
    fails, warns, lines = [], [], []
    seq = seq_from_manifest(manifest)
    body_lines = [(i, t, x) for i, t, x in seq
                  if not x.startswith(FIXED_PREFIXES)]
    full = "\n".join(x for _, _, x in body_lines)

    # 空读保护（2026-12-25 补）：blocks 非空却一个块都读不出来，说明 manifest 是
    # 旧扁平结构 {"h2","p","img"}（历史稿）或结构损坏。静默 PASS 等于假绿，
    # 必须显式 FAIL 让人修结构，任何 Z 闸断言都不允许在 0 字正文上「通过」。
    if manifest.get("blocks") and not body_lines:
        fails.append(
            "Z0 blocks 结构不识别：manifest 有 blocks 但闸读不出任何 p/h2/quote 文本块。"
            "当前权威格式为 manifest_spec.md 的 {\"type\",\"text\"} 数组结构，"
            "旧扁平结构 {\"h2\",\"p\",\"img\"}（历史稿）不再支持，闸禁止空跑假绿。"
        )

    # Z1 段末套话
    for i, t, text in body_lines:
        if t != "p":
            continue
        tail = text[-50:]
        for phrase in CLOSER_HARD:
            if phrase in tail:
                fails.append(
                    f"Z1 段末套话：块{i} 段尾命中「{phrase}」。"
                    f"真实报告里这类收束句与 AIGC 0.99 片段共现，须改成具体动作或后果，"
                    f"不要替读者下结论。"
                )
                break

    # Z2 评论点评模板密度
    seen = set()
    for start, chunk in windows(full):
        hits = [p.pattern for p in REACTION_TEMPLATES if p.search(chunk)]
        if len(hits) >= 2:
            key = tuple(sorted(set(hits)))
            if key in seen:
                continue
            seen.add(key)
            fails.append(
                f"Z2 评论点评模板扎堆：正文约第 {start} 字起一个检测窗内出现 "
                f"{len(hits)} 类作者反应句（{'、'.join(hits[:4])}）。"
                f"保留一条，其余改成评论原话加具体增量。"
            )

    # Z3 图注块重复
    caps = [x for _, t, x in body_lines if t == "img"]
    meta_hits = [c for c in caps if c in META_CAPTIONS]
    if len(meta_hits) > MAX_META_CAPTION:
        fails.append(
            f"Z3 截图说明重复：同一句「{META_CAPTIONS[0]}」出现 {len(meta_hits)} 次。"
            f"每张图仍须标图源，但说明文字要写清画面主体，不得整句复读。"
        )
    src_cnt = {}
    for cap in caps:
        if cap.startswith("图源："):
            head = cap[len("图源："):]
            prefix = re.split(r"[（(，,]", head, maxsplit=1)[0].strip()
            if prefix:
                src_cnt[prefix] = src_cnt.get(prefix, 0) + 1
    for prefix, cnt in src_cnt.items():
        if cnt > MAX_SAME_SOURCE_CAPTION:
            fails.append(
                f"Z3 同一图源前缀重复：图源：{prefix} 出现 {cnt} 次。"
                f"报告高片段里连续图注块会把整段拉成 0.65 以上；"
                f"保留图源标注，但把画面主体写进前缀或合并同场景图。"
            )

    # Z4 口语标记堆砌且无具体细节。按单段判，避免上一段的具体事实替下一段的
    # 空感叹“背锅”；跨段的模板扎堆已由 Z2 覆盖。
    for i, t, text in body_lines:
        if t != "p":
            continue
        markers = sorted({w for w in FORMULAIC_SPOKEN if w in text})
        if len(markers) <= MAX_FORMULAIC_PER_WINDOW:
            continue
        detail = len(CONCRETE_RE.findall(text))
        msg = (f"Z4 口语标记密堆：块{i} 一段里出现 {len(markers)} 类反应词"
               f"（{'、'.join(markers[:6])}）")
        if detail < 2:
            fails.append(msg + f"，本段仅 {detail} 处可核查细节。"
                               f"把反应词换成数字、时间、地点或物件动作。")
        else:
            warns.append(msg + f"，本段有 {detail} 处细节，人工确认不是连续感叹。")

    # Z6 公文连接词指纹（密度 + 复读双判据）
    # 统计口径：只算正文 p/h2/quote 与图注，豁免段（FIXED_PREFIXES）已在上游剔掉
    total_hits = 0
    per_word = {}
    for i, t, text in body_lines:
        for w in CONNECTIVE_WORDS:
            c = text.count(w)
            if c:
                total_hits += c
                per_word[w] = per_word.get(w, 0) + c
    body_chars = zh_len(full)
    if body_chars > 0 and total_hits > 0:
        density = total_hits / (body_chars / 100.0)
        if density >= Z6_DENSITY_MAX_PER_100:
            fails.append(
                f"Z6 公文连接词密堆：正文连接词命中 {total_hits} 处，密度 {density:.2f}/百字"
                f"（上限 {Z6_DENSITY_MAX_PER_100}）。这类书面转折词是机器节奏指纹，"
                f"换成口语过渡或直接删，让事实自己说话。"
            )
    for w, c in per_word.items():
        if c >= Z6_REPEAT_MAX:
            fails.append(
                f"Z6 同一连接词复读：「{w}」出现 {c} 次（上限 {Z6_REPEAT_MAX - 1}）。"
                f"保留一处，其余删掉或换具体动作。"
            )

    # Z5 收尾段落不能只剩抽象感慨（提示，不单独判废）
    paras = [x for i, t, x in body_lines if t == "p"]
    if paras:
        last = paras[-1]
        if not CONCRETE_RE.search(last):
            warns.append("Z5 末段无可核查细节：结尾只留抽象感慨，容易形成 0.99 尾片段。"
                         "建议补一条已核实事实或具体动作后再收。")

    lines.append(f"扫描 {len(body_lines)} 个文本块 / 正文约 {zh_len(full)} 字 / 图注 {len(caps)} 条")
    lines.append(f"Z1 段末套话命中 {sum(1 for f in fails if f.startswith('Z1'))} 处")
    lines.append(f"Z2 模板扎堆命中 {sum(1 for f in fails if f.startswith('Z2'))} 处")
    lines.append(f"Z3 图注重复命中 {sum(1 for f in fails if f.startswith('Z3'))} 处")
    lines.append(f"Z4 口语密堆命中 {sum(1 for f in fails if f.startswith('Z4'))} 处"
                 f" / WARN {sum(1 for w in warns if w.startswith('Z4'))} 处")
    lines.append(f"Z6 公文连接词指纹命中 {sum(1 for f in fails if f.startswith('Z6'))} 处"
                 f"（连接词共 {total_hits} 次）")
    return fails, warns, lines


def report(fails, warns, lines, label):
    out = ["=" * 66, f"朱雀高片段硬化闸：{label}", "=" * 66] + lines
    if fails:
        out.append(f"❌ FAIL {len(fails)} 项")
        out += ["   - " + x for x in fails]
    else:
        out.append("✅ 报告驱动的高风险结构已清零（不替代朱雀实测）")
    if warns:
        out.append(f"⚠️ WARN {len(warns)} 项")
        out += ["   - " + x for x in warns]
    out.append(f"VERDICT = {'FAIL' if fails else 'PASS'}")
    return out


# ---------------------------------------------------------------------------
# 自检：正样本放行，四类坏样本逐个判红，证明断言不是装饰
# ---------------------------------------------------------------------------
GOOD = {
    "blocks": [
        {"type": "p", "text": "10月13日，他带了六张卡去武汉一家茶楼。对方让他收二十万，再刷回去。"},
        {"type": "img", "caption": "图源：极目新闻押解全景"},
        {"type": "p", "text": "有网友问，钱从银行流水过了一遍，为什么还是找不回来。涉诈钱一到手就被拆开转走，等风控反应过来，已经过了几个省市。"},
        {"type": "img", "caption": "图源：本篇评论区首条热评，圈出追赃那一句"},
        {"type": "p", "text": "江岸公安提醒贷款走正规渠道。那六张卡全被冻了，工钱也没借成。"},
    ],
    "disclaimer": "免责声明：测试文案",
    "publish_time": "【推荐发布时间】早7:30",
}


def _with(extra):
    m = json.loads(json.dumps(GOOD))
    m["blocks"] = m["blocks"] + extra
    return m


BAD_CLOSER = _with([{"type": "p", "text": "我后来又翻了一遍判决书，上面写着刑拘两个字。就这么简单。"}])
BAD_REACTION = _with([
    {"type": "p", "text": "有条评论我记到现在，我盯着这行字看了半天。另一条评论换了个角度，问论陪伴谁能比得过豆包。"},
])
BAD_CAPTION = _with([
    {"type": "img", "caption": "网友原话，红圈标注关键句"},
    {"type": "img", "caption": "网友原话，红圈标注关键句"},
])
BAD_SOURCE = {
    "blocks": [{"type": "img", "caption": f"图源：央视新闻（原文图）第 {i} 张"} for i in range(1, 4)]
               + [{"type": "p", "text": "这是一段有具体事实的正文，2024年有三百八十八万职业主播。"}],
}
BAD_SPOKEN = _with([
    {"type": "p", "text": "你看，说白了，凭什么，怪不得，要我说，说穿了，这事儿就是没人管。"},
])
BAD_CONNECTIVE = _with([
    {"type": "p", "text": "此外，警方通报称钱款已被追回。此外，受害者家属表示认可。此外，法院已结案。"},
])
# 旧扁平结构历史稿：闸必须显式判红（Z0 空读保护），不得静默 PASS 假绿
BAD_OLD_FORMAT = {
    "blocks": [
        {"h2": "旧结构标题", "p": "这是一段旧扁平结构的正文，闸应判结构不识别。", "img": "figs/x.jpg"},
        {"h2": "旧结构标题二", "p": "旧格式第二段，同样读不出来，Z0 必须拦。", "img": "figs/y.jpg"},
    ],
}


def self_test():
    ok = True
    print("=" * 66)
    print("zhuque_harden self-test（好稿放行，报告驱动病灶逐个判红）")
    print("=" * 66)
    f, w, _ = scan(GOOD)
    good_ok = not f
    ok = ok and good_ok
    print(f"[{'PASS' if good_ok else 'RED '}] 合格样本应放行 → FAIL {len(f)}")
    for x in f:
        print("        " + x)

    cases = [
        ("Z1 段末套话应判红", BAD_CLOSER, "Z1"),
        ("Z2 反应模板扎堆应判红", BAD_REACTION, "Z2"),
        ("Z3 重复截图说明应判红", BAD_CAPTION, "Z3"),
        ("Z3 同一图源三次应判红", BAD_SOURCE, "Z3"),
        ("Z4 无细节口语密堆应判红", BAD_SPOKEN, "Z4"),
        ("Z6 公文连接词复读应判红", BAD_CONNECTIVE, "Z6"),
        ("Z0 旧扁平结构应判红不假绿", BAD_OLD_FORMAT, "Z0"),
    ]
    for name, manifest, tag in cases:
        f, w, _ = scan(manifest)
        hit = any(x.startswith(tag) for x in f)
        ok = ok and hit
        print(f"[{'PASS' if hit else 'RED '}] {name} → {'命中' if hit else '未命中'}")
        if not hit:
            print("        RED：断言未生效，闸是装饰")
    print("=" * 66)
    print(f"ALL_PASS = {ok}")
    return ok


def main(argv):
    if "--selftest" in argv or "--self-test" in argv:
        sys.exit(0 if self_test() else 2)
    if "--text" in argv:
        i = argv.index("--text")
        if i + 1 >= len(argv):
            print("ERROR: --text 后须给文本")
            sys.exit(2)
        text = argv[i + 1].replace("\\n", "\n")
        manifest = {"blocks": [{"type": "p", "text": p} for p in text.split("\n") if p.strip()]}
        label = "--text"
    else:
        paths = [a for a in argv if not a.startswith("--")]
        if not paths:
            print(__doc__)
            sys.exit(0)
        label = paths[0]
        with open(label, "r", encoding="utf-8") as fh:
            manifest = json.load(fh)
    fails, warns, lines = scan(manifest)
    print("\n".join(report(fails, warns, lines, label)))
    sys.exit(1 if fails else 0)


if __name__ == "__main__":
    main(sys.argv[1:])
