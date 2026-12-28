# -*- coding: utf-8 -*-
"""
zhuque_measure.py  -  头条正文朱雀 AI 率实测 + 回填 manifest.zhuque（模型无关）

设计：把 P4（朱雀 AI 率）从"靠模型自觉跑一遍再手填"下沉成确定性脚本。
输入一份 manifest，取它的**可发布正文**（h2+p blocks，即读者真正读到的文字，
不含内部策划参考/图注/免责声明/图片 markdown——那些会抬高 AI 率但不会发布），
调 朱雀 API 实测，按用户 2026-11-25 定则（人工率>60% 即放行）判定并回填 manifest.zhuque：

  ai_rate            = labels[1]+labels[2]（AI+疑似；人工率>60% 等价 AI率<40% 放行 /
                        30-40% 已放行建议再压 / >=40% 回 7.0 改写）
  max_fragment_aigc  = 各片段 conf 最大值（仅参考，>=0.99 复核）
  human_fragment_ratio = conf<0.5 的片段占比（仅参考记录，不作硬闸）

用法:
  python zhuque_measure.py --manifest <manifest.json> [--no-merge] [--dry]
  --dry  只测不写回 manifest，打印指标
  返回码: 0=全部达标可出稿  1=未达标(某指标 FAIL)  2=读取/接口失败

为什么取"可发布正文"而非整篇 md：build_publish_pack.py 发布时本就剥离
内部策划参考段；朱雀若把"勿发布"块/图注/免责模板算进 AI 率，会与发布物
不一致、虚高。本脚本只测读者真正读到的文字，口径与发布物对齐。
"""
import argparse
import datetime as _dt
import importlib.util
import json
import os
import sys
from pathlib import Path

ZQ_SKILL = os.path.expanduser(r"C:\Users\lenovo\.workbuddy\skills\朱雀检测")
KEY_FILE = os.path.join(ZQ_SKILL, ".zhuque-api-key")
DA_PATH = os.path.join(ZQ_SKILL, "scripts", "detect_api.py")

# 门禁阈值：按用户 2026-11-25 定则放宽——人工率>60% 即放行。
# 朱雀三标签占比和=100%（人工 labels[0] + AI率 labels[1]+[2] 互补），
# 人工率>60% 严格等价 AI率<40%。旧「AI率<10%/人工>90%」太苛刻，实测流畅中文
# 必落 45-77% 疑似带，故按 40% 线放行；30-40% 仅 WARN（已放行，建议再压到 <30%）。
AI_RATE_FAIL = 0.40   # >=40%（人工率<=60%）FAIL：未达用户「人工率>60%」放行线，回 7.0 改写重测
AI_RATE_WARN = 0.30   # 30-40%（人工率60-70%）WARN：已放行，建议再降到 <30% 更稳
# 片段级 conf 只作参考，不作硬闸：疑似(label2)是宽泛模糊带，无法当确定性判据。


def _load_da():
    spec = importlib.util.spec_from_file_location("detect_api", DA_PATH)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def read_key():
    if os.path.exists(KEY_FILE):
        return Path(KEY_FILE).read_text(encoding="utf-8").strip()
    return os.environ.get("ZHUQUE_API_KEY", "").strip()


def publishable_prose(manifest):
    """可发布正文 = h2 + p blocks 的 text，按出现顺序拼接。
    这是读者真正读到的文字；图注/免责/内部策划/图片 markdown 都不算。"""
    parts = []
    for b in manifest.get("blocks", []):
        if isinstance(b, dict) and b.get("type") in ("h2", "p"):
            t = str(b.get("text", "")).strip()
            if t:
                parts.append(t)
    return "\n\n".join(parts)


def measure(text, api_key, no_merge=False):
    da = _load_da()
    res = da.call_api(text, api_key, is_merge=not no_merge)
    ratio = da.ai_ratio(res)  # 百分比或 None
    frags = []
    for s in res.get("segment_labels", []) or []:
        conf = s.get("conf")
        lab = str(s.get("label"))
        if conf is None:
            continue
        frags.append((float(conf), lab))
    max_frag = max((c for c, _ in frags), default=None)
    if frags:
        human = sum(1 for c, _ in frags if c < 0.5)
        human_ratio = human / len(frags)
    else:
        human_ratio = None
    ai_rate_frac = round((ratio or 0) / 100.0, 4)
    return {
        "ai_rate": ai_rate_frac,
        "max_fragment_aigc": max_frag,
        "human_fragment_ratio": round(human_ratio, 4) if human_ratio is not None else None,
        "n_fragments": len(frags),
        "raw_labels_ratio": res.get("labels_ratio"),
        "status": res.get("status"),
        "msg": res.get("msg"),
        "http_code": res.get("http_code"),
    }


def verdicts(m):
    """按用户 2026-11-25 定则判定：人工率>60%（AI率<40%）即放行。
    AI率>=40% FAIL（人工率<=60%，未达放行线，回 7.0 改写）/ 30-40% WARN（已放行，建议再压到 <30%）/
    <30% 干净通过。片段级 conf 与人工占比只作参考记录，不作硬闸。"""
    fails, warns = [], []
    if m["ai_rate"] is None:
        fails.append("ai_rate 缺失（朱雀接口未返回 labels_ratio）")
    elif m["ai_rate"] >= AI_RATE_FAIL:
        fails.append("ai_rate=%.3f >=%.0f%%（人工率<=%.0f%%，未达用户\"人工率>60%%\"放行线，退回改写）"
                     % (m["ai_rate"], AI_RATE_FAIL * 100, (1 - AI_RATE_FAIL) * 100))
    elif m["ai_rate"] >= AI_RATE_WARN:
        warns.append("ai_rate=%.3f 处 30-40%%（人工率 60-70%%，已放行），建议再降到 <30%% 更稳"
                     % m["ai_rate"])
    if m["max_fragment_aigc"] is not None and m["max_fragment_aigc"] >= 0.99:
        warns.append("存在片段 AIGC=%.3f >=0.99，人工复核该段" % m["max_fragment_aigc"])
    return (not fails), fails, warns


def run(manifest_path, no_merge=False, dry=False):
    mani = json.loads(Path(manifest_path).read_text(encoding="utf-8"))
    text = publishable_prose(mani)
    if len(text) < 200:
        print("ERROR: 可发布正文过短（%d 字），无法有效检测" % len(text))
        return 2
    api_key = read_key()
    if not api_key:
        print("ERROR: 朱雀 API Key 缺失（%s）" % KEY_FILE)
        return 2
    m = measure(text, api_key, no_merge=no_merge)
    if m.get("status") in ("http_error", "request_failed"):
        print("接口异常 status=%s http=%s msg=%s" % (m["status"], m["http_code"], m["msg"]))
        return 2
    ok, fails, warns = verdicts(m)
    today = _dt.date.today().isoformat()
    zq = {
        "measured": True,
        "ai_rate": m["ai_rate"],
        "max_fragment_aigc": m["max_fragment_aigc"],
        "human_fragment_ratio": m["human_fragment_ratio"],
        "surface": "可发布正文(h2+p blocks)，朱雀 labels_ratio 人工/疑似/AI，含疑似计 AI率",
        "measured_at": today,
        "tool": "zhuque_measure.py",
    }
    print("AI率(含疑似)   = %.3f  (人工率>60%%即AI率<40%%放行 / 30-40%%已放行建议再压 / >=40%%回7.0改写)" % m["ai_rate"])
    print("max_fragment   = %s   (参考，>=0.99 复核)" % m["max_fragment_aigc"])
    print("human_ratio    = %s   (参考)  [片段 %d 个]"
          % (m["human_fragment_ratio"], m["n_fragments"]))
    print("labels_ratio   = %s" % m["raw_labels_ratio"])
    if fails:
        print("VERDICT = FAIL  ->  " + "；".join(fails))
    elif warns:
        print("VERDICT = WARN  ->  " + "；".join(warns) + "（未到大改线，可出稿但建议再压 AI率）")
    else:
        print("VERDICT = PASS   AI率 <30%，可出稿")
    if not dry:
        mani["zhuque"] = zq
        Path(manifest_path).write_text(json.dumps(mani, ensure_ascii=False, indent=2), encoding="utf-8")
        print("已回填 manifest.zhuque -> %s" % manifest_path)
    return 0 if ok else 1


def main():
    ap = argparse.ArgumentParser(description="头条正文朱雀实测+回填")
    ap.add_argument("--manifest", required=True)
    ap.add_argument("--no-merge", action="store_true", help="逐段独立置信度")
    ap.add_argument("--dry", action="store_true", help="只测不写回")
    args = ap.parse_args()
    sys.exit(run(args.manifest, args.no_merge, args.dry))


if __name__ == "__main__":
    main()
