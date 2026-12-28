# -*- coding: utf-8 -*-
"""
ctr_gate.py — 冷启动第一关 CTR 发布前自检闸门（标题结构 + 七维 + 封面 + 发布时间）

背景（2026-11-12）：4 篇旧文实测 CTR（阅读÷展现）0%~4.8%，全部死在第一关
（技能 9.1 分层五关：第一关 CTR≥8% / 3 秒跳出<60% / 点赞评论率>0.5%，
任一不达标直接锁池不进放量）。但「数据差」三个字太笼统，要拆成可定位的缺陷：
  A. 标题首段唤醒不足（孤立人称+否定 / 软情感词开篇，信息流半秒拦不住拇指）
  B. 封面与标题不协同（封面没替标题兑现一半承诺）
  C. 发布时间窗不在冷启动流量池（下午/上午低活时段，CTR 天生矮一档）

2026-11-19 增补（关键修正）：再回测 5 篇已发布标题，七维 27~32 分全判 PASS，
实测 CTR 0%~5.69%，均值 1.42%。根因是七维只查「有没有唤醒词」，
「竟/坑/刑拘」一刷全绿，判据失效。真实病灶在结构层，故新增与七维正交的结构闸：
  D. 无施动者（前 14 字无人称/身份/话题品牌）
  E. 无可画画面（抓不到一个能画出来的具体动作）
  F. 信息点过载（切出 ≥4 个分句）
  G. 全他者旁观（软缺陷：无你/咱/身边类自利害词）
批量模式另加三条整体约束：角度覆盖≥3 且不重复、结局留白≥2 条、硬缺陷≤2 项。
结局留白条款与 SKILL.md 步骤 3 原「后果闭环用硬事实收尾」冲突时以本闸为准。

辩证关键（不能全怪标题）：
  * 「展现量本身太低」是共因。旧文展现 46~304，远低于冷启动正常量级（几百到几千）。
    展现量上不去是账号权重 / 冷启动池的问题，标题再改也救不回来——标题是放大器不是根因。
  * 因此闸门判 FAIL 只针对「标题首段唤醒不足」这种可改的缺陷；标题够格、只是没进池的，
    闸门应判 PASS（别把合格标题误杀），由运营侧去补权重 / 封面 / 时间。

借鉴（github）：
  - TitleIQ（Gaurav77Kumar/TitleIQ）：四维 CTR 打分（好奇缺口/关键词强度/情绪拉力/长度）
  - youtube-title-lab（ducpt-skills）：透明打分 rubric，「分数是过滤器不是决策」，跑完还要人肉读
  - cover-title-ab（xianyu110/ecommerce-video-skills）：封面替标题兑现一半承诺、单一变量、以 CTR 为准

设计原则（与 SKILL.md 步骤 3 尖峰优先一致）：
  * 爆款靠单点极致，不靠七维均衡。候选须至少有 1 个维度 5 星（爆点）才算第一关候选。
  * 分数是过滤器不是决策：跑完必须人肉读一遍。
  * 断言必须能失败：内置 4 篇旧标题 + 4 个发布时间做正/负样本。

用法：
  python ctr_gate.py "你的标题"            # 单条打分
  python ctr_gate.py "标题1" "标题2" ...  # 多条打分
  python ctr_gate.py --publish 12:30       # 校验发布时间窗口
  python ctr_gate.py --cover "封面图" --title "标题"   # 封面-标题协同检查
  python ctr_gate.py --self-test           # 跑内置断言，证明闸门会红也会绿
"""

import re
import sys
from datetime import time

# ----------------------------------------------------------------------------
# 唤醒词表（按「前 1/2 窗口」扫描判定首段唤醒，命中其一即认为该段有唤醒）
# 三档：高（强义愤/后果/强悬念）/ 中（画面指代 + 软情感）/ 弱（孤立地名时间人称，反例）
# 关键修正：「监控/拍下/画面」只是「有视频」的画面指代，本身不制造冲动，
#           归中档，需靠后段反差后果（如「离奇」「上锁」）拉满才算高唤醒开篇。
# ----------------------------------------------------------------------------
AROUSAL_HIGH = [
    # 义愤 / 不公 / 后果
    "被骗", "骗捐", "贪了", "偷", "被偷", "被搬", "搬空", "侵占", "卷走", "掏空",
    "坑", "被坑", "欠薪", "赖账", "跑路", "塌房", "翻车", "塌了", "被抓", "被拘",
    "刑拘", "行拘", "立案", "批捕", "查封", "落马", "双开", "被查", "通报",
    "爆雷", "血亏", "上锁", "被锁", "打脸", "亏", "赔",
    # 强悬念 / 反常
    "竟然", "居然", "竟", "万万没想到", "没想到", "反转", "离奇", "诡异", "蹊跷",
    "真相", "背后", "内幕", "秘密", "曝光", "起底", "深扒", "首次", "罕见", "史无前例",
    "凌晨", "一夜",
    # 数字后果锚点（后果性强）
    "26万", "27万", "百万", "万块", "6天", "7天", "没了", "清零", "3点",
    # 天价错单题（2026-11-13 A10 沉淀）
    "天价", "25.83亿", "欠费", "吓一跳", "傻眼", "乌龙",
]
AROUSAL_MID = [
    # 画面指代（有视频/有监控，本身不制造冲动）
    "监控", "拍下", "拍到", "实录", "画面", "这一幕",
    # 软情感词
    "扎心", "扎心了", "破防", "看傻了", "绷不住", "辣眼", "魔幻", "离谱",
    "绝了", "上头", "泪目", "共情",
    # 人称 / 泛指（弱唤醒，命中只到中档）
    "你", "我", "咱们", "多少", "多少人", "是多少",
]
AROUSAL_WEAK = [
    # 孤立地名 / 时间 / 人称开篇：典型「开篇判低分」反例
    "她", "他", "一名", "一位", "重庆", "西安", "成都", "北京", "上海",
    "南京", "湖北", "陕西", "今天", "昨天", "近日", "日前", "当地", "辖区", "今", "昨",
    "遵义",
]

# 七维（与 SKILL.md 步骤 3 尖峰优先表一致）
DIMENSIONS = [
    ("首字唤醒", "前 1/2 段是否高唤醒（义愤/后果/强悬念）"),
    ("认知反差", "是否挑战读者固有认知，引发纠错冲动"),
    ("搜索覆盖", "事件关键词 + 身份关键词是否命中"),
    ("具体性", "是否含数字/具体身份/金额/次数"),
    ("后果闭环", "是否给即时结果闭环（硬事实收尾）"),
    ("情绪强度", "高唤醒情绪是否够痛/够爽/够意外"),
    ("传播性", "读者是否会转发，是否自带社交货币"),
]

# ----------------------------------------------------------------------------
# 标题长度口径（2026-11-20 硬化，用户永久要求：靠近 30 字，不轻易写短）
#   背景：旧口径把「≤30 字」当唯一判据，模型倾向写 18-24 字交差，
#   浪费信息流展示位，也丢掉具体数字/后果词的空间。
#   新口径三层：
#     MAX_TITLE_CHARS  硬上限，超了平台折叠后半句，判 FAIL
#     TARGET_TITLE_MIN 目标下限，进入即「最佳区间」
#     SHORT_TITLE_MIN  合格下限，低于它判 WARN（不判废，但要求补足）
# ----------------------------------------------------------------------------
MAX_TITLE_CHARS = 30
TARGET_TITLE_MIN = 26
SHORT_TITLE_MIN = 21

# 钩子结构五型（命中即加分）
HOOK_PATTERNS = {
    "数字锚点": r"\d+|[一二三四五六七八九十百千万两亿]+(万|元|块|岁|天|小时|次|名|人|辆|碗|分|个月|年|日|点)",
    "悬念缺口": r"竟|居然|万万|没想到|反转|离奇|诡异|真相|背后|内幕|秘密|曝光|起底|为什么|凭什么",
    "后果闭环": r"被拘|行拘|刑拘|立案|批捕|查封|落马|双开|罚款|判了|赔|上锁|被搬|搬空|清零|没了|爆雷",
    "身份反差": r"校长|老师|医生|护士|警察|城管|保安|房东|老板|邻居|儿媳|婆婆|保姆|护工|继母",
    "反转反差": r"竟|居然|万万|反转|打脸|翻车|塌房|塌了|没想到|离奇",
}

# SEO 三要素：事件词、身份词、情绪词
SEO_EVENT_WORDS = [
    "监控", "摄像头", "骗捐", "残障", "校长", "小学", "希望小学", "搬空", "转账",
    "一顿饭", "月度", "奢侈", "26万", "27万", "100元", "邻居", "上锁", "浴室",
    # 天价错单题（2026-11-13 A10 沉淀）
    "水费", "水表", "遵义", "账单", "供水", "远程抄表",
]
SEO_IDENTITY_WORDS = [
    "她", "他", "你", "校长", "邻居", "老板", "残障儿童", "普通人", "多少人",
    "媳妇", "婆婆", "儿媳", "房东", "护工", "保姆", "老师", "医生",
    # 天价错单题（2026-11-13 A10 沉淀）
    "居民", "住户", "你家", "每家", "网友",
]
SEO_EMOTION_WORDS = [
    "扎心", "离奇", "塌房", "骗", "搬空", "奢侈", "心疼", "哭了", "怒了", "破防",
    "辣眼", "魔幻", "离谱", "反转", "监控",
    # 天价错单题（2026-11-13 A10 沉淀）
    "傻眼", "吓一跳", "天价", "乌龙", "看傻",
]

# ----------------------------------------------------------------------------
# 缺陷闸词表（2026-11-19 新增，依据 5 篇实测 CTR 0%~5.7% 全部被判 PASS 的失效现场）
#   旧闸门只查「有没有唤醒词」，于是「竟/坑/刑拘」一刷全绿。真实缺陷在结构层，不在词层。
#   三条缺陷：无施动者（谁干的不知道）、信息点过载（一个画面都记不住）、全他者旁观（读者无自利害）
# ----------------------------------------------------------------------------
# 施动者名词：出现在标题前段即认为主语在场
SUBJECT_NOUNS = [
    "她", "他", "她们", "他们", "我", "咱们", "你家", "咱家", "自家",
    "女子", "男子", "小伙", "女孩", "男孩", "大妈", "老人", "老太",
    "夫妻", "丈夫", "妻子", "媳妇", "婆婆", "儿媳", "邻居", "住户", "业主", "租客",
    "工人", "司机", "骑手", "外卖员", "快递员", "乘客", "网友", "民警", "交警",
    "城管", "保安", "医生", "护士", "老师", "校长", "老板", "店主", "商家", "保姆",
    "护工", "顾客", "家长", "孩子", "学生", "病人", "旅客", "房主", "买家", "卖家",
    # 2026-11-19 补：银发消费维权 / 民生法治 / 交通安全 / 职场育儿四类赛道
    "老人", "老太", "大爷", "阿姨", "叔叔", "退休", "子女", "儿女", "独居", "空巢",
    "技师", "店员", "销售", "推销员", "主播", "中介", "装修工", "包工头", "工头",
    "借条", "债主", "欠款人", "当事人", "受害者", "家属", "亲属", "夫妻俩",
    "家长", "班主任", "园长", "月嫂", "育儿嫂", "产妇", "孕妈", "宝妈", "新手爸妈",
    "上班族", "打工人", "加班", "员工", "实习生", "试用期", "离职", "被裁",
    "驾驶员", "车主", "行人", "乘客", "网约车", "货拉拉", "大货车", "电动车",
    # 2026-11-21 补：儿童走失 / 家庭监护类。原词表有「男孩/女孩/孩子」，
    # 但新闻标题通用词是「男童/女童/幼童」，且看护人常是「奶奶/爷爷/外婆」，
    # 两者都缺，导致「4岁男童走失48小时…」被判「无施动者」（施动者其实很清楚）。
    "男童", "女童", "幼童", "儿童", "男婴", "女婴", "婴儿", "小娃",
    "奶奶", "爷爷", "外婆", "外公", "姥姥", "姥爷", "父母", "爸妈",
]
# 话题品牌例外（SKILL 首字钩子硬约束已授权：地名+趋势新词构成话题品牌时可按识别度评高分）
TOPIC_BRANDS = [
    "泰山陪爬", "天水麻辣烫", "尔滨", "淄博烧烤", "哈尔滨", "胖东来", "山姆", "盒马",
    "海底捞", "蜜雪冰城", "瑞幸", "华为", "小米", "比亚迪", "特斯拉", "苹果",
]
# 结局闭合标记：标题把结果交代完，读者获知结局即完成消费
CLOSURE_MARKERS = [
    "被拘", "刑拘", "行拘", "拘留", "判了", "获刑", "立案", "批捕", "罚款", "被罚",
    "全断了", "拿不到", "1分没花", "一分没花", "反转", "已拘", "被踢", "被锁", "上锁",
    "搬空", "没了", "清零", "双开", "落马", "被查", "赔了", "追回",
]
# 读者自利害标记：标题是否把读者拉进现场
READER_STAKE = [
    "你", "咱", "我们", "多少人", "每家", "你家", "自己", "身边",
    # 2026-11-19 补：把读者拉进具体处境的说法（比单字「你」更能形成利害）
    "你家", "你爸妈", "你父母", "你老人", "你孩子", "你上班", "你签", "你也会",
    "谁都", "没人告诉", "轮到你", "换成你", "下次", "这条街", "这栋楼", "这类合同",
    # 2026-11-21 补：与 ANGLE_RULES 的「利害」角度词表对齐。
    # 此前「千万别让孩子独自…」被判为「利害」角度（命中角度表），
    # 同时又被判「全他者旁观，无自利害词」（自利害表缺这几个词），
    # 同一句话两处判据结论相反。两表口径必须一致。
    "千万别", "别让", "避坑", "小心", "也可能", "要是你家",
]
# 读者自利害判定表（A1 治本：与「利害」角度解耦，2026-11-25 用户批准）。
# 根因：原 READER_STAKE 与 ANGLE_RULES「利害」词表几乎全重合，带「你/身边」的标题
# 必被 detect_angle 归「利害」角度，于是 score_batch「自利害≥2 条」与「角度不重复」
# 数学互斥。解法：自利害判定改用本表（只认人称/处境词，不含 千万别/避坑/小心 这类
# 警示词——那些本身是后果/警示角度特征，不该算"读者利害"）；角度归类仍走 ANGLE_RULES。
STAKE_WORDS = [
    "你", "咱", "我们", "每家", "自家", "自己", "身边", "多少人",
    "你家", "你爸妈", "你父母", "你老人", "你孩子", "你上班", "你签", "你也会",
    "谁都", "没人告诉", "轮到你", "换成你", "下次", "这条街", "这栋楼", "这类合同",
]
# 缺口留白标记：标题是否把结局留住
OPEN_MARKERS = ["？", "?", "…", "......", "怎么办", "后来", "结果", "接着", "然后", "该不该"]

# 动作动词（可画出来），角度识别与画面缺陷共用
ACTION_VERBS = [
    "割", "剪", "拆", "砸", "扔", "抛", "撒", "泼", "推", "拽", "拖", "翻", "扒",
    "掏", "塞", "抢", "堵", "锁", "装", "贴", "举", "摁", "踹", "拍", "吊", "悬",
    "钻", "爬", "蹲", "趴", "躺", "跪", "退", "薅", "刷", "下单", "扫码", "付款",
    "探出", "伸出", "摸", "拧", "掰", "撕", "踩", "踢", "抱", "扛", "背", "捡", "站",
    "干活", "抬头", "愣住", "露面", "守着", "盯着", "拦下", "拨通", "冲进", "跪下",
    # 2026-11-19 补：消费维权 / 法治 / 交通 / 育儿类常用可画动作
    "充值", "办了卡", "退款", "签了", "按了手印", "转账", "汇了", "取走", "搬走",
    "锁门", "贴条", "抄表", "收钱", "开单", "催收", "上门", "堵门", "拉扯",
    "撞上", "变道", "鸣笛", "闯灯", "倒车", "追尾", "打滑", "刹不住",
    "喂饭", "抱起", "哄睡", "送医", "挂号", "排队", "住院", "输液", "签字",
    "递过去", "塞给他", "塞给她", "抢过", "夺下", "翻出", "抖出", "拍桌",
    # 2026-11-20 补：包裹/缠绕/绑定类动作。此前缺这三个词，
    # 「胶带缠车头」这类有明确画面感的标题会被误判成「无可画画面」缺陷。
    "缠", "裹", "绑", "缠绕", "缠上", "裹住", "绑上", "捆", "蒙住", "盖住",
    # 2026-11-21 补：搜救/溺水/走失类可画动作。原词表只有「干活/推/翻」等日常动作，
    # 「抽干水库找孩子」这种全篇最核心的画面反而判「无可画画面」。
    "抽干", "抽水", "下水", "打捞", "搜救", "排查", "地毯式", "扩音器", "喊名",
    # 2026-11-21 补：转错账/多付/手滑类动作。原词表有「付款/转账」，
    # 但真实标题写的是「付成/多付/追回/要回」这些变形，全被判「无可画画面」。
    "付成", "多付", "少付", "错付", "转错", "多按", "按错", "手滑", "输错",
    "追回", "要回", "退回", "退钱", "要账", "讨要",
]
VISUAL_CUES = ["监控", "拍下", "拍到", "一幕", "镜头", "当场", "亲眼", "画面", "录像"]

# 角度识别（批量校验用，按优先级匹配，只归一个角度）
# 排序原则：显式角度标记（竟/却/问号/你）优先于句子成分（动作词），
# 因为「动作词」几乎每条标题都有，用它归类会把所有候选压成同一角度。
ANGLE_RULES = [
    ("好奇缺口", ["？", "?", "…", "为什么", "凭什么", "到底", "怎么回事", "原来", "谁递", "谁干", "是谁", "至今不知道"]),
    ("反差", ["却", "反而", "没想到", "万万", "反转", "认定不算", "当成", "偏要", "照样"]),
    # A1 治本（2026-11-25）：「利害」角度词表收窄——人称/处境词（你/咱/身边/多少人/每家）
    # 已交由 STAKE_WORDS 判定自利害，不再作为角度标记，避免「自利害≥2 条」与「角度不重复」互斥。
    # 保留警示/后果型词作「利害」角度特征（这些词本身携带警示动作，仍是有区分力的角度）。
    ("利害", ["千万别", "避坑", "小心", "也可能", "亏", "亏钱", "打水漂", "别花"]),
    ("负空间", ["停掉", "不再", "别再", "放弃", "从来不", "一个字没", "没人", "还没", "不知道", "没拿回"]),
    ("后果闭环", CLOSURE_MARKERS),
    ("画面动作", VISUAL_CUES + ACTION_VERBS),
    ("数字骨架", ["多单", "1件", "3个", "5招", "岁", "元", "万", "分钟"]),
]

# 发布时间窗口（与 SKILL.md 步骤 8 一致）
TIME_WINDOWS = [
    ("晚高峰", time(19, 0), time(21, 40), "全天流量峰值，冲热门概率最高"),
    ("早通勤", time(7, 20), time(8, 30), "通勤碎片阅读，完读率最高"),
    ("午间", time(12, 0), time(13, 30), "午休互动意愿最强"),
]
AVOID = [
    (time(0, 0), time(6, 0), "深夜冷启动池不活跃，CTR 天生矮一档"),
]


def _star(n):
    return "⭐" * n + "·" * (5 - n)


def front_arousal(title):
    """按「前 7 字首读窗口」判首段唤醒，返回 (档位, 命中词)。档位: high/mid/weak/none。

    关键：首字唤醒看的是「前 7 字首读」。强唤醒词若只落在后半段（如「26万」在第 9 字后），
    不能当开篇唤醒用——信息流半秒内根本没扫到。故：
      high：前 7 字内有强唤醒词
      mid ：前 7 字无强词，但（前 7 字有中档词）或（强词只在后半段）
      weak：前 7 字是孤立人称/地名/否定/时间（典型弱开篇反例）
      none：以上皆无
    """
    head7 = title[:7]
    for w in AROUSAL_HIGH:
        if w in head7:
            return "high", w
    # 前 7 字无强词：先看中档，再看强词是否只在后半段
    for w in AROUSAL_MID:
        if w in head7:
            return "mid", w
    for w in AROUSAL_HIGH:
        if w in title[7:]:
            return "mid", f"强词仅在末段({w})"
    for w in AROUSAL_WEAK:
        if w in head7:
            return "weak(反例)", w
    return "none", ""


def hook_types_hit(title):
    hit = []
    for name, pat in HOOK_PATTERNS.items():
        if re.search(pat, title):
            hit.append(name)
    return hit


def seo_coverage(title):
    ev = [w for w in SEO_EVENT_WORDS if w in title]
    iden = [w for w in SEO_IDENTITY_WORDS if w in title]
    emo = [w for w in SEO_EMOTION_WORDS if w in title]
    missing = []
    if not ev:
        missing.append("事件词")
    if not iden:
        missing.append("身份词")
    return ev, iden, emo, missing


def length_info(title):
    """标题长度信息（2026-11-20 修订，模型无关硬规则落代码）。

    新口径（用户永久要求）：30 字是「目标值」不是「上限」。
      - ≤30 字：硬约束，照旧通过（平台信流展示上限，超了后半句被折叠）
      - 26-30 字：最佳区间，计入方向性加分
      - 21-25 字：合格但偏短，提示补足具体性/后果/自利害
      - ≤20 字：过短，判「未逼近目标」，计入结构缺陷（不判废）
    返回 (n, ok_len, band)。ok_len 只看是否 ≤上限；band 表距离目标的位置。
    """
    n = len(title)
    ok_len = n <= MAX_TITLE_CHARS
    if n <= 0:
        band = "empty"
    elif n > MAX_TITLE_CHARS:
        band = "over"
    elif n >= TARGET_TITLE_MIN:
        band = "ideal"
    elif n >= SHORT_TITLE_MIN:
        band = "short"
    else:
        band = "too_short"
    return n, ok_len, band


def check_length(title):
    """标题长度是否逼近 30 字目标（2026-11-20 新增，独立于七维）。

    判据要点（防「换模型结果漂移」）：
      * 超 30 字：判 FAIL（平台折叠，硬伤）。允许超长的说法仅指「标点/数字按1字计」的计数口径，
        不指可以突破 30 字展示上限；超了读者看不到后半句，等于白写。
      * ≤20 字：判 WARN（未逼近目标值），不判废。目标是靠近 30 字，
        写短了浪费信息流展示位、丢掉具体性与后果词的空间。
      * 21-30 字：PASS。26-30 为最佳区间。
    返回 (是否通过, 档位, 提示语)。
    """
    n, ok_len, band = length_info(title)
    if band == "over":
        return False, band, f"{n}/{MAX_TITLE_CHARS} 字，超平台展示上限，后半句会被折叠，须压缩"
    if band == "too_short":
        return True, band, f"{n}/{MAX_TITLE_CHARS} 字，未逼近 {TARGET_TITLE_MIN}-{MAX_TITLE_CHARS} 目标区间，建议补具体数字/后果/自利害词"
    if band == "short":
        return True, band, f"{n}/{MAX_TITLE_CHARS} 字，合格偏短，可再补 3-8 字到近 30 字"
    return True, band, f"{n}/{MAX_TITLE_CHARS} 字，落在最佳区间"


def score_title(title):
    """七维打分（每维 1-5 星）。爆款靠单点极致：须至少 1 维 5 星且首段高唤醒才算第一关候选。"""
    reasons = []
    lvl, hit = front_arousal(title)
    hooks = hook_types_hit(title)
    ev, iden, emo, _missing = seo_coverage(title)
    n, ok_len, band = length_info(title)
    has_num = bool(re.search(HOOK_PATTERNS["数字锚点"], title))

    # 首字唤醒
    d_arouse = {"high": 5, "mid": 3}.get(lvl, 1)
    if lvl == "high":
        reasons.append(f"首段命中高唤醒词「{hit}」")
    elif lvl in ("mid",):
        reasons.append(f"首段仅中唤醒（画面指代/软情感「{hit}」），需前段换强义愤/后果/悬念")
    else:
        reasons.append(f"首段唤醒不足（{lvl}），信息流半秒拦不住拇指")

    diff = [h for h in hooks if h in ("悬念缺口", "反转反差")]
    d_contrast = 1
    if diff:
        d_contrast = 4 if len(diff) >= 2 else 3

    d_search = 5 if (ev and iden) else (3 if (ev or iden) else 1)
    if not (ev and iden):
        reasons.append("SEO 三要素缺事件词/身份词，搜索流量进不来")

    d_specific = min((4 if has_num else 2) + (1 if iden else 0), 5)

    closure = [h for h in hooks if h in ("后果闭环", "数字锚点")]
    d_closure = 5 if (closure and has_num) else (3 if closure else (2 if has_num else 1))

    arousal_score = 5 if lvl == "high" else (3 if lvl == "mid" else 1)
    if "反转反差" in hooks or "后果闭环" in hooks:
        arousal_score = max(arousal_score, 4)
    d_emotion = min(arousal_score + (1 if ("扎心" in title or "破防" in title) else 0), 5)

    social = 2
    if any(k in title for k in ("你", "多少人", "是不是")):
        social += 2
    if has_num and closure:
        social += 1
    d_social = min(social, 5)

    dims = {
        "首字唤醒": d_arouse, "认知反差": d_contrast, "搜索覆盖": d_search,
        "具体性": d_specific, "后果闭环": d_closure, "情绪强度": d_emotion, "传播性": d_social,
    }
    total = sum(dims.values())
    peak = any(v >= 5 for v in dims.values())

    # 长度：只拦「超上限」，不因「偏短」判废（2026-11-20 修订）
    # 偏短不加否决权，改由 check_length 出 WARN + 批量约束要求至少 N 条逼近目标。
    verdict = peak and d_arouse >= 4 and ok_len
    if band == "over":
        reasons.append(f"标题 {n}/{MAX_TITLE_CHARS} 字超平台展示上限，后半句会被折叠，须压缩到 {MAX_TITLE_CHARS} 字内")
    elif band == "too_short":
        reasons.append(f"标题仅 {n}/{MAX_TITLE_CHARS} 字，未逼近目标区间 {TARGET_TITLE_MIN}-{MAX_TITLE_CHARS}，浪费展示位且丢掉具体性空间")
    elif band == "short":
        reasons.append(f"标题 {n}/{MAX_TITLE_CHARS} 字，合格偏短，建议补到 {TARGET_TITLE_MIN}-{MAX_TITLE_CHARS} 字")
    if not verdict:
        if not peak:
            reasons.append("无 5 星爆点维度（尖峰优先不满足），第一关易锁池")
        if d_arouse < 4:
            reasons.append("首段唤醒 <4 星，需前段换更高唤醒开篇")
    return {
        "title": title, "dims": dims, "total": total, "peak": peak,
        "verdict": verdict, "hooks": hooks, "reasons": reasons, "len": n,
        "len_band": band,
    }


def check_defects(title):
    """结构缺陷三查（2026-11-19 新增）。返回缺陷列表，空列表表示无结构缺陷。

    与七维打分正交：七维查「有没有亮点」，这里查「有没有致命缺陷」。
    实测 5 篇全部踩这三条却七维全绿，故必须独立成闸，不得折进总分。
    """
    defects = []
    n = len(title)

    # 缺陷一 · 无施动者：前 14 字既无人称身份名词，也无话题品牌
    head14 = title[:14]
    has_subject = any(w in head14 for w in SUBJECT_NOUNS + TOPIC_BRANDS)
    if not has_subject:
        # 话题品牌在全文任意位置出现也算（地名+新词常需前置铺垫）
        has_subject = any(w in title for w in TOPIC_BRANDS) and len(
            [w for w in TOPIC_BRANDS if w in title]
        ) > 0 and any(w in title[:10] for w in TOPIC_BRANDS)
    if not has_subject:
        defects.append("无施动者：前 14 字无人称/身份/话题品牌，读者扫半秒不知道是谁干的")

    # 缺陷二 · 无可画出的核心画面：读者脑内没有一张图
    # 区分力依据：A 条「割安全绳+5楼监控」实测 5.69%，B~E 无画面全部 0%~0.96%
    # 归一化后再匹配：去掉助词「着/了/过/的/地/得」，「干着活」才能命中「干活」
    norm = re.sub(r"[着了过的地得]", "", title)
    # A2 数字骨架豁免（2026-11-25 用户批准）：资讯/数字锚点类标题（如「7.3万」「0.34元/升」）
    # 的天然可感知画面就是数字本身，不强求冲突动作。命中数字骨架（含数字+量词）时，
    # 「无可画画面」降为软缺陷，不占批量硬缺陷 2 项上限。
    num_anchor = bool(re.search(r"\d", title)) and any(
        u in title for u in ("万", "元", "块", "岁", "分钟", "%", "箱", "升", "件", "单"))
    if not any(w in norm for w in VISUAL_CUES) and not any(w in norm for w in ACTION_VERBS):
        if num_anchor:
            defects.append("无可画画面（软）：数字锚点类已豁免，不占硬缺陷上限")
        else:
            defects.append("无可画画面：抓不到一个能画出来的具体动作，读者脑内没有图")

    # 缺陷三 · 信息点过载：逗号分句 ≥4 段
    clauses = [c for c in re.split(r"[，,、！!？?]", title) if c.strip()]
    if len(clauses) >= 4:
        defects.append(f"信息点过载：切出 {len(clauses)} 个分句，读者记不住一个画面")

    # 缺陷四 · 全他者旁观（软缺陷）：无任何读者自利害标记
    # 降级依据：A 条「割安全绳」无自利害词但实测 5.69% 为全样本最高，
    # 故此项不构成硬阻断，批量约束里按「软缺陷」计数。
    soft = not any(w in title for w in STAKE_WORDS)
    if soft:
        defects.append("全他者旁观（软）：无『你/咱/多少人/身边』类自利害词，只能靠情绪消费")

    return defects


def check_closure(title):
    """结局闭合检查。返回 (是否闭合, 命中的闭合词)。

    依据：卡兹克「三档顶格只露一半」与头条「后果闭环」硬约束正面冲突，
    实测证明闭合式标题读者获知结局即完成消费。本函数只报状态，不判废，
    由批量校验的「五条候选至少 2 条留白」做整体约束。
    """
    hit = [w for w in CLOSURE_MARKERS if w in title]
    open_hit = [w for w in OPEN_MARKERS if w in title]
    closed = bool(hit) and not open_hit
    return closed, hit


def detect_angle(title):
    """按 ANGLE_RULES 归一个角度（按顺序首个命中即返回）。"""
    for name, kws in ANGLE_RULES:
        if any(k in title for k in kws):
            return name
    return "未归类"


def score_batch(titles):
    """批量结构校验（2026-11-19 新增，2026-11-20 加长度目标）。返回 (ok, 报告行列表)。

    整体约束，任一不过判 RED：
      1. 角度互异：至少覆盖 3 个不同角度（5 条候选标准），且不出现两条同角度
      2. 结局留白：至少 2 条为留白式（未闭合）
      3. 结构缺陷：至少 3 条无缺陷（允许至多 2 条带缺陷做过渡）
      4. 标题长度（2026-11-20）：无一条超 30 字展示上限，且至少 ⌈n/2⌉ 条落在
         26-30 字最佳区间（靠近 30 字是本技能永久要求，不得写短交差）
    """
    lines = []
    ok = True
    rows = []
    for t in titles:
        angle = detect_angle(t)
        defects = check_defects(t)
        closed, markers = check_closure(t)
        n, ok_len, band = length_info(t)
        rows.append({"title": t, "angle": angle, "defects": defects, "closed": closed,
                     "markers": markers, "len": n, "ok_len": ok_len, "band": band})

    lines.append("=" * 62)
    lines.append(f"批量结构校验（{len(titles)} 条候选）")
    lines.append("=" * 62)
    for i, r in enumerate(rows, 1):
        tag = "留白" if not r["closed"] else "闭合"
        bad = "❌" if r["defects"] else "✅"
        ltag = "" if r["band"] == "ideal" else f" [{r['len']}字·{r['band']}]"
        lines.append(f"{i}. [{r['angle']}][{tag}]{bad} {r['title']}{ltag}")
        for d in r["defects"]:
            lines.append(f"     - {d}")

    # 约束一：角度互异（未归类不参与统计，也不计作重复）
    angles = [r["angle"] for r in rows if r["angle"] != "未归类"]
    uniq = set(angles)
    dup = [a for a in uniq if angles.count(a) > 1]
    unknown = sum(1 for r in rows if r["angle"] == "未归类")
    if len(uniq) < 3:
        ok = False
        lines.append(f"\n❌ 角度覆盖不足：仅识别出 {len(uniq)} 个角度（{ '、'.join(uniq) }），至少需 3 个（未归类 {unknown} 条）")
    elif dup:
        ok = False
        lines.append(f"\n❌ 角度重复：{ '、'.join(dup) } 出现多次，同角度重复等于少一个候选")
    else:
        lines.append(f"\n✅ 角度互异：{len(uniq)} 个角度 { '、'.join(sorted(uniq)) }" + (f"（未归类 {unknown} 条，不计）" if unknown else ""))

    # 约束二：结局留白
    open_cnt = sum(1 for r in rows if not r["closed"])
    need = 2 if len(rows) >= 4 else 1
    if open_cnt < need:
        ok = False
        lines.append(f"❌ 结局留白不足：仅 {open_cnt} 条留白，至少需 {need} 条（不留白=读者获知结局即完成消费）")
    else:
        lines.append(f"✅ 结局留白：{open_cnt} 条留白 / {len(rows)} 条")

    # 约束三：结构缺陷（软缺陷「全他者旁观」减半计数）
    hard_cnt = sum(1 for r in rows for d in r["defects"] if "（软）" not in d)
    soft_cnt = sum(1 for r in rows for d in r["defects"] if "（软）" in d)
    clean = sum(1 for r in rows if not r["defects"])
    allow_defect = max(2, len(rows) - 3)
    hard_block = hard_cnt > allow_defect
    if hard_block:
        ok = False
        lines.append(f"❌ 硬缺陷过多：{hard_cnt} 项（无施动者/无可画画面/信息点过载），上限 {allow_defect} 项")
    else:
        lines.append(f"✅ 硬缺陷：{hard_cnt} 项（上限 {allow_defect}）；软缺陷（全他者旁观）{soft_cnt} 项；完全无缺陷 {clean} 条")

    # 约束四：自利害覆盖（A1 治本 2026-11-25：改用 STAKE_WORDS，与「利害」角度解耦）
    #   原用 READER_STAKE，与 ANGLE_RULES「利害」词表全重合，导致「自利害≥2」必撞「角度不重复」。
    #   现 STAKE_WORDS 只认人称/处境词（你/咱/身边/多少人…），不带角度标记属性，二者不再互斥。
    stake_cnt = sum(1 for r in rows if any(w in r["title"] for w in STAKE_WORDS))
    need_stake = 2 if len(rows) >= 5 else (1 if len(rows) >= 3 else 0)
    if stake_cnt < need_stake:
        ok = False
        lines.append(f"❌ 读者自利害不足：仅 {stake_cnt} 条含你/咱/身边/轮到你类词，{len(rows)} 条候选至少需 {need_stake} 条")
    else:
        lines.append(f"✅ 读者自利害：{stake_cnt} 条含自利害词（需 ≥{need_stake}）")

    # 约束五：标题长度（2026-11-20 新增，永久要求「靠近 30 字」）
    #   硬线：一条都不许超 30 字展示上限（超了信息流折叠后半句，等于白写）
    #   目标线：至少一半候选落在 26-30 字最佳区间，防止模型挑最短的写
    over = [r for r in rows if not r["ok_len"]]
    ideal_cnt = sum(1 for r in rows if r["band"] == "ideal")
    need_ideal = max(1, (len(rows) + 1) // 2)
    if over:
        ok = False
        lines.append(f"❌ 标题超上限：{len(over)} 条超 {MAX_TITLE_CHARS} 字（信息流折叠后半句）")
        for r in over:
            lines.append(f"     - {r['len']}字：{r['title']}")
    if ideal_cnt < need_ideal:
        ok = False
        lines.append(f"❌ 长度未逼近目标：仅 {ideal_cnt} 条落在 {TARGET_TITLE_MIN}-{MAX_TITLE_CHARS} 字最佳区间，至少需 {need_ideal} 条")
        for r in rows:
            if r["band"] != "ideal":
                lines.append(f"     - {r['len']}字（{r['band']}）：{r['title']}")
    elif not over:
        lines.append(f"✅ 长度逼近目标：{ideal_cnt}/{len(rows)} 条落在 {TARGET_TITLE_MIN}-{MAX_TITLE_CHARS} 字最佳区间（需 ≥{need_ideal}）")

    lines.append("=" * 62)
    lines.append(f"BATCH_VERDICT = {'PASS' if ok else 'RED'}")
    lines.append("RED=候选不达发布标准，回步骤 3 按角度重铺，不带病进确认。")
    return ok, lines


def check_publish_window(hhmm):
    """校验发布时间是否落在冷启动流量池窗口。返回 (ok, window, note)。"""
    try:
        h, m = map(int, hhmm.split(":"))
        t = time(h, m)
    except Exception:
        return False, "无", f"无法解析时间 {hhmm}"
    for name, lo, hi, note in TIME_WINDOWS:
        if lo <= t <= hi:
            return True, name, note
    for lo, hi, note in AVOID:
        if lo <= t < hi:
            return False, "深夜低活池", note
    return False, "窗口外", "未命中三大流量窗口（晚19:00-21:40 / 早7:20-8:30 / 午12:00-13:30），落在低活时段"


def cover_checklist():
    """封面-标题协同 4 项（cover-title-ab：封面替标题兑现一半承诺）。"""
    return [
        "封面含标题所指关键元素（当事人面孔/现场冲突/通报红头/数据大屏），替标题兑现一半承诺",
        "封面主体清晰，信息流缩略图下仍可识别，文字不压主体",
        "比例 16:9 或 3:4，不含平台 logo / 第三方水印",
        "若换标题，封面同步评估是否仍匹配，不匹配则换图或回退标题（避免图文错位拉低 CTR）",
    ]


def fmt_report(r):
    lines = [f"标题：{r['title']}  ({r['len']}/30 字)"]
    lines.append("维度打分：")
    for dim, _d in DIMENSIONS:
        lines.append(f"  {_star(r['dims'][dim])}  {dim}")
    lines.append(f"  爆点(有 5 星维度)：{'是' if r['peak'] else '否'}    总分 {r['total']}/35")
    verdict_cn = "✅ 通过第一关候选（尖峰优先）" if r["verdict"] else "❌ 未达第一关候选（易锁池）"
    lines.append(f"  闸门判定：{verdict_cn}")
    if r["reasons"]:
        lines.append("  判据/建议：")
        for x in r["reasons"]:
            lines.append(f"    - {x}")
    # 结构缺陷独立成段：七维全绿但结构有缺陷的标题，实战照样 0 点击
    defects = check_defects(r["title"])
    closed, markers = check_closure(r["title"])
    lines.append(f"  结局：[{'闭合（读者获知结果即完成消费）' if closed else '留白'}]" + (f" 命中 {markers}" if markers else ""))
    if defects:
        lines.append("  结构缺陷（独立闸，不参与七维总分）：")
        for d in defects:
            mark = "△" if "（软）" in d else "❌"
            lines.append(f"    {mark} {d}")
        hard = [d for d in defects if "（软）" not in d]
        if hard:
            lines.append("  ⚠️ 七维绿但存在硬缺陷，判为「假通过」，须回步骤 3 重铺该角度")
        else:
            lines.append("  △ 仅软缺陷，单条不阻断；但 5 条全部缺自利害时须至少改 2 条把读者拉进现场")
    else:
        lines.append("  结构缺陷：无")
    return "\n".join(lines)


# ----------------------------------------------------------------------------
# 内置断言（必须能失败）
#   旧文 4 标题：2 篇标题够格应 PASS（监控、校长），2 篇标题弱应 FAIL（她、扎心）
#   旧文 4 时间：2 个在窗口应 PASS（她12:04、监控20:02），2 个在低活时段应 FAIL（扎心15:06、校长10:04）
# ----------------------------------------------------------------------------
TITLE_CASES = [
    # (标题, 期望 verdict, 说明)
    ("她没转一分钱，26万6天被搬空，竟是凌晨3点把他关了", False, "孤立人称+否定开篇，唤醒不足"),
    ("扎心了：你一顿饭100元，是多少人的月度奢侈？", False, "软情感词开篇，唤醒不足"),
    ("监控拍下离奇一幕：邻居装摄像头对准他家，转头把她打了两次", True, "画面指代+离奇后果，够格"),
    ("校长骗捐塌房！借残障儿童卖惨募捐，27万建的新浴室上锁", True, "骗捐/塌房强唤醒，够格"),
]
TIME_CASES = [
    # (hhmm, 期望 ok, 说明)
    ("12:04", True, "她·午间窗口内"),
    ("20:02", True, "监控·晚高峰窗口内"),
    ("15:06", False, "扎心·下午低活时段，不在三大窗口"),
    ("10:04", False, "校长·上午低活时段，错过早通勤"),
]
POSITIVE_TITLE = "监控实拍凌晨3点，他把26万转给陌生女人，6天后家被搬空"

# ----------------------------------------------------------------------------
# 结构缺陷回测（2026-11-19 新增，断言必须能红）
#   这 5 条是真实发布过的标题，实测 CTR 0%~5.7%，旧闸门全部判 PASS。
#   新结构闸必须以它们为负样本：每条至少命中 1 个缺陷，否则说明缺陷词表写错了。
#   数据来源：头条号创作后台截图 2026-11-19（展现/阅读原值见注释）
# ----------------------------------------------------------------------------
DEFECT_CASES = [
    # (标题, 实测展现, 实测阅读)
    ("竟拿钝器割8楼工人安全绳，5楼住户被监控拍下，钢丝全断了", 861, 49),
    ("坑惨了！夫妻双亡工亡认定竟被踢，她连1件工服都拿不到", 313, 0),
    ("刑拘了！29岁女子薅盒马400多单1分没花，仅退款竟当了解压", 363, 0),
    ("竟在登机口抛4枚硬币祈福！全机白等58分钟，大妈被行拘5日", 626, 6),
    ("停车9分钟竟被罚50？跑单10年的他急了，交警反转", 904, 4),
]
# 角度全同负样本：5 条同一角度，批量校验必须判 RED
SAME_ANGLE_CASES = [
    "他竟然把工人的安全绳割断了，结局太意外",
    "竟然有人登机口抛硬币，航班白等58分钟",
    "竟有人薅盒马400多单，一分钱没花",
    "停车9分钟竟被罚50，他当场急了",
    "夫妻双亡竟被认定不算工亡，结局太意外",
]

# 长度判据样本（2026-11-20）：(标题, 期望档位, 期望 ok_len)
# 覆盖三个边界：ideal（26-30）/ over（>30 须 FAIL）/ too_short（≤20 须 WARN）
LENGTH_CASES = [
    ("坑！车主撞上200多次没赔过？居然是他用胶带缠车头挣走19万", "ideal", True),
    ("居然！老板娘17分钟里3次钻罐，丈夫和司机跟着下去也全没上来", "ideal", True),
    ("坑！你扫码付款的8块3毛7里，1.52元消费税竟占了整整三成", "ideal", True),
    ("坑！车主撞上200多次从没赔过，居然是他用胶带缠车头挣走19万块", "over", False),
    ("刑拘！他撞了200多次", "too_short", True),
]

# 全短批负样本（2026-11-20）：5 条都写 ≤20 字交差，批量须判 RED
SHORT_ALL_CASES = [
    "刑拘！他撞了200多次",
    "坑！油价又降了5毛",
    "傻眼！她钻罐3次",
    "居然！油价跌了",
    "蹊跷！他也没上来",
]


def self_test():
    ok = True
    lines = []
    lines.append("=" * 62)
    lines.append("ctr_gate self-test（断言必须能红：标题弱判FAIL、够格判PASS、低活时段判FAIL）")
    lines.append("=" * 62)
    for t, expect_verdict, note in TITLE_CASES:
        r = score_title(t)
        passed = (r["verdict"] == expect_verdict)
        ok = ok and passed
        tag = "PASS" if passed else "RED "
        lines.append(f"[{tag}] 标题{'应' + ('FAIL' if not expect_verdict else 'PASS')} | {note}")
        lines.append(f"        {r['title'][:16]}...  实测对应旧文 CTR 见截图")
        lines.append(f"        闸门={'PASS' if r['verdict'] else 'FAIL'}  期望={'PASS' if expect_verdict else 'FAIL'}  总分 {r['total']}/35")
    for hhmm, expect_ok, note in TIME_CASES:
        got = check_publish_window(hhmm)
        passed = (got[0] == expect_ok)
        ok = ok and passed
        tag = "PASS" if passed else "RED "
        lines.append(f"[{tag}] 时间{hhmm}{'应' + ('FAIL' if not expect_ok else 'PASS')} | {note}")
        lines.append(f"        闸门窗口={'在' if got[0] else '不在'}[{got[1]}]  期望={'在' if expect_ok else '不在'}")
    rp = score_title(POSITIVE_TITLE)
    passed = rp["verdict"]
    ok = ok and passed
    lines.append(f"[{'PASS' if passed else 'RED '}] 正样本强标题应PASS | {POSITIVE_TITLE[:16]}...")
    lines.append(f"        闸门={'PASS' if rp['verdict'] else 'FAIL'}  总分 {rp['total']}/35")

    # 新：结构缺陷回测（5 条实测失败标题，每条须命中至少 1 个缺陷）
    lines.append("-" * 62)
    lines.append("结构缺陷回测（实测 CTR 0%~5.7%，旧闸门全 PASS，新闸须判缺陷）")
    for t, imp, read in DEFECT_CASES:
        ctr = round(read / imp * 100, 2) if imp else 0
        d = check_defects(t)
        hit = len(d) > 0
        ok = ok and hit
        tag = "PASS" if hit else "RED "
        lines.append(f"[{tag}] 实测CTR {ctr}% ({read}/{imp}) | 命中缺陷 {len(d)} 项")
        lines.append(f"        {t[:24]}...")
        for x in d:
            lines.append(f"          ❌ {x}")
        if not hit:
            lines.append("          RED：该标题实测 0 点击却查不出缺陷，缺陷词表需补")

    # 新：角度全同负样本（批量校验须判 RED）
    ok_batch, _ = score_batch(SAME_ANGLE_CASES)
    ok = ok and (not ok_batch)
    lines.append(f"[{'PASS' if not ok_batch else 'RED '}] 角度全同负样本应判RED | 5 条同角度")
    if ok_batch:
        lines.append("          RED：同角度 5 条却判通过，角度识别需修")

    # 新：长度目标（2026-11-20 新增，双向断言，必须能红）
    #   正样本：26-30 字应判 ideal；负样本 A：超 30 字应判 FAIL；负样本 B：≤20 字应判 WARN
    for t, want_band, want_ok in LENGTH_CASES:
        n, ok_len, band = length_info(t)
        good = (band == want_band) and (ok_len == want_ok)
        ok = ok and good
        lines.append(f"[{'PASS' if good else 'RED '}] 长度判据 {n}字→{band}（期望 {want_band}，ok_len={want_ok}）")
        if not good:
            lines.append(f"          RED：{t[:26]}… 实得 {band}/{ok_len}，长度口径写错")

    # 全短批负样本：5 条都 ≤20 字，批量须判 RED（证明「写短交差」会被拦）
    ok_short, _ = score_batch(SHORT_ALL_CASES)
    ok = ok and (not ok_short)
    lines.append(f"[{'PASS' if not ok_short else 'RED '}] 全短标题负样本应判RED | 5 条均未逼近目标")
    if ok_short:
        lines.append("          RED：5 条全短却判通过，长度目标约束未生效")

    lines.append("=" * 62)
    lines.append(f"ALL_PASS = {ok}")
    # 2026-11-21 修：原代码无条件打印 RED 提示行，导致 ALL_PASS=True 与
    # 「RED=断言失败」同时出现，读起来像自检失败。改为只在失败时打印。
    if not ok:
        lines.append("RED=断言失败：闸门误判。标题误判太松/太紧，或时间窗判据错，须校准词表。")
    print("\n".join(lines))
    return ok


def main(argv):
    if "--self-test" in argv:
        sys.exit(0 if self_test() else 1)
    if "--publish" in argv:
        hhmm = argv[argv.index("--publish") + 1]
        ok, window, note = check_publish_window(hhmm)
        print(f"发布时间 {hhmm}：{'✅ 命中' if ok else '❌ 不在'}[{window}]  {note}")
        sys.exit(0 if ok else 1)
    if "--cover" in argv:
        print("封面-标题协同 4 项（逐项打勾后才可发布）：")
        for i, item in enumerate(cover_checklist(), 1):
            print(f"  [{i}] {item}")
        if "--title" in argv:
            print(f"\n待匹配标题：{argv[argv.index('--title') + 1]}")
        sys.exit(0)
    titles = [a for a in argv if not a.startswith("--")]
    if not titles:
        print(__doc__)
        sys.exit(0)
    # 批量结构校验：传入 2 条以上时自动跑，结果附在单条报告之后
    batch_ok = None
    if len(titles) >= 2:
        batch_ok, batch_lines = score_batch(titles)
        print("\n".join(batch_lines))
        print()
    for t in titles:
        print(fmt_report(score_title(t)))
        print()
    if batch_ok is False:
        sys.exit(1)


if __name__ == "__main__":
    main(sys.argv[1:])
