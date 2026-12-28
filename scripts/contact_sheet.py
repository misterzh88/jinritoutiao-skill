#!/usr/bin/env python3
"""contact_sheet.py — 待核图拼图（Token 纪律第 1 条，2026-12-26）。

把 5-8 张待核同题图拼成一张 contact sheet，每张缩至 480 宽、左上角标编号，
一次 ViewImage 看完全部并回填 manifest 各图 visual_subject，替代逐张看图。

用法：
  python contact_sheet.py <img1> <img2> ... [--out out.jpg] [--cols 3]
  python contact_sheet.py --dir <目录> --pattern "img_同题_*.jpg" [--out out.jpg]

退出码：0 成功；1 参数/文件错误。
"""
import argparse
import glob
import os
import sys

from PIL import Image, ImageDraw, ImageFont

CELL_W = 480
LABEL_H = 34
BG = (18, 18, 18)
FG = (255, 255, 255)


def _font(size=22):
    for name in ("msyh.ttc", "simhei.ttf", "simsun.ttc", "arial.ttf"):
        try:
            return ImageFont.truetype(name, size)
        except OSError:
            continue
    return ImageFont.load_default()


def load_cells(paths):
    cells = []
    for i, p in enumerate(paths, 1):
        im = Image.open(p).convert("RGB")
        w, h = im.size
        nh = max(1, int(h * CELL_W / w))
        cells.append((i, p, im.resize((CELL_W, nh))))
    return cells


def build(cells, cols, out):
    rows = (len(cells) + cols - 1) // cols
    row_h = []
    for r in range(rows):
        hs = [c[2].height for c in cells[r * cols:(r + 1) * cols]]
        row_h.append(max(hs) + LABEL_H)
    W = cols * CELL_W + (cols + 1) * 8
    H = sum(row_h) + (rows + 1) * 8
    sheet = Image.new("RGB", (W, H), BG)
    d = ImageDraw.Draw(sheet)
    f = _font()
    y = 8
    for r in range(rows):
        x = 8
        for c in cells[r * cols:(r + 1) * cols]:
            idx, path, im = c
            d.rectangle([x, y, x + CELL_W, y + LABEL_H - 4], fill=(40, 40, 40))
            d.text((x + 6, y + 4), f"#{idx}  {os.path.basename(path)}", fill=FG, font=f)
            sheet.paste(im, (x, y + LABEL_H))
            x += CELL_W + 8
        y += row_h[r] + 8
    sheet.save(out, quality=88)
    return sheet.size


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("images", nargs="*")
    ap.add_argument("--dir", help="目录 + --pattern 批量取图")
    ap.add_argument("--pattern", default="img_同题_*.jpg")
    ap.add_argument("--out", default=None)
    ap.add_argument("--cols", type=int, default=3)
    a = ap.parse_args()
    paths = list(a.images)
    if a.dir:
        paths += sorted(glob.glob(os.path.join(a.dir, a.pattern)))
    if not paths:
        print("ERROR: 未指定图片")
        sys.exit(1)
    missing = [p for p in paths if not os.path.isfile(p)]
    if missing:
        print("ERROR: 文件不存在:", missing)
        sys.exit(1)
    out = a.out or os.path.join(os.path.dirname(os.path.abspath(paths[0])), "contact_sheet.jpg")
    cells = load_cells(paths)
    w, h = build(cells, max(1, a.cols), out)
    print(f"OK {out}  {w}x{h}  共 {len(cells)} 张（编号①=图1 …）")


if __name__ == "__main__":
    main()
