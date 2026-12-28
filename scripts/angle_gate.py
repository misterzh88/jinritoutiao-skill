#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""angle_gate.py — 增量角度单闸（2026-12-26 新增，P0-2，对标 toutiao-hotpen 强制增量节点）。

反洗稿定则：写正文前先列「增量角度单」并写进 manifest.angle_sheet：
  {
    "angle_sheet": {
      "common":      ["角度1", "角度2", "角度3"],   # ≥3 个常见角度（全网都会这么写的）
      "incremental": ["增量1", "增量2"]            # ≥2 个增量角度（别人不写、本篇要写的）
    }
  }
判据（纯结构校验，模型无关）：
  A1 common ≥3 条
  A2 incremental ≥2 条
  A3 incremental 与 common 无文本重叠（互不为子串）
  A4 每条 ≥8 字（太短说明没想清楚）
任一 FAIL 退出码 1，禁止进入正文写作。

用法：
  python angle_gate.py <manifest.json> [--selftest]
"""
import json
import sys


def scan(manifest):
    fails, lines = [], []
    sheet = manifest.get("angle_sheet")
    lines.append(f"增量角度单：{'有' if isinstance(sheet, dict) else '缺'}")
    if not isinstance(sheet, dict):
        fails.append("A0 缺 angle_sheet：写正文前先列「3 常见角度 + ≥2 增量角度」写进 manifest.angle_sheet，防洗稿定性。")
        return fails, lines
    common = [str(x).strip() for x in sheet.get("common", []) if str(x).strip()]
    incr = [str(x).strip() for x in sheet.get("incremental", []) if str(x).strip()]
    lines.append(f"常见角度 {len(common)} 条 / 增量角度 {len(incr)} 条")
    if len(common) < 3:
        fails.append(f"A1 常见角度仅 {len(common)} 条，须 ≥3（先承认全网都会怎么写，才能避开）。")
    if len(incr) < 2:
        fails.append(f"A2 增量角度仅 {len(incr)} 条，须 ≥2（拒绝纯搬运的核心证据）。")
    if len(incr) >= 2 and len(common) >= 3:
        for i in incr:
            for c in common:
                if i in c or c in i:
                    fails.append(f"A3 增量角度「{i[:16]}…」与常见角度「{c[:16]}…」文本重叠，增量必须避开常见写法。")
        short = [x for x in common + incr if len(x) < 8]
        if short:
            fails.append("A4 角度描述过短（<8 字）：{}，说明还没想清楚，写具体。".format("、".join(short)))
    if fails:
        lines.append("VERDICT = FAIL")
    else:
        lines.append("VERDICT = PASS")
    return fails, lines


def selftest():
    checks = []

    def ck(name, cond):
        checks.append((name, bool(cond)))

    f, _ = scan({})
    ck("A0 缺角度单 FAIL", bool(f) and any("A0" in x for x in f))

    m = {"angle_sheet": {"common": ["角度一哈哈哈哈哈", "角度二哈哈哈哈哈", "角度三哈哈哈哈哈"],
                         "incremental": ["增量一哈哈哈哈哈哈", "增量二哈哈哈哈哈哈"]}}
    f, _ = scan(m)
    ck("结构齐全 PASS", not f)

    m2 = {"angle_sheet": {"common": ["角度一哈哈哈哈", "角度二哈哈哈哈"],
                          "incremental": ["增量一哈哈哈哈哈"]}}
    f, _ = scan(m2)
    ck("A1/A2 不足 FAIL", bool(f) and any("A1" in x for x in f) and any("A2" in x for x in f))

    m3 = {"angle_sheet": {"common": ["角度一哈哈哈哈", "角度二哈哈哈哈", "增量二哈哈哈哈哈"],
                          "incremental": ["增量一哈哈哈哈哈", "增量二哈哈哈哈哈"]}}
    f, _ = scan(m3)
    ck("A3 重叠 FAIL", bool(f) and any("A3" in x for x in f))

    m4 = {"angle_sheet": {"common": ["短", "角度二哈哈哈哈", "角度三哈哈哈哈"],
                          "incremental": ["增量一哈哈哈哈哈", "增量二哈哈哈哈哈"]}}
    f, _ = scan(m4)
    ck("A4 过短 FAIL", bool(f) and any("A4" in x for x in f))

    ok = all(p for _, p in checks)
    for n, p in checks:
        print(f"  {'PASS' if p else 'FAIL'}  {n}")
    print("SELF_TEST_ALL_PASS =", ok)
    return 0 if ok else 1


def main():
    import argparse
    ap = argparse.ArgumentParser(description="增量角度单闸（反洗稿）")
    ap.add_argument("manifest", nargs="?")
    ap.add_argument("--selftest", "--self-test", dest="selftest", action="store_true")
    a = ap.parse_args()
    if a.selftest:
        return selftest()
    if not a.manifest:
        print("用法: python angle_gate.py <manifest.json> | --selftest")
        return 1
    data = json.loads(open(a.manifest, encoding="utf-8").read())
    fails, lines = scan(data)
    print("\n".join(lines))
    for f in fails:
        print("FAIL  " + f)
    return 1 if fails else 0


if __name__ == "__main__":
    sys.exit(main())
