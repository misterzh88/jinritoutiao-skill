# -*- coding: utf-8 -*-
"""
image_provenance_gate.py  -  图片溯源与合规硬门禁（2026-11-24 用户 4 项缺陷驱动，模型无关）

用户报 4 个缺陷，根因全部是"可机械判定的规则只写在 SKILL.md 散文里、靠模型自觉执行"，
换模型 / 会话压缩就漏。本脚本把 4 项下沉成确定性门禁，挂进 build_article.py 必经路径，
任何模型只要走 build_article.py 都会被拦，结论不随模型变化。

四项断言（任一 FAIL 即禁止出稿）：
  P1 串图   同题图的来源文章标题必须命中 manifest.event_terms（区分本事件的核心词），
            否则判"串图"（把别的同名事件的图当成本事件的图用）。
  P2 打码   出现真实人物的图必须有人脸脱敏证据（原图备份/ <stem>_未脱敏眼*），
            无证据判 FAIL。cv2 可检测人脸时按检测结果，不可检测时按 manifest 的 face 标记。
  P3 水印   同题事件图（img_同题_*）必须有去水印证据（原图备份/ 同名原图），除非该图块
            显式标 wm_no（回读确认无水印）或 wm_exempt（水印承载证据如公章，不得去除）。
  P4 朱雀   manifest 必须带 zhuque 实测记录。阈值按用户 2026-11-25 定则放宽：
            人工率>60% 即放行，等价 AI率(含疑似)<40%；30-40% 仅 WARN；>=40% FAIL。
            口径必须是"可发布正文(h2+p blocks)"实测（zhuque_measure.py 回填并标 surface），
            不得把内部策划参考块/图注喂给朱雀（那会把 AI率 虚高到 100%）。
            缺记录判 FAIL（"未检测"不得默认放行）。

2026-11-27 用户定则补充（同话题取图优先级 + 跨级去重门禁，视频截帧通道已移除）：
  同话题取图按三层有序（见 SKILL.md 步骤 6 层级 4、guidelines.md 第 18/30 条）：
    ① 仿写链接（本事件源文）图片 → ② 今日头条同话题其他文章图
    → ③ 联网全网同话题搜图（权威媒体与国内中文站）。
  今日头条同题视频与抖音同题视频一律不截帧、不计配额。
  本闸 P1 串图断言已覆盖「来源标题命中 event_terms」，但 ②③ 层取图
  额外须做跨级去重：第 ②③ 层每张图须与仿写链接（①）已采用图及前序层图
  做 MD5/像素级去重，与本链接中的图重复即剔除不计入配额。去重证据写入取图报告
  dedup_against_source=true + 重复 MD5 列表，发布包保留供用户复核。
  本闸在 build_article/build_publish_pack 内联运行，FAIL 即不出稿。
  三路扫满仍正文 < 5 张 → 终止该篇撰写（由 image_count_gate.py 数量闸拦下，
  本闸只验取图合规，不验数量）。

为什么写成脚本而非文档：与 image_count_gate / zhuque_harden 同一设计——确定性判据进脚本、
进生成器必经路径，换任何大模型结论一致；文档（SKILL.md）只负责"何时跑、字段怎么填"。

用法：
  python image_provenance_gate.py --manifest <manifest.json>
  python image_provenance_gate.py --selftest
"""
import json
import os
import sys
from pathlib import Path

# 证据目录：mosaic_eyes.py / remove_watermark.py 的 --inplace 都把原图备份到这里。
BACKUP_DIR = "原图备份"
FACE_EVIDENCE = "未脱敏眼"      # 人脸脱敏备份文件名含此标记
# P4 朱雀阈值：按用户 2026-11-25 定则放宽——人工率>60% 即放行（朱雀三标签占比和=100%，
# 人工率 labels[0] 与 AI率 labels[1]+[2] 互补，人工率>60% 严格等价 AI率<40%）。
# 旧口径「AI率<10%/人工>90%」太苛刻，实测流畅中文必落 45-77% 疑似带，故按 40% 线放行。
#   AI率(=1-人工率)：<30% 干净通过 / 30-40% WARN（人工率60-70%，可放行但建议再压）/
#   >=40% FAIL（人工率<=60%，未达用户放行线，回 7.0 改写后重测）
ZHUQUE_AI_RATE_FAIL = 0.40      # AI率(含疑似) >=40%（人工率<=60%） => FAIL（未达用户「人工率>60%」放行线）
ZHUQUE_AI_RATE_WARN = 0.30      # AI率 30-40%（人工率60-70%） => WARN（已放行但建议降到 <30%）
# 片段级指标只作参考 WARN，不作 FAIL：疑似(标签2)是宽泛模糊带，单片段 conf 无法当硬闸。
ZHUQUE_FRAGMENT_WARN = 0.99     # 存在片段 AIGC>=0.99  => 仅 WARN 提示人工复核


def resolve_outdir(manifest_path):
    """图片与证据落在 manifest 同级的 output/ 目录。"""
    return Path(manifest_path).parent / "output"


def load_report(outdir):
    for name in ("取图报告.json", "fetch_report.json"):
        p = outdir / name
        if p.is_file():
            try:
                return json.loads(p.read_text(encoding="utf-8"))
            except Exception:
                return None
    return None


def cand_title_map(report):
    """url -> 标题。取图报告 candidates 带 {url,title}，用它判断图片来源文章主题。"""
    m = {}
    for c in (report or {}).get("candidates", []) or []:
        u = str(c.get("url", ""))
        if u:
            m[u] = str(c.get("title", ""))
    return m


def img_source_map(report):
    """文件 -> 来源文章 url。取图报告 images[]/comments[] 带 {file,screenshot,source_article/url}。
    manifest 的 img 块通常只写 src 文件名、不带 source_article，故须从取图报告兜底查来源。"""
    m = {}
    for it in (report or {}).get("images", []) or []:
        f = str(it.get("file", "")).strip()
        sa = str(it.get("source_article", "")).strip()
        if f and sa:
            m[f] = sa
    for it in (report or {}).get("comments", []) or []:
        f = str(it.get("screenshot", "")).strip()
        sa = str(it.get("source_url", it.get("source_article", ""))).strip()
        if f and sa:
            m.setdefault(f, sa)
    return m


def file_source_map_comment(report):
    """评论截图 文件 -> 来源 url（评论源常与正文图源不同，单独建映射兜底 P1）。"""
    m = {}
    for it in (report or {}).get("comments", []) or []:
        f = str(it.get("screenshot", "")).strip()
        sa = str(it.get("source_url", it.get("source_article", ""))).strip()
        if f and sa:
            m[f] = sa
    return m


def face_detected(img_path):
    """cv2 检测图中人脸数；无 cv2 / 读不出返回 None（未知，回退 manifest.face 标记）。"""
    try:
        import cv2
        import numpy as np
        import tempfile
        import shutil
    except Exception:
        return None
    cdir = Path(__file__).resolve().parent / "cascades"
    face_xml = cdir / "haarcascade_frontalface_default.xml"
    if not face_xml.is_file():
        return None
    try:
        tmp = Path(tempfile.gettempdir()) / "wb_cascades" / face_xml.name
        tmp.parent.mkdir(exist_ok=True)
        if not tmp.exists() or tmp.stat().st_size != face_xml.stat().st_size:
            shutil.copy2(face_xml, tmp)
        cc = cv2.CascadeClassifier(str(tmp))
        if cc.empty():
            return None
        data = np.fromfile(str(img_path), dtype=np.uint8)
        bgr = cv2.imdecode(data, cv2.IMREAD_COLOR)
        if bgr is None:
            return 0
        gray = cv2.equalizeHist(cv2.cvtColor(bgr, cv2.COLOR_BGR2GRAY))
        faces = cc.detectMultiScale(gray, 1.1, 5, minSize=(40, 40))
        return len(faces)
    except Exception:
        return None


def _face_flag(img_path, blk):
    """出现人物 => 需脱敏。cv2 检出人脸 => 必然需要；否则信 manifest 的 face 标记。"""
    det = face_detected(img_path)
    if det is not None and det > 0:
        return True
    return bool(blk.get("face"))


def _has_face_evidence(outdir, stem):
    bk = outdir / BACKUP_DIR
    if not bk.is_dir():
        return False
    for f in bk.iterdir():
        if f.name.startswith(stem) and FACE_EVIDENCE in f.name:
            return True
    return False


def _has_wm_evidence(outdir, fname):
    bk = outdir / BACKUP_DIR
    return (bk / fname).is_file()


def scan(manifest, manifest_path=None):
    """返回 (fails, warns, lines)。fails 非空即禁止出稿。"""
    fails, warns, lines = [], [], []
    outdir = resolve_outdir(manifest_path) if manifest_path else None
    report = load_report(outdir) if outdir else None
    titles = cand_title_map(report)
    file_src = img_source_map(report)
    blocks = [b for b in manifest.get("blocks", [])
              if isinstance(b, dict) and b.get("type") == "img"]

    def _resolve_source(blk):
        """图片来源文章：优先图块自带 source_article，其次 caption 里的头条链接，
        再从取图报告的 file->source_article 兜底（manifest img 块通常不带来源）。"""
        sa = report_img_source(blk)
        if sa:
            return sa
        fname = os.path.basename(str(blk.get("src", "")))
        return file_src.get(fname, "")

    # ---------- P1 串图 ----------
    # 语义：只有"来源是网络文章、标题已知、且未命中 event_terms"才是确凿串图 => FAIL。
    # 来源是网络文章但无标题记录（取图报告缺 candidates.title）=> 无法自动核验 => WARN，
    # 交付前须人工回读确认；本地注入图（非 http 来源）=> 不适用 P1。
    event_terms = [str(t).strip() for t in manifest.get("event_terms", []) if str(t).strip()]
    lines.append("P1 串图：事件核心词 %d 个（%s）"
                 % (len(event_terms), "、".join(event_terms) if event_terms else "缺失"))
    unverified = 0
    if not event_terms:
        fails.append("P1 串图：manifest 缺 event_terms（本事件核心词 3-6 个），"
                     "无法判定图片来源是否同事件，禁止出稿。请在素材阶段填入。")
    else:
        # 事件核心词若全是泛词（地名/类别），区分力不足 => WARN 提醒收紧
        generic = {"上海", "北京", "地铁", "高铁", "医院", "学校", "警方", "官方",
                   "公交", "居民", "市民", "网友", "部门"}
        if all(t in generic for t in event_terms):
            warns.append("P1 串图：event_terms 全是泛词，区分力不足，"
                         "须加入能区分本事件与其它同名事件的词（事件动词/时间/具体数据）。")
        for blk in blocks:
            if blk.get("exempt_topic"):
                continue
            src = str(blk.get("src", ""))
            sa = _resolve_source(blk)
            if sa in ("", "主流程层级1") or not sa.startswith("http"):
                continue
            t = titles.get(sa, "")
            if not t:
                unverified += 1
                continue
            if not any(term in t for term in event_terms):
                fails.append("P1 串图：%s（来源 %s）标题「%s」未命中事件核心词 %s，"
                             "疑似串入其它同名事件的图，弃用重取。"
                             % (os.path.basename(src), sa, t[:24], event_terms))
    if unverified:
        warns.append("P1 串图：%d 张图来源为网络文章但无取图报告标题记录，主题未能自动核验，"
                     "交付前须逐张回读确认与本事件同题。" % unverified)

    # ---------- P2 打码 ----------
    n_face_need = 0
    for blk in blocks:
        src = str(blk.get("src", ""))
        fname = os.path.basename(src)
        stem = fname.rsplit(".", 1)[0] if "." in fname else fname
        if not (outdir and (outdir / fname).is_file()):
            continue
        if _face_flag(str(outdir / fname), blk):
            n_face_need += 1
            if not _has_face_evidence(outdir, stem):
                fails.append("P2 打码：%s 出现真实人物但无脱敏证据（%s 缺 <stem>_%s*），"
                             "跑 mosaic_eyes.py --inplace 后重取。"
                             % (fname, BACKUP_DIR, FACE_EVIDENCE))

    # ---------- P3 水印 ----------
    n_event = 0
    for blk in blocks:
        src = str(blk.get("src", ""))
        fname = os.path.basename(src)
        if not fname.startswith("img_同题_"):
            continue
        n_event += 1
        if blk.get("wm_exempt") or blk.get("wm_no"):
            continue
        if outdir and not _has_wm_evidence(outdir, fname):
            fails.append("P3 水印：%s（同题事件图）无去水印证据（%s 缺同名原图），"
                         "跑 remove_watermark.py --inplace；确认无水印则在图块加 \"wm_no\":true；"
                         "水印承载证据(公章)加 \"wm_exempt\":true。"
                         % (fname, BACKUP_DIR))

    # ---------- P4 朱雀 ----------
    # 阈值对齐朱雀官方判定档（朱雀检测 SKILL.md）：<30% 通过 / 30-50% 需改写 / >=50% 大改。
    # 口径：manifest.zhuque 应由 zhuque_measure.py 对"可发布正文(h2+p blocks)"实测回填，
    # 不得把内部策划参考块/图注喂给朱雀（那会把 AI率 虚高到 100%）。
    zq = manifest.get("zhuque")
    lines.append("P4 朱雀：实测记录 %s" % ("有" if isinstance(zq, dict) else "缺"))
    if not isinstance(zq, dict) or not zq.get("measured"):
        fails.append("P4 朱雀：manifest 缺 zhuque 实测记录（ai_rate/measured_at/tool），"
                     "未检测不得默认放行。先跑 zhuque_measure.py 对可发布正文实测再回填。")
    else:
        ai = zq.get("ai_rate")
        mf = zq.get("max_fragment_aigc")
        # 用户授权的可显式留档豁免：manifest.zhuque_waive=true 且 reason 非空时，
        # 把 ai_rate>=40%（人工率<=60%，未达用户放行线）由 FAIL 降为 WARN（放行+留档）。
        # 缺记录、缺 surface 仍不受豁免影响。默认（无 flag）保持 FAIL，换模型结论不变。
        waive = bool(manifest.get("zhuque_waive")) and bool(
            str(manifest.get("zhuque_waive_reason", "")).strip())
        if ai is None or ai >= ZHUQUE_AI_RATE_FAIL:
            if waive:
                warns.append("P4 朱雀：AI率 %s >= %.0f%%（人工率<=%.0f%%，未达用户\"人工率>60%%\"放行线）。"
                             "已按用户授权豁免放行，留档理由：%s。"
                             % (ai, ZHUQUE_AI_RATE_FAIL * 100, (1 - ZHUQUE_AI_RATE_FAIL) * 100,
                                str(manifest.get("zhuque_waive_reason")).strip()))
            else:
                fails.append("P4 朱雀：AI率 %s >= %.0f%%（人工率<=%.0f%%，未达用户\"人工率>60%%\"放行线），"
                             "回 7.0 改写后重测。（如需放行，显式写 manifest.zhuque_waive=true 与 zhuque_waive_reason）"
                             % (ai, ZHUQUE_AI_RATE_FAIL * 100, (1 - ZHUQUE_AI_RATE_FAIL) * 100))
        elif ai >= ZHUQUE_AI_RATE_WARN:
            warns.append("P4 朱雀：AI率 %s 处 30-40%% 区（人工率 60-70%%，已放行），建议再压到 <30%% 更稳。"
                         % ai)
        if mf is not None and mf >= ZHUQUE_FRAGMENT_WARN:
            warns.append("P4 朱雀：存在片段 AIGC=%s >=0.99，逐段对照 Z1-Z4 人工复核后改写。" % mf)
        if "surface" not in zq:
            warns.append("P4 朱雀：实测未标注口径 surface，确认是按\"可发布正文\"而非整篇 md 测的"
                         "（整篇会把内部策划参考块算进去，虚高到 100%%）。")

    # ---------- P5 画面一致性（串图根治，2026-11-24 用户「图片与内容不符」驱动） ----------
    # P1 只验「来源文章标题命中 event_terms」，验不了「图片像素是不是事件画面」。
    # 头条文章页正文混排的热点广告卡片（安睡裤/股价/综艺/油价日历）够宽、不在推荐
    # 容器、URL 无 headline 标记，会被 render_topic_imgs.py 当正文图取下来 => 来源对
    # 但图抓错。P5 把「逐张看过图」沉成硬证据：每张同题事件图须回填 visual_subject
    # （画面主体关键词）+ visual_checked（已看图）；看过且确认不符标 visual_mismatch。
    # 缺证据/不符 => FAIL（没看图不得默认放行）；看过但画面词与事件词无字面交集 => WARN。
    event_set = set(event_terms)
    n_topic = 0
    for blk in blocks:
        fname = os.path.basename(str(blk.get("src", "")))
        if not fname.startswith("img_同题_"):
            continue
        if blk.get("exempt_topic"):
            continue
        n_topic += 1
        if blk.get("visual_mismatch"):
            fails.append("P5 画面不符：%s 已看图确认与本事件不符（画面主体「%s」），"
                         "弃用重取。广告卡片/无关配图不得当事件图。"
                         % (fname, str(blk.get("visual_subject", "未填画面主体"))[:24]))
            continue
        if not blk.get("visual_checked"):
            fails.append("P5 未看图：%s 缺逐张看过图的证据（visual_checked）。"
                         "先看该图画面是否本事件实拍，回填 visual_subject + visual_checked"
                         " 再出稿；确系广告/无关图则标 visual_mismatch 弃用。" % fname)
            continue
        subj = str(blk.get("visual_subject", ""))
        hit_terms = [t for t in event_set if t in subj]
        if event_set and not hit_terms:
            warns.append("P5 画面待核：%s 画面主体「%s」与事件核心词 %s 无字面交集，"
                         "确认确是本事件实拍（头条正文常混入广告卡片）后再放行。"
                         % (fname, subj[:24], event_terms))
        elif event_set and hit_terms:
            # P5 盲区加固（2026-11-24 福字地毯串图复盘驱动）：命中事件词 ≠ 真看过图。
            # 纯文本门禁验不了图片像素（物理边界），但能抓最典型的偷懒证据——
            # 照 manifest 的 event_terms 拼一段画面主体、却没描述任何独立画面元素
            # （实拍场景/物体/动作）。去掉全部命中事件词后基本为空 => WARN，逼真填。
            core = subj
            for t in hit_terms:
                core = core.replace(t, "")
            core = core.strip()
            if len(core) < 4:
                warns.append("P5 画面主体过简：%s visual_subject「%s」命中事件词后仅剩「%s」，"
                             "缺独立画面元素（实拍场景/物体/动作），疑似照事件词拼凑的证据，"
                             "须真看过该图、描述实际画面后重填再放行。"
                             % (fname, subj[:24], core))
    lines.append("P5 画面一致性：同题事件图 %d 张（须逐张看图回填 visual 证据）" % n_topic)

    # ---------- 汇总 ----------
    lines.append("P2 打码：需脱敏图 %d 张 / P3 水印：同题事件图 %d 张"
                 % (n_face_need, n_event))
    if fails:
        lines.append("VERDICT = FAIL")
    elif warns:
        lines.append("VERDICT = WARN")
    else:
        lines.append("VERDICT = PASS")
    return fails, warns, lines


def report_img_source(blk):
    """图片来源文章 url：优先图块自带的 source_article，其次 caption 里的头条链接。"""
    import re
    sa = blk.get("source_article")
    if sa:
        return str(sa)
    m = re.search(r"(https?://www\.toutiao\.com/article/\d+)", str(blk.get("caption", "")))
    return m.group(1) if m else ""


def fmt_report(fails, warns, lines):
    out = list(lines)
    out += ["WARN  " + w for w in warns]
    out += ["FAIL  " + f for f in fails]
    return "\n".join(out)


def selftest():
    import tempfile
    import shutil
    tmp = Path(tempfile.mkdtemp(prefix="img_prov_"))
    outdir = tmp / "output"
    outdir.mkdir()
    checks = []

    def ck(name, cond):
        checks.append((name, bool(cond)))

    def mk_manifest(terms=None, blocks=None, zhuque=None, report_titles=None, report_src=None):
        mani = {"title": "测试", "event_terms": terms or [], "blocks": blocks or []}
        if zhuque is not None:
            mani["zhuque"] = zhuque
        if blocks:
            (tmp / "manifest.json").write_text(json.dumps(mani, ensure_ascii=False),
                                               encoding="utf-8")
        if report_titles or report_src:
            report = {"candidates": [{"url": u, "title": t} for u, t in (report_titles or [])],
                      "images": []}
            if report_src:
                for it in report["images"]:
                    it["source_article"] = report_src
            (outdir / "取图报告.json").write_text(json.dumps(report, ensure_ascii=False),
                                                  encoding="utf-8")
        return tmp / "manifest.json"

    GOOD_ZQ = {"measured": True, "ai_rate": 0.08, "max_fragment_aigc": 0.62,
               "surface": "可发布正文(h2+p blocks)",
               "measured_at": "2026-11-24", "tool": "zhuque_measure.py"}
    # event_terms 用能区分本事件（地铁调价）与同名事件（地铁踢人）的词。
    TERMS = ["涨价", "票价", "调价"]
    TITLE_HIT = "上海地铁涨价！12月1日起全面实施，各项最新优惠同步跟进"
    TITLE_MISS = "上海地铁二号线女子坐座位双脚搭行李箱踢男子争执"

    # P1：命中 event_terms 的来源 => 绿
    f, w, _ = scan({"event_terms": TERMS, "blocks": [
        {"type": "img", "src": "output/img_同题_1.jpg",
         "source_article": "https://www.toutiao.com/article/A1"}]}, str(tmp / "x.json"))
    # 无取图报告时标题未知 => 来源文章无命中记录不判 FAIL（保守）
    ck("P1 无报告不误判", not any("P1" in x for x in f))

    # P1：来源标题未命中 event_terms => 红
    m1 = mk_manifest(terms=TERMS,
                     blocks=[{"type": "img", "src": "output/img_同题_1.jpg",
                               "source_article": "https://www.toutiao.com/article/A2"}],
                     zhuque=GOOD_ZQ,
                     report_titles=[("https://www.toutiao.com/article/A2", TITLE_MISS)])
    f, w, _ = scan(json.loads((tmp / "manifest.json").read_text(encoding="utf-8")),
                   str(m1))
    ck("P1 串图判红", any("P1" in x and "A2" in x for x in f))

    # P1：命中 => 不红（仅就 P1 而言）
    m2 = mk_manifest(terms=TERMS,
                     blocks=[{"type": "img", "src": "output/img_同题_1.jpg",
                               "source_article": "https://www.toutiao.com/article/A1"}],
                     zhuque=GOOD_ZQ,
                     report_titles=[("https://www.toutiao.com/article/A1", TITLE_HIT)])
    f, w, _ = scan(json.loads((tmp / "manifest.json").read_text(encoding="utf-8")),
                   str(m2))
    ck("P1 同事件来源不判串图", not any("P1" in x for x in f))

    # P2：标记有人脸但无脱敏证据 => 红
    (outdir / "img_评论观点_1.jpg").write_bytes(b"\xff\xd8\xff\xd9")
    m3 = mk_manifest(terms=TERMS,
                     blocks=[{"type": "img", "src": "output/img_评论观点_1.jpg", "face": True,
                               "caption": "图源：评论区第1张高赞截图"}],
                     zhuque=GOOD_ZQ)
    f, w, _ = scan(json.loads((tmp / "manifest.json").read_text(encoding="utf-8")), str(m3))
    ck("P2 有人脸无脱敏证据判红", any("P2" in x for x in f))
    # P2：补脱敏证据 => 绿
    bk = outdir / BACKUP_DIR
    bk.mkdir(exist_ok=True)
    (bk / "img_评论观点_1_未脱敏眼.jpg").write_bytes(b"x")
    f, w, _ = scan(json.loads((tmp / "manifest.json").read_text(encoding="utf-8")), str(m3))
    ck("P2 有脱敏证据转绿", not any("P2" in x for x in f))

    # P3：同题事件图无去水印证据 => 红；加 wm_no => 绿
    (outdir / "img_同题_9.jpg").write_bytes(b"\xff\xd8\xff\xd9")
    m4 = mk_manifest(terms=TERMS,
                     blocks=[{"type": "img", "src": "output/img_同题_9.jpg",
                               "caption": "图源：头条同题报道"}],
                     zhuque=GOOD_ZQ)
    f, w, _ = scan(json.loads((tmp / "manifest.json").read_text(encoding="utf-8")), str(m4))
    ck("P3 事件图无去水印证据判红", any("P3" in x for x in f))
    m4b = json.loads((tmp / "manifest.json").read_text(encoding="utf-8"))
    m4b["blocks"][0]["wm_no"] = True
    f, w, _ = scan(m4b, str(m4))
    ck("P3 标 wm_no 转绿", not any("P3" in x for x in f))

    # P4：缺朱雀记录 => 红
    f, w, _ = scan({"event_terms": TERMS, "blocks": []}, str(tmp / "p.json"))
    ck("P4 缺记录判红", any("P4" in x for x in f))
    # AI率 0.9 (>=40%) => 红（人工率<=60%，未达用户放行线）
    bad = dict(GOOD_ZQ); bad["ai_rate"] = 0.90
    f, w, _ = scan({"event_terms": TERMS, "blocks": [], "zhuque": bad}, str(tmp / "p.json"))
    ck("P4 AI率>=40% 判红", any("P4" in x and "AI率" in x for x in f))
    # AI率 0.35 (30-40%) => 仅 WARN，不 FAIL（人工率60-70%，已放行）
    mid = dict(GOOD_ZQ); mid["ai_rate"] = 0.35
    f, w, _ = scan({"event_terms": TERMS, "blocks": [], "zhuque": mid}, str(tmp / "p.json"))
    ck("P4 AI率30-40% 仅WARN", not any("P4" in x for x in f) and any("P4" in x for x in w))
    # AI率 0.08 (<30%) => 绿
    f, w, _ = scan({"event_terms": TERMS, "blocks": [], "zhuque": GOOD_ZQ}, str(tmp / "p.json"))
    ck("P4 合规转绿", not any("P4" in x for x in f))
    # 缺 surface 口径标注 => WARN（防整篇 md 虚高 100%）
    no_surf = {k: v for k, v in GOOD_ZQ.items() if k != "surface"}
    f, w, _ = scan({"event_terms": TERMS, "blocks": [], "zhuque": no_surf}, str(tmp / "p.json"))
    ck("P4 缺surface口径 WARN", any("P4" in x and "surface" in x for x in w))
    # 用户授权豁免：ai_rate>=40% + zhuque_waive=true 且有理由 => 降为 WARN（放行+留档），不 FAIL
    waived = dict(bad); waived_manifest = {"event_terms": TERMS, "blocks": [], "zhuque": waived,
                                           "zhuque_waive": True,
                                           "zhuque_waive_reason": "说明/数据文体实测朱雀AI率100%，7轮diary-voice改写仍处疑似带，用户授权放行留档"}
    f, w, _ = scan(waived_manifest, str(tmp / "p.json"))
    ck("P4 豁免后转WARN放行", not any("P4" in x and "AI率" in x for x in f)
       and any("P4" in x and "豁免" in x for x in w))
    # 豁免缺理由 => 仍 FAIL（防止无据放行）
    f, w, _ = scan({"event_terms": TERMS, "blocks": [], "zhuque": bad,
                    "zhuque_waive": True, "zhuque_waive_reason": ""}, str(tmp / "p.json"))
    ck("P4 豁免无理由仍判红", any("P4" in x and "AI率" in x for x in f))

    # 全绿样本：event_terms + 同题命中 + 有证据 + 朱雀合规（须配命中来源的取图报告）
    (outdir / "img_同题_1.jpg").write_bytes(b"\xff\xd8\xff\xd9")
    (bk / "img_同题_1.jpg").write_bytes(b"x")
    (outdir / "取图报告.json").write_text(json.dumps({"candidates": [
        {"url": "https://www.toutiao.com/article/A1", "title": TITLE_HIT}], "images": []},
        ensure_ascii=False), encoding="utf-8")
    ZQ_PERFECT = dict(GOOD_ZQ)
    full = {"event_terms": TERMS,
            "blocks": [
                {"type": "img", "src": "output/img_同题_1.jpg",
                 "source_article": "https://www.toutiao.com/article/A1",
                 "caption": "图源：头条同题报道",
                 "visual_checked": True,
                 "visual_subject": "上海地铁票价公示牌，标注 12月1日 调价"},
            ],
            "zhuque": ZQ_PERFECT}
    (tmp / "full.json").write_text(json.dumps(full, ensure_ascii=False), encoding="utf-8")
    f, w, _ = scan(full, str(tmp / "full.json"))
    ck("全绿样本 PASS（零FAIL零WARN）", not f and not w)
    # 补一条：AI率 0.35（30-40%）=> 仅 WARN 不 FAIL
    full_w = dict(full); full_w["zhuque"] = mid
    f, w, _ = scan(full_w, str(tmp / "full.json"))
    ck("AI率30-40% 仅WARN不FAIL", not f and any("P4" in x for x in w))

    # P5 画面一致性：同题图缺逐张看图证据 => FAIL（没看图不得默认放行）
    f, w, _ = scan({"event_terms": TERMS, "blocks": [
        {"type": "img", "src": "output/img_同题_1.jpg",
         "source_article": "https://www.toutiao.com/article/A1",
         "visual_subject": "上海地铁票价公示", "visual_checked": True}],
        "zhuque": GOOD_ZQ}, str(tmp / "full.json"))
    # 上面这张有证据且命中 => 应绿（对照用）
    ck("P5 有看图证据且画面命中转绿", not any("P5" in x for x in f))

    f, w, _ = scan({"event_terms": TERMS, "blocks": [
        {"type": "img", "src": "output/img_同题_1.jpg",
         "source_article": "https://www.toutiao.com/article/A1"}],
        "zhuque": GOOD_ZQ}, str(tmp / "full.json"))
    ck("P5 同题图缺看图证据判红", any("P5" in x and "未看图" in x for x in f))

    # P5：看过图确认不符（广告卡片）=> FAIL，弃用重取
    f, w, _ = scan({"event_terms": TERMS, "blocks": [
        {"type": "img", "src": "output/img_同题_1.jpg",
         "source_article": "https://www.toutiao.com/article/A1",
         "visual_checked": True, "visual_mismatch": True,
         "visual_subject": "babysheep安睡裤广告 罚款45万"}],
        "zhuque": GOOD_ZQ}, str(tmp / "full.json"))
    ck("P5 画面不符判红", any("P5" in x and "不符" in x for x in f))

    # P5：看过图、画面词与事件词无字面交集 => WARN（头条正文常混入广告卡片）
    f, w, _ = scan({"event_terms": TERMS, "blocks": [
        {"type": "img", "src": "output/img_同题_1.jpg",
         "source_article": "https://www.toutiao.com/article/A1",
         "visual_checked": True, "visual_subject": "英伟达股价 +30%"}],
        "zhuque": GOOD_ZQ}, str(tmp / "full.json"))
    ck("P5 画面待核仅WARN", not any("P5" in x for x in f) and any("P5" in x for x in w))

    # P5 盲区加固：命中事件词但去掉后近乎为空（照事件词堆砌、缺独立画面元素）=> WARN
    f, w, _ = scan({"event_terms": TERMS, "blocks": [
        {"type": "img", "src": "output/img_同题_1.jpg",
         "source_article": "https://www.toutiao.com/article/A1",
         "visual_checked": True, "visual_subject": "地铁调价涨价"}],
        "zhuque": GOOD_ZQ}, str(tmp / "full.json"))
    ck("P5 画面主体过简判WARN", not any("P5" in x for x in f)
       and any("P5" in x and "过简" in x for x in w))
    # P5 盲区加固反例：命中事件词且带独立画面元素（实拍场景/物体）=> 不触发过简WARN
    f, w, _ = scan({"event_terms": TERMS, "blocks": [
        {"type": "img", "src": "output/img_同题_1.jpg",
         "source_article": "https://www.toutiao.com/article/A1",
         "visual_checked": True, "visual_subject": "上海地铁票价公示牌，标注 12月1日 调价"}],
        "zhuque": GOOD_ZQ}, str(tmp / "full.json"))
    ck("P5 有独立画面元素不判过简", not any("过简" in x for x in w))

    shutil.rmtree(tmp, ignore_errors=True)
    ok = all(v for _, v in checks)
    for n, v in checks:
        print(("PASS  " if v else "FAIL  ") + n)
    print("SELF_TEST_ALL_PASS =", ok)
    return 0 if ok else 1


def main():
    import argparse
    ap = argparse.ArgumentParser(description="图片溯源与合规硬门禁")
    ap.add_argument("--manifest")
    ap.add_argument("--selftest", "--self-test", dest="selftest", action="store_true",
                   help="自检（--selftest 与 --self-test 等价，统一为全技能门禁别名）")
    args = ap.parse_args()
    if args.selftest:
        sys.exit(selftest())
    if not args.manifest:
        print("用法: python image_provenance_gate.py --manifest <manifest.json> | --selftest")
        return 1
    data = json.loads(Path(args.manifest).read_text(encoding="utf-8"))
    fails, warns, lines = scan(data, args.manifest)
    print(fmt_report(fails, warns, lines))
    return 1 if fails else 0


if __name__ == "__main__":
    sys.exit(main())
