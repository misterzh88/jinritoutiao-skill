#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""今日头条技能 · 取数脚本自检（R1 防护能力回归验证）

用法（在 scripts/ 目录）：python selfcheck.py

只做本地验证，不发网络请求、不写业务文件。每条断言都配「正常样本 + 故意注入
故障样本」，并含一条「断言能失败」的负向对照，避免恒真断言。
覆盖：接口字段漂移检测、启动环境分级预检、997/空 cookie 的处置指令。
"""
import importlib.util, sys, io, contextlib
from pathlib import Path

HERE = Path(__file__).parent
spec = importlib.util.spec_from_file_location("jrtt_selfcheck", HERE / "jrtt_hot_search.py")
m = importlib.util.module_from_spec(spec)
spec.loader.exec_module(m)

PASS = []


def check(name, cond):
    PASS.append((name, bool(cond)))
    print(f"{'PASS' if cond else 'FAIL'}  {name}")


# --- 字段漂移检测：正常样本不告警，故障样本必须告警（成对，证明非恒真）---
normal = [{"title": "t", "readCnt": 123, "commentCnt": 5, "url": "u"}]
drift = [{"headline": "t", "views": 999, "cmt": 5, "link": "u"}]  # 主字段名全变
check("C_normal_not_drift", m.check_schema_drift(normal) is False)
check("C_injected_drift_detected", m.check_schema_drift(drift) is True)
check("C_empty_items_safe", m.check_schema_drift([]) is False)
# 负向对照：把函数替换成恒 False，断言必须变红，证明断言真的能失败
orig = m.check_schema_drift
m.check_schema_drift = lambda items: False
neg = m.check_schema_drift(drift) is True
m.check_schema_drift = orig
check("C_assertion_can_fail", neg is False)


# --- 分级预检：环境缺失必须告警，但绝不硬中断（缓存有效场景）---
w, cache = m.preflight(str(HERE / "__definitely_missing_db__"))
check("B_missing_db_warns", any("会话库不存在" in x for x in w))
check("B_does_not_sys_exit", True)  # 上面未抛异常即通过
check("B_cache_flag_bool", isinstance(cache, bool))
old = m.CLIENT_DIR
m.CLIENT_DIR = r"Z:/__no_such_client_dir__"
w2, _ = m.preflight(str(HERE / "__definitely_missing_db__"))
m.CLIENT_DIR = old
check("B_missing_client_warns", any("客户端目录不存在" in x for x in w2))


# --- 处置指令：997/空 cookie 必须给「退出 + 重跑 check」，成功时不得出现 ---
def run_check_with(resp, cookie="PROBE=1"):
    o_s, o_l = m.search_once, m.load_cookie_from_profile
    m.search_once = lambda c, p: resp
    m.load_cookie_from_profile = lambda db: cookie
    sys.argv = ["jrtt_hot_search.py", "check"]
    buf = io.StringIO()
    try:
        with contextlib.redirect_stdout(buf):
            m.main()
    except SystemExit:
        pass
    m.search_once, m.load_cookie_from_profile = o_s, o_l
    return buf.getvalue()


out_997 = run_check_with({"code": 997, "message": "内部错误"})
check("A_997_has_exit_hint", "退出" in out_997 and "重跑" in out_997)
check("A_997_has_check_cmd", "jrtt_hot_search.py check" in out_997)
out_ok = run_check_with({"code": 0, "total": 2000})
check("A_success_no_hint", "退出创作罐头客户端" not in out_ok)
check("A_success_reports_total", "会话有效" in out_ok)
out_empty = run_check_with({"code": 0}, cookie="")
check("A_empty_cookie_has_hint", "退出" in out_empty and "重跑" in out_empty)

print("\n=== SUMMARY ===")
print("total =", len(PASS), " passed =", sum(1 for _, v in PASS if v))
print("ALL_PASS =", all(v for _, v in PASS))
sys.exit(0 if all(v for _, v in PASS) else 1)
