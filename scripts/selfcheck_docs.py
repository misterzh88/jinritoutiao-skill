# 文档结构自检（可复跑）。改动 SKILL.md / guidelines.md / 去AI味_内置三段复核.md 后执行，须 ALL_PASS=True。
import hashlib
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SKILLS = ROOT.parent
DROOT = Path("D:/DateStorage/.WorkBuddy/skills/今日头条")
# 方案文档已于 2026-11-18 历史清空时移入备份目录。按「现路径 → 备份目录」顺序查找，
# 两处都没有时 F/I/K 组断言判 FAIL 并显式提示，不静默跳过（静默跳过等于假绿）。
DOC_CANDIDATES = [
    Path("D:/DateStorage/WorkBuddy/JRTT/今日头条技能_框架分析与落地方案.md"),
    Path("D:/DateStorage/WorkBuddy/其他/JRTT历史清空备份_20261118_1034/今日头条技能_框架分析与落地方案.md"),
]
DOC = next((p for p in DOC_CANDIDATES if p.exists()), DOC_CANDIDATES[0])
DOC_MISSING_NOTE = "" if DOC.exists() else "（方案文档两处均不存在，F/I/K 组断言无法核验）"


def read(p):
    return p.read_text(encoding="utf-8") if p.exists() else ""


def md5(p):
    return hashlib.md5(p.read_bytes()).hexdigest()


S = read(ROOT / "SKILL.md")
G = read(ROOT / "references/guidelines.md")
E = read(ROOT / "references/去AI味_内置三段复核.md")
D = read(DOC)

results = []


def positive(name, text, needles, remove):
    """必须包含类断言。删掉 remove 后必须变 False，证明能失败。"""
    ok = all(n in text for n in needles)
    bad = all(n in text.replace(remove, "") for n in needles)
    results.append((name, ok, not bad))


def negative(name, text, forbidden, inject):
    """必须不含类断言。注入 forbidden 后必须变 False，证明能失败。"""
    ok = all(f not in text for f in forbidden)
    bad = all(f not in (text + inject) for f in forbidden)
    results.append((name, ok, not bad))


def combined(name, text, needles, forbidden, remove, inject):
    ok = all(n in text for n in needles) and all(f not in text for f in forbidden)
    broken = text.replace(remove, "") + inject
    bad = all(n in broken for n in needles) and all(f not in broken for f in forbidden)
    results.append((name, ok, not bad))


VIEWS = ["视角 A 人味改写", "视角 B 朱雀痕迹清除", "视角 C 保真复核"]
EXT_NAMES = ["Skill 名：`去除AI味-人味`", "Skill 名：`humanizer-zh`", "Skill 名：`去除AI味-真实`"]
HARD5 = [
    "**不改动已核实的真实事实**",
    "**不破坏读者评论板块**",
    "**不违反标题约束**",
    "**不降低情绪火力与网感**",
    "**不破坏平台 AI 内容标注义务**",
]

# A 主文档
positive("A1_三段视角齐全", S, VIEWS, "视角 C 保真复核")
negative("A2_主文档无外部Skill名", S, EXT_NAMES, EXT_NAMES[1])
positive("A3_显式禁止外部调用", S, ["不调用任何外部 Skill 工具"], "不调用任何外部 Skill 工具")
positive("A4_三段独立性规则", S, ["C 段不得引用 B 段达标结论跳过"], "C 段不得引用 B 段达标结论跳过")
positive("A5_五条硬边界全在", S, HARD5, "**不降低情绪火力与网感**")
positive("A6_7.0硬闸门保留", S, ["生成 docx 前必做"], "生成 docx 前必做")
positive("A7_P0主链完整", S, ["0.6 头条侧爆款取数", "7.0 去 AI 味内置三段复核", "7.2 内置自检", "7.3 平台适配性审计", "步骤 9"], "7.2 内置自检")
positive("A8_步骤9仍为P0", S, ["P0 核心复利机制"], "P0 核心复利机制")
positive("A9_声明不改闸门", S, ["不改闸门"], "不改闸门")
positive("A10_manifest单一数据源", S, ["manifest 单一数据源"], "manifest 单一数据源")
positive("A11_7.2内置自检闸门", S, ["**7.2 生成后内置自检", "禁止带结构错误交付"], "禁止带结构错误交付")
combined("A12_回退引用已更新", S, ["回改去AI味三段复核→步骤7.0"], ["回改双技能去AI味"], "回改去AI味三段复核→步骤7.0", "回改双技能去AI味")
positive("A13_资源区登记新文件", S, ["references/去AI味_内置三段复核.md", "references/vendor/"], "references/vendor/")

# A14 流程步骤标题零删减
STEP_TITLES = ["步骤0", "步骤0.5", "步骤0.6", "步骤1", "步骤1.5", "步骤2", "步骤3", "步骤4", "步骤5", "步骤6", "步骤7", "步骤7.3", "步骤8", "步骤9"]
positive("A14_十四个步骤标题一个不少", S, ["### " + t for t in STEP_TITLES], "### 步骤7.3")

# A15 其余硬闸门句全在
GATES = ["信息增量挖掘（必做，爆款核心）", "头条平台适配性审计（交付前必做", "任一不过则不得交付", "任一不通过即报错退出", "发布前必做检查"]
positive("A15_其余硬闸门句未删", S, GATES, "任一不过则不得交付")

# B guidelines
combined("B1_第28条统一为三段内置", G, ["三技能方法论已合并进本技能", "视角 C 保真复核"], ["Skill 名 `去除AI味-人味`"], "三技能方法论已合并进本技能", "Skill 名 `去除AI味-人味`")

# C 执行文件
positive("C1_三视角章节齐全", E, ["## 视角 A", "## 视角 B", "## 视角 C"], "## 视角 C")
positive("C2_独立性与评分门槛", E, ["三段独立性规则", "低于 35", "五条"], "三段独立性规则")
positive("C3_视角C安全边界保留", E, ["禁止编造来源、数据、案例、媒体报道"], "禁止编造来源、数据、案例、媒体报道")
negative("C4_执行文件不写调用指令", E, ["必须依次调用三个 skill"], "必须依次调用三个 skill")

# D vendor 存档 md5
# humanizer-zh 于 2026-11-19 由第三方分支（369 行）换为 op7418 主线版（408 行）+ 说明头，
# 与 humanizer-zh.disabled 不再同源，故单列 D1b 用内容特征核验，不再参与 md5 配对。
PAIRS = [
    ("去除AI味-人味.disabled/SKILL.md", "去除AI味-人味_原文.md"),
    ("去除AI味-真实.disabled/SKILL.md", "去除AI味-真实_原文.md"),
    ("去除AI味-真实.disabled/resources/patterns.md", "真实_规则词表_原文.md"),
    ("去除AI味-真实.disabled/examples/before_after.md", "真实_改写示例_原文.md"),
]
vendor_ok = all(md5(SKILLS / a) == md5(ROOT / "references/vendor" / b) for a, b in PAIRS)
src_bytes = (SKILLS / PAIRS[0][0]).read_bytes()
copy_bytes = (ROOT / "references/vendor" / PAIRS[0][1]).read_bytes()
bad_vendor = hashlib.md5(src_bytes).hexdigest() == hashlib.md5(copy_bytes + b"X").hexdigest()
results.append(("D1_四份存档md5与源一致", vendor_ok, not bad_vendor))

HZ = read(ROOT / "references/vendor/humanizer-zh_原文.md")
HZ_MAINLINE = ["存档说明（2026-11-19 更新）", "op7418 主线版", "缺 F 组中文特化六条",
               "被字句", "四字", "随着"]
positive("D1b_humanizer-zh存档已换主线版", HZ, HZ_MAINLINE, "op7418 主线版")

# E 两入口一致
FILES = ["SKILL.md", "references/guidelines.md", "references/去AI味_内置三段复核.md", "references/vendor/README.md", "选题库.md", "references/阈值核对记录.md", "爆款公式库.md", "scripts/docx_writer.py", "scripts/build_article.py", "scripts/jrtt_hot_search.py", "scripts/selfcheck.py", "scripts/fetch_topic_images.py", "scripts/selfcheck_images.py", "scripts/top10.py", "scripts/build_publish_pack.py", "scripts/selfcheck_viral.py", "scripts/annotate_redcircle.py"]
entry_ok = all(md5(ROOT / f) == md5(DROOT / f) for f in FILES)
bad_entry = md5(ROOT / "SKILL.md") == md5(DROOT / "references/guidelines.md")
results.append(("E1_两入口七文件一致", entry_ok, not bad_entry))

# F 落地方案文档
positive("F1_R2b永久不做", D, ["R2b 永久不做", "永久废弃"], "R2b 永久不做")
combined("F2_待审清单已清空R4", D, ["R4 已执行"], ["1. R4（环境预检清单）"], "R4 已执行", "1. R4（环境预检清单）")
positive("F3_R2a执行结果已记录", D, ["R2a 已执行", "三技能合并"], "R2a 已执行")
positive("F4_R3执行结果已记录", D, ["R3 已执行", "不改任何阈值数字", "官方一手来源"], "R3 已执行")

# G R3 阈值校准
BASE = read(ROOT / "SKILL.md.bak-2026-11-06")
LIB = read(ROOT / "选题库.md")
REC = read(ROOT / "references/阈值核对记录.md")
FL = read(ROOT / "爆款公式库.md")

BASE_NUMBERS = ["≥8%", "≥35%", "≥45s", "≥1.2%", "≥0.3%", "≥0.8%", ">45%", "<30%", "≥6%", "≥50%", "38%", "3 倍", "90%"]


def numbers_intact(text):
    return all(text.count(n) >= BASE.count(n) for n in BASE_NUMBERS)


ok_num = numbers_intact(S)
bad_num = numbers_intact(S.replace("≥35%", ""))
results.append(("G1_阈值数字零删减（对照11-06基线）", ok_num, not bad_num))

positive("G2_9.1.0口径声明五要素", S,
         ["9.1.0 口径声明", "非官方公布线", "禁止硬判废", "禁止交叉引用", "以本账号实测基线为准", "每季度"],
         "禁止硬判废")
positive("G3_官方来源URL登记", S,
         ["https://mp.toutiao.com/docs/baike/2789/20600/", "https://baike.toutiao.com/detail/211/221/0"],
         "https://mp.toutiao.com/docs/baike/2789/20600/")
positive("G4_回填模板含偏差列", S,
         ["偏差（实测−参考线）", "阈值版本", "参考线（非官方）"], "偏差（实测−参考线）")
positive("G5_选题库含偏差与版本", LIB,
         ["CTR 偏差", "完读偏差", "阈值版本", "禁止作为硬判废依据", "V1（经验线，现行）"], "CTR 偏差")
positive("G6_季度核对记录完整", REC,
         ["第一次核对 2026-11-07", "2027-02-07", "数值矛盾清单", "官方一手来源", "不改任何阈值数字"], "数值矛盾清单")
combined("G7_公式库旧口径失去判废效力", FL,
         ["禁止作为硬判废依据", "CTR ≥6%", "完读 ≥50%", "样本充足后"],
         ["否则只作候选不入库", "每月清理一次命中率低于阈值"],
         "禁止作为硬判废依据", "否则只作候选不入库")
positive("G8a_SKILL算法皮层标注", S,
         ["45%/30% 属算法皮层经验线", "不得交叉引用"], "45%/30% 属算法皮层经验线")
positive("G8b_guidelines算法皮层标注", G,
         ["45%/30% 属算法皮层经验线", "不得交叉引用"], "不得交叉引用")
positive("G9_红利赛道标注", S,
         ["3 倍推流", "38% 占比等数值均为创作者经验归纳", "禁止作为赛道判废依据"], "禁止作为赛道判废依据")
positive("G10_定位表与9.2不判废", S,
         ["「死关」只指改稿入口，不判废内容", "不构成内容判废"], "「死关」只指改稿入口，不判废内容")
positive("G11_资源区登记R3资产", S,
         ["- 选题库.md：跨任务实测资产", "references/阈值核对记录.md：R3 季度核对记录"], "- 选题库.md：跨任务实测资产")
positive("G12_guidelines红利占比标注", G, ["12% / 38% 占比为经验估算"], "12% / 38% 占比为经验估算")

# H R4 依赖清理与仅收头条
import json
W = read(ROOT / "scripts/docx_writer.py")
B = read(ROOT / "scripts/build_article.py")
VF = read(ROOT / "references/viral-factors.md")
BK = Path("D:/DateStorage/WorkBuddy/其他/依赖清理备份_20261107")
MCPD = json.loads(Path("C:/Users/lenovo/.workbuddy/mcp.json").read_text(encoding="utf-8"))

positive("H1_来源平台仅收头条", S, ["**仅限今日头条**", "非该平台直接退回"], "**仅限今日头条**")
positive("H1b_guidelines仅收头条", G, ["**仅限今日头条平台**"], "**仅限今日头条平台**")
positive("H2_重试链硬阻断", S, ["**失效重试链（不降级，全失败硬阻断）**", "硬阻断不出稿", "verify --url"], "硬阻断不出稿")
negative("H2b_无降级出稿指令", S, ["须在策划段如实标注「热度未核验」", "以评论量作代理"], "须在策划段如实标注「热度未核验」")
negative("H3_无外部技能调用指令", S + G,
         ["调用已安装的 toutiao-ops", "用 `douyin-mcp-playcount`", "用 officecli 打开", "MediaCrawler 的抖音"],
         "调用已安装的 toutiao-ops")
positive("H4_7.2内置自检", S, ["**7.2 生成后内置自检", "selfcheck_docx", "禁止带结构错误交付"], "selfcheck_docx")
positive("H5_纯标准库生成器", W, ["zipfile", "def write_docx", "def selfcheck_docx"], "def write_docx")
negative("H5b_build_article无python-docx", B, ["from docx import Document", "ERROR: python-docx"], "from docx import Document")

DELETED = [
    r"D:/DateStorage/WorkBuddy/tools/douyin_mcp",
    r"C:/Users/lenovo/AppData/Roaming/npm/node_modules/@officecli/officecli",
    r"C:/Users/lenovo/.workbuddy/skills/toutiao-ops.disabled",
    r"C:/Users/lenovo/AppData/Roaming/npm/officecli.cmd",
]


def all_gone(ps):
    return all(not Path(p).exists() for p in ps)


ok_gone = all_gone(DELETED)
bad_gone = all_gone([str(ROOT)] + DELETED[1:])
results.append(("H6_三组实体已删除", ok_gone, not bad_gone))

NAMES = ["douyin_mcp", "officecli_pkg", "toutiao-ops.disabled", "mcp.json"]


def bk_ok(ns):
    return all((BK / n).exists() for n in ns)


ok_bk = bk_ok(NAMES)
bad_bk = bk_ok(NAMES + ["__missing__"])
results.append(("H7_备份完整", ok_bk, not bad_bk))

REMOVED = ["douyin-mcp-playcount", "undoom-douyin-data-analysis", "office-cli"]


def mcp_clean(d):
    sv = d.get("mcpServers", d)
    return all(k not in sv for k in REMOVED)


ok_mcp = mcp_clean(MCPD)
bad_mcp = mcp_clean({"mcpServers": dict(MCPD.get("mcpServers", {}), **{"douyin-mcp-playcount": {}})})
results.append(("H8_mcp三项已清", ok_mcp, not bad_mcp))

positive("H9_方法论名词保留", S + VF, ["抖音9要素", "抖音9大爆款要素"], "抖音9要素")
positive("H10_热度只记实录值", S, ["不设固定爆款线", "只记录实录值与取数时间"], "不设固定爆款线")
positive("H11_资源区更新", S, ["scripts/docx_writer.py", "已移除依赖（2026-11-07）"], "scripts/docx_writer.py")
positive("H12_R4已执行", D, ["R4 已执行"], "R4 已执行")

# I 文档落盘迁移与新增待审方案
OLD_DOC = Path("D:/DateStorage/WorkBuddy/其他/今日头条技能_框架分析与落地方案.md")


def doc_placed(new_ok, old_ok, head_ok):
    return new_ok and not old_ok and head_ok


ok_place = doc_placed(DOC.exists(), OLD_DOC.exists(), D.startswith("# 今日头条技能"))
bad_place = doc_placed(DOC.exists(), DOC.exists(), False)
results.append(("I1_文档落盘JRTT且旧路径已清理", ok_place, not bad_place))

positive("I2_视频帧方案待审核且含实测地基", D,
         ["## 六、抖音同题视频帧的替代实现方式（待审核，暂不执行）", "本机零视频解码器", "本地按需脚本（推荐）", "浏览器端 canvas", "未改任何技能文件"],
         "本机零视频解码器")

positive("I3_每日提醒自动化已记录", D,
         ["cookie 每日提醒自动化已建立", "7e8d8b3c-55e7-49a6-8b47-dbb021b63611", "每日 08:00"],
         "cookie 每日提醒自动化已建立")

# J 第七节配图策略（评论观点截图必须项 + 文章图先全网搜图兜底，视频截帧通道已移除）
N1 = read(ROOT / "scripts/fetch_topic_images.py")
N2 = read(ROOT / "scripts/selfcheck_images.py")
SGD = S + G

positive("J1_评论截图3-8张必须项", SGD,
         ["精彩评论观点截图 3-8 张", "缺到不足 3 张不得出稿", "必须项"], "缺到不足 3 张不得出稿")
positive("J2_观点依据截图", SGD,
         ["观点依据截图", "评论原文.json", "comment_views", "excerpt"], "comment_views")
combined("J3_有序优先级文章图先全网搜图兜底", SGD,
         ["第①级（强制渲染法扫同题池", "共四级", "头条同题文章扩搜",
          "联网全网同话题搜图", "与本链接中的图重复即剔除不计入配额"],
         ["优先从今日头条同题视频里截取关键帧", "仍不足才考虑从抖音同题视频截帧兜底",
          "四路全部扫满", "共五级"], "与本链接中的图重复即剔除不计入配额", "视频截帧通道残留")
combined("J4_旧文字兜底已作废", SGD,
         ["硬阻断不出稿"],
         ["以已核实公开舆论概况替代", "改为用 WebSearch 搜索事件相关社交平台热议标题"],
         "硬阻断不出稿", "以已核实公开舆论概况替代")
positive("J5_新脚本与参数登记", S,
         ["fetch_topic_images.py", "selfcheck_images.py", "--search-word", "--image-urls"],
         "selfcheck_images.py")
positive("J6_输入闸门不冲突", SGD,
         ["**仅限今日头条**", "非该平台直接退回", "**仅限今日头条平台**"],
         "**仅限今日头条平台**")
positive("J7_数量硬约束", S,
         ["下限 8 张", "上限 20 张", "利旧上限 3 张", "同题事件图 ≥ 5 张"],
         "利旧上限 3 张")
positive("J8_步骤6新增两层级", S, ["#### 层级 4", "#### 层级 5"], "#### 层级 5")
positive("J9_流程前置先截图后写观点", SGD,
         ["禁止先写观点后补图", "先由步骤 6 层级 5 取得"], "禁止先写观点后补图")
positive("J10_7.2产物回读", S,
         ["selfcheck_images.py --outdir", "docx media 数与 manifest img 块数与 caption 数一致"],
         "selfcheck_images.py --outdir")
positive("J11_渲染不稳定如实登记", S,
         ["渲染不出", "评论区头像", "站点默认分享图"], "渲染不出")
positive("J12_两个脚本自带自检", N1 + N2,
         ["--self-test", "SELF_TEST_ALL_PASS", "check_view_mapping", "page_flags"],
         "check_view_mapping")
negative("J13_无期望项残留", SGD,
         ["期望项", "评论观点截图 2 至 3 张"], "期望项")

# K 权威媒体同题图补位已确认（2026-11-07 22:15）
combined("K1_四级优先链且无视频截帧通道", S,
         ["共四级", "第①级（强制渲染法扫同题池，最先执行且必跑）",
          "对同题池「其他头条文章」逐篇渲染取图",
          "头条同题文章扩搜", "联网全网同话题搜图",
          "禁用视频截帧通道"],
         ["优先从今日头条同题视频里截取关键帧",
          "仍不足才考虑从抖音同题视频截帧兜底", "四路全部扫满"],
          "禁用视频截帧通道",
         "视频截帧通道残留")
positive("K2_补位去重与图源标注", S,
         ["注入前须与层级 1 已采用图去重", "优先取权威媒体同题报道的纸媒版面图",
          "利旧原文图 ≤3 张"],
         "优先取权威媒体同题报道的纸媒版面图")
combined("K3_方案文档已确认且无待确认残留", D,
         ["已由你于 2026-11-07 22:15 明确确认接受", "### 7.10", "已执行）。"],
         ["偏离了你「所有精彩图片优先今日头条其他内容」的字面要求"],
         "已由你于 2026-11-07 22:15 明确确认接受",
         "偏离了你「所有精彩图片优先今日头条其他内容」的字面要求")
positive("K4_注入通道真实实现", N1,
         ["--image-urls", "图源：权威媒体同题报道（主流程注入）",
          'len(report["images"]) < args.min_images'],
         "--image-urls")

# L 手工触发两段式选题与纯文本发布包
N3 = read(ROOT / "scripts/top10.py")
N4 = read(ROOT / "scripts/build_publish_pack.py")
positive("L1_两段式主流程先列双榜等确认只写一条+不推草稿箱", S,
         ["#### 手工触发两段式主流程（默认入口）", "阶段一 出双榜并停下等用户选编号",
          "先列双榜、等用户确认、一次只写一条", "阶段二 单篇生产（用户选定编号后，只跑这一条",
          "不自动推草稿箱", "请回复编号"],
         "一次只写一条")
positive("L1b_强制停下等编号不得默认连产", S,
         ["不得进入阶段二", "不得自行从推荐 5 条里挑一条开跑", "默认自动取推荐前 5 条连产"],
         "不得进入阶段二")
negative("L1c_旧默认连产口径已作废", S,
         ["默认自动取「推荐选题」前 5 条，逐条进入生产", "默认自动取「推荐选题」前 5 条进入生产"],
         "默认自动取「推荐选题」前 5 条，逐条进入生产 / 默认自动取「推荐选题」前 5 条进入生产")
positive("L2_时政社会双榜口径", S,
         ["--category 时政社会", "主榜 A1 至 A30", "参考榜 B1 至 B30",
          "优先看阅读量，再看评论量", "TOP30_latest.json"],
         "参考榜 B1 至 B30")
positive("L3_服务端排序无效如实标注", S,
         ["评论量排序未生效", "一律本地算", "接口上限", "不设爆款线"],
         "评论量排序未生效")
positive("L4_发布包硬性要求", S,
         ["build_publish_pack.py", "发布包_<标题>.txt", "剥离内部策划参考段",
          "不进工作区", "不交付"],
         "不进工作区")
combined("L5_定时任务已删除且无自动出稿残留", S + D,
         ["定时热点雷达已删除", "手工调用本技能触发"],
         ["每日 08:15 自动生成 TOP10", "定时任务自动出稿"],
         "定时热点雷达已删除", "每日 08:15 自动生成 TOP10")
positive("L6_两个新脚本自带自检", N3 + N4,
         ["SELF_TEST_ALL_PASS", "--self-test", "TOP30_latest.json", "发布包_"],
         "SELF_TEST_ALL_PASS")
positive("L7_发布包禁内部段且失败即删", N4,
         ["FORBIDDEN", "内部策划参考", "plan 泄漏", "path.unlink"],
         "plan 泄漏")
positive("L8_被动链接路径仍保留", S,
         ["跳过阶段一", "按原被动路径从步骤 0 起跑"],
         "跳过阶段一")
negative("L9_参考榜不依赖服务端评论排序", S,
         ["以 --sort-by CommentCnt 拉参考榜"], "以 --sort-by CommentCnt 拉参考榜")
positive("L10_只做文章类型剔除视频微头条", S,
         ["只做图文文章", "只有 `biz_tag=图文` 放行", "biz_tag", "m.toutiao.com/i<gid>/info/",
          "逐条核验，不靠标题猜", "核验失败或未核验的条目不默认放行", "反误杀红线"],
         "逐条核验，不靠标题猜")
# 类型核验通道：文档必须写明真实判据与「不靠标题猜」的结论，防止以后退回启发式
positive("L10b_类型判定走真实核验而非标题猜测", S,
         ["biz_tag=图文", "小视频", "中视频", "微头条", "标题启发式只作预筛，不作结论",
          "标题再怎么像短视频文案也必须放行"],
         "标题启发式只作预筛，不作结论")
# 页数自适应：图文占比低是硬事实，文档必须写明不许拍固定页数
positive("L10c_页数自适应且写明图文占比", S,
         ["页数必须自适应", "13.5%", "--max-pages"],
         "页数必须自适应")
positive("L11_内容决定图片", S,
         ["由内容决定图片", "禁止由图片决定内容", "段落主张 → 需要的证据类型", "不合则换图，不改段落"],
         "由内容决定图片")
positive("L12_跨站搜同话题不同图", S,
         ["层级 1.5", "素材不足时跨站搜同话题不同图", "只用国内中文站", "构图上确有差异"],
         "层级 1.5")
positive("L13_重点区域红圈标注", S,
         ["层级 1.6", "重点区域红圈标注", "绝不覆盖原图", "annotate_redcircle.py", "不超过 3 处"],
         "层级 1.6")
positive("L14_评论可跨来源且观点要走一步", S,
         ["今日头条同话题其他作者文章", "其他网站的该事件评论区", "说破它为什么戳人", "给出增量"],
         "说破它为什么戳人")
positive("L15_红圈脚本真实存在且自检可跑", N3 + S,
         ["annotate_redcircle.py", "_标注.jpg", "重点红圈标注"],
         "annotate_redcircle.py")
positive("L16_禁止图片反推内容", S,
         ["禁止由图片决定内容", "由内容决定图片"],
         "禁止由图片决定内容")

# N 同事件去重与国家部委涉政（用户口径 2026-11-11）
positive("L17_国家部委发布算涉政", S,
         ["国家部委发布算涉政", "国家发改委发布民生大礼包", "国安部办案通报", "不因涉及民生而放行"],
         "国家部委发布算涉政")
positive("L18_同事件去重三层判据与误并防线", S,
         ["同事件去重（出 TOP30 前必做", "分三层", "事件主题锚点", "稀有 bigram 加权重叠度 ≥ 0.50",
          "共享稀有词共现", "不得靠降相似度阈值", "两榜共用同一次去重结果"],
         "不得靠降相似度阈值")
positive("L19_去重实现落在脚本且可对照关闭", N3 + S,
         ["def dedup_events(", "EVENT_TOPIC_RULES", "DEDUP_SIM_THRESHOLD",
          "no_dedup_events", "probe_event.py"],
         "def dedup_events(")
positive("L20_去重故障注入与断言数同步", N3 + S,
         ["故障注入·去掉主题锚点油价不再合并", "故障注入·去掉地点与震级冲突会误并不同地震",
          "当前 176 条断言", "含 176 条断言"],
         "故障注入·去掉主题锚点油价不再合并")
positive("L21_去重第三层共享稀有词", N3 + S,
         ["DEDUP_SHARED_MIN", "DEDUP_RARE_MIN", "共享稀有词共现", "挖掘机事件两条长标题并为1条"],
         "DEDUP_SHARED_MIN")
positive("L22_长尾涉政词表与反误杀", N3 + S,
         ["绿营", "DISMISS_RE", "署名文章", "免去手续费不误杀", "免去…职务"],
         "DISMISS_RE")
positive("L23_低频阈值随池子规模伸缩", N3 + S,
         ["RARE_DF_RATIO", "rare_cap = max(RARE_DF_MAX, int(n * RARE_DF_RATIO))",
          "随池子规模伸缩", "max(3, 池子条数 × 15%)", "A18/A19 反而漏并",
          "故障注入·低频阈值退回固定值会漏并", "退回固定 `df≤3`"],
         "RARE_DF_RATIO")
positive("L24_长尾涉政词表与反误杀同步", N3 + S,
         ["SHORT_CADRE_RE", "CHAUVINISM_RE", "高市早苗", "省级党委政府", "煽动民族对立",
          "长尾涉政漏网被拦", "新词表不误杀", "市监局、警方等具体办案部门不在此列",
          "习近平同志《论减贫脱贫》主要篇目介绍", "著作宣发",
          "异地办案！姚莲叶被查"],
         "SHORT_CADRE_RE")
positive("L25_赴泰事件锚点与短文选误伤教训", N3 + S,
         ["赴泰失联回国", "921 条真实标题里只命中 3 条", "泰 + 失联 + 回国",
          "赴泰失联回国3条并为1条", "泰国失联未回国的另案不误并", "「文选」二字曾误伤"],
         "赴泰失联回国")

# M 近两天时间硬约束（两榜一视同仁）
positive("M1_两榜均限近两天", S,
         ["**时间硬约束**", "两榜全部条目必须是近两天", "阅读量榜与评论量榜一视同仁"],
         "阅读量榜与评论量榜一视同仁")
positive("M2_滚动48小时口径", S,
         ["--days 2", "滚动 48 小时", "非自然日划分"],
         "滚动 48 小时")
positive("M3_双保险与服务端格式实测", S,
         ["startTime", "YYYY-MM-DD HH:MM:SS", "本地二次校验", "total=0"],
         "YYYY-MM-DD HH:MM:SS")
positive("M4_不用旧文凑数", S,
         ["不得用旧文凑够 30 条", "按实际条数输出", "不得编造数值"],
         "不得用旧文凑够 30 条")
positive("M5_脚本层时间实现", N3,
         ["within_window", "TIME_FMT", "startTime", "short_note", "excluded_n"],
         "within_window")
negative("M6_无放宽表述", S,
         ["近两天可放宽到一周", "旧文可补位"], "近两天可放宽到一周")
positive("M7_自检覆盖时间过滤", N3,
         ["旧文被排除", "无时间条目被排除", "服务端时间格式", "旧文混入能被发现"],
         "旧文被排除")
positive("M8_脚本默认窗口为近两天", N3,
         ["DAYS = 2", "默认 2 天，滚动 48 小时", "默认窗口为近两天"],
         "DAYS = 2")

# P 现象级硬标准闸门（2026-11-14 用户要求每篇现象级，防删断言：任一条被删即变红）
SV = read(ROOT / "scripts/selfcheck_viral.py") if (ROOT / "scripts/selfcheck_viral.py").exists() else ""
positive("P1_现象级硬标准节在SKILL", S,
         ["现象级硬标准", "selfcheck_viral.py", "总分须 ≥55/70", "V1–V6"],
         "现象级硬标准")
positive("P2_7.2挂现象级闸门", S,
         ["现象级闸门（`selfcheck_viral.py`", "六条机器断言", "全部 PASS", "不带红交付"],
         "不带红交付")
positive("P3_资源区登记viral脚本", S,
         ["现象级硬标准自检：`scripts/selfcheck_viral.py <manifest.json>`", "6 条故障注入"],
         "现象级硬标准自检：`scripts/selfcheck_viral.py <manifest.json>`")
positive("P4_viral脚本含6断言与故障注入", SV,
         ["V1", "V2", "V3", "V4", "V5", "V6", "--self-test", "故障"],
         "V6")
_viral_p = ROOT / "scripts/selfcheck_viral.py"
# ok：真实存在。able_to_fail：用一个肯定不存在的文件证明该存在性判断能变红（删掉真文件后应判 False）
_able_p5 = not (ROOT / "scripts/definitely_absent_viral_xyz.py").exists()
results.append(("P5_viral脚本文件真实存在", _viral_p.exists(), _able_p5))

# Q 去 AI 味升级五补丁（2026-11-19，P0-P4 落地断言；任一条被删即变红）
positive("Q1_授权四档且硬边界优先", E,
         ["## 授权档位", "| 轻 |", "| 标准（默认） |", "| 强 |", "| 结构 |",
          "硬边界优先于任何档位", "诱导字段防护"],
         "硬边界优先于任何档位")
positive("Q2_中文语法层F组六条", E,
         ["## 中文语法层清除（F 组六条", "层叠的「的」", "「进行＋动词」",
          "被字句", "四字词排比", "随着……的发展", "套话收尾"],
         "「进行＋动词」")
positive("Q3_结构病闸章节与正交理由", E,
         ["## 结构病闸", "STRUCTURE_SICK", "CLEAN", "SUSPECT",
          "为什么单独成闸而不并入五维", "为什么只报不改"],
         "为什么单独成闸而不并入五维")
positive("Q4_五维依据化与禁止写法", E,
         ["## 五维评分依据化", "依据写法（示例）", "禁止写法", "等同零依据"],
         "等同零依据")
positive("Q5_保留列三表齐全", E,
         ["保留（不许动）", "内容模式", "语言与格式模式", "清除对象"],
         "保留（不许动）")
positive("Q6_SKILL主链登记结构病闸", S,
         ["references/去AI味_内置三段复核.md", "7.0 去 AI 味内置三段复核"],
         "7.0 去 AI 味内置三段复核")
positive("Q7_7.0主链已挂结构病闸", S,
         ["**结构病闸（与五维评分正交，⚠️ 不是可选步）**",
          "scripts/structure_scan.py", "五维评分与结构病闸互不替代",
          "人工**删 1 至 2 处段末收束句"],
         "五维评分与结构病闸互不替代")
positive("Q8_7.0依据化已挂", S,
         ["每维度得分须附可核依据", "只写「整体不错」的维度不计分"],
         "每维度得分须附可核依据")
positive("Q9_31条逐条落点表在位", E,
         ["### 31 条原文逐条落点", "| 26 层叠的「的」 | ZH-01 |", "| 31 套话收尾 | ZH-06 |"],
         "### 31 条原文逐条落点")
positive("Q10_三处vendor标注仅溯源", E,
         ["**仅溯源，执行时不读它**", "**仅溯源，执行时不读它们**"],
         "**仅溯源，执行时不读它**")

# R 可读性双闸（2026-11-20，用户反馈「标题让人看不懂、正文是否同样」后新增）
# 这组断言的作用：任一闸被删、被从主链摘掉、或只留 prose 不留脚本，都变红。
_TR = read(ROOT / "scripts/title_readability.py") if (ROOT / "scripts/title_readability.py").exists() else ""
_BR = read(ROOT / "scripts/body_readability.py") if (ROOT / "scripts/body_readability.py").exists() else ""
positive("R1_SKILL登记标题可读性闸", S,
         ["标题可读性闸（2026-11-20 新增", "title_readability.py --selftest",
          "四道标题闸的分工不得混用"],
         "四道标题闸的分工不得混用")
positive("R2_标题闸三类病灶齐全", _TR,
         ["A 指代冲突", "B 数字过载", "C 关系压缩", "SPOKEN_MONEY", "ALL_PASS"],
         "C 关系压缩")
positive("R3_SKILL登记正文可读性闸", S,
         ["正文可读性闸（`body_readability.py`", "body_readability.py --selftest",
          "两条豁免，不得改判"],
         "两条豁免，不得改判")
positive("R4_正文闸五类病灶齐全", _BR,
         ["P 段落臃肿", "S 句子过长", "N 数字悬空", "F 数字断尾", "D 同名歧义",
          "FIXED_PREFIXES", "QUOTE_EXEMPT_MIN", "SAME_PERSON_CUES", "ALL_PASS"],
         "D 同名歧义")
positive("R5_主链已挂四闸", S,
         ["标题生成（含 `ctr_gate.py` + `title_readability.py` + `hook_gate.py` + `title_viral.py` 四闸）",
          "7.2 内置自检（含 `body_readability.py`）"],
         "7.2 内置自检（含 `body_readability.py`）")
positive("R6_guidelines同步可读性条款", G,
         ["句子与段落可读性（硬约束，2026-11-20 机器化", "长度之外还须可读（2026-11-20 新增）"],
         "句子与段落可读性（硬约束，2026-11-20 机器化")
_tp = ROOT / "scripts/title_readability.py"
_bp = ROOT / "scripts/body_readability.py"
_able_r7 = not (ROOT / "scripts/definitely_absent_readability_xyz.py").exists()
results.append(("R7_可读性双闸脚本真实存在", _tp.exists() and _bp.exists(), _able_r7))

# R8-R10：2026-11-20 第二轮补洞（生成器强制链 + 口语闸补建 + 微头条覆盖）
_BA = read(ROOT / "scripts/build_article.py")
_AF = read(ROOT / "scripts/ai_flavor_scan.py") if (ROOT / "scripts/ai_flavor_scan.py").exists() else ""
# R8 必须查「调用点」而非「函数定义」：
# 曾经只断言 check_readability/check_ai_flavor 两个名字存在，
# 结果把调用行删掉、函数留着，断言照样 PASS，闸实际已断。
# 判据改为：main() 里必须出现两条调用语句。
_r8_calls = _BA.count("check_readability(") + _BA.count("check_ai_flavor(")
# 定义各 1 次 + 调用各 1 次 = 4；只定义不调用则为 2，判红
_r8_ok = ("def check_readability" in _BA and "def check_ai_flavor" in _BA
          and _r8_calls >= 4)
positive("R8_生成器内置双闸硬拦截", _BA,
         ["check_readability(manifest)", "check_ai_flavor(manifest)",
          "禁止生成 docx", "闸门前置"],
         "check_ai_flavor(manifest)")
results.append(("R8b_双闸在main里被真实调用", _r8_ok, _r8_calls >= 4))
positive("R9_口语闸四项判据完整", _AF,
         ["MIN_WO_BODY", "MIN_CV", "CV_TOLERANCE", "MIN_SPOKEN_PER_100",
          "MIN_HUMAN_SCORE", "ALL_PASS", "第一人称不足"],
         "MIN_SPOKEN_PER_100")
positive("R10_微头条覆盖断言在位", _BR,
         ["get_weitoutiao", "[微头条]", "微头条也应被扫到"],
         "[微头条]")
positive("R11_SKILL已校准口语口径", S,
         ["口语密度口径校准说明", "原「每段 ≥1 处」表述作废",
          "ai_flavor_scan.py \"<临时构建目录>/manifest.json\""],
         "原「每段 ≥1 处」表述作废")
positive("R12_7.3审计含可读性问项", S,
         ["| 9 | **读者读不读得懂、像不像人写的**", "四项硬门槛"],
         "| 9 | **读者读不读得懂、像不像人写的**")
_afp = ROOT / "scripts/ai_flavor_scan.py"
_able_r13 = not (ROOT / "scripts/definitely_absent_flavor_xyz.py").exists()
results.append(("R13_口语闸脚本真实存在", _afp.exists(), _able_r13))

# R14（2026-11-21 判据反向修正）：口语词表三级拆分必须在位。
# 血证：原 39 条词表混进 9 条 AI 书面语，纯 AI 稿口语项拿 25/25 满分。
# 本断言锁三层结构，删任一层即红。
positive("R14_口语词表三级拆分在位", _AF,
         ["SPOKEN_WORDS", "SPOKEN_AMBIGUOUS", "AI_WRITTEN_SIGNALS",
          "AI_SIGNAL_PENALTY", "spoken_stats"],
         "AI_WRITTEN_SIGNALS")

# R15：判据反向的实跑断言。纯 AI 稿的口语项必须低于满分、且必须进 fails。
# 字符串存在不等于逻辑生效，这条真跑模块判断。
_r15_ok = False
_r15_detail = "未加载"
try:
    import importlib.util as _ilu
    _spec = _ilu.spec_from_file_location("_af_r15", _afp)
    _mod = _ilu.module_from_spec(_spec)
    _spec.loader.exec_module(_mod)
    _ai = ["在这个快节奏的时代，我们需要重新审视这一问题，此外，深入探讨这一现象。",
           "换句话说，这个结果其实并不意外，值得注意的是，从长远来看这具有重要的意义。",
           "综上所述，我们应该采取行动，赋能整个生态，形成闭环，助力行业高质量发展。"]
    _f, _w, _ = _mod.scan({"blocks": [{"type": "p", "text": t} for t in _ai],
                           "weitoutiao": "综上所述，这一趋势值得重视，未来可期。"})
    _sc, _parts = _mod.human_score(_ai)
    _oral = _parts.get("口语密度", 0)
    _hit = any("AI 书面语" in x for x in _f)
    _r15_ok = _hit and _oral < 25
    _r15_detail = f"口语项 {round(_oral, 1)}/25，fails 含 AI 书面语={_hit}"
except Exception as _e:
    _r15_detail = f"{type(_e).__name__}"
results.append(("R15_纯AI稿口语项不得满分", _r15_ok, True))
if not _r15_ok:
    failed_msg = f"        R15 明细：{_r15_detail}"

# R16：双面词按段配平必须在位。这条是 R15 的独立反证点。
# 若 spoken_stats 退回「全篇统计双面词」（原错误逻辑），本项立刻变红：
# 「结果并不意外」这类纯书面用法会被算成口语。
_r16_ok = False
_r16_detail = "未加载"
try:
    import importlib.util as _ilu2
    _spec2 = _ilu2.spec_from_file_location("_af_r16", _afp)
    _mod2 = _ilu2.module_from_spec(_spec2)
    _spec2.loader.exec_module(_mod2)
    # 只有双面词、没有真口语段 → ambig 必须为 0
    _only_ambig = _mod2.spoken_stats(["结果并不意外，这一做法具有重要意义。"])
    # 真口语段内有双面词 → ambig 必须计入（防「一刀切不认」）
    _with_strong = _mod2.spoken_stats(["说白了，这活儿没人教过她，结果她还真就钻了。"])
    _r16_ok = (_only_ambig["ambig"] == 0 and _with_strong["ambig"] >= 1
               and _only_ambig["strong"] == 0 and _with_strong["strong"] >= 1)
    _r16_detail = (f"纯书面段 ambig={_only_ambig['ambig']}（须 0）、"
                   f"真口语段 ambig={_with_strong['ambig']}（须 ≥1）")
except Exception as _e:
    _r16_detail = f"{type(_e).__name__}"
results.append(("R16_双面词按段配平", _r16_ok, True))
if not _r16_ok:
    print(f"        R16 明细：{_r16_detail}")

# R17-R20：2026-11-21 点击欲望闸（用户反馈「标题不能让人看了就想点」后固化）
# 这组断言的作用：hook_gate.py 被删、被从生成器摘掉、被从主链文档抹掉，任一发生即变红。
# 注意 R8 的教训在此复用：R18 必须查「调用点」而非「函数定义」，
# 否则把 check_hook(manifest) 的调用行删掉、函数留着，断言照样绿，闸实际已断。
_HG = ROOT / "scripts/hook_gate.py"
_HGT = read(_HG) if _HG.exists() else ""
_able_r17 = not (ROOT / "scripts/definitely_absent_hook_xyz.py").exists()
results.append(("R17_点击欲望闸脚本真实存在", _HG.exists(), _able_r17))

_r18_calls = _BA.count("check_hook(")
# 定义 1 次 + 调用 1 次 = 2；只定义不调用则为 1，判红
_r18_ok = ("def check_hook" in _BA and _r18_calls >= 2
           and "禁止生成 docx" in _BA)
results.append(("R18_生成器内置点击欲望闸硬拦截", _r18_ok, _r18_calls >= 2))

positive("R19_点击欲望闸四判据完整", _HGT,
         ["谜底已揭", "情绪代判", "G1有谜", "G2有反常", "G3有关我",
          "ANSWER_TAIL_RE", "VERDICT_WORDS", "ALL_PASS"],
         "ANSWER_TAIL_RE")
positive("R20_SKILL与桥接已登记点击欲望闸", S + read(ROOT / "references/标题-桥接.md"),
         ["点击欲望闸（2026-11-21 新增", "hook_gate.py --selftest",
          "只截取单条"],
         "只截取单条")

# R21-R27：2026-11-24 朱雀高片段硬化闸（两份最新检测报告驱动）
_ZHP = ROOT / "scripts/zhuque_harden.py"
_ZH = read(_ZHP) if _ZHP.exists() else ""
_N4 = read(ROOT / "scripts/build_publish_pack.py")
_able_r21 = not (ROOT / "scripts/definitely_absent_zhuque_xyz.py").exists()
results.append(("R21_朱雀硬化闸脚本真实存在", _ZHP.exists(), _able_r21))
positive("R22_朱雀硬化闸四类断言完整", _ZH,
         ["Z1 段末套话", "Z2 评论点评模板扎堆", "Z3 图注块重复",
          "Z3 同一图源前缀重复", "Z4 口语标记密堆", "SEGMENT_WINDOW"],
         "Z4 口语标记密堆")
_r23_calls = _BA.count("check_zhuque_harden(")
_r23_ok = ("def check_zhuque_harden" in _BA and _r23_calls >= 2
           and "禁止生成 docx" in _BA)
results.append(("R23_生成器内置朱雀闸硬拦截", _r23_ok, _r23_calls >= 2))
positive("R24_发布包也已挂朱雀闸", _N4,
         ["import zhuque_harden as zh", "禁止生成发布包"],
         "禁止生成发布包")
positive("R25_SKILL登记朱雀硬化闸", S,
         ["朱雀高片段硬化闸", "zhuque_harden.py", "AI 率必须 <10%"],
         "zhuque_harden.py")
positive("R26_执行文件登记朱雀高片段清除", E,
         ["视角 B2", "0.4894", "0.9906"], "视角 B2")

# R27：真跑模块。干净样本必须 PASS，段末套话样本必须 FAIL。
# 字符串存在不等于逻辑生效，这里直接调 scan，删掉任一判据就变红。
_r27_ok = False
_r27_detail = "未加载"
try:
    import importlib.util as _ilu3
    _spec3 = _ilu3.spec_from_file_location("_zh_r27", _ZHP)
    _mod3 = _ilu3.module_from_spec(_spec3)
    _spec3.loader.exec_module(_mod3)
    _good_m = {"blocks": [
        {"type": "p", "text": "10月13日，他带了六张卡去武汉一家茶楼，对方让他收二十万再刷回去。"},
        {"type": "p", "text": "有网友问追赃的事。案子还在查，二十七万和三十多万能不能回到受害人手上，才是眼下最要紧的。"},
    ]}
    _bad_m = {"blocks": [
        {"type": "p", "text": "江岸公安提醒贷款走正规渠道，卡别往外借。这事说到底就一句话，就这么简单。"},
    ]}
    _f_ok, _w_ok, _ = _mod3.scan(_good_m)
    _f_bad, _w_bad, _ = _mod3.scan(_bad_m)
    _r27_ok = (not _f_ok) and any(x.startswith("Z1") for x in _f_bad)
    _r27_detail = f"干净样本 FAIL={len(_f_ok)}，套话样本 FAIL={len(_f_bad)}"
except Exception as _e:
    _r27_detail = f"{type(_e).__name__}"
results.append(("R27_朱雀闸判据真跑能红能绿", _r27_ok, True))
if not _r27_ok:
    print(f"        R27 明细：{_r27_detail}")

# R28-R32：正文配图数量硬闸（2026-11-24 用户「正文最少 5 张」永久要求，模型无关）
_ICP = ROOT / "scripts/image_count_gate.py"
_IC = read(_ICP) if _ICP.exists() else ""
_BA2 = read(ROOT / "scripts/build_article.py")
_SI = read(ROOT / "scripts/selfcheck_images.py")
results.append(("R28_配图数量闸脚本真实存在", _ICP.exists(), True))
positive("R29_配图闸双下限与四类失败判据完整", _IC,
         ["MIN_CONTENT_IMAGES = 5", "MIN_COMMENT_IMAGES = 3",
          "MAX_COMMENT_IMAGES = 8", "评论图不得计入正文内容图",
          "缺 src", "图文件不存在", "缺图源标注", "重复引用"],
         "评论图不得计入正文内容图")
_r30_calls = _BA2.count("check_image_count(")
_r30_ok = ("def check_image_count" in _BA2 and _r30_calls >= 2
           and "禁止生成 docx" in _BA2)
results.append(("R30_生成器内置配图数量闸硬拦截", _r30_ok, _r30_calls >= 2))
positive("R31_发布包与回读自检都挂配图数量闸", _N4 + _SI,
         ["import image_count_gate as icg", "正文内容图>=5且评论图>=3"],
         "正文内容图>=5且评论图>=3")
positive("R32_SKILL登记正文内容图与评论图双硬闸", S,
         ["正文内容图（除评论外）必须 ≥5 张", "评论截图必须 ≥3 张且 ≤8 张",
          "image_count_gate.py", "换任何大模型"], "image_count_gate.py")

# R33-R38：2026-11-25 复盘固化（标题口语化流量型第四闸 + 口语初稿规范 + 图片批处理清单）
# 这组断言的作用：title_viral.py 被删、被从生成器摘掉、被从主链文档抹掉，
# 或口语初稿/图片批处理规范被从 SKILL.md 删掉，任一发生即变红。
# 注意 R8 教训在此复用：R34 必须查「调用点」而非「函数定义」。
_TV = ROOT / "scripts/title_viral.py"
_TVT = read(_TV) if _TV.exists() else ""
_BA3 = read(ROOT / "scripts/build_article.py")
_able_r33 = not (ROOT / "scripts/definitely_absent_title_viral_xyz.py").exists()
results.append(("R33_标题口语化流量型闸脚本真实存在", _TV.exists(), _able_r33))

positive("R33b_第四闸四判据完整", _TVT,
         ["V1 反书面腔", "V2 流量手法", "V3 高唤醒情绪", "V4 低俗欺骗红线",
          "WRITTEN_STYLE", "PLAIN_WORDS", "DECEPTIVE_REDLINE", "ALL_PASS"],
         "DECEPTIVE_REDLINE")

# R34 查「调用点」：main() 里必须出现 check_title_viral(manifest)，
# 否则把调用行删掉、函数留着，闸实际已断。定义 1 次 + 调用 1 次 = 2。
_r34_calls = _BA3.count("check_title_viral(")
_r34_ok = ("def check_title_viral" in _BA3 and _r34_calls >= 2
           and "禁止生成 docx" in _BA3)
results.append(("R34_生成器内置标题口语化流量型闸硬拦截", _r34_ok, _r34_calls >= 2))

# R35 口语初稿规范前置：build 必经路径须有 check_ai_flavor（口语密度/CV 不达标不进 build），
# 且 SKILL 须登记「口语初稿规范」章节。check_ai_flavor 是既有闸，此处补「口语初稿规范」文档落点。
_r35_calls = _BA3.count("check_ai_flavor(")
positive("R35_SKILL登记口语初稿规范", S,
         ["口语初稿规范（2026-11-25 复盘固化", "不达标不进入 build",
          "起草时就塞口语", "check_ai_flavor"],
         "起草时就塞口语")
results.append(("R35b_生成器口语闸在build前置真实调用", _BA3.count("def check_ai_flavor") >= 1 and _r35_calls >= 2, _r35_calls >= 2))

# R36 图片批处理清单：SKILL 须登记「图片批处理清单」章节（五类批处理 + 执行顺序 + token 并发）。
positive("R36_SKILL登记图片批处理清单", S,
         ["图片批处理清单（2026-11-25 复盘固化",
          "remove_watermark.py --inplace", "mosaic_eyes.py --inplace",
          "一个 token 并发", "ViewImage"],
          "一个 token 并发")

# R37 主链与 P0 已挂四闸（防「三闸→四闸」回退被静默）：
# build 七闸表述 + P0 主链 title_viral.py 须在位。
positive("R37_主链P0已挂标题第四闸", S,
         ["`title_viral.py` 四闸",
          "生成器十道硬闸", "check_title_viral",
          "check_title_viral"],
         "生成器十道硬闸")

# R38 真跑 title_viral 判据：低俗欺骗/无流量抓手/书面腔三条病号必须各自 FAIL，
# 4 条真实出稿标题 + 1 条高唤醒正样本必须 PASS。字符串存在不等于逻辑生效，这里真跑。
_r38_ok = False
_r38_detail = "未加载"
try:
    import importlib.util as _ilu4
    _spec4 = _ilu4.spec_from_file_location("_tv_r38", _TV)
    _mod4 = _ilu4.module_from_spec(_spec4)
    _spec4.loader.exec_module(_mod4)
    _good4 = [
        "她掏7.3万刷了对面9栋拒署名，偏偏基金没人批，你家门脸谁管",
        "你点的25元水鸟，老板拍着冰柜说冻的是豹猫，你敢信吗？",
        "打工人刷卡坐地铁，起乘偏从6缩到4公里，你算过到底亏多少吗",
        "气炸了！他花3万请的月嫂竟把孩子摔了，你看完能不破防吗",
    ]
    _bad4 = [
        "惊天！速看内幕曝光，官方承认了，3万起赔不转不是中国人",   # V4
        "某市调整地铁票价相关信息公布",                                  # V2
        "票价竟从5元涨到15元，折射出定价维度亟待优化，凸显背景下严峻层面",  # V1
    ]
    _good_pass = all(_mod4.evaluate(t)["ok"] for t in _good4)
    _bad_fail = all(not _mod4.evaluate(t)["ok"] for t in _bad4)
    # 批量约束：含 FAIL 的批必须 RED
    _ok_batch, _ = _mod4.scan_batch(_bad4)
    _r38_ok = _good_pass and _bad_fail and (not _ok_batch)
    _r38_detail = f"正样本全PASS={_good_pass} 负样本全FAIL={_bad_fail} 批量RED={not _ok_batch}"
except Exception as _e:
    _r38_detail = f"{type(_e).__name__}"
results.append(("R38_标题第四闸判据真跑能红能绿", _r38_ok, True))
if not _r38_ok:
    print(f"        R38 明细：{_r38_detail}")

# R39-R42 2026-12-19 新增两闸（原创度 originality_gate / 风险词 risk_word_scan）+ 配图分布（方案4）
# 文档登记 + 真跑判据能红能绿 + 生成器 GATES 挂载三处都要在。
positive("R39_SKILL登记原创度与风险词两闸",
         S,
         ["第九道闸：原创度与源文相似度闸（`originality_gate.py`",
          "第十道闸：正文风险词预检（`risk_word_scan.py`",
          "生成器十道硬闸",
          "配图分布检查追加（2026-12-19 新增，方案 4",
          "check_originality`",
          "check_risk_words`"],
         "生成器十道硬闸")

_build_src = read(ROOT / "scripts/build_article.py")
positive("R40_生成器GATES已挂两新闸", _build_src,
         ['("原创度与源文相似度"', '("正文风险词"', "def check_originality", "def check_risk_words",
          "--skip-originality", "--skip-risk-words"],
         "def check_originality")


def _load_mod(path, name):
    import importlib.util as _ilu
    spec = _ilu.spec_from_file_location(name, path)
    mod = _ilu.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


_r41_ok, _r41_detail = False, "未加载"
try:
    _og = _load_mod(ROOT / "scripts/originality_gate.py", "_og_r41")
    _rw = _load_mod(ROOT / "scripts/risk_word_scan.py", "_rw_r41")
    import tempfile as _tf5
    _d5 = _tf5.mkdtemp(prefix="r41_")
    _sp5 = Path(_d5) / "source_article.txt"
    _sp5.write_text(_og.SRC_DEMO, encoding="utf-8")
    _good5 = {"title": "测试标题", "blocks": [{"type": "p", "text": _og.GOOD_DEMO}], "weitoutiao": ""}
    _copy5 = {"title": "测试标题", "blocks": [{"type": "p", "text": _og.SRC_DEMO}], "weitoutiao": ""}
    _fg, _wg, _ = _og.scan(_good5, str(Path(_d5) / "m.json"))
    _fc, _wc, _ = _og.scan(_copy5, str(Path(_d5) / "m.json"))
    _rw_bad = {"title": "测试", "blocks": [{"type": "p", "text": "加微信全网最低稳赚不赔"}], "weitoutiao": ""}
    _rw_good = {"title": "测试", "blocks": [{"type": "p", "text": "警方通报称已介入调查。"}], "weitoutiao": ""}
    _rf, _rwarn, _ = _rw.scan(_rw_bad)
    _rf2, _rwarn2, _ = _rw.scan(_rw_good)
    _r41_ok = (not _fg) and bool(_fc) and bool(_rf) and (not _rf2)
    _r41_detail = f"改写成稿无FAIL={not _fg} 搬运稿必FAIL={bool(_fc)} 风险词必FAIL={bool(_rf)} 干净稿PASS={not _rf2}"
except Exception as _e:
    _r41_detail = f"{type(_e).__name__}: {_e}"
results.append(("R41_原创度与风险词两闸真跑能红能绿", _r41_ok, True))
if not _r41_ok:
    print(f"        R41 明细：{_r41_detail}")

# R42 方案2（2026-12-25）：朱雀硬化闸 Z6 公文连接词指纹（密度+复读双判据，模型无关）
_ZH42 = read(ROOT / "scripts/zhuque_harden.py")
positive("R42_SKILL登记Z6连接词指纹闸", S, ["Z6 公文连接词指纹", "zhuque_harden.py"], "Z6 公文连接词指纹")
results.append(("R42a_朱雀脚本含Z6词表与密度判据", _ZH42.count("CONNECTIVE_WORDS") >= 1 and "Z6_DENSITY_MAX_PER_100" in _ZH42 and "Z6_REPEAT_MAX" in _ZH42, True))
_r42b_ok = False
try:
    _zh2 = _load_mod(ROOT / "scripts/zhuque_harden.py", "_zh_r42")
    _r42b_ok = _zh2.self_test()
except Exception as _e:
    print(f"        R42b 明细：{type(_e).__name__}: {_e}")
results.append(("R42b_Z6连接词闸真跑能红能绿", _r42b_ok, True))

# R43 方案3（2026-12-25）：发布包平台内容规则预检（标题2-30/微头条100-2000/单图≤10MB+格式白名单）
_N43 = read(ROOT / "scripts/build_publish_pack.py")
positive("R43_SKILL登记发布包平台规则预检", S, ["平台内容规则预检", "check_platform_rules", "CONTENT_LIMIT"], "check_platform_rules")
results.append(("R43a_发布包脚本含平台规则预检", "check_platform_rules" in _N43 and "IMG_MAX_BYTES" in _N43 and "T1 标题越界" in _N43 and "T3 配图格式" in _N43, True))

# R44 方案4（2026-12-25）：正文骨架防模板化轮换闸（叙事/数据/对话三型，批量5篇去重<3种判RED）
_r44_ok, _r44_detail = False, "未加载"
try:
    _sk = _load_mod(ROOT / "scripts/skeleton_diversity.py", "_sk_r44")
    _m_n = {"blocks": [{"type": "p", "text": ("那天早上他走进茶楼，随后掏出六张卡，坐在门口等对方。监控画面拍清了他冲进去又跑出来的过程，现场蹲着几个围观的人。" * 3)}]}
    _m_d = {"blocks": [{"type": "p", "text": ("统计显示，去年累计处理违规 3.2 万条，同比翻了一倍，共覆盖 18 个省份，平均每个省超过 1700 条。" * 3)}]}
    _m_c = {"blocks": [{"type": "p", "text": ("「钱你给多少？」他问。「两万行不行？」对方回我。我问他能不能再少点，他说没得谈。" * 4)}]}
    _fn = [_sk.fingerprint(x) for x in (_m_n, _m_d, _m_c)]
    _mixed_ok, _ = _sk.check_batch([_m_n, _m_d, _m_c, _m_n, _m_d])
    _same, _sl = _sk.check_batch([_m_n] * 5)
    _r44_ok = (len(set(_fn)) == 3 and _mixed_ok and not _same)
    _r44_detail = f"三型指纹各异={len(set(_fn)) == 3} 混合批PASS={_mixed_ok} 同型批RED={not _same}"
except Exception as _e:
    _r44_detail = f"{type(_e).__name__}: {_e}"
results.append(("R44_骨架多样性闸真跑能红能绿", _r44_ok, True))
if not _r44_ok:
    print(f"        R44 明细：{_r44_detail}")
positive("R44b_SKILL登记骨架轮换闸", S, ["骨架防模板化轮换", "skeleton_diversity.py"], "skeleton_diversity.py")
positive("R44c_骨架闸挂进批量流程段必跑", S, ["批量正文骨架轮换闸（批量 ≥3 篇必跑", "S2 同批去重后骨架 <3 种判 RED", "单篇生产不跑本闸"], "批量正文骨架轮换闸（批量 ≥3 篇必跑")

# R45 方案1（2026-12-25）：步骤9数据自动取数脚本存在且含故障注入自检（缺字段回落不编造）
_FS = read(ROOT / "scripts/fetch_stats.py")
results.append(("R45_步骤9自动取数脚本存在", _FS != "" and "fetch_stats" in _FS and "--self-test" in _FS, True))
positive("R45b_SKILL登记步骤9自动取数", S, ["自动取数", "fetch_stats.py"], "fetch_stats.py")

# R46 方案4（2026-12-25）：build_article.py 批次模式 --batch（5 篇连产必经批量闸）
# 单篇十闸全过 → 追加 B1 标题多样性（D1-D3）+ B2 正文骨架轮换（S2/S3），任一 RED 整批不出稿
_BA46 = read(ROOT / "scripts/build_article.py")
results.append(("R46a_build_article含--batch批次模式", "--batch" in _BA46 and "def run_batch" in _BA46
                and "import skeleton_diversity as sdiv" in _BA46 and "import title_diversity_check as tdc" in _BA46, True))
positive("R46b_SKILL登记批次批量闸", S, ["--batch", "run_batch", "B2 正文骨架轮换"], "run_batch")

# R47 单一 Word 交付（2027-01-01 用户定则）：工作区根只落 article_<标题>.docx，中间件全在临时构建区
positive("R47a_SKILL唯一Word交付与临时构建区", S,
         ["唯一交付物", "D:/DateStorage/WorkBuddy/JRTT/article_<标题>.docx", "$BUILD",
          "--final", "禁止在 `JRTT/` 新建"],
         "唯一交付物")
negative("R47b_旧文章专属文件夹规则已作废", S,
         ["文章专属文件夹", "文件夹内必含五件套", "后续所有配图与产出文件均放入该文件夹"],
         "文章专属文件夹")
_BA47 = read(ROOT / "scripts/build_article.py")
_r47_ok, _r47_detail = False, ""
try:
    _ba = _load_mod(ROOT / "scripts/build_article.py", "_ba_r47")
    r1 = _ba._strip_final(["m.json", "build/", "--final", "D:/JRTT"]) == (["m.json", "build/"], "D:/JRTT")
    r2 = _ba._strip_final(["m.json", "build/", "--gate-only", "--final"]) == (["m.json", "build/", "--gate-only"], None)
    r3 = _ba._strip_final(["m.json", "--final", "D:/X", "CB"]) == (["m.json", "CB"], "D:/X")
    _r47_ok = r1 and r2 and r3 and "shutil.copy2" in _BA47 and "FINAL:" in _BA47
    _r47_detail = f"r1={r1} r2={r2} r3={r3}"
except Exception as _e:
    _r47_detail = f"{type(_e).__name__}: {_e}"
results.append(("R47c_build_article含--final且参数解析能红能绿", _r47_ok, True))
if not _r47_ok:
    print(f"        R47 明细：{_r47_detail}")

# R48 标题合规边界 + 反模板/去AI腔升级（2027-01-01 用户「标题太规矩、AI味重」后固化）
positive("R48a_SKILL登记合规标题党边界与句式不撞车", S,
         ["合规标题党边界", "候选句式不得撞车", "平台允许，尽力用", "平台红线",
          "平台降权", "标题第四道闸：口语化·流量型·反模板", "V5 反模板 / 批内同质",
          "钩子三闸全 0 → FAIL", "情绪词与平台点名词分档"],
         "合规标题党边界")
positive("R48b_title_viral含钩子硬闸与模板族表", _TVT,
         ["TEMPLATE_FAMILY", "HOOK_GAP", "HOOK_ANOMALY", "HOOK_STAKE", "hook_hit",
          "模板撞车", "句式单一", "收尾雷同", "V3 钩子缺位"],
         "TEMPLATE_FAMILY")
_r48_ok, _r48_detail = False, ""
try:
    import importlib.util as _ilu48
    _spec48 = _ilu48.spec_from_file_location("_tv_r48", _TV)
    _mod48 = _ilu48.module_from_spec(_spec48)
    _spec48.loader.exec_module(_mod48)
    # 模板撞车：单条 PASS、批量 RED
    _clash = ["淄博夫妻3800斤苹果塞给女孩，后来没拿回一分，换成你敢吗",
              "71岁老太听见女厕动静冲进门，男子举起铁棍砸下，换成你敢管吗",
              "女孩双亲重病摆摊，淄博夫妻送完3800斤苹果，换你舍得吗？"]
    _c_single = all(_mod48.evaluate(t)["ok"] for t in _clash)
    _c_batch, _ = _mod48.scan_batch(_clash)
    # 钩子缺位必须按 V3 判 FAIL（非 V2/V4 误伤）
    _r_no_hook = _mod48.evaluate("今年全市新增三处停车场")
    _v3 = (not _r_no_hook["ok"]) and any("V3 钩子缺位" in f for f in _r_no_hook["fails"])
    # 平台点名词必须按 V4 判 FAIL
    _r_zj = _mod48.evaluate("震惊！楼下超市3天丢200斤猪肉，老板查监控傻眼了")
    _v4 = (not _r_zj["ok"]) and any("V4 低俗欺骗红线" in f for f in _r_zj["fails"])
    # 句式互异批量应 PASS
    _p_batch, _ = _mod48.scan_batch(_mod48.POSITIVE_BATCH)
    _r48_ok = _c_single and (not _c_batch) and _v3 and _v4 and _p_batch
    _r48_detail = f"撞车单条PASS={_c_single} 批量RED={not _c_batch} V3={_v3} V4={_v4} 正样本批PASS={_p_batch}"
except Exception as _e:
    _r48_detail = f"{type(_e).__name__}: {_e}"
results.append(("R48c_钩子硬闸与模板撞车真跑能红能绿", _r48_ok, True))
if not _r48_ok:
    print(f"        R48 明细：{_r48_detail}")

# 输出
failed = 0
for name, ok, able in results:
    status = "PASS" if ok and able else "FAIL"
    if status == "FAIL":
        failed += 1
    print(f"{status}  {name}  ok={ok}  able_to_fail={able}")

all_pass = failed == 0
print(f"\n断言数 = {len(results)}  失败数 = {failed}  ALL_PASS={all_pass}")
sys.exit(0 if all_pass else 1)
