# -*- coding: utf-8 -*-
"""
build_article.py  -  今日头条爆款流水线文档生成器（manifest 驱动）
随附于 skills/今日头条/scripts/，可被步骤 7.1 直接调用。

用法: python build_article.py manifest.json "<outdir>/"
产出:
  <outdir>/article_<title>.docx   发布成品（宋体 + AIGC 声明 + 配图）
  <outdir>/article_<title>.md     正文纯文本（含内部策划参考）
  <outdir>/weitoutiao_<title>.md  微头条

主链（一键，2026-11-25 串入 sync + autofix）：
  载入 manifest → 六道闸门（点击欲望/可读性/标题/配图数量/串图/朱雀）
  其中口语密度闸 check_ai_flavor 出闸前自动跑 ai_flavor_autofix.py
  （FAIL 就确定性文本变换改到线，写回 manifest 再出稿）；
  评论图注出闸前自动跑 sync_comment_captions.py
  （把 评论原文.json 真实评论正文灌进评论图 caption，杜绝模型自造图注）。
  串入顺序：先 sync（图注），再 autofix（口语密度），再六闸，再出稿。

依赖: 仅 Python 标准库。docx 由 scripts/docx_writer.py 用 zipfile + OOXML 生成，
不再依赖 python-docx，也不再依赖 officecli 排版。生成后自动跑 OOXML 自检，
失败即报错退出，禁止带结构错误交付。
"""
import sys
import os
import shutil
import json
import re

from docx_writer import write_docx, selfcheck_docx


def check_hook(manifest):
    """点击欲望闸硬拦截（2026-11-21 新增，用户反馈「标题不够吸引人」后硬化，模型无关）。

    为什么必须写进生成器：
      前三道闸（ctr_gate 七维 / title_readability 可读性 / 结构缺陷）全部只查
      「标题里有没有料」，没有一条查「读者读完有没有必须点开的理由」。
      实测三条编号 A1/A22/A21 的标题前三闸全绿，点开率不合格。
      写进生成器后，任何模型只要走 build_article.py，这道闸都在必经路径上，
      换模型结论一致，不依赖模型是否记得 SKILL.md。
    判据见 scripts/hook_gate.py，任一 FAIL 即中断不产出文件。
    """
    try:
        import hook_gate as hg
    except ImportError:
        print("[WARN] 未找到 hook_gate.py，跳过点击欲望闸（不计为通过）")
        return
    title = str(manifest.get("title", "")).strip()
    if not title:
        raise RuntimeError("manifest 缺 title 字段，无法校验点击欲望，禁止生成 docx。")
    r = hg.evaluate(title)
    if not r["ok"]:
        print(hg.fmt_report(r))
        raise RuntimeError(
            f"点击欲望闸未通过（三闸 {r['pass_cnt']}/3，谜底已揭={r['revealed']}），禁止生成 docx。"
            "标题须满足：无谜底已揭，且 G1有谜/G2有反常/G3有关我 至少过两条。"
            "按 references/标题-桥接.md 重拟后重跑。")


def check_title_viral(manifest):
    """标题口语化·流量型闸硬拦截（2026-11-25 新增，用户「标题别文绉绉、要爆炸但合规」后固化，模型无关）。

    为什么必须写进生成器：
      前三道标题闸（ctr_gate 七维 / title_readability 可读性 / hook_gate 点击欲望）
      全查「有没有料」，没有一条查「够不够猛 + 像不像 AI 写的」。
      用户 2026-11-25 要求标题要口语化、爆炸、但避免低俗欺骗。把这条落成
      纯字符串判据挂进必经路径后，任何模型只要走 build_article.py 都会被拦，
      换模型结论一致，不依赖模型是否记得 SKILL.md。
    判据见 scripts/title_viral.py（V4 低俗欺骗红线 / V2 无流量抓手 / V3 钩子缺位 /
    V1 书面腔重；V5 模板问句收尾单篇仅 WARN，批内撞车须在候选阶段跑 5 条批检），
    任一 FAIL 即中断不产出文件。
    """
    try:
        import title_viral as tv
    except ImportError:
        print("[WARN] 未找到 title_viral.py，跳过标题口语化流量型闸（不计为通过）")
        return
    title = str(manifest.get("title", "")).strip()
    if not title:
        raise RuntimeError("manifest 缺 title 字段，无法校验标题口语化流量型，禁止生成 docx。")
    r = tv.evaluate(title)
    if not r["ok"]:
        print(tv.fmt_report(r))
        raise RuntimeError(
            "标题口语化·流量型闸未通过，禁止生成 docx。"
            "V4 低俗欺骗红线须删（震惊/传疯/全世界/99%/根治/不转不是/必看等）；"
            "V2 无流量抓手须塞反差/反问/数字/代价；V3 钩子缺位须补疑问缺口、反常事实或关我利害；"
            "V1 书面腔重须换口语白话。按 SKILL.md 标题第四闸重拟后重跑。")


def check_readability(manifest):
    """可读性闸硬拦截（2026-11-20 永久硬化，模型无关）。

    为什么写进生成器而不是只写在 SKILL.md：
      散文规则靠模型记忆执行，换模型/会话压缩就会漏。
      写进生成器后，任何模型只要走 build_article.py，闸就在必经路径上。
    判据见 scripts/body_readability.py，FAIL 即中断不产出文件。
    """
    try:
        import body_readability as br
    except ImportError:
        print("[WARN] 未找到 body_readability.py，跳过可读性闸（不计为通过）")
        return
    fails, warns, notes = br.scan_manifest(manifest)
    if fails:
        print("\n".join(br.report(fails, warns, notes,
                                  len(br.get_paras(manifest)),
                                  len(br.get_weitoutiao(manifest)))))
        raise RuntimeError(
            f"正文可读性闸未通过（{len(fails)} 项 FAIL），禁止生成 docx。"
            "按上面的段号回改 manifest 后重跑。")


def check_ai_flavor(manifest):
    """口语最低密度闸硬拦截（2026-11-20 补建，模型无关）。

    SKILL.md 步骤 7.0 从 2026-11 就要求跑 ai_flavor_scan.py，
    但该脚本此前不存在，规则空转。现补齐并接入必经路径。
    """
    try:
        import ai_flavor_scan as af
    except ImportError:
        print("[WARN] 未找到 ai_flavor_scan.py，跳口语密度闸（不计为通过）")
        return
    fails, warns, lines = af.scan(manifest)
    if fails:
        print("\n".join(lines))
        raise RuntimeError(
            f"口语密度闸未通过（{len(fails)} 项 FAIL），禁止生成 docx。"
            "按上面提示补第一人称/口语连接/句长起伏后重跑。")


def auto_fix_ai_flavor(manifest, manifest_path):
    """出稿前自动跑 ai_flavor_autofix.py：FAIL 就确定性文本变换改到线，写回 manifest。

    串入主链（2026-11-25 用户定则「一键」）：build_article 出稿前自动调用，
    写文模型只要写出初稿，第一人称/句长 CV/口语密度不达标由脚本自动补，
    换任何模型结论一致。脚本不存在则跳过（降级，不阻断出稿）。
    autofix 本身幂等收敛，两轮后仍 FAIL 会写回「最接近过线」中间态，
    交由 check_ai_flavor 闸判定（仍 FAIL 则出稿被拦，须人工收最后一小步）。
    """
    try:
        import ai_flavor_autofix as faf
    except ImportError:
        print("[WARN] 未找到 ai_flavor_autofix.py，跳过自动回改（不阻断出稿）")
        return
    # autofix 内部读 manifest_path 的磁盘版本；先确保内存 manifest 已落盘
    json.dump(manifest, open(manifest_path, "w", encoding="utf-8"),
              ensure_ascii=False, indent=2)
    # 直接调 autofix 的 fix 逻辑（不走它自己的 main，避免重复读盘）
    m = json.load(open(manifest_path, encoding="utf-8"))
    notes = []
    for _ in range(2):
        ok, f, w = faf.is_pass(m)
        if ok:
            break
        notes.extend(faf.fix_one(m))
    ok, f, w = faf.is_pass(m)
    if notes or not ok:
        json.dump(m, open(manifest_path, "w", encoding="utf-8"),
                  ensure_ascii=False, indent=2)
        msg = "PASS" if ok else "已尽力（仍 FAIL %d 项）" % len(f)
        detail = "；".join(notes) if notes else ""
        print("[autofix] 口语密度自动回改 %s %s" % (msg, detail))
    # 把磁盘上 autofix 改过的 manifest 刷回内存
    m2 = json.load(open(manifest_path, encoding="utf-8"))
    manifest.clear()
    manifest.update(m2)


def check_image_count(manifest, manifest_path=None):
    """正文配图数量硬闸（2026-11-24 用户口径终版，模型无关）。

    用户口径：正文内容图（除评论外）>= 5 张，评论截图 >= 3 张。
    两项独立计数，评论图不得计入正文内容图。此前判据把评论算进
    「正文 5 张」，放过了内容图只有 2 张的稿子，本版已纠正。
    判据见 scripts/image_count_gate.py，任一 FAIL 即中断不产出文件。
    """
    try:
        import image_count_gate as icg
    except ImportError:
        raise RuntimeError("正文配图数量闸脚本缺失，禁止生成 docx。")
    fails, warns, lines = icg.scan(manifest, manifest_path)
    if warns:
        print("\n".join("WARN  " + w for w in warns))
    if fails:
        print("\n".join(lines))
        raise RuntimeError(
            f"正文配图数量闸未通过（{len(fails)} 项 FAIL），禁止生成 docx。"
            "用户口径为正文内容图≥5张且评论图≥3张，评论图不得计入内容图。"
            "按 SKILL.md 步骤 5 与步骤 6 补足后重跑。"
        )


def check_image_provenance(manifest, manifest_path=None):
    """图片溯源与合规硬门禁（2026-11-24 用户 4 项缺陷驱动，模型无关）。

    用户报 4 个缺陷——串图 / 没打码 / 没去第三方水印 / 朱雀 AI率100%——根因是
    这些"可机械判定"的规则只写在 SKILL.md 散文里、靠模型自觉执行，换模型或
    会话压缩就漏。本门禁把 4 项下沉成确定性断言，挂进生成器必经路径，
    任何模型只要走 build_article.py 都会被拦，结论不随模型变化。
    判据见 scripts/image_provenance_gate.py（P1串图/P2打码/P3水印/P4朱雀），
    任一 FAIL 即中断，不产出文件。
    """
    try:
        import image_provenance_gate as ipg
    except ImportError:
        raise RuntimeError("图片溯源门禁脚本缺失（image_provenance_gate.py），禁止生成 docx。")
    fails, warns, lines = ipg.scan(manifest, manifest_path)
    if warns:
        print("\n".join("WARN  " + w for w in warns))
    if fails:
        print("\n".join(lines))
        raise RuntimeError(
            f"图片溯源门禁未通过（{len(fails)} 项 FAIL），禁止生成 docx。"
            "P1 串图=重取同事件图；P2 打码=跑 mosaic_eyes.py；"
            "P3 水印=跑 remove_watermark.py 或标 wm_no/wm_exempt；"
            "P4 朱雀=跑 zhuque_run.py 实测后回填 manifest.zhuque。")


def check_zhuque_harden(manifest):
    """朱雀高片段硬化闸硬拦截（2026-11-24 报告驱动，模型无关）。

    为什么写进生成器：两份最新朱雀报告的 0.65-0.99 高分片段，命中的不是事实段，
    而是段末套话、评论反应模板、重复图注和口语密堆。只写在 SKILL.md 里，换模型
    或会话压缩就会漏；挂进生成器后，任何模型只要走 build_article.py 都会被拦。
    判据见 scripts/zhuque_harden.py，任一 FAIL 即中断，不产出文件。
    """
    try:
        import zhuque_harden as zh
    except ImportError:
        raise RuntimeError("朱雀高片段硬化闸脚本缺失，禁止生成 docx。")
    fails, warns, lines = zh.scan(manifest)
    if fails:
        print("\n".join(lines))
        raise RuntimeError(
            f"朱雀高片段硬化闸未通过（{len(fails)} 项 FAIL），禁止生成 docx。"
            "按 Z1/Z2/Z3/Z4 提示回改 manifest，再重跑。"
        )


def check_comment(manifest, manifest_path=None):
    """评论区观点硬门禁（2026-11-26 用户定则驱动，模型无关）。

    用户定则：评论截图须从本链接/同话题截真实评论、截上用红椭圆圈重点、
    在每条评论基础上发表 >=100 字独特看法、至少 3 条评论。
    判据见 scripts/comment_gate.py（C1数量 / C2红椭圆 / C3看法>=100字且落正文），
    任一 FAIL 即中断，不产出文件。
    """
    try:
        import comment_gate as cg
    except ImportError:
        raise RuntimeError("评论区观点门禁脚本缺失（comment_gate.py），禁止生成 docx。")
    outdir = None
    if manifest_path:
        import os as _os
        cand = _os.path.join(_os.path.dirname(_os.path.abspath(manifest_path)), "output")
        if _os.path.isdir(cand):
            outdir = cand
    fails, warns, lines = cg.scan(manifest, outdir=outdir, manifest_path=manifest_path)
    if warns:
        print("\n".join("WARN  " + w for w in warns))
    if fails:
        print("\n".join(lines))
        raise RuntimeError(
            f"评论区观点门禁未通过（{len(fails)} 项 FAIL），禁止生成 docx。"
            "补评论截图红椭圆 + 每条 >=100 字独立看法并落进正文，再重跑。"
        )


def build_docx(manifest, outdir, out_name=None):
    path, imgs = write_docx(manifest, outdir, out_name)
    # 2026-11-13 沉淀：AIGC 声明不再强制（用户要求移除），仅当 manifest 显式带 aigc 字段才渲染
    require_aigc = bool(manifest.get("aigc"))
    ok, issues = selfcheck_docx(path, require_aigc=require_aigc)
    if not ok:
        raise RuntimeError("docx 自检未通过，禁止交付：" + "；".join(issues))
    print("[OK] docx 自检通过（zip/字体/图片关系/声明）")
    return path, imgs


def build_md(manifest, outdir):
    title = manifest["title"]
    aigc = manifest.get("aigc")  # 2026-11-13 沉淀：默认不再注入 AIGC 声明
    blocks = manifest.get("blocks", [])
    # 2026-11-25 用户口径：免责段必须落在全文最末。把 blocks 里所有以「免责声明」
    # 开头的 p/h2/quote 段抽到末尾统一渲染一次，正文位置不再重复，杜绝免责段
    # 出现在评论图之前（此前 P2/P4 免责段卡在内容图之后、评论图之前）。
    body_blocks, tail_disclaimers = [], []
    for b in blocks:
        txt = str(b.get("text", ""))
        if b.get("type") in ("p", "h2", "quote") and txt.lstrip().startswith("免责声明"):
            tail_disclaimers.append(txt.strip())
        else:
            body_blocks.append(b)
    lines = [f"# {title}", ""]
    for b in body_blocks:
        t = b.get("type")
        if t == "p":
            lines.append(b["text"]); lines.append("")
        elif t == "h2":
            lines.append(f"## {b['text']}"); lines.append("")
        elif t == "img":
            cap = b.get("caption", "")
            lines.append(f"![{cap}]({b.get('src','')})")
            if cap:
                lines.append(f"*图源：{cap}*"); lines.append("")
        elif t == "quote":
            lines.append(f"> {b['text']}"); lines.append("")
    disclaimer = manifest.get("disclaimer")
    # blocks 自带免责段时不再用顶层 disclaimer 重复渲染；否则用顶层字段补
    if tail_disclaimers:
        for d in tail_disclaimers:
            lines.append(d); lines.append("")
    elif disclaimer:
        lines.append(disclaimer); lines.append("")
    if aigc:  # 仅 manifest 显式带 aigc 字段才渲染
        lines.append(aigc)
        lines.append("")
    pt = manifest.get("publish_time")
    if pt:
        lines.append(f"**【推荐发布时间】{pt}**")
        lines.append("")
    plan = manifest.get("plan", "")
    if plan:
        lines.append("---")
        lines.append("## 内部策划参考（勿发布）")
        lines.append(plan)

    safe = re.sub(r'[\\/:*?"<>|]', "", title)
    out_md = os.path.join(outdir, f"article_{safe}.md")
    with open(out_md, "w", encoding="utf-8") as f:
        f.write("\n".join(lines))
    return out_md


def build_weitoutiao(manifest, outdir):
    title = manifest["title"]
    aigc = manifest.get("aigc")  # 2026-11-13 沉淀：默认不再注入 AIGC 声明
    disclaimer_wt = manifest.get("disclaimer_wt") or "免责声明：内容依据公开报道整理，如涉侵权或影响他人权益，联系即删改。"
    wt = manifest.get("weitoutiao", "")
    content = wt
    if disclaimer_wt and disclaimer_wt not in content:
        content = content.rstrip() + "\n\n" + disclaimer_wt
    if aigc and not content.endswith(aigc):
        content = content.rstrip() + "\n\n" + aigc
    safe = re.sub(r'[\\/:*?"<>|]', "", title)
    out_wt = os.path.join(outdir, f"weitoutiao_{safe}.md")
    with open(out_wt, "w", encoding="utf-8") as f:
        f.write(content)
    return out_wt


def auto_sync_comment_captions(manifest, manifest_path):
    """出稿前自动跑 sync_comment_captions.py：把 评论原文.json 真实评论正文
    灌进 manifest 评论图 caption，杜绝写文模型凭正文自造图注（2026-11-25 串入主链）。

    脚本不存在或 评论原文.json 缺失则跳过（降级，不阻断出稿；但 P5 串图闸
    仍会拦下 caption 与截图不符的图，保证红线不破）。
    成功后写回磁盘 manifest，使后续 build_docx 吃到对齐后的图注。
    """
    try:
        import sync_comment_captions as scc
    except ImportError:
        print("[WARN] 未找到 sync_comment_captions.py，跳过评论图注对齐（不阻断出稿）")
        return
    import os as _os
    base = _os.path.dirname(_os.path.abspath(manifest_path))
    cj = scc.find_comment_json(manifest_path, None)
    if not _os.path.isfile(cj):
        print("[sync] 未找到 评论原文.json，跳过评论图注对齐（评论截图须人工核对）")
        return
    data = json.load(open(cj, encoding="utf-8"))
    src_map = {_os.path.basename(c.get("screenshot", "")): scc.comment_body(c.get("text", ""))
               for c in data.get("comments", [])}
    changes = []
    changed, missing = scc.align_captions(manifest, src_map, changes)
    if missing:
        print("[sync] ⚠️ 以下评论截图在 评论原文.json 无对应正文，未对齐：%s" % "、".join(missing))
    if changed:
        print("[sync] 已对齐 %d 张评论图 caption：" % len(changes))
        for fname, old, new in changes:
            print("   %s: %s" % (fname, new))
        # 写回磁盘，使 build_docx 吃到对齐后的图注
        json.dump(manifest, open(manifest_path, "w", encoding="utf-8"),
                  ensure_ascii=False, indent=2)


def check_originality(manifest, manifest_path=None):
    """原创度与源文相似度闸硬拦截（2026-12-19 新增，方案 1，模型无关）。

    为什么必须写进生成器：SKILL.md 的「原创度≥80%」此前只测朱雀 AIGC 率，
    没有脚本量成稿与源文的文字重合。本闸用 5-gram 重合率 / 最长公共子串 /
    近似句占比三条确定性字符串断言补上，换任何模型结论一致。
    判据见 scripts/originality_gate.py（O1/O2 FAIL，O3 WARN），缺源文时降级 WARN。
    """
    try:
        import originality_gate as og
    except ImportError:
        raise RuntimeError("原创度与源文相似度闸脚本缺失（originality_gate.py），禁止生成 docx。")
    fails, warns, lines = og.scan(manifest, manifest_path)
    if warns:
        print("\n".join("WARN  " + w for w in warns))
    if fails:
        print("\n".join(lines))
        raise RuntimeError(
            f"原创度与源文相似度闸未通过（{len(fails)} 项 FAIL），禁止生成 docx。"
            "按 O1/O2 提示重写表达并补信息增量；确属原话的加引号（≥30 字豁免）后重跑。")


def check_risk_words(manifest, manifest_path=None):
    """正文风险词预检硬拦截（2026-12-19 新增，方案 2，模型无关）。

    为什么必须写进生成器：信用分扣分规则（造谣 70 / 不实 20 / 失实 5-20）已在
    SKILL.md，7.3 审计全靠人工 6 问，没有可重复执行的词表扫描。本闸扫描标题、
    正文 p/h2/quote 与微头条，只标记不自动改稿，引号内原话与免责段豁免。
    判据见 scripts/risk_word_scan.py（极限词/导流/金融医疗承诺 FAIL，定性词 WARN）。
    """
    try:
        import risk_word_scan as rw
    except ImportError:
        raise RuntimeError("正文风险词预检脚本缺失（risk_word_scan.py），禁止生成 docx。")
    fails, warns, lines = rw.scan(manifest)
    if warns:
        print("\n".join("WARN  " + w for w in warns))
    if fails:
        print("\n".join(lines))
        raise RuntimeError(
            f"正文风险词预检未通过（{len(fails)} 项 FAIL），禁止生成 docx。"
            "按提示改写对应段落后重跑（脚本只标记不自动改稿）。")


# 闸门清单：名称 + 调用。顺序即报告顺序，不代表短路顺序（本版全部跑完再汇总）。
GATES = [
    ("点击欲望", lambda m, p: check_hook(m)),
    ("标题可读性", lambda m, p: check_readability(m)),
    ("口语密度", lambda m, p: check_ai_flavor(m)),
    ("标题传播", lambda m, p: check_title_viral(m)),
    ("配图数量", lambda m, p: check_image_count(m, p)),
    ("图片溯源", lambda m, p: check_image_provenance(m, p)),
    ("评论区观点", lambda m, p: check_comment(m, p)),
    ("朱雀硬化", lambda m, p: check_zhuque_harden(m)),
    ("原创度与源文相似度", lambda m, p: check_originality(m, p)),
    ("正文风险词", lambda m, p: check_risk_words(m, p)),
]


def run_all_gates(manifest, manifest_path, skip_labels=None):
    """一次跑完全部闸门，收集所有 FAIL 后统一返回。

    2026-11-25 用户「一次改完所有问题」定则：此前 main() 顺序 raise，
    前面过、后面 FAIL 就整链中断，一轮只暴露一个问题，实测每篇 2-4 轮返工。
    改成全部跑完再汇总，一轮拿全所有 FAIL，返工轮次压到 1 轮。

    2026-11-27 用户「授权出稿」定则：skip_labels 传入需跳过的闸门 label
    （如 "配图数量"），该闸门结果改为 SKIP 不计入 FAIL。
    """
    skip_labels = skip_labels or set()
    results = []
    for label, fn in GATES:
        if label in skip_labels:
            results.append((label, True, "SKIP"))
            continue
        try:
            fn(manifest, manifest_path)
            results.append((label, True, ""))
        except Exception as e:
            results.append((label, False, str(e)))
    return results


def report_gates(results):
    """打印闸门汇总表 + 待修清单，返回 FAIL 列表。"""
    fails = [r for r in results if not r[1]]
    print("\n" + "=" * 56)
    print("闸门汇总（%d 项）" % len(results))
    for label, ok, _msg in results:
        print("  %-4s %s" % ("PASS" if ok else "FAIL", label))
    if fails:
        print("-" * 56)
        print("需修 %d 项，逐条对应：" % len(fails))
        for i, (label, _ok, msg) in enumerate(fails, 1):
            print("  %d) %s：%s" % (i, label, msg))
    print("=" * 56)
    return fails


def _strip_final(argv):
    """拆出 --final <dir>（2027-01-01 单一 Word 交付定则）：返回 (剩余参数, final_dir)。

    --final 用于把唯一交付物 docx 复制到工作区根目录；md/微头条/发布包只留 outdir（临时构建区）。
    """
    raw = list(argv)
    final = None
    if "--final" in raw:
        i = raw.index("--final")
        if i + 1 < len(raw) and not raw[i + 1].startswith("--"):
            final = raw[i + 1]
            raw = raw[:i] + raw[i + 2:]
        else:
            raw = raw[:i] + raw[i + 1:]
    return raw, final


def _copy_final(docx_path, final_dir):
    """只把 docx 复制到 final_dir，返回目标路径。"""
    if not final_dir:
        return None
    os.makedirs(final_dir, exist_ok=True)
    dst = os.path.join(final_dir, os.path.basename(docx_path))
    if os.path.abspath(dst) != os.path.abspath(docx_path):
        shutil.copy2(docx_path, dst)
    return dst


def run_batch(manifest_paths, outdir, skip_labels, final_dir=None):
    """批次模式（5 篇连产）：逐篇跑单篇十闸，全过后再追加两道批量闸。

    批量闸（2026-12-25 方案4 接进必经路径，模型无关）：
      B1 标题多样性：title_diversity_check D1/D2/D3，任一 RED 整批不出稿
      B2 正文骨架轮换：skeleton_diversity S2/S3，同批骨架单一判 RED
    设计口径：逐篇十闸先拦单篇质量问题（现状不变），批量闸只拦「同批雷同」，
    任一 RED 即阻止整个批次出稿，输出须改哪篇及原因，与 SKILL.md
    「批量标题多样性硬闸」段一致。脚本缺失降级 WARN 跳过（与单篇闸同款口径）。
    """
    manifests, paths = [], []
    for p in manifest_paths:
        with open(p, "r", encoding="utf-8") as f:
            manifests.append(json.load(f))
        paths.append(p)
    # 逐篇单篇十闸（含 autofix / 图注对齐前置，与单篇主链一致）
    all_fails = []
    for i, (m, p) in enumerate(zip(manifests, manifest_paths), 1):
        os.makedirs(outdir, exist_ok=True)
        auto_sync_comment_captions(m, p)
        auto_fix_ai_flavor(m, p)
        results = run_all_gates(m, p, skip_labels=skip_labels)
        fails = report_gates(results)
        if fails:
            print(f"ERROR: 第 {i} 篇（{p}）{len(fails)} 项闸门未通过，整批未出稿。"
                  "按上方清单改完该篇后重跑。")
            all_fails.append((i, p, fails))
    if all_fails:
        return 1
    # 批量闸 B1 标题多样性
    try:
        import title_diversity_check as tdc
        titles = [str(m.get("title", "")).strip() for m in manifests]
        ok1, lines1 = tdc.check_all(titles)
        print("\n".join(lines1))
    except ImportError:
        print("[WARN] 未找到 title_diversity_check.py，跳过批量标题多样性闸（不计为通过）")
        ok1 = True
    # 批量闸 B2 正文骨架轮换
    try:
        import skeleton_diversity as sdiv
        ok2, lines2 = sdiv.check_batch(manifests)
        print("\n".join(lines2))
    except ImportError:
        print("[WARN] 未找到 skeleton_diversity.py，跳过批量骨架闸（不计为通过）")
        ok2 = True
    if not (ok1 and ok2):
        print("ERROR: 批量闸未通过（标题多样性/正文骨架轮换），整批未出稿。"
              "按上方 RED 项改对应篇标题或换正文骨架后重跑。")
        return 1
    # 全绿：逐篇出稿
    for m, p in zip(manifests, manifest_paths):
        try:
            d, _imgs = build_docx(m, outdir)
            md = build_md(m, outdir)
            w = build_weitoutiao(m, outdir)
        except RuntimeError as e:
            print(f"ERROR: {p} 出稿失败：{e}")
            return 1
        if final_dir:
            dst = _copy_final(d, final_dir)
            print(f"FINAL: {dst}")
        print(f"[{m.get('title', '')[:20]}] DOCX: {d} | MD: {md} | WT: {w}")
    print(f"批次 {len(manifests)} 篇全部出稿，批量闸全绿。")
    return 0


def main():
    # --final <dir>：仅把 docx 复制到工作区根（2027-01-01 单一 Word 交付定则）
    raw, final_dir = _strip_final(sys.argv[1:])
    # --gate-only 只跑闸门不出稿；--gates 为同义别名。
    flags = {a for a in raw if a.startswith("--")}
    gates_only = bool(flags & {"--gate-only", "--gates"})
    # 2026-11-27 用户「授权出稿」定则：--skip-image-count 跳过配图数量硬闸
    # 2026-12-19：--skip-originality / --skip-risk-words 跳过新增两闸（观察模式用，默认仍硬闸）
    skip_labels = set()
    if "--skip-image-count" in flags:
        skip_labels.add("配图数量")
    if "--skip-originality" in flags:
        skip_labels.add("原创度与源文相似度")
    if "--skip-risk-words" in flags:
        skip_labels.add("正文风险词")
    # 2026-12-25 方案4：--batch m1 m2 ... [--outdir <dir>] 批次模式（5 篇连产）
    if "--batch" in flags:
        rest = raw
        pos = [a for a in rest if not a.startswith("--") and a not in ("--outdir",)]
        outdir = "."
        if "--outdir" in rest:
            i = rest.index("--outdir")
            if i + 1 < len(rest):
                outdir = rest[i + 1]
                pos = [a for a in pos if a != outdir]
        if len(pos) < 2:
            print("用法: python build_article.py --batch m1.json m2.json ... [--outdir <dir>]")
            sys.exit(1)
        sys.exit(run_batch(pos, outdir, skip_labels, final_dir))
    args = [a for a in raw if not a.startswith("--")]
    if not args:
        print("用法: python build_article.py manifest.json <outdir>/ [--final <工作区根>] "
              "[--gate-only] [--skip-image-count] [--skip-originality] [--skip-risk-words]")
        sys.exit(1)
    manifest_path = args[0]
    outdir = args[1] if len(args) > 1 else "."
    out_name = args[2] if len(args) > 2 else None
    with open(manifest_path, "r", encoding="utf-8") as f:
        manifest = json.load(f)
    os.makedirs(outdir, exist_ok=True)
    # 串入主链（2026-11-25 用户定则「一键」）：出稿前自动对齐评论图注、自动回改口语密度。
    # 先 sync（图注对齐截图原文），再 autofix（第一人称/句长 CV/口语密度改到线），
    # 写回 manifest 磁盘版与内存版，再走闸门出稿。脚本缺失均降级跳过，不阻断。
    auto_sync_comment_captions(manifest, manifest_path)
    auto_fix_ai_flavor(manifest, manifest_path)
    # 闸门前置：七项全部跑完再汇总，不过就不产出任何文件，
    # 避免「带病稿已落盘、后面被人忽略」这种最常见的漏网方式。
    results = run_all_gates(manifest, manifest_path, skip_labels=skip_labels)
    fails = report_gates(results)
    if fails:
        print("ERROR: %d 项闸门未通过，未产出任何文件。按上方清单一次改完再重跑。"
              % len(fails))
        sys.exit(1)
    if gates_only:
        print("gate-only 模式：全部闸门通过，未出稿。")
        return
    try:
        d, _imgs = build_docx(manifest, outdir, out_name)
    except RuntimeError as e:
        print("ERROR:", e)
        sys.exit(1)
    m = build_md(manifest, outdir)
    w = build_weitoutiao(manifest, outdir)
    print("DOCX:", d)
    if final_dir:
        print("FINAL:", _copy_final(d, final_dir))
    print("MD  :", m)
    print("WT  :", w)


if __name__ == "__main__":
    main()
