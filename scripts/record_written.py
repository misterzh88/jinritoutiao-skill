# 已写事件台账回填脚本（2026-11-26 用户定则：双榜推荐门禁的数据源）。
# 用法：
#   python record_written.py --gid <源gid> --title <成品标题> --angle <本次角度>
#                            [--terms 词1,词2,词3] [--date YYYY-MM-DD]
# 每次连产批次交付后（步骤 9 之后）对 5 篇逐条执行一次，把本次写过的
# 事件写进 JRTT/written_history.json。top10.py 的推荐门禁每次出榜前读此文件：
#   命中（gid / event_terms≥2 / bigram 重叠≥0.5）且阅读 < 100,000 → 挡出推荐 5 条；
#   命中且阅读 ≥ 100,000 → 「热度太高」例外放行，强制换角度，交付后再次回填（新角度）。
# 幂等：同 gid 已存在时更新角度为最新值并刷新 event_terms，不产生重复行。
# 台账是手工维护资产，禁止脚本自动删行；作废条目请人工改 angle 加「已作废」前缀。
import argparse
import json
import re
from datetime import datetime
from pathlib import Path

LEDGER = Path("D:/DateStorage/WorkBuddy/JRTT/written_history.json")


def bigrams(t):
    s = re.sub(r"[^\u4e00-\u9fff]", "", t)
    return {s[i:i + 2] for i in range(len(s) - 1)}


def overlap(a, b):
    sa, sb = bigrams(a), bigrams(b)
    if not sa or not sb:
        return 0.0
    return len(sa & sb) / min(len(sa), len(sb))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--gid", required=True)
    ap.add_argument("--title", required=True, help="成品标题或源文标题（供 bigram 判重）")
    ap.add_argument("--angle", required=True, help="本次写作角度，如「判决公平性」「消费维权」")
    ap.add_argument("--terms", default="", help="事件专属词，逗号分隔，3 至 6 个为宜（人名/地名/关键事实）")
    ap.add_argument("--date", default=None, help="写作日期，默认今天")
    ap.add_argument("--path", default=str(LEDGER))
    args = ap.parse_args()

    p = Path(args.path)
    data = {"note": "已写事件台账：top10.py 推荐门禁判重数据源。同 gid 幂等更新；人工维护，禁止脚本删行。",
            "entries": []}
    if p.exists():
        data = json.loads(p.read_text(encoding="utf-8"))
    entries = data.setdefault("entries", [])
    date = args.date or datetime.now().strftime("%Y-%m-%d")
    terms = [t.strip() for t in re.split(r"[,，]", args.terms) if t.strip()]

    dup_title = next((e for e in entries if overlap(e.get("title") or "", args.title) >= 0.5 and e.get("gid") != args.gid), None)
    same_gid = next((e for e in entries if str(e.get("gid")) == str(args.gid)), None)
    if dup_title:
        print(f"WARN: 新条目与已有条目「{dup_title['title']}」标题重叠 ≥0.5（不同 gid），请人工确认是否同一事件；"
              "若是同一事件，请补 --gid 或用 --angle 标注换角度后继续。")
    if same_gid:
        same_gid.update({"date": date, "angle": args.angle, "event_terms": terms or same_gid.get("event_terms"),
                         "title": args.title, "last_updated": date})
        action = "updated"
    else:
        entries.append({"date": date, "gid": str(args.gid), "title": args.title,
                        "angle": args.angle, "event_terms": terms, "last_updated": date})
        action = "added"
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"{action}  gid={args.gid}  angle={args.angle}  terms={terms}")
    print(f"台账现有 {len(entries)} 条 -> {p}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
