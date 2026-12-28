# -*- coding: utf-8 -*-
"""
image_count_gate.py  -  正文配图数量与有效性硬闸（2026-11-24 用户口径终版）

用户口径：正文内容图（除评论外）最少 5 张，评论截图最少 3 张。
两者独立计数，评论图不得计入正文内容图。技能 SKILL.md 步骤 6 的
「配图下限 8 张 = 非评论 5 + 评论 3」与本口径一致。

为什么必须写成脚本：
  数量要求此前只写在文档里，build_article.py、build_publish_pack.py、
  selfcheck_images.py 都不查分类计数。selfcheck_images 的 --min-images
  名字像总图数，实际只查同题图。正文内容图只有 2 张、评论 3 张也能全绿。
  本闸挂进两条生成路径并在回读端复用，换任何模型结论一致。

判据：
  1. 正文内容图 >= 5 张（硬下限，FAIL）
  2. 评论截图 >= 3 张且 <= 8 张（硬下限与上限，FAIL）
  3. 有效图口径：img 块须有非空 src、图文件真实存在、caption 含「图源」。
     同一 src 重复引用只计一次，不得用空块、假路径或复制同一张图凑数。
  4. 同题事件图 >= 5 张为技能目标，不足只 WARN。已获用户授权降级的，
     缺口写入 manifest.plan 或交付说明，严禁写进发布正文或发布包。

分类规则：文件名以 img_评论观点_ 开头，或 caption 含「评论」，判为评论图；
其余判为正文内容图。此命名来自 SKILL.md 步骤 6 的配图命名规范。

2026-11-27 用户定则补充（同话题取图优先级 + 终止撰写，视频截帧通道已移除）：
  正文配图不足 5 张时，按三层有序取图优先级补足（见 SKILL.md 步骤 6 层级 4、
  guidelines.md 第 18/30 条）：
    ① 仿写链接（本事件源文）图片（去水印 + 人脸打码）
    ② 今日头条同话题其他文章图（去水印 + 打码，与 ① 做 MD5/像素去重）
    ③ 联网全网同话题搜图（WebSearch 定向权威媒体与国内中文站，
       去水印 + 打码，与 ①② 及源文图去重，重复即剔除）
  今日头条同题视频与抖音同题视频一律不截帧、不计配额。
  第 ②③ 层每张图须与前序层去重，命中重复的剔除不计入配额。
  三路全部扫满仍正文 < 5 张 → 判定该篇内容物理上限，终止该篇撰写
  （本闸 FAIL 不出稿即终止；缺口原因写各篇未完成_记录.md，绝不擅自
  带缺口出稿、绝不用无关图/AI 图/素材库图填充）。

用法：
  python image_count_gate.py --manifest <manifest.json>
  python image_count_gate.py --selftest
"""
import os
import re
import sys

MIN_CONTENT_IMAGES = 5
MIN_COMMENT_IMAGES = 3
MAX_COMMENT_IMAGES = 8
TARGET_TOPIC_IMAGES = 5
COMMENT_PREFIX = "img_评论观点_"
CAP_SOURCE_RE = re.compile(r"图源")
COMMENT_RE = re.compile(r"评论")
TOPIC_RE = re.compile(r"同题")


def _resolve(src, manifest_path):
    """相对路径按 manifest 所在目录与其 output 子目录解析；绝对路径直接验存在。"""
    s = str(src or "").strip()
    if not s:
        return ""
    if os.path.isabs(s):
        return s if os.path.exists(s) else ""
    cands = []
    if manifest_path:
        base = os.path.dirname(os.path.abspath(manifest_path))
        cands.extend([
            os.path.join(base, s),
            os.path.join(base, "output", os.path.basename(s)),
        ])
    cands.append(s)
    for c in cands:
        if os.path.exists(c):
            return c
    return ""


def _is_comment(src, cap):
    return (os.path.basename(src).startswith(COMMENT_PREFIX)
            or bool(COMMENT_RE.search(cap)))


def scan(manifest, manifest_path=None):
    """返回 (fails, warns, lines)。fails 非空即禁止出稿。"""
    blocks = manifest.get("blocks", []) if isinstance(manifest, dict) else []
    imgs = [b for b in blocks if isinstance(b, dict) and b.get("type") == "img"]
    fails, warns, lines = [], [], []
    lines.append(
        f"配图数量闸：img 块 {len(imgs)} 张 / 用户口径：正文内容图≥{MIN_CONTENT_IMAGES} "
        f"+ 评论图≥{MIN_COMMENT_IMAGES}（上限{MAX_COMMENT_IMAGES}）"
    )

    seen = {}
    content, comments = [], []
    for i, b in enumerate(imgs, 1):
        src = str(b.get("src", "")).strip()
        cap = str(b.get("caption", "")).strip()
        resolved = _resolve(src, manifest_path)
        if not src:
            fails.append(f"第 {i} 张 img 块缺 src，不得用空块凑数。")
            continue
        if not resolved:
            fails.append(f"第 {i} 张 img 块图文件不存在：{src}")
            continue
        if not CAP_SOURCE_RE.search(cap):
            fails.append(f"第 {i} 张 img 块 caption 缺图源标注：{src}")
            continue
        if src in seen:
            warns.append(
                f"第 {i} 张与第 {seen[src]} 张 src 重复，重复图不计入有效张数：{src}"
            )
            continue
        seen[src] = i
        (comments if _is_comment(src, cap) else content).append(src)

    n_content, n_comment = len(content), len(comments)
    lines.append(
        f"有效图 {n_content + n_comment} 张，其中正文内容图 {n_content} 张、"
        f"评论图 {n_comment} 张（已剔除空 src、缺文件、缺图源、重复引用）"
    )

    if n_content < MIN_CONTENT_IMAGES:
        fails.append(
            f"正文内容图 {n_content} 张 < 用户硬下限 {MIN_CONTENT_IMAGES} 张，"
            "禁止出稿。评论截图不得计入正文内容图。按 SKILL.md 步骤 6 分层找图补足后重跑。"
        )
    if n_comment < MIN_COMMENT_IMAGES:
        fails.append(
            f"评论截图 {n_comment} 张 < 用户硬下限 {MIN_COMMENT_IMAGES} 张，"
            "禁止出稿。按 SKILL.md 步骤 5 补高赞评论观点截图后重跑。"
        )
    elif n_comment > MAX_COMMENT_IMAGES:
        fails.append(
            f"评论截图 {n_comment} 张 > 上限 {MAX_COMMENT_IMAGES} 张，"
            "禁止出稿。择优删减到 8 张以内。"
        )

    topic = [s for s in content if TOPIC_RE.search(os.path.basename(s))]
    lines.append(f"同题事件图 {len(topic)} 张 / 技能目标 {TARGET_TOPIC_IMAGES} 张")
    if len(topic) < TARGET_TOPIC_IMAGES:
        warns.append(
            f"同题事件图 {len(topic)} 张 < 技能目标 {TARGET_TOPIC_IMAGES} 张。"
            "若已按 SKILL.md 征得用户同意按物理上限降级，须在 manifest 的 plan 策划段"
            "或交付说明中记录缺口与授权，严禁写进发布正文或发布包；否则继续补图。"
        )

    warns.extend(layout_warns(manifest))

    if fails:
        lines.append("VERDICT = FAIL")
    elif warns:
        lines.append("VERDICT = WARN")
    else:
        lines.append("VERDICT = PASS")
    return fails, warns, lines


def layout_warns(manifest):
    """配图分布检查（2026-12-19 新增，方案 4，只 WARN 不 FAIL）。

    两条布局病灶：
      D1 第一张正文内容图落在全文后 2/3，正文前三分之一无图。
      D2 连续 3 张及以上正文内容图堆在一起，中间没有正文段，属扎堆堆图。
    评论图连续排布属正常（评论区 3-8 张），不计入 D2。
    纯图无正文段的合成样本跳过本检查，避免误伤。
    """
    blocks = manifest.get("blocks", []) if isinstance(manifest, dict) else []
    has_text = any(isinstance(b, dict) and b.get("type") in ("p", "h2", "quote")
                   and str(b.get("text", "")).strip() for b in blocks)
    if not blocks or not has_text:
        return []
    out = []
    n = len(blocks)
    first = None
    for i, b in enumerate(blocks):
        if isinstance(b, dict) and b.get("type") == "img":
            if not _is_comment(str(b.get("src", "")).strip(), str(b.get("caption", "")).strip()):
                first = i
                break
    if first is None:
        return []
    if first > n // 3:
        out.append(f"配图分布：第一张正文内容图在第 {first + 1} 块（全文 {n} 块），"
                   "正文前三分之一无内容图，建议把首图前移到开篇段落后。")
    run, start = 0, 0
    for i, b in enumerate(blocks):
        is_c = (isinstance(b, dict) and b.get("type") == "img"
                and not _is_comment(str(b.get("src", "")).strip(), str(b.get("caption", "")).strip()))
        if is_c:
            if run == 0:
                start = i
            run += 1
        else:
            if run >= 3:
                out.append(f"配图分布：第 {start + 1} 至 {i} 块连续 {run} 张正文内容图扎堆，"
                           "中间无正文段，建议每张图紧跟其描述段。")
            run = 0
    if run >= 3:
        out.append(f"配图分布：第 {start + 1} 至 {n} 块连续 {run} 张正文内容图扎堆，"
                   "中间无正文段，建议每张图紧跟其描述段。")
    return out


def fmt_report(fails, warns, lines):
    out = list(lines)
    for w in warns:
        out.append("WARN  " + w)
    for f in fails:
        out.append("FAIL  " + f)
    return "\n".join(out)


def selftest():
    import tempfile
    import shutil
    from pathlib import Path

    tmp = Path(tempfile.mkdtemp(prefix="img_count_gate_"))
    checks = []

    def ck(name, cond):
        checks.append((name, bool(cond)))

    def mk(prefix, n, comment=False):
        out, caps = [], []
        for i in range(1, n + 1):
            name = f"img_评论观点_{i}.jpg" if comment else f"img_同题_{i}.jpg"
            p = tmp / name
            p.write_bytes(b"\xff\xd8\xff\xd9")
            out.append(str(p))
            caps.append(f"图源：测试评论区第{i}张" if comment
                        else f"图源：测试媒体第{i}张")
        return out, caps

    def manifest_with(groups):
        blocks = []
        for srcs, caps in groups:
            for s, c in zip(srcs, caps):
                blocks.append({"type": "img", "src": s, "caption": c})
        return {"title": "测试", "blocks": blocks}

    def combo(nc, nm):
        c, cc = mk(f"c{nc}{nm}", nc)
        m, cm = mk(f"m{nc}{nm}", nm, comment=True)
        return manifest_with([(c, cc), (m, cm)])

    try:
        f, w, _ = scan(combo(5, 3), str(tmp / "m.json"))
        ck("内容5+评论3 全绿", not f and not w)

        f, _w, _ = scan(combo(6, 4), str(tmp / "m.json"))
        ck("内容6+评论4 全绿", not f)

        f, _w, _ = scan(combo(4, 3), str(tmp / "m.json"))
        ck("内容4+评论3 变红（内容不足）", any("正文内容图" in x for x in f))

        f, _w, _ = scan(combo(3, 3), str(tmp / "m.json"))
        ck("内容3+评论3 变红", any("正文内容图" in x for x in f))

        f, _w, _ = scan(combo(5, 2), str(tmp / "m.json"))
        ck("内容5+评论2 变红（评论不足）", any("评论截图" in x for x in f))

        f, _w, _ = scan(combo(5, 9), str(tmp / "m.json"))
        ck("内容5+评论9 变红（评论超限）", any("上限" in x for x in f))

        bad = combo(5, 3)
        bad["blocks"][1]["src"] = str(tmp / "不存在.jpg")
        f, _w, _ = scan(bad, str(tmp / "m.json"))
        ck("假路径变红", bool(f))

        empty = combo(5, 3)
        empty["blocks"][1]["src"] = ""
        f, _w, _ = scan(empty, str(tmp / "m.json"))
        ck("空 src 变红", bool(f))

        nocap = combo(5, 3)
        nocap["blocks"][1]["caption"] = "一张好看的图"
        f, _w, _ = scan(nocap, str(tmp / "m.json"))
        ck("缺图源变红", bool(f))

        dup = combo(5, 3)
        dup["blocks"][4]["src"] = dup["blocks"][0]["src"]
        f, _w, _ = scan(dup, str(tmp / "m.json"))
        ck("复制内容图凑数变红", any("正文内容图" in x for x in f))

        dupc = combo(5, 3)
        dupc["blocks"][6]["src"] = dupc["blocks"][5]["src"]
        f, _w, _ = scan(dupc, str(tmp / "m.json"))
        ck("复制评论图凑数变红", any("评论截图" in x for x in f))

        caponly = combo(5, 3)
        caponly["blocks"][0]["caption"] = "图源：本篇评论区截图"
        f, _w, _ = scan(caponly, str(tmp / "m.json"))
        ck("caption含评论也计入评论图", any("评论截图" in x for x in f))

        # —— 配图分布检查（2026-12-19，方案 4，只 WARN）——
        c5, cc5 = mk("ly1", 5)
        m3, cm3 = mk("ly2", 3, comment=True)
        ok_blocks = []
        for i, (s, cp) in enumerate(zip(c5, cc5)):
            ok_blocks.append({"type": "p", "text": f"正文段落{i + 1}"})
            ok_blocks.append({"type": "img", "src": s, "caption": cp})
        for s, cp in zip(m3, cm3):
            ok_blocks.append({"type": "img", "src": s, "caption": cp})
        ok_blocks.append({"type": "p", "text": "收尾段"})
        _f, w, _ = scan({"title": "测试", "blocks": ok_blocks}, str(tmp / "m.json"))
        ck("图文穿插且首图前置 无分布 WARN", not any("配图分布" in x for x in w))

        cl_blocks = [{"type": "p", "text": "开头段"}]
        for s, cp in zip(c5, cc5):
            cl_blocks.append({"type": "img", "src": s, "caption": cp})
        for s, cp in zip(m3, cm3):
            cl_blocks.append({"type": "img", "src": s, "caption": cp})
        cl_blocks.append({"type": "p", "text": "结尾段"})
        _f, w, _ = scan({"title": "测试", "blocks": cl_blocks}, str(tmp / "m.json"))
        ck("连续堆图必出分布 WARN", any("扎堆" in x for x in w))

        tail_blocks = [{"type": "p", "text": f"开头正文{i}"} for i in range(1, 7)]
        for s, cp in zip(c5, cc5):
            tail_blocks.append({"type": "p", "text": "夹段"})
            tail_blocks.append({"type": "img", "src": s, "caption": cp})
        _f, w, _ = scan({"title": "测试", "blocks": tail_blocks}, str(tmp / "m.json"))
        ck("首图落在后三分之二必出分布 WARN", any("前三分之一" in x for x in w))
    finally:
        shutil.rmtree(tmp, ignore_errors=True)

    ok = all(p for _, p in checks)
    for n, p in checks:
        print(f"  {'PASS' if p else 'FAIL'}  {n}")
    print("SELF_TEST_ALL_PASS =", ok)
    return 0 if ok else 1


def main():
    import argparse
    ap = argparse.ArgumentParser(description="正文配图数量与有效性硬闸")
    ap.add_argument("--manifest")
    ap.add_argument("--selftest", "--self-test", dest="selftest", action="store_true",
                   help="自检（--selftest 与 --self-test 等价，统一为全技能门禁别名）")
    args = ap.parse_args()
    if args.selftest:
        return selftest()
    if not args.manifest:
        print("用法: python image_count_gate.py --manifest <manifest.json> | --selftest")
        return 1
    import json
    from pathlib import Path
    data = json.loads(Path(args.manifest).read_text(encoding="utf-8"))
    fails, warns, lines = scan(data, args.manifest)
    print(fmt_report(fails, warns, lines))
    return 1 if fails else 0


if __name__ == "__main__":
    sys.exit(main())
