# 纯文本发布包生成器。吃与 build_article.py 同一份 manifest，
# 产出可直接复制进今日头条编辑器的 txt，剥离内部策划参考段。
# 原 docx / 正文 md / 微头条 md 三文件仍由 build_article.py 产出，本脚本不改动它们。
import argparse
import json
import os
import re
import sys
from datetime import datetime
from pathlib import Path

FORBIDDEN = ["内部策划参考", "勿发布", "策划段", "取数方式", "热度未核验"]

# 平台内容规则预检（方案3，2026-12-25，源自 toutiao-mcp 服务端拦截规则，本地先拦省一次后台报错）。
# 超出即 CONTENT_LIMIT，后台会拒；在出包前本地拦下。
TITLE_MIN, TITLE_MAX = 2, 30          # 平台标题 2-30 字（用户硬闸 26-30 更严，天然过）
WT_MIN, WT_MAX = 100, 2000           # 微头条 100-2000 字（首发下限 100 为用户口径）
IMG_MAX_BYTES = 10 * 1024 * 1024     # 单图 ≤10MB
IMG_EXTS = {".png", ".jpg", ".jpeg", ".gif", ".webp", ".bmp"}


def _zh_len(s):
    return len(re.sub(r"\s+", "", str(s)))


def check_platform_rules(manifest, outdir):
    """平台内容规则预检。返回问题列表（空=放行）。

    判据纯字符串/文件大小，跨模型一致：
      T1 标题 2-30 字；T2 微头条 100-2000 字；
      T3 封面与正文配图单图 ≤10MB 且格式白名单（找不到文件只 WARN 不拦，
          格式可判则拦，大小需真实文件）。
    """
    problems = []
    title = str(manifest.get("title", "")).strip()
    tl = _zh_len(title)
    if tl < TITLE_MIN or tl > TITLE_MAX:
        problems.append(f"T1 标题越界 {tl} 字（平台 2-30），回步骤3压回")
    wt = str(manifest.get("weitoutiao", "")).strip()
    if wt:
        wl = _zh_len(wt)
        if wl < WT_MIN:
            problems.append(f"T2 微头条 {wl} 字 < {WT_MIN}（首发下限），扩到 ≥100 字")
        elif wl > WT_MAX:
            problems.append(f"T2 微头条 {wl} 字 > {WT_MAX}（平台上限），压到 ≤2000 字")
    outdir = Path(outdir)
    paths = []
    for b in manifest.get("blocks", []):
        if b.get("type") == "img":
            src = str(b.get("src", "")).strip()
            if src:
                paths.append(src)
    cover = manifest.get("cover") or {}
    if str(cover.get("src", "")).strip():
        paths.append(str(cover.get("src")))
    seen = set()
    for src in paths:
        if src in seen:
            continue
        seen.add(src)
        ext = Path(src).suffix.lower()
        if ext and ext not in IMG_EXTS:
            problems.append(f"T3 配图格式 {ext} 不在白名单 {sorted(IMG_EXTS)}，转 png/jpg/webp")
        # 找真实文件（manifest 目录 / outdir / outdir/output 三层）
        cand = None
        for base in (Path(outdir), outdir / "output", outdir.parent):
            p = base / src
            if p.is_file():
                cand = p
                break
        if cand is None:
            continue  # 找不到文件不拦（可能尚未生成），只查格式
        sz = cand.stat().st_size
        if sz > IMG_MAX_BYTES:
            problems.append(f"T3 单图 {src} = {sz / 1048576:.1f}MB > 10MB，压缩后再出包")
    return problems


def safe_name(title):
    return re.sub(r'[\\/:*?"<>|]', "", str(title))[:60]


def _load_activities():
    """读 fetch_activities.py 产出的 activities_latest.json（脚本同目录）。缺文件返回 []。"""
    p = os.path.join(os.path.dirname(os.path.abspath(__file__)), "activities_latest.json")
    try:
        d = json.load(open(p, encoding="utf-8"))
        return [x for x in d.get("activities", []) if isinstance(x, dict)]
    except Exception:
        return []


def build(manifest, outdir):
    title = str(manifest.get("title", "")).strip()
    if not title:
        raise RuntimeError("manifest 缺 title")
    aigc = manifest.get("aigc")  # 2026-11-13 沉淀：不再默认注入 AIGC 声明
    blocks = manifest.get("blocks", [])
    wt = str(manifest.get("weitoutiao", "")).strip()
    plan = str(manifest.get("plan", ""))
    cover = manifest.get("cover") or {}
    cover_src = str(cover.get("src", "")).strip()
    cover_cap = str(cover.get("caption", "")).strip()
    cover_note = str(cover.get("note", "")).strip()
    disclaimer = str(manifest.get("disclaimer", "")).strip()

    body, imgs = [], []
    # 2026-11-25 用户口径：免责段必须落在全文最末。先抽掉 blocks 里所有以「免责声明」
    # 开头的段，正文区只放内容+配图，免责统一在正文末尾（评论图之后）渲染一次。
    _tail_discl, _body_only = [], []
    for b in blocks:
        _txt = str(b.get("text", ""))
        if b.get("type") in ("p", "h2", "quote") and _txt.lstrip().startswith("免责声明"):
            _tail_discl.append(_txt.strip())
        else:
            _body_only.append(b)
    for b in _body_only:
        t = b.get("type")
        if t in ("p", "h2", "quote"):
            text = str(b.get("text", "")).strip()
            if text:
                body.append(text)
        elif t == "img":
            cap = str(b.get("caption", "")).strip()
            src = str(b.get("src", "")).strip()
            imgs.append({"caption": cap, "src": src})
            body.append(f"[配图 {len(imgs)}：{cap or '见配图清单'}]")
    if not body:
        raise RuntimeError("manifest 无正文 blocks")

    L = [
        f"今日头条发布包 · 生成于 {datetime.now().isoformat(timespec='seconds')}",
        "",
        "【一】文章标题 · 可直接复制到标题栏",
        "",
        title,
        "",
        "【二】文章正文 · 可直接复制到文章编辑器",
        "",
    ]
    L += [x + "\n" for x in body]
    # 免责段：blocks 自带则渲染 blocks 的（已移到末尾），否则用顶层字段补；保证全文最末
    if _tail_discl:
        for _d in _tail_discl:
            L.append(_d)
            L.append("")
    elif disclaimer:
        L.append(disclaimer)
        L.append("")
    # 2026-11-19 沉淀：manifest 带 aigc 时须同步注入发布包，否则 docx/md 有、发布包无，三处不一致
    has_block_aigc = any(
        str(b.get("text", "")).lstrip().startswith("本文由 AI 辅助创作")
        for b in blocks if b.get("type") in ("p", "h2", "quote")
    )
    if aigc and not has_block_aigc:
        L.append(str(aigc).strip())
        L.append("")
    L += ["【三】微头条 · 可直接复制到微头条编辑器", "", wt or "（本篇未生成微头条）", "",
          "【四】配图清单 · 插图指引，请勿复制进正文", ""]

    def _cap(c):
        # caption 自身已带「图源：」前缀时不再重复注入，避免「图源：图源：」
        c = (c or "").strip()
        if not c:
            return "未标注"
        return c if c.startswith("图源") else "图源：" + c

    if cover_src or cover_cap:
        L.append("【封面】（独立展示位，非正文配图，不与正文配图重复）")
        L.append(f"  {_cap(cover_cap)} | 文件：{cover_src or '未指定'}"
                 + (f" | 备注：{cover_note}" if cover_note else ""))
        L.append("")
    if imgs:
        for i, g in enumerate(imgs, 1):
            L.append(f"正文配图 {i}. {_cap(g['caption'])} | 文件：{g['src'] or '未指定'} | 插入位置：正文第 {i} 个配图占位处")
    else:
        L.append("（本篇无正文配图）")
    L.append("")

    # 【五】奖励活动建议（2026-12-26 新增，P1-4）：读 activities_latest.json 与标题/事件词
    # 做关键词交集，输出前 3 条建议。发布时人工在头条后台勾选对应活动，不自动绑定。
    L += ["【五】奖励活动建议 · 发布时在头条后台「活动投稿」勾选，非强制", ""]
    acts = _load_activities()
    if acts:
        hay = title + " " + " ".join(str(t) for t in (manifest.get("event_terms") or []))
        scored = []
        for it in acts:
            name = str(it.get("name", ""))
            # 活动名对标题/事件词的 2 字以上关键词命中数
            kws = [w for w in set(str(manifest.get("title", ""))) if False]  # 占位，下面用分词近似
            hits = sum(1 for term in (manifest.get("event_terms") or [])
                       if str(term)[:2] and str(term)[:2] in name)
            # 标题里 2-6 字滑窗与活动名交集
            for i in range(len(title) - 1):
                gram = title[i:i + 3]
                if len(gram) >= 2 and gram in name:
                    hits += 1
            scored.append((hits, it))
        scored.sort(key=lambda x: -x[0])
        top = [it for h, it in scored[:3] if h > 0]
        if top:
            for it in top:
                reward = str(it.get("reward", "")).strip()
                end = str(it.get("end_time", "")).strip()
                L.append(f"  · {it.get('name','')}"
                         + (f"（奖励：{reward}）" if reward else "")
                         + (f"（截止：{end}）" if end else ""))
        else:
            L.append("  （活动清单与本篇主题无关键词交集，可不绑活动）")
    else:
        L.append("  （未取到活动清单：跑 python scripts/fetch_activities.py --login 拉取）")
    L.append("")

    outdir = Path(outdir)
    outdir.mkdir(parents=True, exist_ok=True)
    path = outdir / f"发布包_{safe_name(title)}.txt"
    text = "\n".join(L)
    path.write_text(text, encoding="utf-8")

    # 生成后回读自检：拿真实文件内容判，不拿内存变量判
    actual = path.read_text(encoding="utf-8")
    problems = [w for w in FORBIDDEN if w in actual]
    if plan and plan.strip() in actual:
        problems.append("plan 泄漏")
    # 2026-11-13 沉淀：AIGC 不再强制；免责声明仍强制（合规底线）
    if "免责声明" not in actual:
        problems.append("缺免责声明")
    # 2026-11-13 沉淀：正文不得点名具体网友昵称（截图可保留，文字必须泛称）
    for v in (manifest.get("comment_views") or []):
        author = str(v.get("author", "")).strip()
        if author and author in actual:
            problems.append(f"正文点名了具体网友：{author}")
    for mark in ("【一】文章标题", "【二】文章正文", "【三】微头条", "【四】配图清单", "【五】奖励活动建议"):
        if mark not in actual:
            problems.append(f"缺段标记 {mark}")
    if (cover_src or cover_cap) and "【封面】" not in actual:
        problems.append("缺封面条目")
    # 方案3 平台内容规则预检（标题/微头条字数 + 单图大小与格式）
    problems.extend(check_platform_rules(manifest, outdir))
    if problems:
        path.unlink(missing_ok=True)
        raise RuntimeError("发布包自检失败：" + "、".join(problems))
    return path, len(body), len(imgs)


def self_test():
    good = {
        "title": "测试标题",
        "blocks": [
            {"type": "p", "text": "第一段正文。"},
            {"type": "h2", "text": "小标题"},
            {"type": "img", "src": "img_1.jpg", "caption": "图源：权威媒体同题报道（主流程注入）"},
            {"type": "quote", "text": "引用一句"},
            {"type": "p", "text": "末段。有网友说这事儿该平台负责。"},
        ],
        "weitoutiao": "微头条内容：这事让我想到上个月陪朋友去办事，排队两小时，窗口一句材料不齐打发了。别遇到这种事干等，先查清渠道再办。后来我按清单把材料备齐，一次就办下来了，全程不到四十分钟，省时省力。遇到类似情况，别慌，按清单走，真管用。",
        "plan": "内部数据：阅读量 12345，取数方式 聚合接口",
        "cover": {"src": "封面_test.jpg", "caption": "权威媒体同题报道封面", "note": "3:4 封面"},
        "disclaimer": "免责声明：测试免责内容",
        "comment_views": [
            {"screenshot": "img_1.jpg", "author": "测试网友甲", "text": "平台应担责视角", "excerpt": "平台等同于公司"},
        ],
    }
    tmp = Path("D:/DateStorage/WorkBuddy/JRTT/_pack_selftest")
    checks = []

    def ck(name, cond, bad_cond):
        checks.append((name, bool(cond) and not bool(bad_cond)))

    try:
        p, nb, ni = build(good, tmp)
        t = p.read_text(encoding="utf-8")
        ck("文件真实落盘", p.exists(), False)
        ck("正文段数", nb == 5, nb == 0)
        ck("配图计数", ni == 1, ni == 99)
        ck("含标题", "测试标题" in t, "测试标题" not in t)
        ck("含微头条", "微头条内容" in t, "微头条内容" not in t)
        ck("含封面条目", "【封面】" in t and "封面_test.jpg" in t, "【封面】" not in t)
        ck("plan 未泄漏", "内部数据" not in t, "内部数据" in t)
        # 故障注入：删掉 cover，封面条目必须消失（证明封面逻辑真生效，非恒真）
        nocover = dict(good)
        nocover.pop("cover", None)
        np_ = None
        try:
            np_, _, _ = build(nocover, tmp)
            no_t = np_.read_text(encoding="utf-8")
            ck("无 cover 时封面条目消失", "【封面】" not in no_t, "【封面】" in no_t)
        finally:
            if np_ and np_.exists():
                np_.unlink(missing_ok=True)
        ck("无禁用词", not any(w in t for w in FORBIDDEN), any(w in t for w in FORBIDDEN))
        ck("含免责声明", "免责声明" in t and "测试免责内容" in t, "免责声明" not in t)
        ck("正文未点名网友", "测试网友甲" not in t, "测试网友甲" in t)
        # 故障注入：正文若含具体网友昵称，必须报错并不留文件
        named = dict(good)
        named["blocks"] = good["blocks"] + [{"type": "p", "text": "网友@测试网友甲认为平台该负责"}]
        failed4 = False
        try:
            build(named, tmp)
        except RuntimeError:
            failed4 = True
        ck("正文点名网友能变红", failed4, not failed4)
        # 故障注入：把 plan 塞进正文，生成器必须报错并不留文件
        bad = dict(good)
        bad["blocks"] = good["blocks"] + [{"type": "p", "text": "内部策划参考（勿发布）"}]
        failed = False
        try:
            build(bad, tmp)
        except RuntimeError:
            failed = True
        ck("注入内部段能变红", failed, not failed)
        # 故障注入：缺正文
        empty = dict(good)
        empty["blocks"] = []
        failed2 = False
        try:
            build(empty, tmp)
        except RuntimeError:
            failed2 = True
        ck("缺正文能变红", failed2, not failed2)
        # 故障注入：有 aigc 却无 disclaimer，自检必须报「缺免责声明」并删文件
        nodis = dict(good)
        nodis.pop("disclaimer", None)
        failed3 = False
        try:
            build(nodis, tmp)
        except RuntimeError:
            failed3 = True
        ck("缺免责声明能变红", failed3, not failed3)
        # 故障注入·方案3 T1：标题超 30 字应报 CONTENT_LIMIT 级 FAIL
        bad_t1 = dict(good)
        bad_t1["title"] = "这个标题故意做得特别长超过三十个字用来验证平台标题上限拦截是否真正生效"
        failed_t1 = False
        try:
            build(bad_t1, tmp)
        except RuntimeError as e:
            failed_t1 = "T1 标题越界" in str(e)
        ck("T1 标题超30字能变红", failed_t1, not failed_t1)
        # 故障注入·方案3 T2：微头条 <100 字应报 FAIL
        bad_t2 = dict(good)
        bad_t2["weitoutiao"] = "太短了"
        failed_t2 = False
        try:
            build(bad_t2, tmp)
        except RuntimeError as e:
            failed_t2 = "T2 微头条" in str(e)
        ck("T2 微头条<100字能变红", failed_t2, not failed_t2)
        # 故障注入·方案3 T3：非白名单图片格式应报 FAIL
        bad_t3 = dict(good)
        bad_t3["blocks"] = good["blocks"] + [{"type": "img", "src": "x.zip", "caption": "图源：测试"}]
        failed_t3 = False
        try:
            build(bad_t3, tmp)
        except RuntimeError as e:
            failed_t3 = "T3 配图格式" in str(e)
        ck("T3 非白名单图片格式能变红", failed_t3, not failed_t3)
    finally:
        import shutil
        shutil.rmtree(tmp, ignore_errors=True)

    ok = all(p for _, p in checks)
    for n, p in checks:
        print(f"  {'PASS' if p else 'FAIL'}  {n}")
    print("SELF_TEST_ALL_PASS =", ok)
    return 0 if ok else 1


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("manifest", nargs="?")
    ap.add_argument("outdir", nargs="?", default=".")
    ap.add_argument("--self-test", action="store_true")
    # 2026-11-27 用户「授权出稿」定则：--skip-image-count 跳过配图数量硬闸
    ap.add_argument("--skip-image-count", action="store_true")
    args = ap.parse_args()
    if args.self_test:
        return self_test()
    if not args.manifest:
        print("用法: python build_publish_pack.py manifest.json <outdir>/ [--skip-image-count]")
        return 1
    data = json.loads(Path(args.manifest).read_text(encoding="utf-8"))
    # 2026-11-24 正文配图数量闸：用户口径为正文内容图（除评论外）≥5 张、
    # 评论截图 ≥3 张，两项独立计数。发布包与 docx 吃同一份 manifest，
    # 这里也拦一次，防止绕过 build_article.py 单独出发布包。
    # 2026-11-27 --skip-image-count 授权跳过。
    if not args.skip_image_count:
        try:
            import image_count_gate as icg
            ic_fails, ic_warns, ic_lines = icg.scan(data, args.manifest)
            if ic_warns:
                print("\n".join("WARN  " + w for w in ic_warns))
            if ic_fails:
                print("\n".join(ic_lines))
                raise RuntimeError(
                    f"正文配图数量闸未通过（{len(ic_fails)} 项 FAIL），禁止生成发布包。"
                    "正文内容图≥5张且评论图≥3张，评论图不得计入内容图。"
                )
        except ImportError:
            raise RuntimeError("正文配图数量闸脚本缺失，禁止生成发布包。")
    # 2026-11-24 朱雀高片段硬化闸：发布包与 docx 吃同一份 manifest，
    # 这里也必须拦一次，防止绕过 build_article.py 单独出发布包。
    try:
        import zhuque_harden as zh
        fails, _warns, lines = zh.scan(data)
        if fails:
            print("\n".join(lines))
            raise RuntimeError(f"朱雀高片段硬化闸未通过（{len(fails)} 项 FAIL），禁止生成发布包。")
    except ImportError:
        raise RuntimeError("朱雀高片段硬化闸脚本缺失，禁止生成发布包。")
    try:
        p, nb, ni = build(data, args.outdir)
    except RuntimeError as e:
        print("ERROR:", e)
        return 2
    print(f"发布包: {p}")
    print(f"正文段 {nb} 个，配图 {ni} 张，已剥离内部策划参考段")
    return 0


if __name__ == "__main__":
    sys.exit(main())
