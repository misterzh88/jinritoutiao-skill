# -*- coding: utf-8 -*-
"""fetch_stats.py — 步骤9 数据自动取数（2026-12-25 方案1，替代 9.1.1 手动抄数）

为什么独立成一个脚本、并默认关闭
================================================================================
SKILL.md 步骤9 复盘五关定位需要「后台实测值」。此前 9.1.1 唯一路径是用户手动
登录创作者后台逐字段抄数，慢且易抄错。本脚本用 Playwright + 系统 Chrome（零新
依赖，与 capture_real_comments.py 同款架构）直接读自有授权账号后台数据，字段
与 9.1.1 表一一对应，取到值写回 manifest / 选题库偏差列，取不到回落为「-」
（9.1.1 口径：后台无对应字段则标 -，不得臆测）。

定位与红线
--------------------------------------------------------------------------------
  只读，不发布。不碰发布链路（与 2026-11-07「不自动发布」定则不冲突）。
  默认关闭：只有用户明确说「自动取数」才跑；跑不到自动回落现手动路径，
  不阻断复盘。模拟真人节奏（随机延迟 + 持久化登录档案），降低风控面，
  但仍是浏览器自动化，存在平台风控可能，**建议小号先验证**。
  取数结果须人工回读确认后才写进选题库，脚本只产出 JSON，不直接改台账。

数据源（均为 mp.toutiao.com 创作者后台，复用登录态浏览器内 fetch）
--------------------------------------------------------------------------------
  作品数据（五关指标）  /profile_v4/analysis/works-overall/{all,article,video,weitoutiao}
  粉丝画像            /profile_v4/analysis/fans/overview（性别/年龄/地域/机型价格分布）
  收益数据            /profile_v4/analysis/income-overview 等
  单作品详情          /mp/agw/statistic/v2/item/info?item_id=&type=&app_id=1231

用法
================================================================================
  # 取作品数据（默认 all 类型）
  python fetch_stats.py works --user-data-dir toutiao_stats_profile
  # 首跑未登录：加 --login-wait 90，浏览器窗口停留 90s 给你扫码
  python fetch_stats.py works --user-data-dir toutiao_stats_profile --login-wait 90
  # 取粉丝画像
  python fetch_stats.py fans --user-data-dir toutiao_stats_profile
  # 取单作品详情（须给 item_id）
  python fetch_stats.py item --item-id 7412345678 --type 2 --user-data-dir ...
  # 自检（不发网络请求，验证 JSON 解析与缺字段回落）
  python fetch_stats.py --self-test
退出码
  0  成功（产出 JSON）
  1  取数失败或输入错误
  2  自检失败
"""
import json
import re
import sys
import time
import random
from pathlib import Path
from datetime import datetime

# 后台端点（源自公开 toutiao-ops 项目 analytics.js，只读）
WORKS_URLS = {
    "all": "https://mp.toutiao.com/profile_v4/analysis/works-overall/all",
    "article": "https://mp.toutiao.com/profile_v4/analysis/works-overall/article",
    "video": "https://mp.toutiao.com/profile_v4/analysis/works-overall/video",
    "weitoutiao": "https://mp.toutiao.com/profile_v4/analysis/works-overall/weitoutiao",
}
FANS_URL = "https://mp.toutiao.com/profile_v4/analysis/fans/overview"
INCOME_URLS = {
    "all": "https://mp.toutiao.com/profile_v4/analysis/income-overview",
    "article": "https://mp.toutiao.com/profile_v4/analysis/new-income-advertisement",
    "video": "https://mp.toutiao.com/profile_v4/analysis/video-income",
}
ITEM_API = "https://mp.toutiao.com/mp/agw/statistic/v2/item/info?item_id={id}&type={t}&app_id=1231"
LANDING = "https://mp.toutiao.com/profile_v4/manage/content/all"

UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
      "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36")
ARGS = ["--no-sandbox", "--disable-dev-shm-usage"]


def _human_delay(a=0.8, b=1.6):
    time.sleep(random.uniform(a, b))


def _parse_metrics(raw):
    """把后台返回的 metrics dict 规范成 9.1.1 字段。缺字段回落为 '-'，不编造。

    返回 (out_dict, note)。out_dict 键与 9.1.1 表一致。"""
    def pick(*keys, default="-"):
        for k in keys:
            v = raw.get(k)
            if v not in (None, ""):
                return v
        return default
    out = {
        "展现量": pick("show_cnt", "showCount", "impression"),
        "点击率CTR": pick("ctr", "click_rate"),
        "3秒跳出率": pick("3s_bounce_rate", "bounce_rate"),
        "点赞评论率": pick("like_comment_rate"),
        "完读率": pick("read_finish_rate", "finish_rate"),
        "人均停留时长": pick("stay_duration", "avg_duration"),
        "点赞率": pick("like_rate"),
        "评论率": pick("comment_rate"),
        "收藏率": pick("collect_rate"),
        "获利阅读量": pick("profit_read_cnt", "effective_read"),
        "涨粉数": pick("new_fans", "fans_increase"),
        "收益金额": pick("income", "revenue"),
    }
    filled = sum(1 for v in out.values() if v != "-")
    note = f"取到 {filled}/{len(out)} 字段，缺的回落为 -（9.1.1 口径：不臆测）"
    return out, note


def _safe_goto(pg, url, timeout=30000):
    """导航容错：未登录重定向会打断导航（Playwright 报 interrupted），不抛，返回 False。"""
    try:
        pg.goto(url, wait_until="domcontentloaded", timeout=timeout)
        return True
    except Exception:
        return False


# 页面文案正则（第二数据来源，移植自 toutiao-ops extractPageMetrics 思路）。
# API 拦截为空时（2026-12-25 实测：works 页数据接口 URL 不含 analysis 等关键词，
# captured 为 0），从页面可见文案直接提数。键名与 9.1.1 表一致。
PAGE_RULES = [
    ("展现量", r"(?:昨日)?展现量[：:\s]*([\d,\.]+\s*万?)"),
    ("点击率CTR", r"(?:点击率|CTR)[^：:\s\d%]*[：:\s]*([\d\.]+%)"),
    ("3秒跳出率", r"(?:3秒跳出|跳出率)[：:\s]*([\d\.]+%)"),
    ("完读率", r"完读率[：:\s]*([\d\.]+%)"),
    ("人均停留时长", r"(?:人均停留|停留时长|平均停留)[：:\s]*([\d\.]+\s*[sS秒])"),
    ("点赞率", r"点赞率[：:\s]*([\d\.]+%)"),
    ("评论率", r"评论率[：:\s]*([\d\.]+%)"),
    ("收藏率", r"收藏率[：:\s]*([\d\.]+%)"),
    ("获利阅读量", r"获利阅读[：:\s]*([\d,\.]+\s*万?)"),
    # 涨粉数映射 fans 页「昨日粉丝变化数」（2026-12-25 实测文案）
    ("涨粉数", r"(?:昨日粉丝变化数|涨粉)[：:\s\n]*([\d,\-\.]+)"),
    # 收益金额映射 income 页「昨日收益」（12-25 实测：昨日收益/本月/累计/可提现）
    ("收益金额", r"昨日收益[：:\s\n]*([\d,\.]+)"),
    # 账号级核心数据卡与粉丝/收益明细，不在 12 字段表内，经 *_extra 输出
    ("阅读量", r"(?:昨日)?阅读(?:\(播放\))?量[：:\s]*([\d,\.]+\s*万?)"),
    ("点赞量", r"(?:昨日)?点赞量[：:\s]*([\d,\.]+\s*万?)"),
    ("评论量", r"(?:昨日)?评论量[：:\s]*([\d,\.]+\s*万?)"),
    ("近30日收益", r"近30日[：:\s\n]*([\d,\.]+)"),
    ("本月收益", r"本月收益[：:\s\n]*([\d,\.]+)"),
    ("累计收益", r"累计收益[：:\s\n]*([\d,\.]+)"),
    ("可提现金额", r"可提现金额[：:\s\n]*([\d,\.]+)"),
    ("昨日活跃粉丝数", r"昨日活跃粉丝数[：:\s\n]*([\d,]+)"),
    ("昨日活跃粉丝占比", r"昨日活跃粉丝占比[：:\s\n]*([\d\.]+%)"),
    ("昨日粉丝总数", r"昨日粉丝总数[：:\s\n]*([\d,]+)"),
    ("男性占比", r"男性[：:\s\n]*([\d\.]+%)"),
    ("女性占比", r"女性[：:\s\n]*([\d\.]+%)"),
]


def _parse_page_text(text):
    """从页面可见文案提指标。返回命中的 {键: 值}，没命中的键不出现在结果里。"""
    out = {}
    for label, pat in PAGE_RULES:
        m = re.search(pat, str(text or ""))
        if m:
            out[label] = m.group(1).strip()
    return out


def _merge(api_m, dom_m):
    """API 值优先（非 '-'），DOM 文案值补缺。两路都空回落 '-'。"""
    out = {}
    for k, v in api_m.items():
        out[k] = v if v != "-" else dom_m.get(k, "-")
    return out


def _fetch_item(page, item_id, ctype="2"):
    """单作品详情：进后台落地页拿 cookie 上下文，再浏览器内 fetch 统计 API。"""
    url = ITEM_API.format(id=item_id, t=ctype)
    if not _safe_goto(page, LANDING):
        raise RuntimeError("导航被登录重定向打断，疑似未登录")
    _human_delay(1.5, 2.5)
    return page.evaluate(
        "(u) => fetch(u, { credentials: 'include' }).then(r => r.json())", url
    )


def _login_state(pg):
    """三重判定登录态（URL 判定在 JS 重定向落地前会误报已登录，故加后两层）。

    ① URL：含 login/passport 即未登录（快）；
    ② DOM：落地页含「扫码」+「登录」特征文案即未登录（重定向后页面可读）；
    ③ API 探测：浏览器内 fetch 一个必登录端点，响应文本含 "login" 即未登录。
    不臆测响应字段结构，只做全文小写匹配。"""
    cur = pg.url or ""
    if "login" in cur or "passport" in cur:
        return False
    try:
        txt = pg.evaluate("() => document.body ? document.body.innerText.slice(0, 4000) : ''")
    except Exception:
        return False
    if ("扫码" in txt and "登录" in txt) or "请登录" in txt or "登录后" in txt:
        return False
    try:
        probe = pg.evaluate(
            "(u) => fetch(u, { credentials: 'include' }).then(r => r.text()).catch(() => '')",
            ITEM_API.format(id=1, t=2))
        if "login" in str(probe).lower():
            return False
    except Exception:
        return False
    return True


def _ensure_login(pg, login_wait):
    """首跑登录窗口：打开后台首页（未登录会显示扫码页），轮询检测登录态。

    login_wait>0 且未登录时，保持浏览器窗口 open，给用户扫码时间，每 4s 刷新探测一次，
    最长等 login_wait 秒。已登录则直接返回。返回是否最终登录成功。"""
    try:
        pg.goto(LANDING, wait_until="domcontentloaded", timeout=30000)
    except Exception:
        pass  # 未登录时后台重定向会打断导航，属预期；等落地后再判 URL
    _human_delay(4, 6)  # 给 JS 重定向落地时间；即使 URL 未变，DOM 与 API 探测仍能兜底
    if _login_state(pg):
        print("[已登录] 复用登录态，直接取数")
        return True
    print(f"[等待登录] 浏览器窗口已打开，请用头条 App 扫码登录创作者后台（最长 {login_wait}s）...")
    sys.stdout.flush()
    deadline = time.time() + login_wait
    while time.time() < deadline:
        time.sleep(4)
        try:
            pg.reload(wait_until="domcontentloaded", timeout=15000)
        except Exception:
            pass
        _human_delay(1, 2)
        if _login_state(pg):
            print("[登录成功] 开始取数")
            sys.stdout.flush()
            return True
    print(f"[未登录] 等待 {login_wait}s 内未完成扫码，本次按未登录处理（回落 9.1.1 手动抄数）。")
    sys.stdout.flush()
    return False


def _run(cmd, user_data_dir, item_id="", ctype="2", raw_dir="", login_wait=0):
    """cmd: works/fans/income/item。用持久化档案（headless=False）复用登录态最稳。

    raw_dir：原始 JSON 落盘目录。字段映射未标定时 raw 是唯一回读依据，必填。
    login_wait：首跑扫码等待秒数（0=不等待，复用已有登录态）。"""
    from playwright.sync_api import sync_playwright
    pw = sync_playwright().start()
    ctx = pw.chromium.launch_persistent_context(
        user_data_dir=user_data_dir, channel="chrome", headless=False,
        viewport={"width": 1280, "height": 1000}, user_agent=UA, args=ARGS)
    pg = ctx.new_page()
    result = {"command": cmd, "fetched_at": datetime.now().isoformat(timespec="seconds")}
    try:
        # 拦截相关 JSON 响应
        captured = []
        pg.on("response", lambda r: _capture(r, captured, raw_dir or None))
        core = {"展现量", "点击率CTR", "3秒跳出率", "点赞评论率", "完读率",
                "人均停留时长", "点赞率", "评论率", "收藏率", "获利阅读量",
                "涨粉数", "收益金额"}
        # 首跑/无登录态时先给扫码窗口，登录成功才继续取数
        if login_wait > 0:
            _ensure_login(pg, login_wait)
        if cmd == "works":
            url = WORKS_URLS.get("all", WORKS_URLS["all"])
            if not _safe_goto(pg, url):
                raise RuntimeError("导航被登录重定向打断，疑似未登录")
            _human_delay(5, 7)  # 等页面 JS 拉数渲染
            api_m, note = _parse_metrics(_flatten(captured))
            dom_m = _parse_page_text(pg.evaluate(
                "() => document.body ? document.body.innerText : ''"))
            _dump_page_text(raw_dir, cmd, pg)
            result["works"] = _merge(api_m, dom_m)
            result["works_extra"] = {k: v for k, v in dom_m.items() if k not in core}
            result["works_note"] = note + f"；DOM 文案命中 {len(dom_m)} 项"
        elif cmd == "fans":
            if not _safe_goto(pg, FANS_URL):
                raise RuntimeError("导航被登录重定向打断，疑似未登录")
            _human_delay(5, 7)
            api_m, note = _parse_metrics(_flatten(captured))
            dom_m = _parse_page_text(pg.evaluate(
                "() => document.body ? document.body.innerText : ''"))
            _dump_page_text(raw_dir, cmd, pg)
            result["fans"] = _merge(api_m, dom_m)
            result["fans_extra"] = {k: v for k, v in dom_m.items() if k not in core}
            result["fans_note"] = "分布数据见 raw；" + note + f"；DOM 文案命中 {len(dom_m)} 项"
            result["raw"] = _flatten(captured)
        elif cmd == "income":
            url = INCOME_URLS.get("all", INCOME_URLS["all"])
            if not _safe_goto(pg, url):
                raise RuntimeError("导航被登录重定向打断，疑似未登录")
            _human_delay(5, 7)
            api_m, note = _parse_metrics(_flatten(captured))
            dom_m = _parse_page_text(pg.evaluate(
                "() => document.body ? document.body.innerText : ''"))
            _dump_page_text(raw_dir, cmd, pg)
            result["income"] = _merge(api_m, dom_m)
            result["income_extra"] = {k: v for k, v in dom_m.items()
                                      if k not in core}
            result["income_note"] = note + f"；DOM 文案命中 {len(dom_m)} 项"
        elif cmd == "item":
            if not item_id:
                raise ValueError("item 命令须传 --item-id")
            data = _fetch_item(pg, item_id, ctype)
            m, note = _parse_metrics(_flatten([data]))
            result["item"] = m
            result["item_note"] = note
            result["raw"] = data
        else:
            raise ValueError(f"未知命令 {cmd}")
        # 有效数据判定：数据块里有至少一个非 '-' 值
        data_blocks = [v for k, v in result.items()
                       if k in ("works", "fans", "income", "item") and isinstance(v, dict)]
        result["ok"] = any(any(x != "-" for x in b.values()) for b in data_blocks)
        if not result["ok"]:
            result["note"] = ("未取到有效数据：可能未登录或后台无此字段。"
                              "回落 9.1.1 手动抄数路径，不阻断复盘。")
        return (0 if result["ok"] else 1), result
    finally:
        ctx.close()
        pw.stop()


def _dump_page_text(raw_dir, cmd, pg):
    """页面可见文案落盘：字段映射缺项时，这是标定新正则的唯一回读依据。"""
    if not raw_dir:
        return
    try:
        Path(raw_dir).mkdir(parents=True, exist_ok=True)
        txt = pg.evaluate("() => document.body ? document.body.innerText : ''")
        (Path(raw_dir) / f"page_text_{cmd}.txt").write_text(
            str(txt), encoding="utf-8")
    except Exception:
        pass


def _capture(response, sink, raw_dir=None):
    try:
        if "json" not in (response.headers().get("content-type") or ""):
            return
        u = response.url()
        if any(k in u for k in ("analysis", "statistic", "overview", "income", "fans_data", "data_overview")):
            data = response.json()
            sink.append(data)
            # 原始 JSON 落盘：字段映射未标定时 raw 是唯一回读依据，必须留全量
            if raw_dir:
                Path(raw_dir).mkdir(parents=True, exist_ok=True)
                n = len(sink)
                (Path(raw_dir) / f"raw_{n:02d}.json").write_text(
                    json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    except Exception:
        pass


def _flatten(objs):
    """把捕获的多个 JSON 对象拍平成一个 dict（浅合并，后者优先）。"""
    merged = {}
    for o in objs:
        if isinstance(o, dict):
            merged.update(o)
        elif isinstance(o, list):
            for it in o:
                if isinstance(it, dict):
                    merged.update(it)
    return merged


def self_test():
    """不发网络请求：验证缺字段回落 '-' 不编造，与多源 JSON 拍平。"""
    ok = True
    print("=" * 58)
    print("fetch_stats self-test（缺字段回落 / 拍平逻辑，不发网络请求）")
    print("=" * 58)
    # 空 raw → 全 '-'，不编造
    out, note = _parse_metrics({})
    a = all(v == "-" for v in out.values()) and "0/12" in note
    ok = ok and a
    print(f"[{'PASS' if a else 'RED '}] 空 raw 全字段回落 - 不编造")
    # 部分 raw → 有值字段正确，缺的仍是 -
    out2, _ = _parse_metrics({"ctr": "8.2%", "income": 120})
    b = out2["点击率CTR"] == "8.2%" and out2["收益金额"] == 120 and out2["完读率"] == "-"
    ok = ok and b
    print(f"[{'PASS' if b else 'RED '}] 部分 raw 有值正确、缺字段仍 -")
    # 拍平：多 JSON 合并，列表展开
    flat = _flatten([{"a": 1}, {"b": 2}, [{"c": 3}]])
    c = flat.get("a") == 1 and flat.get("b") == 2 and flat.get("c") == 3
    ok = ok and c
    print(f"[{'PASS' if c else 'RED '}] 多源 JSON 拍平正确")
    # DOM 文案提取：命中正确、未命中不出键
    page = "展现量：1.2万 点击率 8.2% 完读率：36.5% 昨日收益 12.34"
    d = _parse_page_text(page)
    d2 = _parse_page_text("完全无关的页面文案")
    e = d.get("点击率CTR") == "8.2%" and d.get("完读率") == "36.5%" and d.get("收益金额") == "12.34" and len(d2) == 0
    ok = ok and e
    print(f"[{'PASS' if e else 'RED '}] DOM 文案提取命中正确、无关页不误报")
    # 合并：API 优先、DOM 补缺、双空回落 -
    m3 = _merge({"点击率CTR": "-", "展现量": "API值"}, {"点击率CTR": "8.2%"})
    f2 = m3["点击率CTR"] == "8.2%" and m3["展现量"] == "API值"
    ok = ok and f2
    print(f"[{'PASS' if f2 else 'RED '}] API 优先、DOM 补缺合并正确")
    print("=" * 58)
    print(f"ALL_PASS = {ok}")
    return ok


def main(argv):
    if "--self-test" in argv or "--selftest" in argv:
        sys.exit(0 if self_test() else 2)
    import argparse
    ap = argparse.ArgumentParser()
    ap.add_argument("command", nargs="?", choices=["works", "fans", "income", "item"])
    ap.add_argument("--user-data-dir", required=True, help="持久化浏览器档案路径（复用已登录会话）")
    ap.add_argument("--item-id", default="")
    ap.add_argument("--type", default="2", help="作品类型 2=图文/微头条 3=视频")
    ap.add_argument("--out", default="", help="结果 JSON 输出路径（可选）")
    ap.add_argument("--out-dir", default="", help="原始 JSON 落盘目录（缺省 <user-data-dir>/raw）")
    ap.add_argument("--login-wait", type=int, default=0,
                    help="首跑扫码等待秒数（0=不等待，复用已有登录态；建议 90）")
    a = ap.parse_args()
    if not a.command:
        ap.print_help()
        sys.exit(1)
    Path(a.user_data_dir).mkdir(parents=True, exist_ok=True)
    # 原始 JSON 落盘目录：字段映射未标定时 raw 是唯一回读依据，默认放档案目录下
    raw_dir = a.out_dir or str(Path(a.user_data_dir) / "raw")
    try:
        rc, result = _run(a.command, a.user_data_dir, item_id=a.item_id, ctype=a.type,
                          raw_dir=raw_dir, login_wait=a.login_wait)
    except Exception as e:
        print(f"[取数失败] {type(e).__name__}: {e} → 回落 9.1.1 手动抄数路径，不阻断复盘。")
        sys.exit(1)
    result["raw_dir"] = raw_dir
    # 写回结果 JSON（供复盘读取），再打印
    payload = json.dumps(result, ensure_ascii=False, indent=2)
    print(payload)
    outp = a.out or f"stats_{a.command}_{datetime.now():%Y%m%d_%H%M}.json"
    Path(outp).write_text(payload, encoding="utf-8")
    print(f"[已写] {outp}")
    sys.exit(rc)


if __name__ == "__main__":
    main(sys.argv[1:])
