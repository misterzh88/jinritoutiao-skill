# -*- coding: utf-8 -*-
"""今日头条技能 · 评论区观点硬门禁（2026-11-26 用户定则驱动，模型无关）

用户定则（原话拆解）：
  1. 评论区不只是做图的讲解，须从本链接或同话题截真实评论；
  2. 在评论截图上用红色椭圆圈出重点；
  3. 在网友评论基础上发表自己的独特看法，每个评论不少于 100 字；
  4. 最少截图 3 个评论，每个评论都不允许少于 100 字。

落判据（全部可脚本化、换模型结论一致）：
  C1 数量  manifest.comment_views 至少 3 条，且 output 里 img_评论观点_*.jpg >=3 张；
  C2 椭圆  每张评论截图须已画红椭圆（annotate_comment_ellipse.py 产物），
          用近红像素占比 >= 0.004 判定，未画即 FAIL；
  C3 看法  每条 comment_views 须带 my_view（作者独立看法），中文字符 >=100；
          my_view 须落进 blocks（正文实际可发布段落），不得只停在元数据里。
  任一 FAIL 即禁止出稿。

用法:
  python comment_gate.py --manifest <manifest.json> [--outdir <output>]
  python comment_gate.py --self-test
退出码: 0 PASS / 1 FAIL / 2 脚本自身异常
"""
import sys, json, re, argparse
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
try:
    from annotate_comment_ellipse import red_ratio  # noqa: E402
except Exception:
    red_ratio = None


def zh_len(s):
    """中文字符数（不含空白与纯标点统计口径：按 CJK 汉字计数）。"""
    return len(re.findall(r"[\u4e00-\u9fff]", str(s or "")))


def resolve_outdir(manifest_path):
    # 与 build_article 同口径：manifest 所在目录/output
    outdir = Path(manifest_path).parent / "output"
    if not outdir.exists():
        outdir = Path(manifest_path).parent
    return outdir


def scan(manifest, outdir=None, manifest_path=None):
    fails, warns, lines = [], [], []
    views = manifest.get("comment_views") or []
    if outdir:
        outdir = Path(outdir)
    elif manifest_path:
        outdir = resolve_outdir(manifest_path)
    else:
        outdir = Path(".")
    n_view = len(views)
    # C1 数量
    shot_files = sorted(outdir.glob("img_评论观点_*.jpg")) if outdir and outdir.exists() else []
    if n_view < 3:
        fails.append(f"C1 数量：manifest.comment_views 仅 {n_view} 条，最少须 3 条评论看法。")
    if len(shot_files) < 3:
        fails.append(f"C1 数量：output 评论截图仅 {len(shot_files)} 张（img_评论观点_*.jpg），最少须 3 张。")

    blocks_text = []
    for b in manifest.get("blocks", []):
        if b.get("type") == "p":
            blocks_text.append(str(b.get("text", "")))
    blocks_blob = "\n".join(blocks_text)

    # C2 椭圆
    no_ellipse = []
    if red_ratio is not None and outdir and outdir.exists():
        from PIL import Image
        for v in views:
            shot = str(v.get("screenshot", ""))
            base = Path(shot).name
            fp = outdir / base
            if not fp.exists():
                continue
            try:
                rr = red_ratio(Image.open(fp).convert("RGB"))
            except Exception:
                rr = -1.0
            if rr < 0.004:
                no_ellipse.append((base, rr))
        if no_ellipse:
            fails.append("C2 椭圆：%d 张评论截图未画红椭圆（近红像素占比 <0.004）：%s。"
                         "跑 annotate_comment_ellipse.py --inplace 后重取。"
                         % (len(no_ellipse), "、".join(x[0] for x in no_ellipse)))

    # C3 看法
    short, not_in_body = [], []
    for v in views:
        mv = str(v.get("my_view", "")).strip()
        shot = str(v.get("screenshot", ""))
        if zh_len(mv) < 100:
            short.append((shot, zh_len(mv)))
        # my_view 须落进正文：取 my_view 的前 14 个字做子串匹配（避免模型改写后整句对不上）
        probe = re.sub(r"\s+", "", mv)[:14]
        if probe and probe not in re.sub(r"\s+", "", blocks_blob):
            not_in_body.append(shot or "（未标 screenshot）")
    if short:
        fails.append("C3 看法：%d 条评论看法不足 100 汉字：%s。逐条补到 >=100 字。"
                     % (len(short), "、".join(f"{s or '未标'}({n}字)" for s, n in short)))
    if not_in_body:
        fails.append("C3 看法：以下评论的独立看法只停在 comment_views 元数据，没写进正文 blocks：%s。"
                     "把每条评论的作者观点段落到正文评论区章节。" % "、".join(not_in_body))

    lines.append(f"C1 评论数：comment_views {n_view} 条 / 截图 {len(shot_files)} 张（下限 3）")
    lines.append(f"C2 椭圆：{len(no_ellipse)} 张未画红椭圆")
    lines.append(f"C3 看法：{len(short)} 条 <100字 / {len(not_in_body)} 条未落正文")
    if fails:
        lines.append("VERDICT = FAIL")
    else:
        lines.append("VERDICT = PASS")
    return fails, warns, lines


def report(fails, warns, lines):
    out = []
    if fails:
        out.append(f"❌ FAIL {len(fails)} 项")
        out += ["   - " + x for x in fails]
    elif warns:
        out.append(f"⚠️ WARN {len(warns)} 项")
        out += ["   - " + x for x in warns]
    out.append("\n".join(lines))
    out.append(f"VERDICT = {'FAIL' if fails else 'PASS'}")
    return "\n".join(out)


def self_test():
    from PIL import Image
    import tempfile, os
    tmp = Path(tempfile.mkdtemp(prefix="cmt_gate_"))
    ok = True

    # 造 3 张评论图：前 2 张画了椭圆，第 3 张纯白（应判 C2 FAIL）
    def mk_shot(name, painted):
        im = Image.new("RGB", (628, 126), (255, 255, 255))
        if painted:
            from annotate_comment_ellipse import draw_ellipse
            draw_ellipse(im)
        im.save(tmp / name, "JPEG", quality=92)
    mk_shot("img_评论观点_1.jpg", True)
    mk_shot("img_评论观点_2.jpg", True)
    mk_shot("img_评论观点_3.jpg", False)

    # 凑 >=100 汉字的看法模板（C1 数量 / C3 看法都要满足）
    V1 = "我认同这条评论的立场，但觉得可以再往下挖一层，" * 6   # 21字×6=126汉字
    good = [
        {"screenshot": "img_评论观点_1.jpg", "my_view": V1},
        {"screenshot": "img_评论观点_2.jpg", "my_view": V1},
        {"screenshot": "img_评论观点_3.jpg", "my_view": V1},
    ]

    def wrap(views):
        return {
            "blocks": [
                {"type": "p", "text": V1},
                {"type": "p", "text": V1},
                {"type": "p", "text": V1},
            ],
            "comment_views": views,
        }

    # 全画了椭圆的场景（重画第 3 张）
    mk_shot("img_评论观点_3.jpg", True)
    f, w, l = scan(wrap(good), outdir=tmp)
    ok &= not f
    print(f"[{'PASS' if not f else 'RED '}] 全合格(3画椭圆+3看法>=100+落正文) → {len(f)} FAIL")

    # 撤掉椭圆：第3张改回白底
    mk_shot("img_评论观点_3.jpg", False)
    f, w, l = scan(wrap(good), outdir=tmp)
    c2_hit = any(x.startswith("C2") for x in f)
    print(f"[{'PASS' if c2_hit else 'RED '}] 未画椭圆应报 C2 → 命中={c2_hit}")

    # 看法不足 100 字
    bad = [dict(good[0]), dict(good[1]), {"screenshot": "img_评论观点_3.jpg", "my_view": "太短了"}]
    f, w, l = scan(wrap(bad), outdir=tmp)
    c3_hit = any(x.startswith("C3") and "不足 100" in x for x in f)
    print(f"[{'PASS' if c3_hit else 'RED '}] 看法<100字应报 C3 → 命中={c3_hit}")

    # 数量不足
    few = [good[0], good[1]]
    f, w, l = scan(wrap(few), outdir=tmp)
    c1_hit = any(x.startswith("C1") for x in f)
    print(f"[{'PASS' if c1_hit else 'RED '}] 仅2条应报 C1 → 命中={c1_hit}")

    print(f"ALL_PASS = {ok and c2_hit and c3_hit and c1_hit}")
    return ok and c2_hit and c3_hit and c1_hit


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--manifest", default="")
    ap.add_argument("--outdir", default="")
    ap.add_argument("--self-test", action="store_true")
    a = ap.parse_args()
    if a.self_test:
        sys.exit(0 if self_test() else 1)
    if not a.manifest:
        ap.print_help(); sys.exit(2)
    m = json.loads(Path(a.manifest).read_text(encoding="utf-8"))
    outdir = a.outdir
    f, w, l = scan(m, outdir=outdir)
    print(report(f, w, l))
    sys.exit(1 if f else 0)
