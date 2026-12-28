# -*- coding: utf-8 -*-
"""今日头条技能 · 现象级硬标准自检（步骤 4 现象级达标闸门，2026-11-14 起永久硬化）

用途：把「冲现象级」从 prose 期望变成机器可判的硬闸门。本脚本回读 manifest.json，
对 4 条可失败断言逐条判红绿，全绿才允许进入交付；任一 FAIL 即退出码 1，禁止交付。
设计原则与 selfcheck_images.py 一致：不拿日志当结论，回读真实字段终判；带故障注入
（--self-test）证明每条断言「能红也能绿」，换任何模型执行都不复发。

6 条现象级硬断言（均为现象级强特征，可机器判定；7 维里首字唤醒/搜索覆盖/情绪强度 3 维
  最难机判，列在 SKILL 现象级核对清单由人工过，不进本脚本，避免启发式阈值不稳破坏模型无关性）
  V1 结尾互动钩子：正文末尾须有「站队/提问」钩子（问号或互动词），拉评论与转发。
  V2 标题认知反差：标题须含 ≥1 个具体数字 且 含 ≥1 个反差/结果词（双数字锚点是现象级强特征）。
  V3 结果前置：正文前 20% 段落须命中任意冲突词（开头有张力），且标题命中的反差词至少 1 个
     出现在正文前 40% 段落（标题承诺在开头兑现），情绪峰值不能全堆结尾，冷启动完读才不塌。
  V4 微头条网感：微头条首段须含数字或反差词（前 60 字），且全文须含第一人称「我」（真实在场感）。
  V5 具体性：正文数字密度 ≥0.5 个/百字（空话连篇、无干货的会红）。
  V6 后果闭环：正文须含 ≥2 个不同冲突/后果词（后果链断裂的会红）。

用法：
  python selfcheck_viral.py <manifest.json>
  python selfcheck_viral.py --self-test

退出码 0 全过，1 有断言失败，须回改 manifest 后重跑；禁止带红交付。
"""
import argparse
import json
import re
import sys
from pathlib import Path

# 反差/结果词库（标题与正文共用）。命中即认为该位置带冲突张力。
CLASH_WORDS = [
    "只剩", "竟", "居然", "逼到", "逼出", "打脸", "反转", "反了", "取消",
    "围堵", "报警", "转让", "挂牌", "干不下去", "掉了一半", "免费", "限",
    "只给", "松口", "扛不住", "连夜", "改", "撤", "禁", "涨", "跌", "翻车",
]
# 结尾互动钩子词（V1）
INTERACT_WORDS = ["聊聊", "说说", "你看", "你怎么", "评论区", "该不该", "支持", "看法", "站"]
# 正文按块拼接后的段落分隔（用换行近似）
BLOCK_SPLIT = re.compile(r"\s+")


def _paras(blocks):
    """取 manifest.blocks 中所有 type=p 的正文段，按顺序返回文本列表。"""
    return [str(b.get("text", "")).strip() for b in blocks if b.get("type") == "p"]


def _clash_hits(text):
    return [w for w in CLASH_WORDS if w in text]


def check_viral(manifest):
    """返回 [(name, ok, detail), ...]，4 条现象级断言。"""
    res = []
    title = str(manifest.get("title", "")).strip()
    blocks = manifest.get("blocks", [])
    paras = _paras(blocks)
    body = "\n".join(paras)
    weit = str(manifest.get("weitoutiao", "")).strip()

    # V1 结尾互动钩子：最后 2 个正文段内必须出现问号或互动词
    tail = "\n".join(paras[-2:]) if paras else ""
    v1 = ("?" in tail) or ("？" in tail) or any(w in tail for w in INTERACT_WORDS)
    res.append(("V1 结尾互动钩子（问号或站队提问）", v1,
                ("末2段含问号/互动词" if v1 else "末尾无互动钩子，评论与转发会被拖累")))

    # V2 标题认知反差：≥1 个阿拉伯数字 且 ≥1 个反差/结果词
    title_nums = re.findall(r"\d+", title)
    title_clash = _clash_hits(title)
    v2 = len(title_nums) >= 1 and len(title_clash) >= 1
    res.append(("V2 标题认知反差（数字锚点+反差词）", v2,
                (f"数字{title_nums} 反差词{title_clash}" if v2 else
                 f"标题缺数字锚点或缺反差词（数字{title_nums} 反差词{title_clash}）")))

    # V3 结果前置（按段判，字数法在短样本会误判）：
    # ① 正文前 20% 段落须命中任意冲突词（开头要有张力，冷启动不塌）；
    # ② 标题命中的反差词至少 1 个须出现在正文前 40% 段落（标题承诺在开头兑现，M7 钩子链一致）。
    if title_clash:
        n_par = max(1, len(paras))
        p20 = max(1, int(round(n_par * 0.2)))
        p40 = max(1, int(round(n_par * 0.4)))
        head20 = "\n".join(paras[:p20])
        head40 = "\n".join(paras[:p40])
        c_any20 = _clash_hits(head20)
        c_title40 = [w for w in title_clash if w in head40]
        v3 = len(c_any20) >= 1 and len(c_title40) >= 1
        res.append(("V3 结果前置（前20%段有冲突张力 且 标题反差词进前40%段）", v3,
                    (f"前{p20}段冲突词{c_any20} 标题词进前{p40}段={c_title40}" if v3 else
                     f"前{p20}段冲突词{c_any20} 标题反差词{title_clash}进前{p40}段={c_title40}，需同时满足")))
    else:
        res.append(("V3 结果前置", False, "无标题反差词可判，须先满足 V2"))

    # V4 微头条网感：首段前 60 字含数字或反差词，且全文含「我」
    wt_head = weit[:60]
    wt_hook = (re.search(r"\d+", wt_head) is not None) or _clash_hits(wt_head)
    wt_wo = ("我" in weit)
    v4 = wt_hook and wt_wo
    res.append(("V4 微头条网感（首段钩子+第一人称）", v4,
                (f"首段钩子={bool(wt_hook)} 第一人称={wt_wo}" if v4 else
                 f"微头条首段缺数字/反差钩子({bool(wt_hook)})或缺第一人称「我」({wt_wo})")))

    # V5 具体性（数字密度，机器稳定判）：正文数字个/百字 ≥ 0.5。空话连篇、无干货的会红。
    body_chars = len(BLOCK_SPLIT.sub("", body)) or 1
    body_nums = re.findall(r"\d+", body)
    density = len(body_nums) / body_chars * 100
    v5 = density >= 0.5
    res.append(("V5 具体性（正文数字密度≥0.5个/百字）", v5,
                f"{len(body_nums)} 个数字 / {body_chars} 字 = {density:.2f}/百字"))

    # V6 后果闭环（冲突词密度，机器稳定判）：正文须含 ≥2 个不同冲突/后果词。
    body_clash = _clash_hits(body)
    v6 = len(body_clash) >= 2
    res.append(("V6 后果闭环（正文≥2个冲突/后果词）", v6,
                (f"命中 {body_clash}" if v6 else "正文冲突词不足 2 个，后果链断裂")))

    return res


def self_test():
    """构造最小 manifest 样本，注入 4 类故障，证明每条断言都能红也能绿。"""
    good = {
        "title": "排了200米队后，零元面馆只剩4类人免费",
        "blocks": [
            {"type": "p", "text": "南京一条商业街，面馆门口队伍最长见过两三百米，11月13日隔壁带人上门围堵、店员报了警。"},
            {"type": "p", "text": "老板连夜改规则，取消所有人免费，只给4类人，残障、老人、环卫工、外卖员。"},
            {"type": "p", "text": "周边小店客流掉了，有人挂牌转让，账算不下去。"},
            {"type": "p", "text": "一碗0元的面喂得饱肚子，却喂不平整条街的账。你支持这种面馆吗？评论区说说你的看法。"},
        ],
        "weitoutiao": "南京一碗0元的面，把一条街小店生意逼到挂牌转让。我看完挺不是滋味。",
    }
    base = self_test_cases(good)
    good_pass = all(ok for _, ok, _ in self_test_cases(good))

    # 故障1：删结尾互动钩子 → V1 应红
    bad1 = json.loads(json.dumps(good))
    bad1["blocks"][-1]["text"] = "一碗面喂得饱肚子，却喂不平整条街的账。"
    v1_red = next(r for r in self_test_cases(bad1) if r[0].startswith("V1"))[1] is False

    # 故障2：标题去掉数字与反差词 → V2 应红
    bad2 = json.loads(json.dumps(good))
    bad2["title"] = "零元面馆的故事"
    v2_red = next(r for r in self_test_cases(bad2) if r[0].startswith("V2"))[1] is False

    # 故障3：把结果词「围堵」从头段移到末尾 → V3 应红
    bad3 = json.loads(json.dumps(good))
    bad3["blocks"][0]["text"] = "南京一条商业街，面馆门口队伍最长见过两三百米。"
    bad3["blocks"][-1]["text"] = "最后隔壁带人上门围堵，店员报了警。你支持吗？"
    v3_red = next(r for r in self_test_cases(bad3) if r[0].startswith("V3"))[1] is False

    # 故障4：微头条删「我」→ V4 应红
    bad4 = json.loads(json.dumps(good))
    bad4["weitoutiao"] = "南京一碗0元的面，把一条街小店生意逼到挂牌转让。"
    v4_red = next(r for r in self_test_cases(bad4) if r[0].startswith("V4"))[1] is False

    # 故障5：正文清空所有数字 → V5 密度归零，应红
    bad5 = json.loads(json.dumps(good))
    for b in bad5["blocks"]:
        if b.get("type") == "p":
            b["text"] = re.sub(r"\d+", "", b["text"])
    v5_red = next(r for r in self_test_cases(bad5) if r[0].startswith("V5"))[1] is False

    # 故障6：正文去掉冲突/后果词（把 4 段全换成无冲突词的白话）→ V6 应红
    bad6 = json.loads(json.dumps(good))
    bad6["blocks"] = [
        {"type": "p", "text": "南京江宁一条商业街，面馆门口排起了队伍。"},
        {"type": "p", "text": "老板调整了营业规则，面向特定人群提供免费素面。"},
        {"type": "p", "text": "周边餐饮商户对客流变化有不同看法。"},
        {"type": "p", "text": "你怎么看这件事，欢迎留言。"},
    ]
    v6_red = next(r for r in self_test_cases(bad6) if r[0].startswith("V6"))[1] is False

    checks = [
        ("正常样本6条全绿", good_pass),
        ("删结尾互动钩子 V1 变红", v1_red),
        ("标题去数字反差 V2 变红", v2_red),
        ("结果词移末尾 V3 变红", v3_red),
        ("微头条删我 V4 变红", v4_red),
        ("清空数字密度 V5 变红", v5_red),
        ("去冲突词后果断裂 V6 变红", v6_red),
    ]
    ok = all(v for _, v in checks)
    for n, v in checks:
        print(f"  {'PASS' if v else 'FAIL'}  {n}")
    print(f"SELF_TEST_ALL_PASS = {ok}")
    return 0 if ok else 1


def self_test_cases(manifest):
    return check_viral(manifest)


def main():
    ap = argparse.ArgumentParser(description="现象级硬标准自检")
    ap.add_argument("manifest", nargs="?", default="")
    ap.add_argument("--self-test", action="store_true")
    args = ap.parse_args()

    if args.self_test:
        return self_test()
    if not args.manifest:
        print("ERROR: 需要 manifest.json 路径，或 --self-test")
        return 2

    manifest = json.loads(Path(args.manifest).read_text(encoding="utf-8"))
    results = check_viral(manifest)
    failed = 0
    for name, ok, detail in results:
        failed += 0 if ok else 1
        print(f"{'PASS' if ok else 'FAIL'}  {name}  | {detail}")
    print(f"\n断言数 = {len(results)}  失败数 = {failed}  ALL_PASS={failed == 0}")
    if failed:
        print("❌ 现象级硬标准未达标，禁止交付。请按 FAIL 项回改 manifest 后重跑。")
    return 0 if failed == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
