# -*- coding: utf-8 -*-
"""今日头条技能 · 评论截图红椭圆标注（2026-11-26 用户定则驱动）

用户定则：评论截图不只是图讲解，须在截图上用红色椭圆圈出重点评论正文，
让读者一眼看到被圈出的那条评论。本脚本对 img_评论观点_*.jpg 在正文区画
红色椭圆（避开顶部昵称打码带，圈住正文区），--inplace 原地改并留原图备份。

用法:
  python annotate_comment_ellipse.py <img_评论观点_*.jpg ...> [--inplace] [--outdir DIR]
  # --inplace：原地改写，原图备份到 outdir/原图备份/<stem>_未画椭圆.jpg
  # 门禁检测：comment_gate.py 读图统计「近红像素」占比判断是否已画椭圆。
  # 自检: --self-test

椭圆几何（相对卡宽高，稳健适配不同评论卡高度）：
  顶部 0.0~0.24h 是昵称+头像打码带（capture_real_comments.py 已马赛克），
  正文区在其下。椭圆中心 (0.50w, 0.58h)，半轴 a=0.46w、b=0.30h，红 (230,30,30) 线宽 4px。
"""
import sys, argparse
from pathlib import Path
from PIL import Image, ImageDraw


def draw_ellipse(im):
    """在 im 上画红椭圆圈正文区，返回 ImageDraw 是否成功。"""
    w, h = im.size
    cx, cy = 0.50 * w, 0.58 * h
    a, b = 0.46 * w, 0.30 * h
    box = [cx - a, cy - b, cx + a, cy + b]
    d = ImageDraw.Draw(im)
    for i in range(4):  # 多描几遍让红线更实
        d.ellipse(box, outline=(230, 30, 30), width=4 - i)
    return True


def red_ratio(im):
    """统计近红像素（红椭圆）占比，供 comment_gate 检测是否已画椭圆。"""
    px = im.convert("RGB").load()
    w, h = im.size
    total = w * h
    cnt = 0
    for y in range(0, h, 2):
        for x in range(0, w, 2):
            r, g, b = px[x, y]
            if r > 180 and g < 90 and b < 90 and (r - g) > 80 and (r - b) > 80:
                cnt += 1
    return cnt / (total / 4.0)  # 抽样 1/4，折算回全图比例


def annotate(files, inplace, outdir):
    from PIL import Image as _I
    out = []
    for f in files:
        p = Path(f)
        im = _I.open(p).convert("RGB")
        draw_ellipse(im)
        if inplace:
            bak = (Path(outdir) / "原图备份") if outdir else p.parent / "原图备份"
            bak.mkdir(parents=True, exist_ok=True)
            stem = p.stem
            orig = _I.open(p).convert("RGB")
            orig.save(bak / f"{stem}_未画椭圆.jpg", "JPEG", quality=95)
            im.save(p, "JPEG", quality=92)
            print(f"[inplace] {p.name} 已画红椭圆，原图备份 {bak / (stem + '_未画椭圆.jpg')}")
        else:
            o = Path(outdir or p.parent) / p.name
            im.save(o, "JPEG", quality=92)
            print(f"[out] {o}")
        out.append(str(p))
    return out


def self_test():
    from PIL import Image as _I
    print("red-ellipse self-test")
    im = _I.new("RGB", (628, 126), (255, 255, 255))
    assert red_ratio(im) < 0.001, "白底图红色占比应接近 0"
    draw_ellipse(im)
    rr = red_ratio(im)
    assert rr > 0.004, f"画椭圆后红色占比 {rr:.4f} 应 >0.004"
    print(f"[PASS] 白底→画椭圆 红色占比 {rr:.4f}")
    print("ALL_PASS = True")


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("files", nargs="*")
    ap.add_argument("--inplace", action="store_true")
    ap.add_argument("--outdir", default="")
    ap.add_argument("--self-test", action="store_true")
    a = ap.parse_args()
    if a.self_test:
        self_test()
        sys.exit(0)
    if not a.files:
        self_test()
        sys.exit(0)
    sys.exit(0 if annotate(a.files, a.inplace, a.outdir) else 2)
