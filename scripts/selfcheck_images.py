# -*- coding: utf-8 -*-
"""今日头条技能 · 配图产物回读自检（落地方案第七节 7.6 / 7.7）

生成 docx 后运行，回读真实文件终判，不拿日志当结论。
校验：同题图数量、PIL 可打开、评论观点截图 3-8 张（下限3、上限8、按内容取数）、
观点逐条对应截图原文、图源标注齐全、docx media 数与 manifest img 块数与 caption 数一致。

用法：
  python selfcheck_images.py --outdir "<标题>/output" \
      --manifest "<标题>/manifest.json" --docx "<标题>/article_<标题>.docx" \
      [--min-comments 3 --max-comments 8]
  python selfcheck_images.py --self-test

评论观点截图条数区间（2026-11-17 用户永久指令固化）：下限 3、上限 8，
具体取几张按本事件实际可用的优质评论与正文需要决定，不必恒为 3。
退出码 0 表示全部通过，1 表示有断言失败，须禁止交付。
"""
import argparse
import json
import sys
import zipfile
from pathlib import Path

MIN_COMMENTS = 3
MAX_COMMENTS = 8
MIN_IMG_WIDTH = 600
COMMENT_PREFIX = "img_评论观点_"
TOPIC_PREFIX = "img_同题_"


def check_counts(media_n, rel_n, img_n, cap_n):
    """docx 内图片关系、media、manifest img 块、caption 四者必须相等。"""
    return media_n == rel_n == img_n == cap_n and img_n > 0


def check_view_mapping(views, originals, min_c=MIN_COMMENTS, max_c=MAX_COMMENTS):
    """观点逐条对应截图，且摘录必须能在该截图原文中找到（依据截图阐述）。

    views: manifest.comment_views，每项含 screenshot / text / excerpt
    originals: 评论原文.json 的 comments，每项含 screenshot / text
    评论观点条数须在 [min_c, max_c] 区间（下限3、上限8、按内容取数），
    且 views 与 originals 条数一致；禁止复用同一张截图。
    """
    if not (min_c <= len(views) <= max_c):
        return False, f"观点条数 {len(views)} 不在 [{min_c},{max_c}] 区间（下限{min_c}、上限{max_c}、按内容取数）"
    if not (min_c <= len(originals) <= max_c):
        return False, f"评论原文条数 {len(originals)} 不在 [{min_c},{max_c}] 区间"
    if len(views) != len(originals):
        return False, f"观点条数 {len(views)} 与评论原文条数 {len(originals)} 不一致"
    idx = {}
    for o in originals:
        if not o.get("screenshot") or not o.get("text"):
            return False, "评论原文缺 screenshot 或 text"
        idx[o["screenshot"]] = o["text"]
    used = set()
    for v in views:
        shot = v.get("screenshot", "")
        if shot not in idx:
            return False, "观点引用了不存在的截图"
        if shot in used:
            return False, "多个观点复用同一张截图"
        used.add(shot)
        ex = v.get("excerpt", "")
        if not ex or ex not in idx[shot]:
            return False, "观点摘录不在对应截图原文中"
        if not v.get("text"):
            return False, "观点文本为空"
    return True, "OK"


def docx_counts(path):
    with zipfile.ZipFile(path) as z:
        names = z.namelist()
        media = [n for n in names if n.startswith("word/media/")]
        rel = z.read("word/_rels/document.xml.rels").decode("utf-8")
        return len(media), rel.count("/image\""), names


def check_watermark_removed(topic_refs, outdir):
    """同题事件图去水印硬闸门（2026-11-19 沉淀）。

    remove_watermark.py --inplace 会把被覆盖的原图备份到 <outdir>/原图备份/<同文件名>。
    故 manifest 引用的每张 img_同题_* 事件图，必须在 原图备份/ 留有同名版本，
    否则说明跳过了去水印步骤（带媒体台标的原始图直接进稿，版权投诉风险）。
    评论观点截图（img_评论观点_*）已打码、非台标图，不受本断言约束。
    返回 (ok, detail)。topic_refs: manifest blocks 中所有 同题 图的 src 文件名集合。
    """
    bk = outdir / "原图备份"
    names = set()
    for r in topic_refs:
        base = str(r).replace("\\", "/")
        base = base.split("/")[-1]  # 只取文件名，原图备份按文件名存放
        if base:
            names.add(base)
    if not names:
        return True, "无同题事件图引用，跳过"
    if not bk.is_dir():
        return False, "缺少 原图备份/ 目录，未执行 remove_watermark.py 去水印"
    missing = [n for n in sorted(names) if not (bk / n).is_file()]
    if missing:
        return False, f"以下同题事件图无原图备份，未去水印: {missing}"
    return True, f"{len(names)} 张同题事件图均有原图备份（已去水印）"


def self_test():
    views = [
        {"screenshot": "img_评论观点_1.jpg", "text": "观点一", "excerpt": "原文片段一"},
        {"screenshot": "img_评论观点_2.jpg", "text": "观点二", "excerpt": "原文片段二"},
        {"screenshot": "img_评论观点_3.jpg", "text": "观点三", "excerpt": "原文片段三"},
    ]
    origs = [
        {"screenshot": "img_评论观点_1.jpg", "text": "完整原文片段一及后续内容"},
        {"screenshot": "img_评论观点_2.jpg", "text": "完整原文片段二及后续内容"},
        {"screenshot": "img_评论观点_3.jpg", "text": "完整原文片段三及后续内容"},
    ]
    ok, _ = check_view_mapping(views, origs)
    missing_shot = json.loads(json.dumps(views, ensure_ascii=False))
    missing_shot[1]["screenshot"] = "img_评论观点_9.jpg"
    bad_excerpt = json.loads(json.dumps(views, ensure_ascii=False))
    bad_excerpt[0]["excerpt"] = "凭空编造的内容"
    rewritten_orig = json.loads(json.dumps(origs, ensure_ascii=False))
    rewritten_orig[2]["text"] = "被改写成完全不同的话"
    # 区间样本：4 张落在 [3,8] 应通过；9 张超限应变红；2 张低于下限应变红（区间双向可失败）
    views4 = views + [{"screenshot": "img_评论观点_4.jpg", "text": "观点四", "excerpt": "原文片段四"}]
    origs4 = origs + [{"screenshot": "img_评论观点_4.jpg", "text": "完整原文片段四及后续内容"}]
    over = [{"screenshot": f"img_评论观点_{i}.jpg", "text": f"v{i}", "excerpt": f"o{i}"} for i in range(9)]
    overo = [{"screenshot": f"img_评论观点_{i}.jpg", "text": f"原文{i}"} for i in range(9)]
    cases = [
        ("正常样本观点对应通过", ok is True),
        ("删掉一张截图引用变红", check_view_mapping(views[:2], origs)[0] is False),
        ("观点引用不存在截图变红", check_view_mapping(missing_shot, origs)[0] is False),
        ("观点摘录编造变红", check_view_mapping(bad_excerpt, origs)[0] is False),
        ("评论原文被改写变红", check_view_mapping(views, rewritten_orig)[0] is False),
        ("区间内4张通过", check_view_mapping(views4, origs4, 3, 8)[0] is True),
        ("超上限9张变红", check_view_mapping(over, overo, 3, 8)[0] is False),
        ("低于下限2张变红", check_view_mapping(views[:2], origs[:2], 3, 8)[0] is False),
        ("四数一致通过", check_counts(8, 8, 8, 8) is True),
        ("docx少一张图变红", check_counts(7, 8, 8, 8) is False),
        ("缺caption变红", check_counts(8, 8, 8, 7) is False),
        ("零图变红", check_counts(0, 0, 0, 0) is False),
    ]
    # 2026-11-19 沉淀：同题事件图去水印硬闸门，三条故障注入（有备份绿/缺备份红/无引用跳过绿）
    import tempfile
    tmp = Path(tempfile.mkdtemp())
    has_bk = tmp / "有备份.out"
    has_bk.joinpath("原图备份").mkdir(parents=True)
    (has_bk / "原图备份" / "img_同题_01_720x480.jpg").write_bytes(b"x")
    miss_bk = tmp / "缺备份.out"
    miss_bk.mkdir(parents=True)
    refs1 = {"img_同题_01_720x480.jpg"}
    cases += [
        ("去水印:有原图备份通过", check_watermark_removed(refs1, has_bk)[0] is True),
        ("去水印:缺原图备份变红", check_watermark_removed(refs1, miss_bk)[0] is False),
        ("去水印:无同题引用跳过", check_watermark_removed(set(), miss_bk)[0] is True),
    ]
    good = all(v for _, v in cases)
    for n, v in cases:
        print(("PASS  " if v else "FAIL  ") + n)
    print("SELF_TEST_ALL_PASS =", good)
    return 0 if good else 1


def main():
    ap = argparse.ArgumentParser(description="配图产物回读自检")
    ap.add_argument("--outdir", default="")
    ap.add_argument("--manifest", default="")
    ap.add_argument("--docx", default="")
    ap.add_argument("--min-images", type=int, default=5)
    ap.add_argument("--min-comments", type=int, default=MIN_COMMENTS)
    ap.add_argument("--max-comments", type=int, default=MAX_COMMENTS)
    ap.add_argument("--self-test", action="store_true")
    args = ap.parse_args()

    if args.self_test:
        return self_test()

    if not (args.outdir and args.manifest and args.docx):
        print("ERROR: 需要 --outdir --manifest --docx")
        return 1

    out = Path(args.outdir)
    manifest = json.loads(Path(args.manifest).read_text(encoding="utf-8"))
    results = []

    def ck(name, cond, detail=""):
        results.append((name, bool(cond), detail))

    from PIL import Image
    jpgs = sorted(out.glob("*.jpg"))
    topic = [p for p in jpgs if p.name.startswith(TOPIC_PREFIX)]
    comments = [p for p in jpgs if p.name.startswith(COMMENT_PREFIX)]
    ck("同题新增图达标", len(topic) >= args.min_images,
       f"{len(topic)}/{args.min_images}")
    # 2026-11-19 沉淀：同题事件图去水印硬闸门。manifest 引用的每张 同题 图，
    # 须在 原图备份/ 留有同名原图（remove_watermark.py --inplace 的强制副产物），
    # 缺失即说明跳过去水印、带台标原图直接进稿，判红禁交付。
    topic_refs = {str(b.get("src", "")).split("/")[-1]
                  for b in manifest.get("blocks", [])
                  if b.get("type") == "img" and str(b.get("src", "")).split("/")[-1].startswith(TOPIC_PREFIX)}
    wm_ok, wm_why = check_watermark_removed(topic_refs, out)
    ck("同题事件图已去水印（留有原图备份）", wm_ok, wm_why)
    ck(f"评论观点截图 {args.min_comments}-{args.max_comments} 张（按内容取数）",
       args.min_comments <= len(comments) <= args.max_comments,
       f"{len(comments)}/{args.min_comments}-{args.max_comments}")
    ck("所有图片PIL可打开且宽度达标",
       all(Image.open(p).size[0] >= MIN_IMG_WIDTH for p in jpgs),
       f"{len(jpgs)} 张")

    orig_path = out / "评论原文.json"
    ck("评论原文.json存在", orig_path.is_file())
    originals = json.loads(orig_path.read_text(encoding="utf-8"))["comments"] if orig_path.is_file() else []
    ck(f"评论原文 {args.min_comments}-{args.max_comments} 条（按内容取数）",
       args.min_comments <= len(originals) <= args.max_comments, str(len(originals)))
    ck("每条原文含截图与文本",
       all(o.get("screenshot") and o.get("text") for o in originals))
    ck("每条原文截图文件真实存在",
       all((out / o.get("screenshot", "__missing__")).is_file() for o in originals))

    views = manifest.get("comment_views", [])
    ok_map, why = check_view_mapping(views, originals, args.min_comments, args.max_comments)
    ck("观点逐条依据截图原文", ok_map, why)
    body_text = " ".join(str(b.get("text", "")) for b in manifest.get("blocks", []))
    # 2026-11-13 沉淀：校验"圈出短语(excerpt)进正文"，不再校验具体网友昵称(已改为泛称)
    ck("观点文本确实写进正文",
       all(v.get("excerpt") and v["excerpt"] in body_text for v in views))
    # 2026-11-13 沉淀：正文不得点名具体网友昵称（截图可保留原昵称，文字必须泛称）
    ck("正文未点名具体网友",
       all(v.get("author") and v["author"] not in body_text for v in views))

    img_blocks = [b for b in manifest.get("blocks", []) if b.get("type") == "img"]
    captions = [b for b in img_blocks if b.get("caption")]
    # 2026-11-24 用户口径终版：正文内容图（除评论外）>=5 张、评论图 >=3 张，
    # 两项独立计数。此前 --min-images 名字像总图数实际只查同题图，
    # 且把评论算进「正文 5 张」，放过内容图只有 2 张的稿子。
    # 此处复用生成器的同一份判据，保证生成端与回读端口径一致。
    try:
        sys.path.insert(0, str(Path(__file__).resolve().parent))
        import image_count_gate as icg
        ic_fails, _ic_warns, _ic_lines = icg.scan(manifest, args.manifest)
        ck("正文内容图>=5且评论图>=3（用户硬下限）", not ic_fails,
           f"{len(img_blocks)} 个img块 / {len(ic_fails)} 项失败")
    except ImportError:
        ck("正文内容图>=5且评论图>=3（用户硬下限）", False, "image_count_gate.py 缺失")
    ck("每个img块都有图源标注", len(captions) == len(img_blocks),
       f"{len(captions)}/{len(img_blocks)}")
    # 2026-11-24 用户 4 项缺陷驱动：图片溯源与合规门禁（P1串图/P2打码/P3水印/P4朱雀实测），
    # 与生成端 build_article.py 复用同一份 image_provenance_gate 判据，口径一致。
    try:
        sys.path.insert(0, str(Path(__file__).resolve().parent))
        import image_provenance_gate as ipg
        ip_fails, _ip_warns, _ip_lines = ipg.scan(manifest, args.manifest)
        ck("图片溯源门禁：串图/打码/水印/朱雀实测", not ip_fails,
           f"{len(ip_fails)} 项 FAIL（串图/未脱敏/未去水印/缺朱雀记录）")
    except ImportError:
        ck("图片溯源门禁：串图/打码/水印/朱雀实测", False,
           "image_provenance_gate.py 缺失")
    ck("评论截图进入manifest",
       all(any(o["screenshot"] in str(b.get("src", "")) for b in img_blocks)
           for o in originals))

    dpath = Path(args.docx)
    ck("docx文件存在", dpath.is_file())
    if dpath.is_file():
        media_n, rel_n, _ = docx_counts(dpath)
        ck("docx四数一致", check_counts(media_n, rel_n, len(img_blocks), len(captions)),
           f"media={media_n} rel={rel_n} img={len(img_blocks)} cap={len(captions)}")

    failed = 0
    for name, ok, detail in results:
        if not ok:
            failed += 1
        print(f"{'PASS' if ok else 'FAIL'}  {name}" + (f"  | {detail}" if detail else ""))
    print(f"\n断言数 = {len(results)}  失败数 = {failed}  ALL_PASS={failed == 0}")
    if failed:
        print(f"❌ 产物自检未通过，禁止交付。评论观点截图须在 {args.min_comments}-{args.max_comments} 张区间（下限{args.min_comments}、上限{args.max_comments}、按内容取数）且观点逐条依据截图。")
    return 0 if failed == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
