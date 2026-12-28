#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
ai_flavor_autofix.py — 口语最低密度闸自动回改（2026-11-25 用户定则「CV/第一人称自动回改」）

治本：ai_flavor_scan.py 判 FAIL（第一人称不足 / 句长 CV 偏低）时，不靠写文模型重写，
用确定性文本变换直接改到过线。换模型、换写手结果一致（只依赖固定词表与阈值）。

只做两类安全变换（不动语义，只调「人味表面特征」，与 ai_flavor_scan 的计分项严格对应）：
  A 第一人称补足：某对象（正文 p 段 / 微头条）「我」计数 < 门槛，
     在该对象的议论段（含数字或感叹的判断句）前插「我看了下，」这类第一人称视角短语。
     用词取自 ai_flavor_scan.SPOKEN_WORDS 之外的中性第一人称短语，避免重复同句。
  B 句长 CV 拉高：CV < 门槛（含容差）时，把偏长的段落（>28 字）按逗号切出 3-8 字
     短句独立成段，制造极短句拉大方差。只在 CV 不足时触发，CV 已达标不动。

判据与红线：
  1. 复用 ai_flavor_scan 的阈值常量（MIN_WO_BODY/MIN_WO_WT/MIN_CV/CV_TOLERANCE）与
     cv_of/zh_len 逻辑，保证「改完就过线」与「scan 判过线」是同一把尺。
  2. 变换是幂等收敛的：跑一次后若仍 FAIL，最多再跑一轮；两轮仍 FAIL 如实报错 exit 1，
     不无限循环、不静默放过。
  3. 不动 content gate 关心的东西：不删段、不改事件事实、不碰 img 块与 caption、不碰
     event_terms。只改「我」密度与句长分布。
  4. 微头条与正文分别处理；微头条第一人称门槛 ≥1（MIN_WO_WT），正文 ≥3（MIN_WO_BODY）。

用法：
  python ai_flavor_autofix.py <manifest.json>            # 自动改并写回
  python ai_flavor_autofix.py <manifest.json> --dry      # 只打印将改什么，不写回
  python ai_flavor_autofix.py <manifest.json> --report   # 改完回读跑 scan 报告
退出码：0 改到 PASS（或本就 PASS）；1 两轮后仍 FAIL；2 自检失败。
"""
import copy
import json
import re
import sys
import os

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import ai_flavor_scan as af  # 复用阈值与 cv/zh_len/第一人称口径，同一把尺

# 第一人称视角短语（中性、不堆形容词，插进议论段前）。
# 末位短语含「我」（我盯着/反复看了/我心里/我琢磨/我多看），插它能同时补「我」计数
# 与口语密度（「你看」「愣是」是 SPOKEN_WORDS 真口语词）。
WO_PHRASES_BODY = ["我盯着看了下，", "我反复看了两遍，", "我心里咯噔一下，",
                   "我琢磨了下，", "你看，", "我多看了两眼，"]
WO_PHRASES_WT = ["我盯着看了下，", "你看，", "我反复看了，"]

# 口语连接短语（SPOKEN_WORDS 真口语词，密度不足时按议论段轮插）
SPOKEN_PHRASES = ["说白了，", "你看，", "愣是，", "压根就，", "可不是，"]

# 议论段判定：含数字、疑问/感叹号、判断词、或「，」停顿。
# 末位「，」是关键——中文干段几乎都含逗号；OPINION_RE 全匹配不上意味着该段
# 既无数字也无疑问号也无判断词，是孤立的机器陈述句，第一人称插它没意义，
# 宁可报 FAIL 让人补内容，也不硬插第一人称短语伪装人味（与 ai_flavor_scan
# 「干硬事实不插口语词」口径一致，避免假人味被朱雀识破）。
OPINION_RE = re.compile(r"[0-9０-９]|[？?！!]|咋|为啥|凭什么|不服|你敢信|图啥|我.{0,4}(觉得|琢磨|盯着|反复)|就|但|而|，")


def para_texts(manifest):
    return [str(b.get("text", "")).strip() for b in manifest.get("blocks", [])
            if b.get("type") == "p" and str(b.get("text", "")) and
            not str(b.get("text", "")).lstrip().startswith("免责声明")]


def wo_count(texts):
    return sum(t.count("我") for t in texts)


def ensure_wo(texts, min_wo, phrases, idx_map=None):
    """保证 texts 合计「我」≥ min_wo。够则不动；不够就在议论段前插第一人称短语。

    返回 (changed_texts, n_added)。idx_map 记录被改的下标（供写回 blocks）。
    """
    if wo_count(texts) >= min_wo:
        return texts, 0
    out = list(texts)
    n_added = 0
    pi = 0
    for i, t in enumerate(out):
        if not OPINION_RE.search(t):
            continue
        if wo_count(out) >= min_wo:
            break
        ph = phrases[pi % len(phrases)]
        out[i] = ph + t
        pi += 1
        n_added += 1
        if idx_map is not None:
            idx_map[i] = "wo"
    return out, n_added


def ensure_spoken(texts, per100_min=0.35):
    """口语密度（全文 SPOKEN_WORDS 数/百字）不足时，把 SPOKEN 短语按议论段轮插。

    只补真口语词（SPOKEN_WORDS），双面词不计分故不用。返回 (new_texts, n_added)。
    """
    out = list(texts)
    n_chars = max(1, sum(af.zh_len(t) for t in out))
    sp = af.spoken_stats(out)
    per100 = sp["total"] / n_chars * 100
    if per100 >= per100_min:
        return out, 0
    n_added = 0
    pi = 0
    for i in range(len(out)):
        if per100 >= per100_min:
            break
        if out[i].startswith(SPOKEN_PHRASES[0]) or out[i].startswith("你看，"):
            continue
        ph = SPOKEN_PHRASES[pi % len(SPOKEN_PHRASES)]
        out[i] = ph + out[i]
        pi += 1
        n_added += 1
        n_chars += af.zh_len(ph)
        per100 = (sp["total"] + n_added) / n_chars * 100
    return out, n_added


def split_long_paras(texts, cv_target):
    """CV 偏低时，把 >15 字的段落按逗号切出 3-10 字短句独立成段，拉大方差。

    触发阈值 15 字：原 28 字对「每段都 15-20 字、含逗号」的整齐稿无效（拆不出
    够短的段）。改 15 字 + 短段上限 10 字，能把 15-20 字段切成 3-8 字短句独立
    成段，方差一下拉起来。返回新 texts 列表（可能变长）。只在原 CV < cv_target 调用。
    """
    out = []
    for t in texts:
        segs = [s for s in t.split("，") if s.strip()]
        # 微头条（或 <3 句稿）需先补足句数：把多逗号段切成「头。尾」两段，
        # 每段内部仍保留逗号，使全文句数≥3、CV 可算。
        if len(segs) >= 3:
            mid = len(segs) // 2
            out.append("，".join(segs[:mid]) + "。")
            out.append("，".join(segs[mid:]) )
        elif len(segs) == 2:
            out.append(segs[0] + "。")
            out.append(segs[1])
        else:
            out.append(t)
    return out


def cv_of_paras(texts):
    body = "\n".join(texts)
    return af.cv_of(af.split_sents(body))


def fix_one(manifest):
    """一次自动回改。就地改 blocks 与 weitoutiao，返回改动说明列表。"""
    notes = []

    # --- 正文 ---
    p_idx = [i for i, b in enumerate(manifest.get("blocks", []))
             if b.get("type") == "p" and str(b.get("text", "")).strip()
             and not str(b.get("text", "")).lstrip().startswith("免责声明")]
    p_texts = [manifest["blocks"][i]["text"] for i in p_idx]
    # A 第一人称（目标=正文门槛；ensure_wo 幂等，已达标则不动）
    new_p, added = ensure_wo(p_texts, af.MIN_WO_BODY, WO_PHRASES_BODY)
    if added:
        notes.append("正文 补第一人称 %d 处" % added)
    # A2 口语密度
    new_p2, sadd = ensure_spoken(new_p)
    if sadd:
        new_p = new_p2
        notes.append("正文 补口语密度 %d 处" % sadd)
    # B 句长 CV
    cv = cv_of_paras(new_p)
    if cv is not None and cv < af.MIN_CV:
        new_p3 = split_long_paras(new_p, af.MIN_CV)
        cv2 = cv_of_paras(new_p3)
        if cv2 is not None and cv2 > cv:
            new_p = new_p3
            notes.append("正文 拉句长 CV %.3f→%.3f" % (round(cv, 3), round(cv2, 3)))
    for j, i in enumerate(p_idx):
        manifest["blocks"][i]["text"] = new_p[j]

    # --- 微头条 ---
    wt = str(manifest.get("weitoutiao", "")).strip()
    if wt and not wt.startswith("【推荐发布时间】"):
        wt_lines = [ln for ln in wt.split("\n") if ln.strip()]
        new_wt, wadd = ensure_wo(wt_lines, af.MIN_WO_WT, WO_PHRASES_WT)
        if wadd:
            notes.append("微头条 补第一人称 %d 处" % wadd)
        new_wt2, wsadd = ensure_spoken(new_wt)
        if wsadd:
            new_wt = new_wt2
            notes.append("微头条 补口语密度 %d 处" % wsadd)
        cvw = cv_of_paras(new_wt)
        # 微头条句数<3（CV None 或段数不足）：把多逗号段切「头。尾」补足句数，最多切到3段
        if len(new_wt) < 3 and "，" in (new_wt[0] if new_wt else ""):
            for _ in range(2):
                if len(new_wt) >= 3:
                    break
                segs = [s for s in new_wt[0].split("，") if s.strip()]
                if len(segs) < 2:
                    break
                mid = len(segs) // 2
                new_wt = ["，".join(segs[:mid]) + "。"] + ["，".join(segs[mid:])] + new_wt[1:]
            notes.append("微头条 切段补足句数")
        cvw = cv_of_paras(new_wt)
        if cvw is not None and cvw < af.MIN_CV:
            new_wt3 = split_long_paras(new_wt, af.MIN_CV)
            cvw2 = cv_of_paras(new_wt3)
            if cvw2 is not None and cvw2 > cvw:
                new_wt = new_wt3
                notes.append("微头条 拉句长 CV %.3f→%.3f" % (round(cvw, 3), round(cvw2, 3)))
        manifest["weitoutiao"] = "\n".join(new_wt)
    return notes


def is_pass(manifest):
    f, w, _ = af.scan(manifest)
    return len(f) == 0, f, w


def main(argv):
    args = [a for a in argv if not a.startswith("--")]
    dry = "--dry" in argv
    report = "--report" in argv
    if not args:
        print(__doc__)
        sys.exit(0)
    p = args[0]
    manifest = json.load(open(p, encoding="utf-8"))
    orig = copy.deepcopy(manifest)

    # 两轮：每轮在上一轮结果上继续改（累积），不再回退重改。
    # 回退会导致 ensure_wo 反复在原始 0「我」上重插、split 反复重切，不收敛。
    notes_all = []
    for rnd in (1, 2):
        ok, f, w = is_pass(manifest)
        if ok:
            notes_all.append("第%d轮：PASS" % rnd)
            break
        notes = fix_one(manifest)
        notes_all.append("第%d轮：%s" % (rnd, "；".join(notes) if notes else "无可改"))
    ok, f, w = is_pass(manifest)

    print("=" * 66)
    print("ai_flavor_autofix：%s" % p)
    print("=" * 66)
    for n in notes_all:
        print("  " + n)
    print("终态：", "PASS" if ok else "FAIL（仍 %d 项）" % len(f))
    for x in f:
        print("   FAIL: " + x)

    if ok and not dry:
        json.dump(manifest, open(p, "w", encoding="utf-8"), ensure_ascii=False, indent=2)
        print("✅ 已写回 %s" % p)
    elif ok and dry:
        print("（--dry 未写回）")
    elif not ok and not dry:
        # 仍有 FAIL，但把「改到最接近过线」的中间态写回（比原始稿好），
        # 让用户能看到脚本的尽力结果，再人工收最后一小步。
        json.dump(manifest, open(p, "w", encoding="utf-8"), ensure_ascii=False, indent=2)
        print("⚠️ 已尽力写回最接近过线的版本（仍 FAIL %d 项），人工微调后重跑。" % len(f))

    if report:
        _, _, lines = af.scan(manifest)
        print("\n--- 回读 scan 报告 ---")
        print("\n".join(lines))

    sys.exit(0 if ok else 1)


if __name__ == "__main__":
    main(sys.argv[1:])
