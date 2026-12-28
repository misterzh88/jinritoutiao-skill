# -*- coding: utf-8 -*-
"""skeleton_diversity.py — 正文骨架防模板化轮换闸（2026-12-25 方案4，模型无关）

为什么需要这道闸
================================================================================
单篇十闸全绿，管的是「这一篇读得顺不顺、像不像人写的」，管不了「5 篇连产
是不是一个腔」。5 篇全用叙事铺陈、或全堆数据、或全引对话，读者刷到第 2 篇
就察觉模板化，划走。借鉴开源头条热笔「叙事/数据/对话三骨架轮换」，落成
纯字符串判据：先给每篇正文判一个骨架指纹，再对同批 5 篇做去重。

三条判据（批量层，输入同批 ≥3 篇）
--------------------------------------------------------------------------------
  S1 骨架判定   每篇正文归入 叙事 / 数据 / 对话 三型之一（取命中特征最多的型）
  S2 去重下限   同批 5 篇去重后骨架种类 < 3 种 → 整批 RED（须换至少 1 篇骨架）
  S3 同型扎堆   同一骨架出现 ≥4 篇 → 整批 RED（说明整批在抄同一套路）

单篇也可跑：`python skeleton_diversity.py <manifest.json>` 输出该篇骨架指纹，
供步骤4写文时主动换骨架参考。批量：传多个 manifest 路径。

用法
================================================================================
  python skeleton_diversity.py m1.json m2.json m3.json m4.json m5.json
  python skeleton_diversity.py --selftest
退出码
  0  批量骨架足够多样 / 单篇正常输出
  1  批量骨架单一（S2 或 S3 FAIL）
  2  输入错误
"""
import json
import sys
from pathlib import Path

# 各骨架的字符串特征词。命中越多越像该型；纯字符串，跨模型一致。
# 叙事：场景铺陈 + 时间线 + 动作
NARRATIVE = ["那天", "早上", "下午", "晚上", "随后", "然后", "走进", "翻出",
             "掏出", "拍", "喊", "冲", "跑", "蹲", "坐在", "站在", "门口", "现场",
             "镜头", "监控", "画面", "当时"]
# 数据：量化 + 统计 + 对比
DATA = ["占", "比例", "万", "亿", "统计", "据", "数据", "共", "累计", "平均",
        "同比", "环比", "增长", "下跌", "元", "元/月", "个", "张", "条", "笔",
        "超过", "不足", "翻", "倍"]
# 对话：引号成对 + 直接引语
DIALOGUE = ["「", "」", "“", "”", "说", "问", "答", "回复", "回我", "跟他说",
            "她讲", "他提", "原话", "我问他", "对方说", "对方回"]

MIN_LEN = 60  # 正文去空白 < 60 字，骨架判定不可靠，记 OTHER 不参与去重


def _zh_len(s):
    import re
    return len(re.sub(r"\s+", "", str(s)))


def body_text(manifest):
    out = []
    for b in manifest.get("blocks", []):
        if b.get("type") in ("p", "h2", "quote"):
            t = str(b.get("text", "")).strip()
            if t and not t.startswith("免责声明"):
                out.append(t)
    return "\n".join(out)


def fingerprint(manifest):
    """返回该篇骨架指纹：叙事 / 数据 / 对话 / OTHER（取命中特征最多的一型）。"""
    text = body_text(manifest)
    if _zh_len(text) < MIN_LEN:
        return "OTHER"
    scores = {
        "叙事": sum(text.count(w) for w in NARRATIVE),
        "数据": sum(text.count(w) for w in DATA),
        "对话": sum(text.count(w) for w in DIALOGUE),
    }
    best = max(scores, key=lambda k: scores[k])
    if scores[best] == 0:
        return "OTHER"
    return best


def check_batch(manifests):
    """批量判 S2/S3。manifests 为 list[manifest]。返回 (ok, lines)。"""
    from collections import Counter
    fps = [fingerprint(m) for m in manifests]
    valid = [f for f in fps if f != "OTHER"]
    cnt = Counter(valid)
    kinds = len(cnt)
    # 空读保护（2026-12-25 补）：总篇数 ≥3 却全部判 OTHER，说明 blocks 结构不识别
    # （旧扁平结构历史稿），静默跳过等于假绿，必须 RED 让人修结构。
    # 仅当总篇数本身 <3（单篇或两篇参考跑）时才允许 OTHER 跳过。
    if len(fps) >= 3 and not valid:
        ok = False
        lines = ["=" * 58, "正文骨架防模板化闸（%d 篇）" % len(fps), "=" * 58]
        lines.append("  各篇骨架：" + " / ".join(fps))
        lines.append("❌ 空读保护：全部篇目判 OTHER（正文读不出或过短），"
                     "blocks 结构须为 manifest_spec.md 的 {\"type\",\"text\"} 新格式，判 RED。")
        lines.append(f"SKELETON_VERDICT = RED")
        return ok, lines
    s2_ok = kinds >= 3 or len(valid) < 3
    # S3：同型扎堆 ≥4 篇
    heavy = {k: v for k, v in cnt.items() if v >= 4}
    s3_ok = not heavy
    ok = s2_ok and s3_ok
    lines = ["=" * 58, "正文骨架防模板化闸（%d 篇）" % len(fps), "=" * 58]
    lines.append("  各篇骨架：" + " / ".join(fps))
    note = "" if kinds >= 3 else "（可判篇不足 3，跳过下限）" if len(valid) < 3 else ""
    lines.append(f"{'✅' if s2_ok else '❌'} S2 骨架种类：{kinds} 种{note}，须 ≥3 种")
    if heavy:
        lines.append("❌ S3 同型扎堆：" + "、".join(f"{k}×{v}" for k, v in heavy.items())
                     + "（同型 ≥4 篇判 RED）")
    else:
        lines.append("✅ S3 无同型 ≥4 篇扎堆")
    lines.append("-" * 58)
    lines.append(f"SKELETON_VERDICT = {'PASS' if ok else 'RED'}")
    if not ok:
        lines.append("RED：须按 S1 指纹换至少 1 篇正文骨架（叙事↔数据↔对话），重出后再批")
    return ok, lines


def self_test():
    from collections import Counter
    def m(text):
        return {"blocks": [{"type": "p", "text": text}]}

    narr = m("那天早上他走进茶楼，随后掏出六张卡，坐在门口等对方。监控画面拍清了他冲进去又跑出来的过程，现场蹲着几个围观的人。" * 3)
    data = m("统计显示，该平台去年累计处理违规 3.2 万条，同比翻了一倍，共覆盖 18 个省份，平均每个省超过 1700 条，占比最高的翻了两倍。" * 3)
    dia = m("「钱你给多少？」他问。「两万行不行？」对方回我。我问他能不能再少点，他说没得谈。我问他凭啥，他原话是不好商量。" * 4)
    ok, lines = check_batch([narr, data, dia, narr, data])
    good = ok  # 叙事×2 数据×2 对话×1 → 3 种，且无同型 ≥4
    print("\n".join(lines))
    print("-" * 58)
    bad, blines = check_batch([narr, narr, narr, narr, narr])
    bad_red = not bad  # 全叙事 → S2 种类 1 <3 RED
    print("全叙事批应判 RED →", "RED" if bad_red else "误绿")
    allok = good and bad_red
    print("=" * 58)
    print(f"ALL_PASS = {allok}")
    return allok


def main(argv):
    if "--selftest" in argv or "--self-test" in argv:
        sys.exit(0 if self_test() else 2)
    paths = [a for a in argv if not a.startswith("--")]
    if not paths:
        print(__doc__)
        sys.exit(0)
    manifests = []
    for p in paths:
        manifests.append(json.loads(Path(p).read_text(encoding="utf-8")))
    if len(manifests) == 1:
        print("骨架指纹：%s" % fingerprint(manifests[0]))
        print("(写步骤4时参考：若同批已多篇此骨架，换另一型)")
        return
    ok, lines = check_batch(manifests)
    print("\n".join(lines))
    sys.exit(0 if ok else 1)


if __name__ == "__main__":
    main(sys.argv[1:])
