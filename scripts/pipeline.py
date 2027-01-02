# -*- coding: utf-8 -*-
"""pipeline.py - P0 后半程一键出稿（把标题批处理、朱雀探测、十闸、出稿、自检、发布包串成一条命令）

用法:
  python pipeline.py <manifest.json> <outdir> [选项]
选项:
  --final DIR      正式出稿后把 docx 复制到 DIR（交付目录）
  --titles FILE    标题候选文件（每行一条），先跑 title_batch 并校验 manifest.title 在候选内且通过，不过即停
  --no-zhuque      跳过朱雀实测（沿用 manifest.zhuque 已有记录）
  --skip-preflight 跳过依赖体检
  --dry            只跑到十闸预检（--gate-only）为止，不出稿
  --no-pack        不出发布包
  --skip-selfcheck 不跑成稿自检

步骤（每步一行结论，失败即停并打印截断后的失败详情）:
  preflight -> [titles] -> quick_check -> zhuque_probe -> build_article --gate-only
  -> build_article 正式出稿 -> selfcheck_viral + selfcheck_images -> build_publish_pack
"""
import argparse
import glob
import io
import re
import os
import subprocess
import sys

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8", errors="replace")
HERE = os.path.dirname(os.path.abspath(__file__))


def run(cmd, timeout=1200):
    r = subprocess.run([sys.executable] + cmd, capture_output=True, text=True,
                       encoding="utf-8", errors="replace", timeout=timeout)
    return r.returncode, (r.stdout or "") + (r.stderr or "")


def tail(out, n=6, width=96):
    lines = [l.rstrip() for l in out.splitlines() if l.strip()]
    return [l if len(l) <= width else l[: width - 1] + "…" for l in lines[-n:]]


def fail(title, out):
    print("失败于 %s" % title)
    for l in tail(out, 10):
        print("  " + l)
    sys.exit(1)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("manifest")
    ap.add_argument("outdir")
    ap.add_argument("--final")
    ap.add_argument("--titles")
    ap.add_argument("--no-zhuque", action="store_true")
    ap.add_argument("--skip-preflight", action="store_true")
    ap.add_argument("--dry", action="store_true")
    ap.add_argument("--no-pack", action="store_true")
    ap.add_argument("--skip-selfcheck", action="store_true")
    a = ap.parse_args()
    man = os.path.abspath(a.manifest)
    out = os.path.abspath(a.outdir)
    S = lambda name: os.path.join(HERE, name)

    # 0 preflight
    if not a.skip_preflight:
        rc, o = run([S("preflight.py")], 120)
        print("preflight: %s" % ("OK" if rc == 0 else "需处理（继续）"))
        for l in tail(o, 2, 110):
            print("  " + l)

    # 1 titles
    if a.titles:
        rc, o = run([S("title_batch.py"), "--file", os.path.abspath(a.titles)], 300)
        print("title_batch: %s" % ("PASS" if rc == 0 else "RED"))
        for l in o.splitlines():
            if l.strip() and (l.strip().startswith(("序", "批量结论", "✅", "❌")) or l.strip()[0:1].isdigit() or l.strip().startswith("#")):
                print("  " + (l if len(l) <= 110 else l[:109] + "…"))
        import json as _json
        title = _json.load(open(man, encoding="utf-8")).get("title", "")
        ok_self = False
        for l in o.splitlines():
            mm = re.match(r"^\s*\d+\s+(\d+)\s+\d+\s+\S+\s+\d+\s+Y\s+Y\s+Y\s+PASS\s*$", l)
            if mm and int(mm.group(1)) == len(title):
                ok_self = True
        print("  manifest.title 过闸: %s" % ("是" if ok_self else "否（请核对标题或重新批测）"))
        if rc != 0:
            fail("title_batch（批量 RED）", o)
        if not ok_self:
            sys.exit("标题批处理通过但 manifest.title 未在过闸行中，停。")

    # 2 quick_check
    rc, o = run([S("quick_check.py"), man], 180)
    print("quick_check: rc=%d" % rc)
    keep = [l for l in o.splitlines() if any(k in l for k in ("正文汉字", "CV", "口语密度", "人味", "ai_flavor", "微头条汉字"))]
    for l in keep[:8]:
        print("  " + l.strip()[:108])
    if rc != 0:
        fail("quick_check", o)

    # 3 zhuque_probe
    if not a.no_zhuque:
        rc, o = run([S("zhuque_probe.py"), "--manifest", man], 600)
        print("zhuque_probe: rc=%d" % rc)
        for l in tail(o, 3, 110):
            print("  " + l)

    # 4 gate-only
    rc, o = run([S("build_article.py"), man, out + os.sep, "--gate-only"], 600)
    print("十闸预检: %s" % ("PASS" if rc == 0 else "FAIL"))
    for l in tail(o, 4, 110):
        print("  " + l)
    if rc != 0:
        fail("十闸预检", o)
    if a.dry:
        print("dry 结束，未出稿。")
        return

    # 5 正式出稿
    cmd = [S("build_article.py"), man, out + os.sep]
    if a.final:
        cmd += ["--final", os.path.abspath(a.final)]
    rc, o = run(cmd, 600)
    print("正式出稿: %s" % ("OK" if rc == 0 else "FAIL"))
    if rc != 0:
        fail("正式出稿", o)
    docs = sorted(glob.glob(os.path.join(out, "article_*.docx")), key=os.path.getmtime)
    if not docs:
        sys.exit("未找到生成的 article_*.docx")
    docx = docs[-1]
    print("  docx: %s (%d KB)" % (os.path.basename(docx), os.path.getsize(docx) // 1024))

    # 6 selfcheck
    if not a.skip_selfcheck:
        rc1, o1 = run([S("selfcheck_viral.py"), man], 300)
        rc2, o2 = run([S("selfcheck_images.py"), "--manifest", man, "--outdir", os.path.join(out, "output"), "--docx", docx], 300)
        print("selfcheck_viral: %s | selfcheck_images: %s" % ("PASS" if rc1 == 0 else "FAIL", "PASS" if rc2 == 0 else "FAIL"))
        for l in tail(o1, 2, 100) + tail(o2, 2, 100):
            print("  " + l)
        if rc1 != 0:
            fail("selfcheck_viral", o1)
        if rc2 != 0:
            fail("selfcheck_images", o2)

    # 7 publish pack
    if not a.no_pack:
        rc, o = run([S("build_publish_pack.py"), man, out + os.sep], 300)
        print("发布包: %s" % ("OK（已落 outdir）" if rc == 0 else "FAIL"))
        if rc != 0:
            fail("build_publish_pack", o)

    print("全链完成。")


if __name__ == "__main__":
    main()
