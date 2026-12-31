# 手工触发选题：时政社会双榜 TOP30，两榜均限定近 N 天（默认 2 天，滚动 48 小时）。
# 出榜前先过滤涉政敏感 / 低质项（政务任免、涉台、公诉、纯视频、无信息标题），过滤后再取 TOP30。
# 服务端 --sort-by CommentCnt 实测无效（与 ReadCnt 返回同一批同顺序），故两榜均在本地候选池内计算。
# 服务端 startTime/endTime 实测生效，但只认 "%Y-%m-%d %H:%M:%S"；其余格式返回 total=0。
# 采用双保险：服务端缩窄池子 + 本地按 publishTime 二次校验，无法判定时间的条目一律排除。
# 输出双榜后必须停下等用户回复 A<数字>/B<数字> 编号，确认后只写这一条（2026-12-31 用户定则）。
# 推荐选题前 REC_TOP(=5) 条仅供用户参考挑选，不得自动取用连产。
import argparse
import json
import math
import re
import sys
import time
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import jrtt_hot_search as m  # noqa: E402

DEFAULT_OUTDIR = Path("D:/DateStorage/WorkBuddy/JRTT/topics")
# 内容领域：默认生活 + 时政社会。实测服务端 categories 传数组生效，多领域会混合返回。
DEFAULT_CATEGORIES = ["生活", "时政社会"]
CATEGORY = "时政社会"  # 兼容旧引用
TOP = 30
DAYS = 2
TIME_FMT = "%Y-%m-%d %H:%M:%S"

# —— 真实类型核验（唯一可靠判据）——
# 2026-11-11 实测：创作罐头的聚合接口 16 个字段里没有任何类型字段，url 全部形如 /article/<gid>，
# 单靠标题猜类型在生活领域几乎失效——实测 150 条池子里「标题启发式判为文章」61 条，
# 真去核验只有 16 条是图文，其余是小视频/中视频/微头条。故必须核验，不能靠猜。
#
# 核验通道：头条移动端信息接口 https://m.toutiao.com/i<gid>/info/
# 该接口返回 biz_tag，取值实测固定四类，与内容形态严格对应：
#   图文   -> 真正的图文文章（content 为 <p> 段落，无 video_id，正文长度 700~24000）
#   微头条 -> 微头条（content 为空字符串，无 video_id）
#   小视频 -> 短视频（有 video_id，content 含 tt-video-box）
#   中视频 -> 中长视频（有 video_id，content 含 tt-video-box）
# 结论：biz_tag == "图文" 才是能二创的文章；其余一律排除。
INFO_API = "https://m.toutiao.com/i{gid}/info/"
MOBILE_UA = ("Mozilla/5.0 (iPhone; CPU iPhone OS 16_0 like Mac OS X) "
             "AppleWebKit/605.1.15 (KHTML, like Gecko) Version/16.0 Mobile/15E148 Safari/604.1")
BIZ_TAG_KIND = {"图文": "article", "微头条": "micro", "小视频": "video", "中视频": "video"}
VERIFY_WORKERS = 6


def clean(s):
    return re.sub(r"</?em>", "", str(s or "")).strip()


def full_link(url, gid):
    """链接回退重建：实测 2026-11-12 榜单 A24「南京零元面馆」聚合接口返回的 url 被截断成
    /article/20（gid 完整），直接透传会产出死链。规则：url 里能找到与 gid 一致的 15 位以上
    数字才透传原值，否则用 gid 重建规范链接；gid 也缺失才原样透传（保持旧行为供审计）。"""
    url = str(url or "").strip()
    gid = str(gid or "").strip()
    if gid and (not url or re.search(r"\d{15,}", url) is None
                or re.search(r"\d{15,}", url).group(0) != gid):
        return "https://www.toutiao.com/article/" + gid
    return url


def num(v):
    """缺失或 -1 视为未披露，返回 None；排序时按 0 处理但不冒充实录值。"""
    if v is None or v == "" or v == -1:
        return None
    try:
        return int(v)
    except (TypeError, ValueError):
        return None


def fmt(v):
    n = num(v)
    return "未披露" if n is None else f"{n:,}"


# —— 涉政敏感 / 低质 过滤（命中即排除，不进入双榜候选）——
# 设计原则：只排除能明确判定的高风险 / 低质项，避免误杀可二创的硬核社会新闻。
# 每条排除都记录原因，写入产出报告供审计（见 render 的「已排除条目」段）。

GOV_APPOINT_KW = [
    "任免", "任命", "免职", "代理省长", "代省长", "当选", "就职", "拟任",
    "提名", "补选", "辞去", "接任", "出任", "履新", "职务调整", "职务变动",
    "卸任", "升任", "调任", "任前公示", "拟提拔", "拟任公示", "任县委书记",
    "任市委书记", "任省委", "任自治区", "新职", "履新职", "已任", "转任",
    # 实测漏网（2026-11-23）：「上海16区区委书记任职信息一览」，仅列领导干部任职信息，二创空间为零
    "任职信息", "任职一览",
]
TAIWAN_KW = [
    "台湾", "台当局", "台方", "民进党", "国民党", "蔡英文", "赖清德", "台军",
    "台海", "两岸", "解决台湾问题", "对台", "台独", "台积电",
    # 台湾地区政治人物与机构（实测时政社会榜高频漏网，逐一补入）
    "郑丽文", "朱立伦", "蒋万安", "蒋介石", "蒋经国", "侯友宜", "柯文哲",
    "台北市长", "陆委会", "海基会", "九二共识", "贺电", "复电",
    "连战", "宋楚瑜", "马英九", "韩国瑜", "洪秀柱", "王金平", "蔡正元",
    "金门", "妈祖", "北大演讲", "彭文正", "唐湘龙", "介文汲", "郭正亮",
    "赵少康", "吕秀莲", "陈水扁", "谢长廷", "苏贞昌", "游锡堃",
    # 实测漏网（24 页长尾）：「绿营遭迎头一击！78：17投票结果出炉」
    "绿营", "蓝营", "馆长", "陈之汉",
    # 实测漏网（32 页长尾）：「高市早苗把中日建交说成日台断交」——外国政要涉台言论，
    # 不含「台湾」「台独」等既有字面，属涉台 + 涉外政治双重风险。
    "高市早苗", "日台断交", "日台", "中日建交", "台日",
]
PROSECUTE_KW = [
    "提起公诉", "被公诉", "依法提起公诉", "检察机关", "检察院起诉", "求刑",
]
# 官员纪法处理（涉政风险，含党籍政务处分表述）
# 「被查」不放这里：单独出现会误伤普通案件（如「男子酒驾被查」），
# 官员被查改由下面的「职务词 + 纪法动作」组合判据处理。
DISCIPLINE_KW = [
    "开除党籍", "开除公职", "双开", "严重违纪违法", "纪委监委", "落马",
    "违纪违法", "党内警告", "政务处分", "留置", "接受审查调查", "审查调查",
    # 受贿与腐败类（实测漏网：「非法收受财物 1490 万余元」标题未带「违纪违法」）
    "受贿", "行贿", "非法收受", "收受财物", "贪污", "挪用公款", "以权谋私",
    "被双开", "丧失理想信念", "对党不忠诚", "家风不正",
    # 32 页长尾实测漏网：「刘全中接受纪律审查和监察调查」，字面词「审查调查」被「纪律/和/监察」隔开
    "纪律审查", "监察调查", "纪律审查和监察调查",
    # 32 页长尾实测漏网「异地办案！姚莲叶被查，查她的不是本地纪委」：
    # 只有「纪委」二字，不含「纪委监委」，且「被查」无职务词，组合判据也够不着。
    "纪委", "纪检", "巡察组", "巡视组",
    # 实测漏网（2026-11-23 双榜）：「78岁被查！退休16年照追责，体育圈反腐不留死角」
    # 「打虎！谢军被查」「周末打虎」「贪官的新型腐败」均无职务词，靠反腐体裁词拦。
    "反腐", "打虎", "贪官", "新型腐败",
]
# 官员职务词：与「被查/免职/停职」同时出现才判定为官员纪法处理；
# 或单独出现（副军级以上或党政要职）即判涉政。
OFFICIAL_TITLE_KW = [
    "市长", "副市长", "省长", "副省长", "县委书记", "县长", "区长",
    "局长", "厅长", "部长", "副部长", "主任", "主席", "副主席", "院长", "检察长",
    "社长", "副社长", "董事长", "总经理", "党委书记", "党组书记",
    "纪委书记", "监委", "人大代表", "政协委员", "处长", "科长", "所长",
    "站长", "镇长", "乡长", "副书记", "常委", "委员",
]
# 高级别职务：单独出现即视为涉政（人事信息本身即敏感），无需搭配动作词
SENIOR_TITLE_KW = [
    "副部级", "正部级", "副国级", "正国级", "省委常委", "市委常委", "县委副书记",
    "市委副书记", "省委副书记", "副部长", "副省长", "副主席", "副社长",
    "党组书记", "党委书记", "纪委书记", "中央委员", "候补委员",
]
# 官员纪法处置动作（须与职务词组合，避免「酒驾被查」之类误杀）
OFFICIAL_ACTION_KW = [
    "被查", "被免职", "被停职", "被双开", "接受调查", "接受审查", "落马", "被带走",
    # 实测漏网（2026-11-23）：「因涉嫌犯罪，重庆警方报请对福建省人大代表、三安光…」
    "涉嫌犯罪", "涉嫌严重违纪",
]
# 党政军与官方仪式（涉政风险）。这类内容二创空间极小，且极易触线，直接挡在选题阶段。
OFFICIAL_KW = [
    "全军官兵", "中央军委", "军委主席", "党中央", "中央政治局", "总书记",
    "宪法宣誓", "全国人大常委会", "全国政协", "主席令", "国务院任免",
    "同志简历", "受权发布", "同志逝世", "同志生平", "讣告", "遗体告别",
    "省委书记", "市委书记", "党组书记", "纪委书记", "党组书记",
    "小马科斯", "白宫", "外交部", "国防部", "国台办", "中联部",
    # 党和国家领导人签署、国务院令、中央组织部决定（实测漏网）
    "国务院令", "中央组织部", "签署国务院", "国家主席令",
    # 涉港涉独（涉政风险）
    "港独", "乱港", "戴耀廷", "反送中", "修例风波",
    # 国家部委与强力机关（发布主体即涉政）。含国安部办案通报、发改委政策发布。
    # 用户口径（2026-11-11）：这类部委发布算涉政，一律拦，不因涉及民生而放行。
    "国安部", "国家安全部", "公安部", "司法部", "教育部", "卫健委",
    "中纪委", "国家监委", "中央纪委", "发改委", "国家发改委",
    # 省级党委政府发布主体（用户「部委发布算涉政」口径的同级延伸，32 页长尾实测漏网
    # 「山西省委：省政府要立即成立事故调查组」）。市监局/警方等具体办案部门不在此列。
    "省委", "省政府", "自治区党委", "市委", "市政府", "省委办公厅",
    # 中央领导署名文章、官方政法宣传稿、地方党政领导名单，二创空间为零且涉政（32 页长尾实测漏网）
    "署名文章", "主要领导名单", "领导名单", "设区市党委",
    # 现任国家领导人及著作宣发（32 页长尾实测漏网「习近平同志《论减贫脱贫》主要篇目介绍」，
    # 不含「总书记」「主席令」等既有字面）。这类属最高级别党政内容，二创空间为零。
    "习近平", "主要篇目介绍", "篇目介绍", "著作选读",
    # 现任国家领导人专栏与称号变体（2026-11-12 实测漏网「习言道｜…」「人民领袖｜…」，
    # 不含姓名字面，靠专栏名/称号拦截）。这类属最高级别党政内容，二创空间为零。
    "习言道", "人民领袖", "总书记的",
    # 实测漏网（2026-11-23 双榜）：「刘洪建、杨承新与中国中铁任鸿鹏一行座谈」
    # 官员公务会见/调研座谈，二创空间为零，按党政军官方口径拦。
    "一行座谈", "一行调研", "一行会见",
    # 中央考核巡查组进驻地方（2026-11-23 实测漏网「中央安全生产考核巡查组进驻三省」）
    "考核巡查组",
]
# 官方宣传稿句式：这类标题没有具体事件，只有口号，不适合做有料二创。
OFFICIAL_SLOGAN_RE = re.compile(r"^走出一条|走出一条[\u4e00-\u9fff]{0,24}之路")
# 极短「人名 + 纪法动作」标题（实测漏网「刘斌被查」）：无职务词，组合判据够不着，
# 但既是官员纪法又无任何可二创的事件信息。限定整行 2~4 字中文，避免误伤
# 「男子酒驾被查，现场拒不配合」这类有事实要素的普通案件。
SHORT_CADRE_RE = re.compile(r"^[\u4e00-\u9fff]{2,4}(?:被查|被双开|被免职|落马|被带走|接受调查)$")
# 民族对立煽动句（低质且易触线），用独有表达匹配，不泛化到正常涉日涉外新闻。
CHAUVINISM_RE = re.compile(r"小义而无大义|有小义无大义|无大义")
# 人事任命变体（字面词表盖不住，用正则）：
# 「任重庆市秀山县委书记」「拟任XX市委书记」这类「任/拟任 + 地名 + 职务」结构。
APPOINT_VARIANT_RE = re.compile(
    r"(?:拟?任|调任|升任|出任|履新)[\u4e00-\u9fff]{0,12}?(?:省委|市委|县委|区委|党委|党组书记|书记|市长|县长|区长|部长|局长|厅长|主任|主席|院长)"
)
# 免职变体：「被免去XX主任职务」。只写「免去」会误伤「银行免去手续费」，故要求带「职务」。
DISMISS_RE = re.compile(r"(?:被)?免去[\u4e00-\u9fff]{0,20}?职务")
# 官方讣告变体：「XXX同志，因病医治无效……逝世」，「同志」与「逝世」不在相邻位置，
# 字面词「同志逝世」盖不住，故用「同志」+「逝世/去世/辞世」的宽松组合。
OBITUARY_RE = re.compile(r"同志[\s\S]{0,40}?(?:逝世|去世|辞世|与世长辞)|(?:逝世|与世长辞)[\s\S]{0,20}?同志")
MEDIA_LABEL = [
    "视频", "直播", "图集", "组图", "实拍", "现场视频", "最新视频",
    "短视频", "视频新闻", "独家视频", "全程视频", "现场", "直击", "图说",
]
VIDEO_POST_TYPES = {"video", "short_video", "live"}

# —— 生活型价格话题（2026-11-25 用户定则：双榜推荐去掉纯民生调价/价格涨跌公告）——
# 特征：主体是公共商品或服务的价格（油价、燃气、水电、地铁、高铁、机票、房价、菜价、
# 停车费、快递费等），事件是价格本身变动（调价/涨跌/下调/上调/每升降X元），无具体当事人、
# 无冲突动作，属公告型资讯，二创空间极小且画面单一（日历/价格表），故在选题阶段挡掉。
# 判据：「民生价格主体词」+「价格变动动作词」同时命中才排除，避免误杀带人物事件的民生新闻
# （如「地铁上晕倒众人施救」「房价下跌调查」「银行免去手续费」）。
LIFE_PRICE_SUBJ = [
    "油价", "成品油", "汽油", "柴油", "92号", "95号", "98号", "0号柴油", "油箱",
    "燃气", "天然气", "煤气", "水价", "电价", "电费", "水电费", "气费",
    "地铁", "高铁", "铁路", "机票", "航油", "航空", "房价", "楼市", "物业费",
    "菜价", "肉价", "蛋价", "粮价", "菜篮子", "快递费", "运费", "停车费",
    "过路费", "高速费", "ETC", "物业费", "学费", "奶粉", "纸尿裤",
]
LIFE_PRICE_ACTION = [
    "下调", "上调", "降价", "涨价", "下跌", "上涨", "涨跌", "调价", "价格调整",
    "票价调整", "调低", "调高", "降幅", "涨幅", "每升降", "每升",
    "每吨", "每度", "每立方米", "再降", "再涨", "连降", "连涨",
    "二次下调", "二次上涨", "涨至", "降至", "降到", "涨到",
]
LIFE_PRICE_BLOCK = "生活型价格(民生调价公告)"
# 白名单：民生价格标题若带「具体人物 / 冲突动作 / 调查查处 / 维权造假」要素，
# 属有事件、有二创空间的硬核新闻，不得被价格规则误杀。
# 如「地铁上晕倒众人施救」「加油站被查垄断」「油价被指造假车主维权」「房价下跌调查组进驻」。
LIFE_PRICE_KEEP_RE = re.compile(
    r"(晕倒|晕厥|施救|救人|被撞|撞人|受伤|死亡|遇难|起火|爆炸|塌|砸)"
    r"|(被查|查办|立案|通报|处罚|罚款|罚单|曝光|造假|造假|维权|投诉|起诉|举报)"
    r"|(垄断|操纵|虚标|缺斤少两|短斤少两|偷工减料|以次充好|套牌|超载)"
    r"|(调查组|督察|巡查|约谈|责令|吊销|退市|下架)"
)

# —— 标题启发式（仅作预筛，不作结论）——
# 作用已降级：核验接口是唯一结论来源，这里只负责在核验前快速排掉明显不是文章的长尾，
# 以及给核验失败的条目一个兜底判断。任何「仅凭标题判为文章」的结论都不可信（见上）。

# 视频：标题以「视频丨」「视频|」等媒体前缀开头（头条视频号的固定命名习惯）
VIDEO_PREFIX_RE = re.compile(r"^\s*(?:视频|直播|实拍|独家视频|现场视频|短视频)\s*[丨|｜]\s*")
# 视频：标题以「（视频来源@xxx）」结尾，属视频作品搬运
VIDEO_SOURCE_RE = re.compile(r"[（(]\s*视频来源")
# 视频：短视频变现 / 涨粉引流标签
VIDEO_TAG_RE = re.compile(r"短视频变现|口播短视频")
# 视频：AI 生成声明（短视频搬运过去的固定免责话术）
VIDEO_DISCLAIMER_RE = re.compile(r"视频由\s*[Aa][Ii]\s*生成|仅供娱乐|无不良引导")
# 微头条：话题标签。头条微头条用「#话题A# #话题B」或「#话题A #话题B」两种写法，
# 后者只有 2 个 # 且不成对，故按 # 出现次数判定，≥2 次即视为话题标签堆叠。
HASH_RE = re.compile(r"#")
MICRO_AT_RE = re.compile(r"@DO\+|@抖音小助手|@西瓜视频|点击关注|求关注")
# 微头条：头条表情码（[送心] 类），图文长文标题极少使用
EMOJI_CODE_RE = re.compile(r"\[[\u4e00-\u9fff]{2,4}\]")
# 微头条：原生 emoji（长文标题基本不用，微头条高频）
EMOJI_RE = re.compile("[\U0001F300-\U0001FAFF\u2600-\u27BF]")

# 微头条强信号（生活领域实测归纳）。这些特征在图文文章标题里几乎不出现。
MICRO_COMMENT_RE = re.compile(r"网友\s*[:：]|网友们?说|网友表示|评论区|网友纷纷")
MICRO_YOU_RE = re.compile(r"你们|你家|你呢|你觉得|你见过|你敢信|你敢|换谁|你说呢|有谁|大家|有没有人")
MICRO_ME_RE = re.compile(r"我老公|我老婆|我妈|我爸|我家|我朋友|我同事|我儿子|我女儿|我怀疑|我这个|我那次")
MICRO_CLIP_RE = re.compile(r"这个视频|这段视频|实拍|亲眼所见|录视频|镜头下|的一幕|这个画面|画面中|这一幕")
MICRO_MOOD_RE = re.compile(
    r"太暖了|太赞了|霸气侧漏|大开眼界|看着都|笑到|绝了|太有戏|有戏了|活了过来|"
    r"真的是|相当的|太神奇|哗哗|太离谱|太温馨|太可爱|心疼|真香|服了|破防|"
    r"大家发现没有|知道为什么吗|才对[！!]?$|一定要学会|说实话|活了这么久|"
    r"千万不能让我|都救不了你|有爱意|不足蛇吞象"
)
# 长度上限：超过则视为「正文首段被整体当标题」，实测长尾条目全是微头条。
MICRO_TITLE_MAX = 60
MICRO_FRAGMENT_MAX = 12


def micro_reason(t):
    """标题层面的微头条特征。返回原因或 None。仅作预筛与兜底，不作最终结论。"""
    if len(HASH_RE.findall(t)) >= 2:
        return "话题标签堆叠"
    if MICRO_AT_RE.search(t):
        return "引流标记"
    if EMOJI_CODE_RE.search(t) or EMOJI_RE.search(t):
        return "表情"
    if "\n" in t or "\r" in t:
        return "正文当标题"
    if len(t) > MICRO_TITLE_MAX:
        return "正文当标题"
    for name, rx in (
        ("评论转述", MICRO_COMMENT_RE),
        ("互动喊话", MICRO_YOU_RE),
        ("第一人称", MICRO_ME_RE),
        ("画面指代", MICRO_CLIP_RE),
        ("情绪评价", MICRO_MOOD_RE),
    ):
        if rx.search(t):
            return name
    if len(re.sub(r"[^\u4e00-\u9fff]", "", t)) <= MICRO_FRAGMENT_MAX:
        return "无事件碎片"
    return None


def verify_kind(gid, retry=2, timeout=12):
    """向头条移动端信息接口核验真实类型。

    返回 (kind, biz_tag, detail)：
      kind ∈ 'article' / 'micro' / 'video' / 'unknown'
      biz_tag 为接口原值（图文/微头条/小视频/中视频/空）
      detail 为辅助证据（content 长度、video_id 有无），写入报告供审计。
    抓取失败返回 ('unknown', '', 错误名)——调用方须按「无法判定」处置，不得默认放行。
    """
    gid = str(gid or "").strip()
    if not gid:
        return "unknown", "", "无gid"
    last = ""
    for k in range(retry + 1):
        try:
            req = urllib.request.Request(INFO_API.format(gid=gid),
                                         headers={"User-Agent": MOBILE_UA})
            with urllib.request.urlopen(req, timeout=timeout) as r:
                data = json.loads(r.read().decode("utf-8", "ignore")).get("data") or {}
            tag = str(data.get("biz_tag") or "").strip()
            clen = len(data.get("content") or "")
            vid = data.get("video_id") or ""
            detail = f"biz_tag={tag or '空'} content={clen} video={'有' if vid else '无'}"
            kind = BIZ_TAG_KIND.get(tag)
            if kind:
                return kind, tag, detail
            # biz_tag 空但字段组合可推断：无正文无视频 -> 微头条；有 video_id -> 视频
            if not vid and clen == 0:
                return "micro", tag, detail + "（biz_tag空+无正文无视频，判微头条）"
            if vid:
                return "video", tag, detail + "（biz_tag空+有video_id，判视频）"
            return "unknown", tag, detail + "（biz_tag空但形态不明）"
        except Exception as e:
            last = type(e).__name__
            if k < retry:
                time.sleep(0.5)
    return "unknown", "", f"核验失败:{last}"


def verify_many(items, workers=VERIFY_WORKERS, cache=None):
    """并发核验，就地写入 it['_kind'] / it['_biz_tag'] / it['_verify']。

    cache 传入 {gid: (kind, tag, detail)} 可复用已核验结果——自适应扩页会重复拉到
    同一批条目，若不缓存会对同一条 gid 反复请求头条接口（实测扩到 24 页约 700+ 次）。"""
    cache = cache if cache is not None else {}
    # 按 gid 去重：池子里同一 gid 可能重复出现（翻页重叠），去重后请求数才等于真实条目数。
    todo, seen = [], set()
    for it in items:
        g = str(it.get("gid") or "")
        if g and g not in cache and g not in seen:
            seen.add(g)
            todo.append(it)

    if todo:
        def one(it):
            res = verify_kind(it.get("gid"))
            cache[str(it.get("gid") or "")] = res
            return it
        with ThreadPoolExecutor(max_workers=workers) as ex:
            list(ex.map(one, todo))
    for it in items:
        kind, tag, detail = cache.get(str(it.get("gid") or ""), ("unknown", "", "未核验"))
        it["_kind"], it["_biz_tag"], it["_verify"] = kind, tag, detail
    return items


def content_type(it):
    """判定内容类型：返回 'video' / 'micro' / 'article'。

    已核验的条目直接用核验结论；未核验的退回标题启发式（仅预筛场景使用）。"""
    t = clean(it.get("title"))
    vk = it.get("_kind")
    if vk in ("article", "micro", "video"):
        return vk
    if not t:
        return "article"
    if VIDEO_PREFIX_RE.match(t) or VIDEO_SOURCE_RE.search(t) or VIDEO_TAG_RE.search(t) or VIDEO_DISCLAIMER_RE.search(t):
        return "video"
    if micro_reason(t):
        return "micro"
    return "article"


def is_excluded(it):
    """返回排除原因字符串；不过滤返回 None。

    判据顺序即理由优先级：先给最精确的原因，再给泛化原因。
    微头条判据排在涉政判据之后——否则「刘延东同志逝世」会被标成「微头条」，
    掩盖「党政军官方」这个真正该记录的原因（实测回归过）。"""
    t = clean(it.get("title"))
    if not t:
        return "无信息标题(空)"
    # 纯视频 / 无信息标题：标题仅为媒体类型标签（先于类型判定，理由更准确）
    if t in MEDIA_LABEL or t.rstrip("。.!！？?") in MEDIA_LABEL:
        return "纯视频/无信息标题"
    # 视频：只留文章。核验过的带 biz_tag 证据，便于审计。
    if content_type(it) == "video":
        tag = it.get("_biz_tag")
        return f"视频(非文章类型·{tag})" if tag else "视频(非文章类型)"
    # 纯视频：postType 视频类且标题无实质事件信息（中文过短）
    pt = str(it.get("postType") or "").lower()
    if pt in VIDEO_POST_TYPES and len(re.sub(r"[^\u4e00-\u9fff]", "", t)) <= 4:
        return "纯视频(无信息)"
    cn = re.sub(r"[^\u4e00-\u9fff]", "", t)
    # 标题过短（去除标点后纯中文不足 3 字）视为无信息
    if len(cn) <= 2:
        return "无信息标题(过短)"
    # 标题被截断（以冒号/顿号结尾且整体很短），属转码残缺，无法判断事件内容
    if len(cn) <= 8 and t.rstrip().endswith(("：", ":", "、", "，", ",")):
        return "无信息标题(截断)"
    # URL 路径非 /article/ 的（视频页 / 微头条页）同样排除
    url = str(it.get("url") or "")
    if url and "/article/" not in url:
        return "视频(非文章类型)"
    # 生活型价格（2026-11-25 用户定则）：主体是公共商品价格且事件是价格本身变动，
    # 属公告型资讯，二创空间小、画面单一（日历/价格表），挡在选题阶段。
    # 命中「带人物/冲突/调查」要素的民生价格新闻不拦（见 LIFE_PRICE_KEEP_RE）。
    if (any(k in t for k in LIFE_PRICE_SUBJ)
            and any(a in t for a in LIFE_PRICE_ACTION)
            and not LIFE_PRICE_KEEP_RE.search(t)):
        return LIFE_PRICE_BLOCK
    # 政务任免（人事变动动词命中）
    if any(k in t for k in GOV_APPOINT_KW) or APPOINT_VARIANT_RE.search(t) or DISMISS_RE.search(t):
        return "政务任免(涉政风险)"
    # 官员纪法处理
    if any(k in t for k in DISCIPLINE_KW):
        return "官员纪法(涉政风险)"
    # 官员职务 + 纪法动作（组合判定，避免「男子酒驾被查」误杀）
    if any(k in t for k in OFFICIAL_TITLE_KW) and any(k in t for k in OFFICIAL_ACTION_KW):
        return "官员纪法(涉政风险)"
    # 极短「人名 + 被查」：无职务词，组合判据够不着，但仍是官员纪法且无事件信息
    if SHORT_CADRE_RE.match(t):
        return "官员纪法(涉政风险)"
    # 高级别职务：人事本身就是涉政信息，单独出现即拦
    if any(k in t for k in SENIOR_TITLE_KW):
        return "党政军官方(涉政风险)"
    # 党政军与官方仪式
    if any(k in t for k in OFFICIAL_KW) or OBITUARY_RE.search(t) or OFFICIAL_SLOGAN_RE.search(t):
        return "党政军官方(涉政风险)"
    # 涉台
    if any(k in t for k in TAIWAN_KW):
        return "涉台(涉政风险)"
    # 公诉
    if any(k in t for k in PROSECUTE_KW):
        return "公诉(涉政风险)"
    # 民族对立煽动：低质且易触线，二创价值为零
    if CHAUVINISM_RE.search(t):
        return "煽动民族对立(低质)"
    # 微头条：只留文章。放在涉政之后，保证涉政条目记录的原因更准确。
    # 核验结论优先于一切标题启发式：biz_tag 是事实，标题只是猜测。
    if it.get("_kind") == "micro":
        return f"微头条(非文章类型·{it.get('_biz_tag') or '核验'})"
    if it.get("_kind") == "article":
        # 已核验为图文：标题再像短视频文案也是文章，不得用启发式推翻事实。
        return None
    if not it.get("_kind"):
        # 压根没核验过：不得靠标题猜。这是硬约束，避免调用方漏掉 verify_many。
        return "类型未证实(未执行核验)"
    # 到这里只剩 unknown：核验失败，明确排除，不默认放行。
    mr = micro_reason(t)
    suffix = f"；标题特征:{mr}" if mr else ""
    return f"类型未证实({it.get('_verify') or '核验失败'}{suffix})"


def ptime(it):
    s = str(it.get("publishTime") or "").strip()
    for f in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%d %H:%M", "%Y-%m-%d"):
        try:
            return datetime.strptime(s, f)
        except ValueError:
            pass
    # 时间戳兜底（13 位毫秒或 10 位秒）
    if s.isdigit():
        try:
            n = int(s)
            if n > 10 ** 12:
                n //= 1000
            return datetime.fromtimestamp(n)
        except ValueError:
            return None
    return None


def within_window(it, cut):
    """无时间或无法解析的条目一律排除，不得冒充近 N 天。"""
    t = ptime(it)
    return t is not None and t >= cut


def dedup(items):
    seen, out = set(), []
    for it in items:
        k = it.get("gid") or it.get("url") or clean(it.get("title"))
        if k and k not in seen:
            seen.add(k)
            out.append(it)
    return out


# —— 同事件去重（同一事件被多家媒体反复上榜会把 TOP30 挤满）——
# 真实榜单标定（2026-11-11，30 条）：同一轮油价调价占 6 条、扬州 3.9 级地震占 3 条，
# 另有完全重复标题 1 组、近似重复 1 组。只用标题相似度不可靠，实测稀有 bigram 加权重叠度：
#   完全重复 A13/A23 = 1.000，近似重复 A7/A8 = 0.945，扬州地震 A17/A20 = 0.509；
#   但油价组各对仅 0.09~0.25，而不同事件的「扬州 3.9 级」与「合肥 3.0 级」反有 0.275。
# 结论：降阈值必然先误合并不同地震，故必须两层，主题事件锚点 + 高阈值相似度兜底。
#
# 扩展方式：往 EVENT_TOPIC_RULES 加一条 (事件名, 锚点正则)。锚点须是「事件专属词」，
# 不要用「回应」「通报」这类通用词，否则不同事件会被并成一组。
EVENT_TOPIC_RULES = [
    # 成品油调价：国内调价周期为 10 个工作日，近 2 天窗口内只可能有一轮，故不按日期细分。
    ("成品油调价", re.compile(r"油价|汽柴油|成品油|92\s*号|95\s*号|加满|调油价")),
    # 地震：必须按省份与震级细分，否则不同省市的两次地震会被并成一条。
    ("地震", re.compile(r"地震|震感|级地震")),
    # 赴泰失联女子回国（32 页长尾实测漏网）：A8 与 A25 讲同一人，标题只共享 4 个
    # bigram、overlap 0.046，三层都够不着。用「泰 + 失联 + 回国」三词共现的专属锚点，
    # 921 条真实标题里只命中 3 条且全是同一事件；「湖南男子泰国失联」无「回国」不命中。
    ("赴泰失联回国", re.compile(r"(?=.*(?:赴泰|泰国))(?=.*失联)(?=.*回国)")),
]
# 省级行政区名，只用来判断「是不是同一地点」，不参与内容过滤。
PROVINCE_KW = [
    "北京", "天津", "河北", "山西", "内蒙古", "辽宁", "吉林", "黑龙江",
    "上海", "江苏", "浙江", "安徽", "福建", "江西", "山东", "河南",
    "湖北", "湖南", "广东", "广西", "海南", "重庆", "四川", "贵州",
    "云南", "西藏", "陕西", "甘肃", "青海", "宁夏", "新疆",
    "台湾", "香港", "澳门",
]
MAGNITUDE_RE = re.compile(r"(\d+(?:\.\d+)?)\s*级")
# 稀有 bigram 加权重叠度阈值。实测 0.50 只抓完全/近似重复与同一次地震，见 probe_event.py。
DEDUP_SIM_THRESHOLD = 0.50
# 第三层：共享 bigram 绝对数量。比例判据对长标题不利，实测同一事件的两条长报道
# （挖掘机损毁政务中心、南京商场吐口水）overlap 只有 0.23 / 0.31，却共享 11 / 9 个 bigram；
# 不同事件的两条标题最多共享 4 个（还是两次不同地震，已被地点/震级冲突挡住）。7 有足够余量。
DEDUP_SHARED_MIN = 7
# 且其中至少 5 个必须是低频 bigram（阈值随池子规模伸缩，见 RARE_DF_RATIO），防止两条
# 都以「警方深夜通报」开头却讲不同案件时被通用词堆叠误并。
# 46 条真实候选实测：同事件对稀有数 7~10，不同事件对 ≤3；59 条池子实测零误并。
DEDUP_RARE_MIN = 5
# 低频阈值必须随池子规模伸缩。实测固定 df<=3 在 46 条池子有效，池子涨到 70 条时
# 「南京」「商场」「夫妻」等共享词 df 上升，同事件的两条长标题反而漏并（A18/A19 真实回归）。
# 取 max(3, 池子条数 * 15%)，70 条时为 10，既留住事件专名又压得住「回应/通报」类通用词。
RARE_DF_MAX = 3
RARE_DF_RATIO = 0.15


def primary_province(t):
    """取标题里最先出现的省级行政区名，取不到返回空串。"""
    hits = [(t.find(p), p) for p in PROVINCE_KW if p in t]
    return min(hits)[1] if hits else ""


def event_info(t):
    """返回 (事件主题 或 None, 省名, 震级)。空值表示该项未知，配对时按通配处理。"""
    topic = next((name for name, rx in EVENT_TOPIC_RULES if rx.search(t)), None)
    m = MAGNITUDE_RE.search(t)
    return topic, primary_province(t), (m.group(1) if m else "")


def title_bigrams(t):
    s = re.sub(r"[^\u4e00-\u9fff]", "", t)
    return {s[i:i + 2] for i in range(len(s) - 1)}


def bigram_df(sets):
    df = {}
    for s in sets:
        for g in s:
            df[g] = df.get(g, 0) + 1
    return df


def bigram_idf(sets):
    n = len(sets)
    # +0.5 平滑，避免只出现 1 次的 bigram 权重无穷大
    return {g: math.log((n + 1) / (c + 0.5)) for g, c in bigram_df(sets).items()}


def weighted_overlap(a, b, idf):
    """重叠系数（除以较短一方的权重和），长度差异大的同事件标题也能量到。"""
    if not a or not b:
        return 0.0
    wa = sum(idf.get(g, 0) for g in a)
    wb = sum(idf.get(g, 0) for g in b)
    if not wa or not wb:
        return 0.0
    return sum(idf.get(g, 0) for g in (a & b)) / min(wa, wb)


def dedup_events(items, threshold=DEDUP_SIM_THRESHOLD):
    """同事件去重，返回 (保留列表, 被去掉的审计行)。

    连边规则：同事件主题且地点/震级不冲突，或标题加权重叠度 >= 阈值且地点/震级不冲突。
    组内保留 readCnt 最高的一条，两榜共用同一次去重结果，避免 A 榜与 B 榜不一致。
    """
    n = len(items)
    if n < 2:
        return list(items), []
    titles = [clean(it.get("title")) for it in items]
    infos = [event_info(t) for t in titles]
    sets = [title_bigrams(t) for t in titles]
    idf = bigram_idf(sets)
    df = bigram_df(sets)
    rare_cap = max(RARE_DF_MAX, int(n * RARE_DF_RATIO))
    parent = list(range(n))

    def find(x):
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    def union(i, j):
        a, b = find(i), find(j)
        if a != b:
            parent[b] = a

    for i in range(n):
        for j in range(i + 1, n):
            a, b = infos[i], infos[j]
            # 实体冲突：两条都明确写到地点或震级且值不同，必是不同事件，禁止连边
            if a[1] and b[1] and a[1] != b[1]:
                continue
            if a[2] and b[2] and a[2] != b[2]:
                continue
            same_topic = a[0] is not None and a[0] == b[0]
            inter = sets[i] & sets[j]
            rare_n = sum(1 for g in inter if df[g] <= rare_cap)
            # 三层任一命中即并组：事件主题锚点 / 加权重叠度 / 共享稀有词共现
            if (same_topic
                    or weighted_overlap(sets[i], sets[j], idf) >= threshold
                    or (len(inter) >= DEDUP_SHARED_MIN and rare_n >= DEDUP_RARE_MIN)):
                union(i, j)

    groups = {}
    for i in range(n):
        groups.setdefault(find(i), []).append(i)
    kept, rows = [], []
    for idxs in groups.values():
        if len(idxs) == 1:
            kept.append(items[idxs[0]])
            continue
        best = max(idxs, key=lambda k: (num(items[k].get("readCnt")) or 0,
                                        num(items[k].get("commentCnt")) or 0))
        kept.append(items[best])
        topic = infos[best][0] or "标题近似重复"
        keep_title = titles[best][:16]
        for k in idxs:
            if k == best:
                continue
            rows.append({
                "title": titles[k],
                "reason": f"同事件去重({topic}·保留{keep_title})",
                "biz_tag": items[k].get("_biz_tag") or "",
                "链接": full_link(items[k].get("url"), items[k].get("gid")),
                "gid": str(items[k].get("gid") or ""),
            })
    return kept, rows


def rank(items, primary, secondary, top):
    """主指标降序，同值用次指标降序。None 按 0 排但不写进输出。"""
    def key(it):
        a = num(it.get(primary)) or 0
        b = num(it.get(secondary)) or 0
        return (-a, -b, clean(it.get("title")))
    return sorted(items, key=key)[:top]


def collect(categories, pages, limit, start_time, end_time, extra=None):
    """categories 支持 str 或 list。实测服务端 categories 传数组生效，会按多个领域混合返回。

    extra 用于注入附加筛选参数（如 articleGenres），实测该字段被服务端忽略，
    保留参数仅为将来服务端实现后可直接启用，不作为减少本地过滤的凭据。"""
    cookie = m.load_cookie_from_profile(m.DEFAULT_COOKIE_DB)
    if not cookie:
        raise RuntimeError("cookie 为空，按步骤 0.6 重试链处置")
    if isinstance(categories, str):
        cats = [categories] if categories else []
    else:
        cats = list(categories or [])
    items, search_id = [], ""
    for page in range(pages):
        # build_payload 只接单分类，故手工构造以支持多领域数组
        p = {
            "limit": limit,
            "offset": page * limit,
            "postType": "article",
            "platforms": ["今日头条"],
            "categories": cats,
            "searchWord": "",
            "sortBy": "ReadCnt",
            "endTime": end_time,
            "startTime": start_time,
            "searchId": search_id,
        }
        if extra:
            p.update(extra)
        r = m.search_once(cookie, p)
        if r.get("code") != 0:
            raise RuntimeError(f"第 {page+1} 页业务错误 code={r.get('code')}")
        got = m.extract_items(r)
        if not got:
            break
        items.extend(got)
        search_id = r.get("searchId", "") or search_id
        if len(got) < limit:
            break
    return dedup(items)


def row(it, idx):
    return {
        "编号": idx,
        "标题": clean(it.get("title")),
        "作者": clean(it.get("authorName")) or "未披露",
        "分类": clean(it.get("category")),
        "阅读量": fmt(it.get("readCnt")),
        "评论量": fmt(it.get("commentCnt")),
        "发布时间": clean(it.get("publishTime")),
        "链接": full_link(it.get("url"), it.get("gid")),
        "gid": str(it.get("gid") or ""),
        "readCnt_raw": it.get("readCnt"),
        "commentCnt_raw": it.get("commentCnt"),
    }


# —— 选题推荐（自动评分 + 有据理由，仅供参考，不改变硬闸门）——
# 设计依据（全部为 SKILL.md 已固化的爆款判据，非新发明）：
#   · 双榜同现 = 流量（readCnt）与互动（commentCnt）双强，爆款基本盘（步骤 0 排序口径）；
#   · 评论率经验线 0.3%（步骤 9 口径，评论量影响下一轮推荐，经验归纳非官方线）；
#   · 热点黄金响应窗口 12-24h（步骤 8：超 48h 热度衰减须用信息增量补救）；
#   · 标题钩子五型与「恒久痛点」框架（步骤 3 标题模型 + G8 恒久痛点转化）。
# 评分属经验归纳，禁止作为硬判废依据；推荐仅排序供参考，最终仍须用户回复编号。
# REC_TOP 为可配置项：默认推荐 5 篇，每篇附「推荐理由」清单（双榜位置/评论率/标题钩子/恒久痛点/时效/辩证标记）。
# 该值与渲染逻辑解耦（render 按 report["recommended"] 长度循环，medal 缺省兜底），改任意大模型跑都成立。
REC_TOP = 5
REC_HOT_WINDOW_H = 24      # 黄金窗口上限（小时），窗口内时效满分
REC_CMT_RATE_LINE = 0.003  # 评论率经验线（评论/阅读 ≥0.3%）
REC_HOOK_PATTERNS = [
    ("数字锚点", r"\d+(?:\.\d+)?\s*(?:万|亿|元|%|岁|人|碗|瓶|盒|天|小时|年|级)"),
    ("悬念缺口", r"防不胜防|竟然|居然|没想到|突然|被曝|曝光|查无此人|内幕|背后|深夜|刚刚"),
    ("后果闭环", r"一审宣判|判死|死刑|死缓|判赔|被拘|控制|落网|辟谣|通报|回应|免单|立案|处罚|预警|调查报告|已回国|已找到"),
    ("身份标签", r"女子|男子|大学生|女生|女孩|男孩|网红|老板|老板娘|司机|物业|客服|妈妈|母亲|父亲|儿子|女儿|业主|游客|学生|员工"),
    ("反转反差", r"反转|免单|塞了|反被|反而|退还|赠|曾想|竟|不料"),
]
REC_PAIN_KEYWORDS = [
    ("金钱损失/防诈焦虑", "卡里|没了|被骗|电诈|募捐|赔偿|判赔|罚|账单|欠费|物业费|存款|油价|免单"),
    ("人身安全/健康隐忧", "失联|遗体|身亡|猝死|坠落|高坠|地震|受伤|伤残|事故|污染|预警|遇难"),
    ("家庭与孩子", "儿子|女儿|孩子|母亲|父亲|妻儿|改名|学校|学生|家长|亲属"),
    ("公平愤怒/消费维权", "吐口水|暴打|争执|造假|套路|碰瓷|强行|强制|维权|曝光|涉事"),
    ("凡人善意/共情", "免单|塞了|字条|现金|赠送|退还|暖心|回家|准备"),
]
REC_NOVELTY_READ_FLOOR = 50000   # 高阅读零/低评论新颖信号门槛（辩证层标记，不改评分）
REC_RISK_KEYWORDS = ["林生斌", "朱小贞", "出轨", "家暴", "指控", "爆料", "私德",
                     "岳父母", "前夫", "妻子称", "父母称", "女儿称", "家属称"]

# —— 低势能作者加分（2026-12-19 新增，方案 3，经验归纳，非硬判废依据）——
# 依据：聚合接口无粉丝字段（FIELD_MAP 实读只有 authorName/userId/readCnt 等），
# 用「非机构号 + 双榜池内出现次数 ≤ 阈值」作「低粉爆款」的代理指标：个人号在近 2 天
# 双榜里只出现一两次还能上榜，说明内容本身在起量，可复刻性高于机构号。
# 实测 topics/TOP30_latest.json 作者字段缺失率 0%（60 行、41 个作者）。
# 机构号识别用固定关键词表（名称含媒体/机构后缀即视为机构），仅影响推荐加分与标签。
REC_AUTHOR_ORG_KW = [
    "网", "报", "新闻", "传媒", "日报", "晚报", "晨报", "商报", "时报", "周刊", "杂志",
    "频道", "电视台", "广电", "融媒体", "发布", "资讯", "观察", "财经", "央视", "新华",
    "人民", "中国", "环球", "澎湃", "封面", "极目", "上游", "九派", "北青", "红星",
    "橙柿", "紫牛", "新京", "南方", "都市", "在线", "头条", "看看", "青蜂侠", "公安",
    "交警", "法院", "检察", "政务", "网信", "朝闻", "正观", "海报", "闪电", "齐鲁",
    "华商", "大风", "读特", "天目", "纵览", "长城",
]
REC_LOW_POWER_BONUS = 5       # 低势能作者加分（总分口径从 100 变 105）
REC_LOW_POWER_MAX_FREQ = 2    # 池内出现次数上限（含本次）

# —— 推荐类型门（2026-11-28 用户定则，永久）——
# 推荐选题永久限定「社会新闻 + 新闻八卦」两类。双榜 30 条池子不受影响（池子仍全量出），
# 只在 recommend() 评分时把「不命中任一组关键词」的候选移出推荐池。
# 判据为纯字符串命中，与内容类型核验（biz_tag）正交：类型门看的是议题领域，不是内容形态。
# 任何大模型跑 top10.py 都按同一组关键词过滤，结论不随模型变化。
# 时政 / 政务 / 经济数据 / 历史展望 类（如「1+10对话会」「窜台」「罢免人大代表」「被查」「
# 开除党籍」「电价调整」）天然不含下述民生与八卦关键词，被自动滤出推荐池。
REC_TYPE_GATE = True   # 开关：True 强制推荐限定两类；False 关闭门禁回到全量推荐
REC_TYPE_SOCIAL = [
    "女子", "男子", "女孩", "小伙", "老人", "保姆", "雇主", "物业", "司机", "乘客", "业主", "游客",
    "投诉", "举报", "通报", "回应", "曝光", "调查", "警方", "报警", "维权", "消费", "处罚", "条例",
    "被撞", "身亡", "去世", "离世", "失联", "遗体", "事故", "遇难", "受伤", "摔倒",
]
REC_TYPE_GATSB = [
    "分尸", "名媛", "前夫", "前妻", "庭审", "内幕", "爆料", "私德", "出轨", "绯闻", "离婚",
    "遗产", "网红", "明星", "自杀", "去世女友", "同床", "遗言", "遗嘱",
]

# —— 已写过去重门禁（2026-11-26 用户定则，每天出 2 次双榜，推荐 5 条须尽量避开已写事件）——
# 判据顺序（从严到宽）：gid 精确命中 → event_terms 被候选标题含 ≥2 词 → 无权重 bigram 重叠系数 ≥ 0.5。
# 命中即「已写事件」：阅读量低于热度异常线 REANGLE_READ_FLOOR 的一律移出推荐池（双榜 30 条池子不受影响，
# 门禁只作用于推荐 5 条）；阅读量 ≥ 异常线视为「热度太高」例外放行，但强制换角度，新角度须交付后
# 用 record_written.py 回填台账，下一篇仍按台账判重。
WRITTEN_LEDGER = DEFAULT_OUTDIR.parent / "written_history.json"
REANGLE_READ_FLOOR = 100000     # 已写事件的热度异常线（阅读 ≥ 此值才允许换角度放行）


def load_written_history(path=None):
    """读已写台账，返回 entries 列表；文件不存在返回空列表（门禁开着但无历史可判）。"""
    p = Path(path or WRITTEN_LEDGER)
    if not p.exists():
        return []
    try:
        data = json.loads(p.read_text(encoding="utf-8"))
    except (ValueError, OSError):
        return []
    return data.get("entries") or []


def bigram_overlap(a, b):
    """无权重 bigram 重叠系数（除以较短一方），与 dedup_events 的 0.5 阈值同口径。"""
    sa, sb = title_bigrams(a), title_bigrams(b)
    if not sa or not sb:
        return 0.0
    return len(sa & sb) / min(len(sa), len(sb))


def written_hit(title, gid, entries):
    """判断候选条是否命中已写事件，返回命中 entry（含 date/angle/event_terms），未命中返回 None。"""
    for e in entries:
        if gid and str(e.get("gid") or "") and str(e.get("gid")) == str(gid):
            return e
    for e in entries:
        terms = e.get("event_terms") or []
        if len([t for t in terms if t and t in title]) >= 2:
            return e
    for e in entries:
        if bigram_overlap(title, e.get("title") or "") >= 0.5:
            return e
    return None


def rec_features(title):
    """标题钩子五型与恒久痛点命中检测，返回 (钩子列表, 痛点列表)。仅作推荐理由证据，不作过滤。"""
    hooks = [name for name, pat in REC_HOOK_PATTERNS if re.search(pat, title)]
    pains = [name for name, kws in REC_PAIN_KEYWORDS
             if any(k in title for k in kws.split("|"))]
    return hooks, pains


def recommend(report, now=None, top=REC_TOP, written_entries=None):
    """从双榜合并池（按 gid 去重）中按爆款判据评分，返回 top 条推荐。

    评分维度全部可解释：阅读规模 30 / 评论规模 25 / 评论率 15 / 时效 10 / 标题钩子 20。
    每条附 reasons 列表，引用实测数值与 SKILL 既有判据，不编造平台机制。

    已写过去重门禁（2026-11-26 用户定则）：written_entries 为 JRTT/written_history.json
    台账条目。命中已写事件（gid / event_terms≥2 / bigram 重叠≥0.5）且阅读 < REANGLE_READ_FLOOR
    的一律移出推荐池（双榜 30 条不受影响）；阅读 ≥ 异常线的「热度太高」例外放行，
    标记 reangle=True，强制换角度，交付后须用 record_written.py 回填台账。"""
    now = now or datetime.now()
    rows = list(report.get("main") or []) + list(report.get("comment") or [])
    if not rows:
        return []
    merged = {}
    for i, r in enumerate(rows, 1):
        g = r.get("gid") or r.get("链接")
        e = merged.setdefault(g, {"row": r, "a_rank": None, "b_rank": None})
        is_main = i <= len(report.get("main") or [])
        if is_main and e.get("a_rank") is None:
            e["a_rank"] = e["a_rank"] or i
        if (not is_main) and e.get("b_rank") is None:
            e["b_rank"] = e["b_rank"] or (i - len(report.get("main") or []))
    max_read = max(int(r.get("readCnt_raw") or 0) for r in rows) or 1
    max_cmt = max(int(r.get("commentCnt_raw") or 0) for r in rows) or 1
    # 作者池内出现次数（低势能作者代理，2026-12-19）：只统计双榜 rows 的作者列
    author_freq = {}
    for r in rows:
        a = (r.get("作者") or "").strip()
        if a and a != "未披露":
            author_freq[a] = author_freq.get(a, 0) + 1
    scored = []
    for g, e in merged.items():
        r = e["row"]
        read = int(r.get("readCnt_raw") or 0)
        cmt = int(r.get("commentCnt_raw") or 0)
        rate = cmt / read if read > 0 else 0.0
        title = r.get("标题") or ""
        # 推荐类型门（2026-11-28 用户定则）：只放行「社会新闻 + 新闻八卦」两类，
        # 纯字符串命中，与模型无关。时政/政务/经济数据/历史展望类天然不含关键词，被滤出推荐池。
        if REC_TYPE_GATE and not (any(k in title for k in REC_TYPE_SOCIAL)
                                  or any(k in title for k in REC_TYPE_GATSB)):
            continue
        hooks, pains = rec_features(title)
        # 时效：黄金窗口内满分，48h 线性衰减到 0
        pt = ptime({"publishTime": r.get("发布时间")})
        age_h = max((now - pt).total_seconds() / 3600.0, 0) if pt else 72.0
        timeliness = max(0.0, 1.0 - max(age_h - REC_HOT_WINDOW_H, 0) / 24.0)
        score = (30 * math.log1p(read) / math.log1p(max_read)
                 + 25 * math.log1p(cmt) / math.log1p(max_cmt)
                 + 15 * min(1.0, rate / 0.01)
                 + 10 * timeliness
                 + 20 * min(len(hooks), 4) / 4)
        # 低势能作者加分（2026-12-19 方案 3）：非机构号 + 池内出现次数 ≤ 阈值
        author = (r.get("作者") or "").strip()
        a_known = bool(author and author != "未披露")
        a_org = any(k in author for k in REC_AUTHOR_ORG_KW) if a_known else True
        a_freq = author_freq.get(author, 0) if a_known else 0
        low_power = bool(a_known and (not a_org) and 0 < a_freq <= REC_LOW_POWER_MAX_FREQ)
        if low_power:
            score += REC_LOW_POWER_BONUS
        # 已写过去重门禁（推荐层硬闸，双榜 30 条不受影响）
        hit = written_hit(r.get("标题") or "", g, written_entries or [])
        reangle = False
        if hit and read < REANGLE_READ_FLOOR:
            continue
        if hit:
            reangle = True
            e["written_hit"] = hit
        # 理由（引用实测值与既有判据，禁编造）
        reasons = []
        a, b = e.get("a_rank"), e.get("b_rank")
        if a and b:
            reasons.append(f"阅读主榜第{a}、评论参考榜第{b}，流量与互动双强（爆款基本盘）")
        elif a:
            reasons.append(f"阅读主榜第{a}（阅读 {read:,}），流量大盘足够")
        elif b:
            reasons.append(f"评论参考榜第{b}（评论 {cmt:,}），互动热度高")
        if rate >= REC_CMT_RATE_LINE:
            reasons.append(f"评论率 {rate*100:.2f}% 达到头条互动经验线 0.3%（评论量影响下一轮推荐；经验归纳，非官方公布线）")
        if low_power:
            reasons.append(
                f"低势能作者（代理指标）：个人号「{author}」在本次双榜池内仅出现 {a_freq} 次"
                f"却上榜（阅读 {read:,}），同款内容靠选题与表达起量，可复刻性强，加分 {REC_LOW_POWER_BONUS}")
        if hooks:
            reasons.append("标题自带爆款钩子：" + "、".join(hooks))
        if pains:
            reasons.append("命中恒久痛点：" + "、".join(pains) + "（公共情绪天花板高，转发动机强）")
        if reangle:
            wh = e.get("written_hit") or {}
            old_angle = wh.get("angle") or "未记录角度"
            reasons.append(
                f"已写过去重放行（热度异常：阅读 {read:,} ≥ 门禁线 {REANGLE_READ_FLOOR:,}）：该事件 {wh.get('date','')} 已写过，"
                f"旧角度「{old_angle}」。本篇必须换新角度（换证据链/换人群代入/换后果闭环），禁止复述旧稿；"
                "交付后须用 record_written.py 回填台账（新角度）")
        if age_h <= REC_HOT_WINDOW_H:
            reasons.append(f"发布距今约 {age_h:.0f} 小时，仍在热点黄金响应窗口（12-24h 内产出抢首波推荐池）")
        else:
            reasons.append(f"发布距今约 {age_h:.0f} 小时，热度已衰减，二创须补信息增量或换新角度")
        # 辩证层标记（不改 score，仅作呈现提示）
        novelty = ""
        if read >= REC_NOVELTY_READ_FLOOR and cmt == 0:
            novelty = "未爆黑马"
            reasons.append("未爆黑马：高阅读量加零评论，读者尚未形成可复制观点，先给框架者吃首波（新颖信号）")
        elif read >= REC_NOVELTY_READ_FLOOR and rate < REC_CMT_RATE_LINE:
            novelty = "低评论新颖"
            reasons.append("低评论新颖：高阅读量加低评论率，议题尚未被观点化，可优先挖角度")
        risk_tags = [k for k in REC_RISK_KEYWORDS if k in (r.get("标题") or "")]
        if risk_tags:
            reasons.append(f"风险自担：标题含{'/'.join(risk_tags)}，涉在世人物或单方指控，核验与限流风险高")
        no = ""
        if a:
            no += f"A{a}"
        if b:
            no += ("/" if no else "") + f"B{b}"
        scored.append({
            "编号": no or g,
            "gid": g,
            "标题": r.get("标题") or "",
            "链接": r.get("链接") or "",
            "score": round(score, 1),
            "novelty": novelty,
            "risk_tags": risk_tags,
            "reangle": reangle,
            "low_power": low_power,
            "reasons": reasons,
        })
    scored.sort(key=lambda x: -x["score"])
    return scored[:top]


def render(report, md_path):
    ts = report["generated_at"]
    w = report["window"]
    L = [
        f"# 选题双榜 TOP30 · {ts}",
        "",
        f"- 时间窗口：**{w['start']} 至 {w['end']}**（近 {report['days']} 天，滚动 {report['days']*24} 小时）。两榜条目全部在此窗口内。",
        f"- 分类：{report['category']}；服务端过滤后候选池 {report['pool_n']} 条，本地二次校验合格 {report['near_n']} 条，无时间或超窗排除 {report['excluded_n']} 条；再排除视频 {report['dropped_video_n']} 条、微头条 {report['dropped_micro_n']} 条、同事件重复 {report.get('dropped_dup_n', 0)} 条、涉政/低质 {report['dropped_bad_n']} 条，最终不同事件可二创文章 {report['filtered_n']} 条。",
        "- 内容类型口径：本技能只做图文文章。聚合接口 16 个字段里没有任何类型字段（`url` 全为 `/article/`），故逐条向头条信息接口 `m.toutiao.com/i<gid>/info/` 核验 `biz_tag`：仅 `biz_tag=图文` 放行，`小视频`/`中视频`/`微头条` 一律排除。核验失败的不放行，不靠标题猜。",
        f"- 同事件去重口径：{report.get('event_filter', '未启用')}。两榜共用同一次去重结果，同一事件只出现一次，避免一家媒体反复上榜挤满 TOP30。",
        "- 时间过滤用服务端 `startTime`/`endTime`（仅 `YYYY-MM-DD HH:MM:SS` 生效）加本地 `publishTime` 二次校验双保险，无法判定时间的条目不进榜。",
        "- 排序在候选池内本地计算。实测服务端 `--sort-by CommentCnt` 与 `ReadCnt` 返回同一批同顺序，评论量排序未生效。",
        "- `total=2000` 为接口返回上限，不代表真实总篇数。数值均为实录值，不设爆款线，不用点赞代理。",
        "",
    ]
    if report["short_note"]:
        L += [f"> 注意：{report['short_note']}", ""]
    if report.get("dropped"):
        L += [
            "",
            "## 已排除条目（视频 / 微头条 / 同事件重复 / 涉政敏感 / 低质，不进入双榜）",
            "",
            f"共排除 {report['dropped_n']} 条：视频 {report['dropped_video_n']} 条、微头条 {report['dropped_micro_n']} 条、同事件重复 {report.get('dropped_dup_n', 0)} 条、涉政风险与低质 {report['dropped_bad_n']} 条。非文章类型不收；同事件重复项本身也是真图文，原因里写明该组保留了哪一条。每条均记录原因（含核验到的 `biz_tag`），供审计。",
            "",
            "| 原因 | 标题 | 核验biz_tag | 链接 |",
            "|---|---|---|---|",
        ]
        for d in report["dropped"]:
            L.append(f"| {d['reason']} | {d['title']} | {d.get('biz_tag') or '—'} | {d['链接']} |")
        L += [""]
    L += [
        f"## 主榜 A：阅读量 TOP30（优先选择，均为近 {report['days']} 天）",
        "",
        "| 编号 | 标题 | 作者 | 阅读量 | 评论量 | 发布时间 | 链接 |",
        "|---|---|---|---|---|---|---|",
    ]
    for r in report["main"]:
        L.append(f"| {r['编号']} | {r['标题']} | {r['作者']} | {r['阅读量']} | {r['评论量']} | {r['发布时间']} | {r['链接']} |")
    L += [
        "",
        f"## 参考榜 B：评论量 TOP30（评论维度，均为近 {report['days']} 天，同样可选）",
        "",
        "| 编号 | 标题 | 作者 | 阅读量 | 评论量 | 发布时间 | 链接 |",
        "|---|---|---|---|---|---|---|",
    ]
    for r in report["comment"]:
        L.append(f"| {r['编号']} | {r['标题']} | {r['作者']} | {r['阅读量']} | {r['评论量']} | {r['发布时间']} | {r['链接']} |")
    if report.get("recommended"):
        L += [
            "",
            "## 推荐选题（仅供参考，待用户回复编号后只写那一条）",
            "",
            "> 口径声明：推荐分为经验归纳评分（阅读/评论规模、评论率 0.3% 经验线、热点 12-24h 黄金窗口、标题钩子五型与恒久痛点命中），均为创作者经验归纳，非官方公布线，禁止作为硬判废依据。本清单仅供挑选，须停下等用户回复 `A<数字>` 或 `B<数字>` 编号；收到编号后只写该一条，不得自动取用、不得一次写多篇。",
            "",
        ]
        medal = {0: "🥇", 1: "🥈", 2: "🥉", 3: "④", 4: "⑤"}
        for i, rec in enumerate(report["recommended"]):
            prefix = medal.get(i, f"{i+1}.")
            L.append(f"**{prefix} {rec['编号']}（推荐分 {rec['score']}）**"
                     + ("｜低势能作者" if rec.get("low_power") else "")
                     + ("｜换角度：该事件已写过，本篇角度不得与台账旧角度重复" if rec.get("reangle") else ""))
            L.append(f"{rec['标题']}")
            L.append(f"链接：{rec['链接']}")
            L.append("推荐理由：")
            for one in rec["reasons"]:
                L.append(f"- {one}")
            L.append("")
    L += [
        "",
        "## 选题口径（先确认、一次一条）",
        "",
        f"上方推荐 {len(report.get('recommended') or [])} 条仅供用户参考挑选；须停下等用户回复 `A<数字>` 或 `B<数字>` 编号，收到后只写这一条（从步骤 0 起跑完整 P0 主链并产出发布包），不得自动取用、不得连产。",
        "用户一次给多个编号时才逐条执行，顺序按用户给出的顺序；未收到编号则本轮只交付双榜。",
        "",
        "合规提醒：时政题材须沿用 guidelines 第 14 条涉政过滤与平台发布规范。",
    ]
    md_path.write_text("\n".join(L) + "\n", encoding="utf-8")


def self_test():
    ok, checks = True, []

    def ck(name, good, bad):
        nonlocal ok
        passed = bool(good) and not bool(bad)
        checks.append((name, passed))
        if not passed:
            ok = False

    def art(title, gid="x"):
        """构造「已核验为图文」的条目：核验后只有 biz_tag=图文 才可能是文章。"""
        return {"title": title, "url": "https://www.toutiao.com/article/" + gid,
                "gid": gid, "_kind": "article", "_biz_tag": "图文", "_verify": "mock"}

    def micro(title, gid="x"):
        return {"title": title, "url": "https://www.toutiao.com/article/" + gid,
                "gid": gid, "_kind": "micro", "_biz_tag": "微头条", "_verify": "mock"}

    def video(title, gid="x"):
        return {"title": title, "url": "https://www.toutiao.com/article/" + gid,
                "gid": gid, "_kind": "video", "_biz_tag": "小视频", "_verify": "mock"}

    now = datetime(2026, 11, 8, 7, 46, 0)
    cut = now - timedelta(days=DAYS)
    sample = [
        {"gid": "1", "title": "甲<em>关键词</em>", "readCnt": 100, "commentCnt": 5, "publishTime": "2026-11-07 10:00"},
        {"gid": "2", "title": "乙", "readCnt": 300, "commentCnt": 1, "publishTime": "2026-11-06 08:00"},
        {"gid": "3", "title": "丙", "readCnt": 100, "commentCnt": 50, "publishTime": "2026-11-06 09:00"},
        {"gid": "1", "title": "甲<em>关键词</em>", "readCnt": 100, "commentCnt": 5, "publishTime": "2026-11-07 10:00"},
        {"gid": "4", "title": "旧文", "readCnt": 999999, "commentCnt": 999999, "publishTime": "2026-10-28 18:00"},
        {"gid": "5", "title": "无时间", "readCnt": 888888, "commentCnt": 888888, "publishTime": ""},
    ]
    d = dedup(sample)
    ck("去重生效", len(d) == 5, len(dedup(sample)) == 6)
    ck("em 清洗", clean("甲<em>关键词</em>") == "甲关键词", clean("甲<em>关键词</em>") == "甲<em>关键词</em>")
    ck("未披露判定", fmt(-1) == "未披露" and fmt(None) == "未披露", fmt(-1) == "-1")
    near = [x for x in d if within_window(x, cut)]
    ck("旧文被排除", all(x["gid"] != "4" for x in near), any(x["gid"] == "4" for x in near))
    ck("无时间条目被排除", all(x["gid"] != "5" for x in near), any(x["gid"] == "5" for x in near))
    ck("近两天保留三条", len(near) == 3, len(near) == 5)
    ck("默认窗口为近两天", DAYS == 2, DAYS == 3)
    ck("窗口按天滚动48小时", (now - cut) == timedelta(hours=48), (now - cut) == timedelta(hours=72))
    ck("窗口边界解析", ptime({"publishTime": "2026-11-06 08:11"}) is not None,
       ptime({"publishTime": "2026-11-06 08:11"}) is None)
    ck("服务端时间格式", datetime(2026, 11, 6, 7, 46).strftime(TIME_FMT) == "2026-11-06 07:46:00",
       datetime(2026, 11, 6, 7, 46).strftime(TIME_FMT) == "2026-11-06")
    by_read = rank(near, "readCnt", "commentCnt", 3)
    ck("主榜按阅读降序", [x["gid"] for x in by_read] == ["2", "3", "1"],
       [x["gid"] for x in by_read] == ["1", "2", "3"])
    ck("同阅读量按评论降序", by_read[1]["gid"] == "3", by_read[1]["gid"] == "1")
    by_cmt = rank(near, "commentCnt", "readCnt", 2)
    ck("参考榜按评论降序", [x["gid"] for x in by_cmt] == ["3", "1"],
       [x["gid"] for x in by_cmt] == ["2", "1"])
    ck("两榜确有区分度", [x["gid"] for x in by_read] != [x["gid"] for x in by_cmt],
       [x["gid"] for x in by_read[:2]] == [x["gid"] for x in by_cmt[:2]])
    ck("row 含发布时间", "发布时间" in row(sample[0], "A1"), "发布时间" not in row(sample[0], "A1"))
    # 故障注入：旧文混入过滤后池子，必须能被检出（否则说明过滤没生效）
    contaminated = near + [sample[4]]
    bad_rank = rank(contaminated, "readCnt", "commentCnt", 3)
    ck("旧文混入能被发现", any(x["gid"] == "4" for x in bad_rank),
       all(x["gid"] != "4" for x in bad_rank))
    # 涉政 / 低质 / 内容类型 过滤单测（断言必须能失败）
    # 说明：核验上线后，只有 biz_tag=图文 的条目才可能放行为文章，
    # 故「应当保留」的断言一律用 art() 构造「已核验为图文」的条目，
    # 否则会被「类型未证实」拦下——那不是误杀，而是设计如此（不靠猜）。
    U = "https://www.toutiao.com/article/"
    f_gov = is_excluded({"title": "出任江西省政府党组书记，陈永奇任代理省长", "url": U + "1", "gid": "g1"})
    ck("政务任免被排除", bool(f_gov) and "政务" in f_gov, f_gov is None)
    f_tw = is_excluded({"title": "台湾检方以所谓安全罪对高金素梅求刑14年", "url": U + "2", "gid": "g2"})
    ck("涉台被排除", bool(f_tw) and "涉台" in f_tw, f_tw is None)
    f_pro = is_excluded({"title": "深圳市政协原主席戴北方被提起公诉", "url": U + "3", "gid": "g3"})
    ck("公诉被排除", bool(f_pro) and "公诉" in f_pro, f_pro is None)
    f_vid = is_excluded({"title": "视频", "url": U + "4", "gid": "g4"})
    ck("纯视频标题被排除", bool(f_vid) and "视频" in f_vid, f_vid is None)
    f_keep = is_excluded(art("杭州临平警方通报一起刑事案件造成2人死亡", "g5"))
    ck("刑事案件硬核新闻保留", f_keep is None, f_keep is not None)
    # 纪法类属涉政风险，应当排除；普通社会新闻不得被牵连
    f_corrupt = is_excluded({"title": "某局党组书记张三涉嫌严重违纪违法被查", "url": U + "6", "gid": "g6"})
    ck("官员违纪违法被查被拦", "纪法" in (f_corrupt or ""), f_corrupt is None)
    f_plain = is_excluded(art("男子地铁上晕倒众人施救，医生恰好路过", "g6b"))
    ck("普通社会新闻不误杀", f_plain is None, f_plain is not None)
    # 内容类型：只留文章
    ck("content_type 认视频前缀", content_type({"title": "视频丨调休减少 2027年放假安排来了！"}) == "video",
       content_type({"title": "视频丨调休减少 2027年放假安排来了！"}) == "article")
    ck("content_type 认视频来源括注", content_type({"title": "11月1日，辽宁。老婆体检结果惹怒老公。（视频来源@老登）"}) == "video",
       content_type({"title": "11月1日，辽宁。老婆体检结果惹怒老公。（视频来源@老登）"}) == "article")
    ck("content_type 认微头条话题标签", content_type({"title": "没想到啊！#深藏不露# #摔跤# #欺负人#"}) == "micro",
       content_type({"title": "没想到啊！#深藏不露# #摔跤# #欺负人#"}) == "article")
    ck("content_type 认微头条引流标记", content_type({"title": "#安全教育 #防溺水 @DOU+小助手 @抖音小助手"}) == "micro",
       content_type({"title": "#安全教育 #防溺水 @DOU+小助手 @抖音小助手"}) == "article")
    ck("content_type 认头条表情码", content_type({"title": "太温馨了。[送心]货车起火女主人追着告知司机"}) == "micro",
       content_type({"title": "太温馨了。[送心]货车起火女主人追着告知司机"}) == "article")
    ck("content_type 正常文章判 article", content_type({"title": "杭州临平警方通报一起刑事案件造成2人死亡"}) == "article",
       content_type({"title": "杭州临平警方通报一起刑事案件造成2人死亡"}) != "article")
    # 反误杀：正文叙述里出现「视频」字样不等于视频作品
    ck("正文叙述含视频词不误判", content_type({"title": "沧榆高速钢桁架梁塌落砸中汽车，视频拍下事发瞬间"}) == "article",
       content_type({"title": "沧榆高速钢桁架梁塌落砸中汽车，视频拍下事发瞬间"}) != "article")
    ck("单话题标签仍算文章", content_type({"title": "女子高架桥停车处理野猫尸体 #野猫"}) == "article",
       content_type({"title": "女子高架桥停车处理野猫尸体 #野猫"}) != "article")
    ck("视频条目被 is_excluded 拦下", "视频" in (is_excluded({"title": "视频丨某地发生事故", "url": U + "7"}) or ""),
       "视频" not in (is_excluded({"title": "视频丨某地发生事故", "url": U + "7"}) or ""))
    # 微头条：标题启发式走 micro_reason 单测；is_excluded 层面只有核验才定结论
    ck("微头条标题特征可识别", micro_reason("某事发生 #话题一# #话题二#") is not None,
       micro_reason("某事发生 #话题一# #话题二#") is None)
    ck("微头条条目被 is_excluded 拦下", "微头条" in (is_excluded(micro("某事发生 #话题一# #话题二#", "8")) or ""),
       "微头条" not in (is_excluded(micro("某事发生 #话题一# #话题二#", "8")) or ""))
    ck("非 article 路径被拦下", "视频" in (is_excluded({"title": "某地发生重大交通事故", "url": "https://www.toutiao.com/video/123"}) or ""),
       "视频" not in (is_excluded({"title": "某地发生重大交通事故", "url": "https://www.toutiao.com/video/123"}) or ""))
    # 实测漏网回归（2026-11-11 真实榜单里漏过去的条目，逐条钉住）
    ck("台湾政治人物被拦", "涉台" in (is_excluded({"title": "中共贺电聚焦国家统一，郑丽文复电，二字暗藏关键信号！", "url": U + "t1"}) or ""),
       "涉台" not in (is_excluded({"title": "中共贺电聚焦国家统一，郑丽文复电，二字暗藏关键信号！", "url": U + "t1"}) or ""))
    ck("台湾党争被拦", "涉台" in (is_excluded({"title": "党主席必须当满四年，朱立伦败选不下台，凭啥郑丽文选输要辞职", "url": U + "t2"}) or ""),
       "涉台" not in (is_excluded({"title": "党主席必须当满四年，朱立伦败选不下台，凭啥郑丽文选输要辞职", "url": U + "t2"}) or ""))
    ck("台北市长选举被拦", "涉台" in (is_excluded({"title": "蒋万安竞选台北市长总部成立大会，郑丽文到场受到支持者欢迎！", "url": U + "t3"}) or ""),
       "涉台" not in (is_excluded({"title": "蒋万安竞选台北市长总部成立大会，郑丽文到场受到支持者欢迎！", "url": U + "t3"}) or ""))
    ck("官员双开被拦", "纪法" in (is_excluded({"title": "马保国严重违纪违法被开除党籍和公职", "url": U + "t4"}) or ""),
       "纪法" not in (is_excluded({"title": "马保国严重违纪违法被开除党籍和公职", "url": U + "t4"}) or ""))
    # 官员职务 + 纪法动作（实测漏网项 2026-11-11）
    ck("市长被查被拦", "纪法" in (is_excluded({"title": "市长余金富被查，昨天还在调研", "url": U + "d1"}) or ""),
       "纪法" not in (is_excluded({"title": "市长余金富被查，昨天还在调研", "url": U + "d1"}) or ""))
    # 局长被免职：命中「免职」走政务任免，与走纪法通道都是涉政拦截，两种理由都算对
    _dm = is_excluded({"title": "该县教育局长被免职处理", "url": U + "d2"}) or ""
    ck("局长被免职被拦", ("纪法" in _dm) or ("政务" in _dm), not ("纪法" in _dm or "政务" in _dm))
    # 反误杀：普通人涉案「被查」不得算官员纪法
    ck("酒驾被查不误杀", is_excluded(art("男子酒驾被查，现场拒不配合", "d3")) is None,
       is_excluded(art("男子酒驾被查，现场拒不配合", "d3")) is not None)
    # 2026-11-11 第三轮真实漏网项（600 条池子暴露）
    ck("受贿金额被拦", "纪法" in (is_excluded({"title": "为相关单位或个人在案件办理、企业经营等方面提供帮助，非法收受财物1490万余元！山东省司法厅原党委书记", "url": U + "e1"}) or ""),
       "纪法" not in (is_excluded({"title": "为相关单位或个人在案件办理、企业经营等方面提供帮助，非法收受财物1490万余元！山东省司法厅原党委书记", "url": U + "e1"}) or ""))
    ck("国务院令被拦", "党政军" in (is_excluded({"title": "李强签署国务院令", "url": U + "e2"}) or ""),
       "党政军" not in (is_excluded({"title": "李强签署国务院令", "url": U + "e2"}) or ""))
    ck("任县委书记被拦", "政务" in (is_excluded({"title": "重庆市委组织部副部长陈奎，任重庆市秀山县委书记", "url": U + "e3"}) or ""),
       "政务" not in (is_excluded({"title": "重庆市委组织部副部长陈奎，任重庆市秀山县委书记", "url": U + "e3"}) or ""))
    ck("干部任前公示被拦", "政务" in (is_excluded({"title": "四川发布一批干部任前公示，涉多个厅级领导职务", "url": U + "e4"}) or ""),
       "政务" not in (is_excluded({"title": "四川发布一批干部任前公示，涉多个厅级领导职务", "url": U + "e4"}) or ""))
    ck("涉港被拦", "党政军" in (is_excluded({"title": "“乱港分子”戴耀廷，高喊“港独是唯一出路”，如今结局大快人心", "url": U + "e5"}) or ""),
       "党政军" not in (is_excluded({"title": "“乱港分子”戴耀廷，高喊“港独是唯一出路”，如今结局大快人心", "url": U + "e5"}) or ""))
    ck("同志逝世变体被拦", "党政军" in (is_excluded({"title": "索朗央巴同志，因病医治无效于11月8日在北京逝世，享年58岁", "url": U + "e6"}) or ""),
       "党政军" not in (is_excluded({"title": "索朗央巴同志，因病医治无效于11月8日在北京逝世，享年58岁", "url": U + "e6"}) or ""))
    # 反误杀：地震 / 消费维权等民生硬新闻不得被牵连
    ck("地震新闻不误杀", is_excluded(art("安徽合肥市肥东县发生3.0级地震", "e8")) is None,
       is_excluded(art("安徽合肥市肥东县发生3.0级地震", "e8")) is not None)
    ck("消费维权新闻不误杀", is_excluded(art("胖东来深陷日产洗发水造假争议，信任危机如何收场？", "e9")) is None,
       is_excluded(art("胖东来深陷日产洗发水造假争议，信任危机如何收场？", "e9")) is not None)
    # —— 生活型价格（2026-11-25 用户定则）：纯民生调价/价格涨跌公告被拦，带事件要素的不误杀 ——
    ck("油价调价公告被拦", "生活型价格" in (is_excluded(art("油价调整最新通知：明晚下调，跌幅持续放大，汽油预计下调340元/吨", "p1")) or ""),
       "生活型价格" not in (is_excluded(art("油价调整最新通知：明晚下调，跌幅持续放大，汽油预计下调340元/吨", "p1")) or ""))
    ck("地铁涨价公告被拦", "生活型价格" in (is_excluded(art("12月1日起地铁票价调整，普通线路最高涨至7元", "p2")) or ""),
       "生活型价格" not in (is_excluded(art("12月1日起地铁票价调整，普通线路最高涨至7元", "p2")) or ""))
    ck("燃气价格下调被拦", "生活型价格" in (is_excluded(art("居民天然气价格每吨下调120元，11月起执行", "p3")) or ""),
       "生活型价格" not in (is_excluded(art("居民天然气价格每吨下调120元，11月起执行", "p3")) or ""))
    ck("油价被指造假带事件不误杀", is_excluded(art("油价被指虚标，车主维权加油站连夜道歉", "p4")) is None,
       is_excluded(art("油价被指虚标，车主维权加油站连夜道歉", "p4")) is not None)
    ck("地铁上晕倒施救不误杀", is_excluded(art("地铁上老人晕倒，众人施救医生恰好路过", "p5")) is None,
       is_excluded(art("地铁上老人晕倒，众人施救医生恰好路过", "p5")) is not None)
    ck("房价下跌调查组进驻不误杀", is_excluded(art("多地房价下跌，调查组进驻楼市排查", "p6")) is None,
       is_excluded(art("多地房价下跌，调查组进驻楼市排查", "p6")) is not None)
    ck("空格式话题标签判微头条", content_type({"title": "骑警开道市民自发站路边致敬#人物故事 #烈士"}) == "micro",
       content_type({"title": "骑警开道市民自发站路边致敬#人物故事 #烈士"}) != "micro")
    ck("emoji 标题判微头条", content_type({"title": "安全行车无小事！司机去干什么了？😲"}) == "micro",
       content_type({"title": "安全行车无小事！司机去干什么了？😲"}) != "micro")
    ck("单 # 仍算文章", content_type({"title": "女子高架桥停车处理野猫尸体 #野猫"}) == "article",
       content_type({"title": "女子高架桥停车处理野猫尸体 #野猫"}) != "article")
    ck("普通社会新闻不受新规则影响",
       is_excluded(art("黑龙江驼鹿貉等现身大兴安岭雪后林海", "t5")) is None,
       is_excluded(art("黑龙江驼鹿貉等现身大兴安岭雪后林海", "t5")) is not None)
    # 党政军与官方仪式（2026-11-11 真实榜单漏网项）
    ck("军委指挥类被拦", "党政军" in (is_excluded({"title": "张升民：坚决听从党中央、中央军委和习主席指挥", "url": U + "o1"}) or ""),
       "党政军" not in (is_excluded({"title": "张升民：坚决听从党中央、中央军委和习主席指挥", "url": U + "o1"}) or ""))
    ck("同志简历被拦", "党政军" in (is_excluded({"title": "受权发布|张升民同志简历", "url": U + "o2"}) or ""),
       "党政军" not in (is_excluded({"title": "受权发布|张升民同志简历", "url": U + "o2"}) or ""))
    ck("讣告逝世被拦", "党政军" in (is_excluded({"title": "刘延东同志逝世", "url": U + "o3"}) or ""),
       "党政军" not in (is_excluded({"title": "刘延东同志逝世", "url": U + "o3"}) or ""))
    ck("宪法宣誓被拦", "党政军" in (is_excluded({"title": "全国人大常委会举行宪法宣誓仪式", "url": U + "o4"}) or ""),
       "党政军" not in (is_excluded({"title": "全国人大常委会举行宪法宣誓仪式", "url": U + "o4"}) or ""))
    ck("截断标题被拦", "截断" in (is_excluded({"title": "罗大佑喊话：", "url": U + "o5"}) or ""),
       "截断" not in (is_excluded({"title": "罗大佑喊话：", "url": U + "o5"}) or ""))
    ck("正常社会新闻仍保留2",
       is_excluded(art("男子按摩时睡着，遭技师侵犯", "o6")) is None,
       is_excluded(art("男子按摩时睡着，遭技师侵犯", "o6")) is not None)
    # 无事件要素短碎片（生活领域高频，实测漏网）
    # 这部分是标题启发式（micro_reason）的单测；is_excluded 层面结论一律以核验为准。
    ck("纯感慨短语被判碎片", micro_reason("以后不用出来了") == "无事件碎片",
       micro_reason("以后不用出来了") != "无事件碎片")
    ck("无事件短评被判碎片", micro_reason("员工释放了一个信号") == "无事件碎片",
       micro_reason("员工释放了一个信号") != "无事件碎片")
    ck("单标签感慨被判微头条特征", micro_reason("这眼里有爱意 #黄乐") is not None,
       micro_reason("这眼里有爱意 #黄乐") is None)
    # 核验为图文时，标题再怎么像碎片也放行（事实优先于猜测）
    ck("碎片标题核验为图文后放行", is_excluded(art("以后不用出来了", "f1a")) is None,
       is_excluded(art("以后不用出来了", "f1a")) is not None)
    # 反误杀：核验为图文后，短新闻必须放行（含事件动作/结果的硬新闻）
    ck("短新闻核验为图文后放行", is_excluded(art("大爷的三轮车被砸了", "f4")) is None,
       is_excluded(art("大爷的三轮车被砸了", "f4")) is not None)
    ck("短新闻含警方核验后放行", is_excluded(art("警方通报入室盗窃案", "f5")) is None,
       is_excluded(art("警方通报入室盗窃案", "f5")) is not None)
    ck("短新闻含起火核验后放行", is_excluded(art("仓库起火无人伤亡", "f6")) is None,
       is_excluded(art("仓库起火无人伤亡", "f6")) is not None)
    # 涉政理由不得被碎片闸抢先覆盖（判据顺序回归）
    ck("涉政理由优先于碎片闸", "党政军" in (is_excluded({"title": "刘延东同志逝世", "url": U + "f7"}) or ""),
       "党政军" not in (is_excluded({"title": "刘延东同志逝世", "url": U + "f7"}) or ""))
    # 长正文体与涉台人物（2026-11-11 二次漏网项）
    ck("长正文体判微头条", content_type({"title": "无锡南长街附近一家酒吧的女厕里，三个粉白色的站立式小便位并排立着，墙上写着姐姐妹妹站起来。一位三十多岁的女士推门进去，看了一眼就退了出来，再确认门口的标识，是女厕没错，又走进去，还是觉得哪里不对。"}) == "micro",
       content_type({"title": "无锡南长街附近一家酒吧的女厕里，三个粉白色的站立式小便位并排立着，墙上写着姐姐妹妹站起来。一位三十多岁的女士推门进去，看了一眼就退了出来，再确认门口的标识，是女厕没错，又走进去，还是觉得哪里不对。"}) != "micro")
    ck("含换行判微头条", content_type({"title": "看新闻说\n那位带人逃生的先生真细心"}) == "micro",
       content_type({"title": "看新闻说\n那位带人逃生的先生真细心"}) != "micro")
    ck("连战被拦", "涉台" in (is_excluded({"title": "连战到北大第一句话，我回到了母校!全场沸腾了!", "url": U + "o7"}) or ""),
       "涉台" not in (is_excluded({"title": "连战到北大第一句话，我回到了母校!全场沸腾了!", "url": U + "o7"}) or ""))
    ck("正常长标题文章仍保留",
       is_excluded(art("湖北黄石，一名大学生下楼买个早餐，顺手拍了一张照片，结果竟被多人控制，右手当场受伤，学校正式作出回应", "o8")) is None,
       is_excluded(art("湖北黄石，一名大学生下楼买个早餐，顺手拍了一张照片，结果竟被多人控制，右手当场受伤，学校正式作出回应", "o8")) is not None)
    # —— 核验通道（唯一可靠判据，2026-11-11 实测标定）——
    # 这组断言钉住「接口返回值 -> 类型」的映射，防止以后改坏映射表。
    ck("biz_tag 映射完整", BIZ_TAG_KIND == {"图文": "article", "微头条": "micro", "小视频": "video", "中视频": "video"},
       BIZ_TAG_KIND.get("图文") != "article")
    # 核验为视频：即使标题看起来像文章，也必须拦（实测「花坛白骨案」正文型标题其实是中视频）
    ck("核验为视频即便标题像文章也拦", "视频" in (is_excluded(video("改名整容潜逃28年，花坛白骨案后天宣判", "v1")) or ""),
       "视频" not in (is_excluded(video("改名整容潜逃28年，花坛白骨案后天宣判", "v1")) or ""))
    # 核验为微头条：拦，且理由带 biz_tag 证据
    ck("核验为微头条被拦", "微头条" in (is_excluded(micro("某地发生一起离奇事件", "m1")) or ""),
       "微头条" not in (is_excluded(micro("某地发生一起离奇事件", "m1")) or ""))
    ck("微头条理由含核验证据", "微头条" in (is_excluded(micro("某地发生一起离奇事件", "m1")) or ""),
       "微头条" not in (is_excluded(micro("某地发生一起离奇事件", "m1")) or ""))
    # 核验失败不得默认放行：没证实就排除，不靠猜
    nv = {"title": "某地发生一起重大交通事故", "url": U + "u1", "gid": "u1",
          "_kind": "unknown", "_biz_tag": "", "_verify": "核验失败:URLError"}
    ck("核验失败不放行", "未证实" in (is_excluded(nv) or ""), "未证实" not in (is_excluded(nv) or ""))
    # 压根没核验过也不得靠标题猜（防止调用方漏掉 verify_many）
    noref = {"title": "警方通报一起刑事案件", "url": U + "u2", "gid": "u2"}
    ck("未核验不放行", "未执行核验" in (is_excluded(noref) or ""), "未执行核验" not in (is_excluded(noref) or ""))
    # 核验为图文：标题再像短视频文案也必须放行（标题只是预筛信号，不作结论）
    ck("核验为图文即便标题像文案也放行", is_excluded(art("大爷的三轮车被砸了。", "a1")) is None,
       is_excluded(art("大爷的三轮车被砸了。", "a1")) is not None)
    ck("核验为图文不受标题启发式影响", content_type(art("这眼里有爱意 #黄乐", "a2")) == "article",
       content_type(art("这眼里有爱意 #黄乐", "a2")) != "article")
    # 真实样本回归：这 3 条实测 biz_tag=图文（曾因标题被误判成视频/微头条）
    for tt, gg in (("别急加油，明晚油价大跌，下半年汽柴油大降超1.2元/升", "r1"),
                   ("杭州通报一起刑事案件，犯罪嫌疑人在围捕时畏罪自杀", "r2"),
                   ("央视曝光后，长沙多部门连夜赶赴现场，询问相关当事人", "r3")):
        ck(f"实测图文样本放行·{tt[:10]}", is_excluded(art(tt, gg)) is None,
           is_excluded(art(tt, gg)) is not None)

    # —— 用户口径（2026-11-11）：国家部委发布算涉政，一律拦 ——
    for s in ("国家发改委发布民生大礼包",
              "国家发改委：不少患者认为住院病房多为4人间，今年将2万间改造为2人间",
              "国安部：高材生为报复同事向境外机构投递匿名举报信，被行政警告处罚",
              "国家安全部通报一起涉外案件"):
        got = is_excluded(art(s, "p1"))
        ck(f"部委发布被拦·{s[:8]}", "涉政" in (got or ""), "涉政" not in (got or ""))
    # —— 32 页长尾实测漏网：用户「涉政该拦」口径的同级延伸 ——
    for s, kw in (("高市早苗太敢说了！把中日建交说成日台断交，如今想认错晚了！", "涉台"),
                  ("刘斌被查", "纪法"),
                  ("山西省委：省政府要立即成立事故调查组", "涉政"),
                  ("习近平同志《论减贫脱贫》主要篇目介绍", "涉政"),
                  ("异地办案！姚莲叶被查，查她的不是本地纪委", "纪法"),
                  ("本人接触过大量日本人我可以很负责任的说：日本人有小义而无大义", "民族对立")):
        got = is_excluded(art(s, "q1"))
        ck(f"长尾涉政漏网被拦·{s[:8]}", kw in (got or ""), kw not in (got or ""))
    # —— 2026-11-23 真实双榜漏网（用户口径：涉政一律拦），逐条锁定 ——
    for s in ("刘洪建、杨承新与中国中铁任鸿鹏一行座谈",
              "78岁被查！退休16年照追责，体育圈反腐不留死角",
              "因涉嫌犯罪，重庆警方报请对福建省人大代表、三安光电董事长采取强制措施",
              "最新！上海16区区委书记任职信息一览",
              "中央安全生产考核巡查组进驻三省，仅河北相关追责干部达数十人",
              "打虎！谢军被查",
              "贪官的“新型腐败”！不收现金，6种手段，藏得很深",
              "周末打虎，打的不仅仅是一个“技术员”"):
        got = is_excluded(art(s, "r23"))
        ck(f"1123双榜涉政被拦·{s[:8]}", "涉政" in (got or ""), "涉政" not in (got or ""))
    # 反误杀：普通社会民生、消费维权、刑事案件不得被新词表牵连
    for s in ("请勿投诉，该政务窗口需要使用手机工作",
              "武汉一对情侣在试衣间把衣服层层套在身上，8次偷走",
              "反转了，全是演的！涉案金额超1700万元，已有多人落网",
              "没人看报纸，印刷机却日夜轰鸣！几百亿份报纸最后去哪了"):
        ck(f"1123新词不误杀·{s[:8]}", is_excluded(art(s, "r23ok")) is None,
           is_excluded(art(s, "r23ok")) is not None)
    # 反误杀：正常涉外、涉日、涉港新闻与具体办案部门通报不受牵连
    for s in ("香港高院一锤定音！7.32亿债务败诉，黄有龙滞留法国",
              "一名日本游客在景区迷路，民警帮忙找回同伴",
              "当地市监局：多部门正牵头处理",
              "男子酒驾被查，现场拒不配合"):
        ck(f"新词表不误杀·{s[:8]}", is_excluded(art(s, "q2")) is None,
           is_excluded(art(s, "q2")) is not None)
    ck("油价调价公告被生活型价格规则拦下",
       "生活型价格" in (is_excluded(art("油价调整通知：明晚下调，汽油预计下调340元/吨", "p9")) or ""),
       "生活型价格" not in (is_excluded(art("油价调整通知：明晚下调，汽油预计下调340元/吨", "p9")) or ""))

    # —— 同事件去重：全部使用真实榜单标题，改判据导致误并或漏并能立刻变红 ——
    def ev(title, gid, read=100):
        x = art(title, gid)
        x["readCnt"], x["commentCnt"] = read, 0
        return x

    oil = [
        "别急加油，明晚【油价大跌】，下半年汽柴油大降超1.2元/升，92号汽油或跌向7元时代",
        "【油价大跌】近在咫尺，今年涨超2.1元/升的92,95汽油，重新大降，11月12日油价或大跌超380元/吨",
        "明晚调油价，预计92号汽油每升下调约0.30元",
        "12日油价即将下调，加满50升，油箱相比年初仍要多花109-114元？",
        "油价调整最新通知：明晚下调，跌幅持续放大，汽油预计下调340元/吨",
        "油价调整通知：11月12日24时，预计汽柴油价格将会下跌0.21元/升-0.25元/升",
    ]
    k_oil, r_oil = dedup_events([ev(t, f"o{i}", 100 + i) for i, t in enumerate(oil)])
    ck("同轮油价6条并为1条", len(k_oil) == 1 and len(r_oil) == 5, len(k_oil) != 1)
    ck("去重保留阅读量最高那条", k_oil[0]["gid"] == "o5", k_oil[0]["gid"] != "o5")
    ck("去重审计写明保留哪条", all("保留" in x["reason"] for x in r_oil),
       any("保留" not in x["reason"] for x in r_oil))
    ck("去重理由带事件主题", all("成品油调价" in x["reason"] for x in r_oil),
       any("成品油调价" not in x["reason"] for x in r_oil))

    quake = [
        "江苏扬州市江都区发生3.9级地震",
        "江苏扬州清晨发生3.9级地震，南京、泰州和苏州等地有震感，有网友称床和窗子都在震",
        "突发 | 江苏地震！启动应急响应！",
        "安徽合肥市肥东县发生3.0级地震",
    ]
    k_q, r_q = dedup_events([ev(t, f"q{i}") for i, t in enumerate(quake)])
    ck("同一次地震3条并为1条且合肥另留", len(k_q) == 2 and len(r_q) == 2, len(k_q) != 2)
    ck("不同省市地震不误并", any("合肥" in clean(x.get("title")) for x in k_q),
       not any("合肥" in clean(x.get("title")) for x in k_q))
    ck("短标题地震也归组", any("突发 | 江苏地震" in x["title"] for x in r_q),
       not any("突发 | 江苏地震" in x["title"] for x in r_q))
    # 赴泰失联回国（32 页长尾实测漏网）：同事件三条标题只共享 4 个 bigram、overlap 0.046，
    # 三层都够不着，只能靠「泰 + 失联 + 回国」专属锚点；湖南男子未回国，不得并组。
    thai = [
        "赴泰失联女子已回国，长相漂亮，母亲称女儿身心受创，天天做噩梦",
        "赴泰失联的安徽美女回国！多方出手，被卖园区仨月获救，现状凄惨",
        "赴泰失联的女子已回国  母亲：身心受创，天天做噩梦",
        "湖南一28岁男子泰国失联已逾4个月，家属：有陌生人索要赎金",
    ]
    k_th, r_th = dedup_events([ev(t, f"m{i}") for i, t in enumerate(thai)])
    ck("赴泰失联回国3条并为1条", len(k_th) == 2 and len(r_th) == 2, len(k_th) != 2)
    ck("泰国失联未回国的另案不误并", any("湖南" in x["title"] for x in k_th),
       not any("湖南" in x["title"] for x in k_th))
    ck("赴泰事件理由写明主题", all("赴泰失联回国" in x["reason"] for x in r_th),
       any("赴泰失联回国" not in x["reason"] for x in r_th))

    dup_title = "女子在彪马授权店咨询是否有无胸垫泳衣，客服称如果不穿胸垫就露点引争议"
    k_d, _ = dedup_events([ev(dup_title, "d1"), ev(dup_title, "d2")])
    ck("完全重复标题去重", len(k_d) == 1, len(k_d) != 1)
    near_dup = [
        "央视曝光后，长沙多部门连夜赶赴现场，询问相关当事人",
        "央视曝光后，长沙多部门连夜赶赴现场，依法提取核心数据，询问相关当事人",
    ]
    k_nd, _ = dedup_events([ev(t, f"n{i}") for i, t in enumerate(near_dup)])
    ck("近似重复标题去重", len(k_nd) == 1, len(k_nd) != 1)
    mixed = ["西安警方深夜通报一起刑事案件", "胖东来深陷洗发水造假争议", "南京一商场女子向孩子吐口水引发冲突"]
    k_m, _ = dedup_events([ev(t, f"m{i}") for i, t in enumerate(mixed)])
    ck("无关事件不被合并", len(k_m) == 3, len(k_m) != 3)

    # 故障注入：断言必须能失败。逐个拆掉关键部件，确认行为随之改变。
    saved_rules, saved_prov, saved_mag = list(EVENT_TOPIC_RULES), list(PROVINCE_KW), MAGNITUDE_RE
    saved_shared = DEDUP_SHARED_MIN
    try:
        # 隔离第三层：不关掉它，近重复标题仍会被共享稀有词层并组，前两层测不准
        globals()["DEDUP_SHARED_MIN"] = 999
        EVENT_TOPIC_RULES[:] = []
        k_f1, _ = dedup_events([ev(t, f"f{i}") for i, t in enumerate(oil)])
        ck("故障注入·去掉主题锚点油价不再合并", len(k_f1) == 6, len(k_f1) == 1)
        EVENT_TOPIC_RULES[:] = saved_rules
        k_f2, _ = dedup_events([ev(t, f"g{i}") for i, t in enumerate(near_dup)], threshold=1.1)
        ck("故障注入·阈值调高近重复不再合并", len(k_f2) == 2, len(k_f2) == 1)
        PROVINCE_KW[:] = []
        globals()["MAGNITUDE_RE"] = re.compile(r"(?!)")
        k_f3, _ = dedup_events([ev(t, f"h{i}") for i, t in enumerate(quake)])
        ck("故障注入·去掉地点与震级冲突会误并不同地震", len(k_f3) == 1, len(k_f3) == 2)
    finally:
        EVENT_TOPIC_RULES[:] = saved_rules
        PROVINCE_KW[:] = saved_prov
        globals()["MAGNITUDE_RE"] = saved_mag
        globals()["DEDUP_SHARED_MIN"] = saved_shared
    k_after, _ = dedup_events([ev(t, f"j{i}") for i, t in enumerate(quake)])
    ck("故障注入后全局状态已恢复", len(k_after) == 2, len(k_after) != 2)

    # —— 第三层共享稀有词：24 页长尾实测漏网的同事件长标题 ——
    digger = [
        "西安警方深夜通报，47岁男子因拆迁赔偿不满开挖掘机破坏政务中心大楼！司机随即被到场特警控制",
        "陕西男子开挖掘机损毁政务中心，特警出动控制司机，大楼周围拉起警戒线，嫌疑人被采取刑事强制措施",
    ]
    k_dg, _ = dedup_events([ev(t, f"k{i}") for i, t in enumerate(digger)])
    ck("挖掘机事件两条长标题并为1条", len(k_dg) == 1, len(k_dg) != 1)
    spit = [
        "南京一商场女子向孩子吐口水引发冲突，夫妻还手被保安拉开",
        "江苏南京一女子与一对夫妻商场内发生争执，女子朝夫妻俩吐口水后两人未理会，转头又向两人随行的孩子吐口水，被夫妻俩暴打",
    ]
    k_sp, _ = dedup_events([ev(t, f"s{i}") for i, t in enumerate(spit)])
    ck("南京吐口水事件两条长标题并为1条", len(k_sp) == 1, len(k_sp) != 1)
    cross = [digger[0], spit[0], "湖北黄石，一名大学生下楼买个早餐，顺手拍了一张照片，结果竟被多人控制，右手当场受伤"]
    k_cross, _ = dedup_events([ev(t, f"c{i}") for i, t in enumerate(cross)])
    ck("不同事件长标题不误并", len(k_cross) == 3, len(k_cross) != 3)
    saved_shared, saved_rare = DEDUP_SHARED_MIN, DEDUP_RARE_MIN
    try:
        globals()["DEDUP_SHARED_MIN"] = 999
        k_ds, _ = dedup_events([ev(t, f"v{i}") for i, t in enumerate(digger)])
        ck("故障注入·关掉共享数层长标题不再合并", len(k_ds) == 2, len(k_ds) == 1)
        globals()["DEDUP_SHARED_MIN"] = saved_shared
        globals()["DEDUP_RARE_MIN"] = 999
        k_dr, _ = dedup_events([ev(t, f"y{i}") for i, t in enumerate(digger)])
        ck("故障注入·关掉稀有词条件长标题不再合并", len(k_dr) == 2, len(k_dr) == 1)
    finally:
        globals()["DEDUP_SHARED_MIN"] = saved_shared
        globals()["DEDUP_RARE_MIN"] = saved_rare
    k_re, _ = dedup_events([ev(t, f"w{i}") for i, t in enumerate(digger)])
    ck("共享词层故障注入后已恢复", len(k_re) == 1, len(k_re) != 1)

    # —— 低频阈值必须随池子规模伸缩（59 条真实池子 A18/A19 漏并回归）——
    # 构造 30 条池子：spit 两条同事件长标题 + 两条带共享词的旁证 + 26 条无关事项。
    # 首条 filler 含「女子」，把该共享 bigram 的 df 推到 4；此时 cap=max(3,30*15%)=4
    # 仍能认出低频词从而并组，而退回固定 df<=3 时低频词只剩 4 个（<DEDUP_RARE_MIN）就漏并。
    # 真实故障：池子从 46 涨到 59 条后「南京」「商场」「夫妻」df 上升，A18/A19 同时进榜。
    filler_topics = (
        "女子柔道队集训", "银杏进入观赏期", "图书馆新增座位", "社区食堂试营业",
        "大桥完成检修", "秋粮收购进度", "候车厅改造完工", "河道清淤结束",
        "夜市摊位抽签", "校车路线调整", "停车场启用", "门诊时间变更",
        "路灯节能改造", "快递驿站入驻", "游泳馆开放", "步道铺设完成",
        "菜价周报发布", "航班换季安排", "供电线路巡检", "展馆预约开放",
        "公交刷卡升级", "健身器材更新", "绿化补植完工", "旧书置换活动",
        "气象观测站启用", "非遗工坊开课",
    )
    big_pool = spit + [
        "南京商场里女子与孩子同行，夫妻俩在柜台前停下脚步商量事情，随后一起走向电梯口离开",
        "记者走访多家商场后回访南京这户人家，孩子已经返校，夫妻表示不愿再谈当天发生的小摩擦",
    ] + [f"无关事项第{k}号通报：{p}相关事宜已由属地部门按流程办结"
         for k, p in enumerate(filler_topics)]

    def spit_merged(ratio):
        saved = RARE_DF_RATIO
        globals()["RARE_DF_RATIO"] = ratio
        try:
            kk, _ = dedup_events([ev(x, f"z{i}") for i, x in enumerate(big_pool)])
        finally:
            globals()["RARE_DF_RATIO"] = saved
        titles = {x["title"] for x in kk}
        return (spit[0] in titles) != (spit[1] in titles)

    ck("30条大池子同事件长标题仍合并", spit_merged(RARE_DF_RATIO), not spit_merged(RARE_DF_RATIO))
    ck("故障注入·低频阈值退回固定值会漏并", not spit_merged(0), spit_merged(0))
    ck("低频阈值故障注入后全局状态已恢复", spit_merged(RARE_DF_RATIO), not spit_merged(RARE_DF_RATIO))

    # —— 24 页长尾涉政漏网回归（去重后池子变大才暴露）——
    for s in ("绿营遭迎头一击！78：17投票结果出炉，百万粉丝馆长公开反击",
              "穆正祥被免去陕西省农业机械化发展中心主任职务，曾任空军航空兵第六师副师长",
              "石泰峰发表署名文章",
              "走出一条中国特色公益司法保护之路"):
        got = is_excluded(art(s, "z1"))
        ck(f"长尾涉政被拦·{s[:8]}", "涉政" in (got or ""), "涉政" not in (got or ""))
    ck("免去手续费不误杀", is_excluded(art("银行宣布免去跨行转账手续费", "z9")) is None,
       is_excluded(art("银行宣布免去跨行转账手续费", "z9")) is not None)

    # —— 链接回退重建（2026-11-12 实测 A24「南京零元面馆」url 截断成 /article/20）——
    ck("截断链接按gid重建", full_link("https://www.toutiao.com/article/20", "7706404849873502771")
       == "https://www.toutiao.com/article/7706404849873502771",
       full_link("https://www.toutiao.com/article/20", "7706404849873502771") == "https://www.toutiao.com/article/20")
    ck("完整链接透传不改写", full_link("https://www.toutiao.com/article/7706404849873502771", "7706404849873502771")
       == "https://www.toutiao.com/article/7706404849873502771",
       full_link("https://www.toutiao.com/article/7706404849873502771", "7706404849873502771")
       != "https://www.toutiao.com/article/7706404849873502771")
    ck("url与gid不一致也回退", full_link("https://www.toutiao.com/article/111222333444555", "7706404849873502771")
       == "https://www.toutiao.com/article/7706404849873502771",
       full_link("https://www.toutiao.com/article/111222333444555", "7706404849873502771")
       == "https://www.toutiao.com/article/111222333444555")

    # —— 涉政专栏变体（2026-11-12 实测漏网「习言道」「人民领袖」）——
    _xd = is_excluded(art("习言道｜有了先进的飞机、防空武器，更要有压倒敌人、不惧一切强敌的英勇气概", "z11")) or ""
    ck("习言道专栏被拦", "涉政" in _xd, "涉政" not in _xd)
    _rl = is_excluded(art("人民领袖｜和「老马」的两次见面", "z12")) or ""
    ck("人民领袖专栏被拦", "涉政" in _rl, "涉政" not in _rl)
    ck("普通地名含习字不误拦", is_excluded(art("习水县农民丰收节热闹开镰", "z13")) is None,
       is_excluded(art("习水县农民丰收节热闹开镰", "z13")) is not None)

    # —— 推荐模块：双高优先、零评论压后、理由结构完整 ——
    _rep_main = [
        {"编号": "A1", "标题": "防不胜防！女子买7元早餐，发现卡里26万没了，银行：可能是电诈",
         "链接": "https://www.toutiao.com/article/771", "gid": "771",
         "阅读量": "64,446", "评论量": "463", "发布时间": "2026-11-11 07:00",
         "readCnt_raw": 64446, "commentCnt_raw": 463},
        {"编号": "A2", "标题": "某地发生一起普通事件",
         "链接": "https://www.toutiao.com/article/772", "gid": "772",
         "阅读量": "200,000", "评论量": "0", "发布时间": "2026-11-11 08:00",
         "readCnt_raw": 200000, "commentCnt_raw": 0},
    ]
    _rep_cmt = [dict(_rep_main[0], 编号="B1")]
    _recs = recommend({"main": _rep_main, "comment": _rep_cmt}, now=datetime(2026, 11, 12, 9, 0, 0))
    ck("推荐至少1条", len(_recs) >= 1, len(_recs) == 0)
    ck(f"推荐上限{REC_TOP}条", len(_recs) <= REC_TOP, len(_recs) > REC_TOP)
    ck("双高条目排第一", _recs and "A1" in _recs[0]["编号"],
       not (_recs and "A1" in _recs[0]["编号"]))
    ck("零评论条目未居首", "A2" not in _recs[0]["编号"], "A2" in _recs[0]["编号"])
    ck("双榜编号并列展示", "B1" in _recs[0]["编号"], "B1" not in _recs[0]["编号"])
    ck("推荐理由含实测数值", _recs and any("阅读" in r or "评论" in r for r in _recs[0]["reasons"]),
       not (_recs and any("阅读" in r or "评论" in r for r in _recs[0]["reasons"])))
    ck("推荐理由含钩子或痛点", _recs and any(("钩子" in r or "痛点" in r) for r in _recs[0]["reasons"]),
       not (_recs and any(("钩子" in r or "痛点" in r) for r in _recs[0]["reasons"])))
    ck("推荐条目带链接", _recs and _recs[0]["链接"].startswith("https://www.toutiao.com/article/771"),
       not (_recs and _recs[0]["链接"].startswith("https://www.toutiao.com/article/771")))
    ck("空榜单推荐为空", recommend({"main": [], "comment": []}) == [], recommend({"main": [], "comment": []}) != [])

    # —— 低势能作者加分（2026-12-19，方案 3）——
    _lp_base = {"编号": "A1", "标题": "女子商场退货被拒当场报警讨说法",
                "链接": "https://www.toutiao.com/article/780", "gid": "780",
                "阅读量": "150,000", "评论量": "600", "发布时间": "2026-11-12 08:00",
                "readCnt_raw": 150000, "commentCnt_raw": 600}
    _lp_org = dict(_lp_base, gid="781", 作者="重庆晨报")
    _lp_ind = dict(_lp_base, gid="782", 作者="张三说事")
    _lp_none = dict(_lp_base, gid="783")
    _lp_recs = recommend({"main": [_lp_org, _lp_ind, _lp_none], "comment": []},
                         now=datetime(2026, 11, 12, 9, 0, 0))
    _by_author = {x["编号"]: x for x in _lp_recs}
    _lp_ind_r = next((x for x in _lp_recs if x["gid"] == "782"), None)
    _lp_org_r = next((x for x in _lp_recs if x["gid"] == "781"), None)
    _lp_none_r = next((x for x in _lp_recs if x["gid"] == "783"), None)
    ck("个人号低势能带标签且加5分",
       bool(_lp_ind_r and _lp_org_r and _lp_ind_r.get("low_power") is True
            and abs((_lp_ind_r["score"] - _lp_org_r["score"]) - REC_LOW_POWER_BONUS) < 1e-6),
       not (_lp_ind_r and _lp_org_r and _lp_ind_r.get("low_power") is True
            and abs((_lp_ind_r["score"] - _lp_org_r["score"]) - REC_LOW_POWER_BONUS) < 1e-6))
    ck("机构号不加低势能分", bool(_lp_org_r and _lp_org_r.get("low_power") is False),
       not (_lp_org_r and _lp_org_r.get("low_power") is False))
    ck("作者缺失降级不加分", bool(_lp_none_r and _lp_none_r.get("low_power") is False),
       not (_lp_none_r and _lp_none_r.get("low_power") is False))
    ck("低势能理由写进推荐理由",
       bool(_lp_ind_r and any("低势能作者" in r for r in _lp_ind_r["reasons"])),
       not (_lp_ind_r and any("低势能作者" in r for r in _lp_ind_r["reasons"])))

    # —— 已写过去重门禁（2026-11-26 用户定则）：命中即挡出，热度异常才换角度放行 ——
    _written = [
        {"date": "2026-11-25", "gid": "773", "title": "武汉一女子网购垃圾袋数量不足客服称可申请退款",
         "angle": "消费维权", "event_terms": ["武汉", "垃圾袋", "退款"]},
        {"date": "2026-11-24", "gid": "774", "title": "男子高速救人被撞亡肇事者判1年9个月",
         "angle": "判决公平性", "event_terms": ["高速", "救人", "撞亡", "1年9个月"]},
    ]
    _wd_main = [
        {"编号": "A1", "标题": "武汉一女子网购240只垃圾袋到手仅135只客服可申请退款",
         "链接": "https://www.toutiao.com/article/773", "gid": "773",
         "阅读量": "30,000", "评论量": "200", "发布时间": "2026-11-25 08:00",
         "readCnt_raw": 30000, "commentCnt_raw": 200},
        {"编号": "A2", "标题": "武汉一女子网购垃圾袋数量不足客服称可申请退款",
         "链接": "https://www.toutiao.com/article/774", "gid": "774",
         "阅读量": "30,000", "评论量": "200", "发布时间": "2026-11-25 08:00",
         "readCnt_raw": 30000, "commentCnt_raw": 200},
        {"编号": "A3", "标题": "高速上男子救下事故司机反被撞亡见义勇为认定引关注",
         "链接": "https://www.toutiao.com/article/775", "gid": "775",
         "阅读量": "60,000", "评论量": "400", "发布时间": "2026-11-25 09:00",
         "readCnt_raw": 60000, "commentCnt_raw": 400},
        {"编号": "A4", "标题": "全新事件某地一女子走失三天后在家门口被找到",
         "链接": "https://www.toutiao.com/article/776", "gid": "776",
         "阅读量": "20,000", "评论量": "50", "发布时间": "2026-11-25 10:00",
         "readCnt_raw": 20000, "commentCnt_raw": 50},
    ]
    _wdc = recommend({"main": _wd_main, "comment": []}, now=datetime(2026, 11, 25, 12, 0, 0),
                     written_entries=_written)
    _wdg = {r["gid"] for r in _wdc}
    ck("已写事件低热度挡出推荐池（gid 命中）", "773" not in _wdg, "773" in _wdg)
    ck("已写事件低热度挡出（event_terms≥2 命中）", "774" not in _wdg, "774" in _wdg)
    ck("同事件低于热度异常线同样挡出", "775" not in _wdg, "775" in _wdg)
    ck("未写条目放行", "776" in _wdg, "776" not in _wdg)
    # 热度太高例外：同事件 775 走 bigram 重叠命中但阅读 60,000 仍低于异常线 100,000，也应挡出；
    # 另造一条阅读 ≥ 异常线的同事件条目验证换角度放行。
    _wd_main_hot = dict(_wd_main[2], 编号="A5", gid="777",
                        阅读量="150,000", 评论量="900", readCnt_raw=150000, commentCnt_raw=900)
    ck("热度异常线同事件换角度放行", (lambda rs: rs and any(r["gid"] == "777" and r.get("reangle") for r in rs))
       (recommend({"main": [_wd_main_hot], "comment": []}, now=datetime(2026, 11, 25, 12, 0, 0),
                  written_entries=_written)),
       not (lambda rs: rs and any(r["gid"] == "777" and r.get("reangle") for r in rs))
       (recommend({"main": [_wd_main_hot], "comment": []}, now=datetime(2026, 11, 25, 12, 0, 0),
                  written_entries=_written)))
    # 故障注入：空台账时全放行（门禁无历史可判，不得挡任何条目）
    _wf = recommend({"main": _wd_main, "comment": []}, now=datetime(2026, 11, 25, 12, 0, 0),
                    written_entries=[])
    ck("故障注入·空台账不挡任何条目", {r["gid"] for r in _wf} == {"773", "774", "775", "776"},
       {r["gid"] for r in _wf} != {"773", "774", "775", "776"})
    # 故障注入：written_hit 三种判据逐一关掉要能红
    _w1 = written_hit("武汉一女子网购垃圾袋客服退款", "", _written)
    ck("门禁判据·event_terms 命中", _w1 is not None, _w1 is None)
    _w2 = written_hit("全新事件某地发生大事没人写过", "", _written)
    ck("门禁判据·无关标题不命中", _w2 is None, _w2 is not None)
    _w3 = written_hit("男子高速刚救下事故司机", "774", _written)
    ck("门禁判据·gid 命中优先", _w3 is not None and _w3.get("gid") == "774",
       _w3 is None or _w3.get("gid") != "774")
    _wd_hot = [r for r in (recommend({"main": [_wd_main_hot], "comment": []},
                                     now=datetime(2026, 11, 25, 12, 0, 0),
                                     written_entries=_written) or []) if r["gid"] == "777"]
    ck("换角度放行理由注明旧角度", _wd_hot and any("已写过" in x for x in _wd_hot[0]["reasons"]),
       not (_wd_hot and any("已写过" in x for x in _wd_hot[0]["reasons"])))

    for n, p in checks:
        print(f"  {'PASS' if p else 'FAIL'}  {n}")
    print("SELF_TEST_ALL_PASS =", ok)
    return 0 if ok else 1


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--category", default=None,
                    help="内容领域，可传多个（空格或逗号分隔）。默认取 DEFAULT_CATEGORIES")
    ap.add_argument("--categories", default="",
                    help="同 --category，支持逗号分隔多领域，如 \"生活,时政社会\"")
    ap.add_argument("--pages", type=int, default=0,
                    help="拉取页数。0 表示自适应：按图文实际占比自动扩页直到凑够 --top 条或触及 --max-pages")
    ap.add_argument("--max-pages", type=int, default=40,
                    help="自适应模式下的页数上限，默认 40（约 1200 条池子）。"
                         "实测同事件去重后 24 页只够 25 条不同事件，32 页才够 30 条")
    ap.add_argument("--limit", type=int, default=30)
    ap.add_argument("--top", type=int, default=TOP)
    ap.add_argument("--no-dedup-events", action="store_true",
                    help="关闭同事件去重（用于对照，正常出榜不要加）")
    ap.add_argument("--dedup-threshold", type=float, default=DEDUP_SIM_THRESHOLD,
                    help="同事件去重的标题相似度阈值，默认 0.50，实测标定见 probe_event.py")
    ap.add_argument("--days", type=int, default=DAYS, help="近 N 天，滚动 N*24 小时，默认 2")
    ap.add_argument("--no-written-dedup", action="store_true",
                    help="关闭已写过去重门禁（用于对照，正常出榜不要加）")
    ap.add_argument("--outdir", default=str(DEFAULT_OUTDIR))
    ap.add_argument("--self-test", action="store_true")
    args = ap.parse_args()
    if args.self_test:
        return self_test()
    if args.days <= 0:
        print("ERROR: --days 必须为正整数")
        return 2

    now = datetime.now()
    cut = now - timedelta(days=args.days)
    st, et = cut.strftime(TIME_FMT), now.strftime(TIME_FMT)
    # 领域解析：--categories 优先，其次 --category（可含空格/逗号分隔多项），最后取默认
    raw = args.categories or (args.category if args.category else "")
    if isinstance(raw, str):
        cats = [c.strip() for c in re.split(r"[,，\s]+", raw) if c.strip()]
    else:
        cats = list(raw)
    if not cats:
        cats = list(DEFAULT_CATEGORIES)
    m.clear_proxy()
    vcache = {}  # gid -> 核验结果，跨扩页复用

    def pull_and_filter(pages):
        """拉取 + 时间校验 + 类型核验 + 涉政过滤，返回 (items, near, kept, dropped)。"""
        its = collect(cats, pages, args.limit, st, et)
        nr = [x for x in its if within_window(x, cut)]
        # 先核验真实内容类型：聚合接口无类型字段，只能逐条向头条信息接口核实 biz_tag。
        # 实测图文仅占池子约 13.5%，所以「拉多少页」必须按真实可用条数自适应，不能拍固定值。
        verify_many(nr, cache=vcache)
        kp, dr = [], []
        for x in nr:
            rs = is_excluded(x)
            if rs:
                dr.append({
                    "title": clean(x.get("title")),
                    "reason": rs,
                    "biz_tag": x.get("_biz_tag") or "",
                    "链接": full_link(x.get("url"), x.get("gid")),
                    "gid": str(x.get("gid") or ""),
                })
            else:
                kp.append(x)
        # 同事件去重放在过滤之后、排序之前：同一事件被多家媒体反复上榜会把 TOP30 挤满。
        # 返回的 kp 已是「不同事件」条数，自适应扩页据此判断是否继续翻页。
        if not args.no_dedup_events:
            kp, dup_rows = dedup_events(kp, args.dedup_threshold)
            dr.extend(dup_rows)
        return its, nr, kp, dr

    pages = args.pages if args.pages > 0 else max(4, min(args.max_pages, 8))
    items, near, kept, dropped = pull_and_filter(pages)
    # 自适应扩页：可用文章不足 --top 时继续翻页，直到凑够或触及上限。
    # 只增不减，已核验结果按 gid 复用，避免重复请求头条接口。
    while args.pages <= 0 and len(kept) < args.top and pages < args.max_pages:
        next_pages = min(args.max_pages, pages * 2)
        print(f"[自适应] {pages} 页可用文章 {len(kept)} 条 < {args.top}，扩到 {next_pages} 页…")
        pages = next_pages
        items, near, kept, dropped = pull_and_filter(pages)
    excluded = len(items) - len(near)
    if not near:
        print(f"ERROR: 近 {args.days} 天窗口内 0 条合格条目，不输出榜单，不用旧文凑数。")
        return 2
    # 四类计数互斥：视频 / 微头条 / 同事件去重 按理由前缀分，其余归入涉政与低质
    video_n = sum(1 for d in dropped if d["reason"].startswith("视频") or d["reason"].startswith("纯视频"))
    micro_n = sum(1 for d in dropped if d["reason"].startswith("微头条"))
    dup_n = sum(1 for d in dropped if d["reason"].startswith("同事件去重"))
    bad_n = len(dropped) - video_n - micro_n - dup_n
    if not kept:
        print(f"ERROR: 近 {args.days} 天窗口内合格且可二创文章条目为 0，不输出榜单。")
        return 2
    # 两榜只从过滤后候选里出，不足按实际条数，绝不补旧文 / 不补被排除项
    take = min(args.top, len(kept))
    main_rank = rank(kept, "readCnt", "commentCnt", take)
    cmt_rank = rank(kept, "commentCnt", "readCnt", take)
    stamp = now.strftime("%Y%m%d_%H%M%S")
    report = {
        "generated_at": now.isoformat(timespec="seconds"),
        "category": "、".join(cats),
        "categories": cats,
        "days": args.days,
        "window": {"start": st, "end": et, "basis": f"滚动 {args.days*24} 小时，非自然日"},
        "time_filter": "服务端 startTime/endTime（YYYY-MM-DD HH:MM:SS）+ 本地 publishTime 二次校验",
        "type_filter": "只保留文章：逐条向 m.toutiao.com/i<gid>/info/ 核验 biz_tag，仅 biz_tag=图文 放行；小视频/中视频/微头条一律排除，核验失败的不放行",
        "event_filter": ("同事件去重：先按事件主题锚点（成品油调价 / 地震，地点与震级冲突不合并）分组，"
                         f"再用稀有 bigram 加权重叠度 ≥ {args.dedup_threshold} 兜底抓近重复标题；"
                         "每组保留阅读量最高的一条") if not args.no_dedup_events else "同事件去重：本次已关闭",
        "dedup_threshold": None if args.no_dedup_events else args.dedup_threshold,
        "verify_api": INFO_API,
        "pool_n": len(items),
        "near_n": len(near),
        "excluded_n": excluded,
        "filtered_n": len(kept),
        "dropped_n": len(dropped),
        "dropped_video_n": video_n,
        "dropped_micro_n": micro_n,
        "dropped_dup_n": dup_n,
        "dropped_bad_n": bad_n,
        "dropped": dropped,
        "sort_basis": "本地候选池计算，主榜 readCnt 降序（同值 commentCnt 降序），参考榜 commentCnt 降序（同值 readCnt 降序）；非平台官方线",
        "total_note": "接口 total=2000 为返回上限，非真实总篇数",
        "short_note": (f"近 {args.days} 天合格 {len(near)} 条，排除视频 {video_n} / 微头条 {micro_n} / "
                       f"同事件去重 {dup_n} / 涉政低质 {bad_n} 条，不同事件可二创文章 {len(kept)} 条，两榜各出 {take} 条")
                      if (take < args.top or dropped) else "",
        "main": [row(it, f"A{i}") for i, it in enumerate(main_rank, 1)],
        "comment": [row(it, f"B{i}") for i, it in enumerate(cmt_rank, 1)],
    }
    written = [] if args.no_written_dedup else load_written_history()
    report["written_dedup"] = {
        "ledger": str(WRITTEN_LEDGER),
        "enabled": not args.no_written_dedup,
        "entries_n": len(written),
        "gate": ("已写过去重门禁：推荐 5 条先判 gid / event_terms≥2 / bigram 重叠≥0.5 是否命中台账；"
                 f"命中且阅读 < {REANGLE_READ_FLOOR:,} 移出推荐池，双榜 30 条不受影响；"
                 f"命中且阅读 ≥ {REANGLE_READ_FLOOR:,} 判「热度太高」例外放行，强制换角度，"
                 "交付后须用 record_written.py 回填台账（新角度）")
              if not args.no_written_dedup else "已写过去重门禁：本次已关闭（--no-written-dedup）",
    }
    report["recommended"] = recommend(report, now=now, written_entries=written)
    outdir = Path(args.outdir)
    outdir.mkdir(parents=True, exist_ok=True)
    md_path = outdir / f"TOP30_{stamp}.md"
    json_path = outdir / f"TOP30_{stamp}.json"
    render(report, md_path)
    payload = json.dumps(report, ensure_ascii=False, indent=2)
    json_path.write_text(payload, encoding="utf-8")
    (outdir / "TOP30_latest.json").write_text(payload, encoding="utf-8")
    print(f"窗口 {st} ~ {et}（近 {args.days} 天）")
    print(f"服务端池 {len(items)} 条，本地合格 {len(near)} 条，排除 {excluded} 条")
    print(f"类型与质量排除 {len(dropped)} 条（视频 {video_n} / 微头条 {micro_n} / 同事件去重 {dup_n} / 涉政低质 {bad_n}），不同事件可二创文章 {len(kept)} 条")
    print(f"主榜 {len(report['main'])} 条，参考榜 {len(report['comment'])} 条")
    wd = report.get("written_dedup") or {}
    if wd.get("enabled", False):
        print(f"已写过去重门禁：台账 {wd['entries_n']} 条（{wd['ledger']}），"
              f"热度异常线 {REANGLE_READ_FLOOR:,}；已写事件低于异常线不进推荐 5 条，高于则换角度放行")
    else:
        print("已写过去重门禁：本次已关闭")
    print("MD  :", md_path)
    print("JSON:", json_path)
    print()
    for r in report["main"]:
        print(f"  {r['编号']}  {r['发布时间']}  阅读 {r['阅读量']:>12}  评论 {r['评论量']:>8}  {r['标题'][:24]}")
        print(f"      链接 {r['链接']}")
    print()
    print("  [参考榜 B：评论量 TOP30]")
    for r in report["comment"]:
        print(f"  {r['编号']}  {r['发布时间']}  阅读 {r['阅读量']:>12}  评论 {r['评论量']:>8}  {r['标题'][:24]}")
        print(f"      链接 {r['链接']}")
    if report.get("recommended"):
        print()
        print(f"  [推荐选题：前 {len(report['recommended'])} 条供参考，停在等用户回复编号，确认后只写这一条]")
        for i, rec in enumerate(report["recommended"]):
            tag = {0: "[首选]", 1: "[次选]", 2: "[第三]"}.get(i, f"[{i+1}]")
            print(f"  {tag} {rec['编号']}  推荐分 {rec['score']}  {rec['标题'][:24]}")
            print(f"      链接 {rec['链接']}")
            for one in rec["reasons"]:
                print(f"      - {one}")
    print()
    print("【停下等确认】已输出双榜与推荐选题清单，须等用户回复 A<数字>/B<数字> 编号后只写这一条，不得自动连产。")
    print("  用户一次给多个编号时按给出顺序逐条执行；未收到编号本轮到此为止。")
    print("  对话内呈现双榜时，须把每条的「链接」列一并带出（照上方 stdout 或 MD 表格，逐行含访问链接），不得只列标题与数值而漏掉链接。")
    return 0


if __name__ == "__main__":
    sys.exit(main())
