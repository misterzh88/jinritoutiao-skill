# -*- coding: utf-8 -*-
"""今日头条技能 · 配图重点红圈标注（步骤 6 后置处理）

用途：把配图中「要读者看的那一块」用红色圈出来，突出关键证据（通报红头、数字、
人物面孔、破损部位、聊天记录要点、评论爆点句等）。头条图文里红圈是最有效的
视线引导手段，但圈错位置比不圈更糟，因此本脚本只按人工给定的框画，不做自动检测。

设计原则
  1. 坐标为相对值 0-1（x1,y1,x2,y2），不随原图分辨率变化，换图可复用。
  2. 只画框，不裁图、不改构图，保留完整上下文（裁掉的图无法自证真实性）。
  3. 默认输出新文件 *_标注.jpg，绝不覆盖原图，原图始终是事实基准。
  4. 线宽按短边比例自适应，小图也看得见、大图不过粗。

用法
  # 单框
  python annotate_redcircle.py img_01_通报.jpg --boxes "0.18,0.42,0.78,0.62"

  # 多框（分号分隔）
  python annotate_redcircle.py img_02_评论.jpg --boxes "0.05,0.30,0.95,0.45;0.05,0.60,0.95,0.72"

  # 批量：把标注定义写成 json 一次跑完
  # {"files":[{"path":"img_01.jpg","boxes":[[0.2,0.4,0.8,0.6]]}]}
  python annotate_redcircle.py --manifest 标注清单.json

  # 自检
  python annotate_redcircle.py --self-test
"""
import argparse
import json
import sys
from pathlib import Path

try:
    from PIL import Image, ImageDraw
except ImportError:
    print("ERROR: 需要 Pillow。pip install Pillow")
    sys.exit(3)

RED = (230, 20, 20)
# 线宽 = 短边 * WIDTH_RATIO，夹在 [MIN_W, MAX_W] 之间
# 2026-11-13 沉淀（用户反馈「圈出来的不好显示」）：下限从 3px 提到 6px，
# 缩略显示（docx/头条预览压到 300px 宽时）仍清晰可辨，不做细线。
# 2026-11-13 二次沉淀（用户反馈「红框线太粗遮住文字」）：圈文字截图时 6~16px
# 直接压住字。降到 0.005 / [3,8]，600~1000px 宽的评论截图线宽 3~5px，
# 缩略后仍可辨且不遮字。圈大面积画面（水表、风景）可再手动加粗。
WIDTH_RATIO = 0.005
MIN_W, MAX_W = 3, 8


def parse_boxes(s):
    """解析 "x1,y1,x2,y2;x1,y1,x2,y2" 为 [(x1,y1,x2,y2), ...]，全部校验在 0-1。"""
    if not s:
        return []
    out = []
    for seg in str(s).split(";"):
        seg = seg.strip()
        if not seg:
            continue
        parts = [p.strip() for p in seg.split(",")]
        if len(parts) != 4:
            raise ValueError(f"框需 4 个数值 x1,y1,x2,y2，收到 {len(parts)} 个：{seg}")
        try:
            vals = [float(p) for p in parts]
        except ValueError:
            raise ValueError(f"框内有非数值：{seg}")
        for v in vals:
            if not (0.0 <= v <= 1.0):
                raise ValueError(f"相对坐标须在 0-1 之间，收到 {v}（{seg}）")
        x1, y1, x2, y2 = vals
        if x1 >= x2 or y1 >= y2:
            raise ValueError(f"框需满足 x1<x2 且 y1<y2，收到 {seg}")
        out.append((x1, y1, x2, y2))
    return out


def validate_box(b):
    """与 parse_boxes 同规则，供 manifest 路径复用。"""
    if len(b) != 4:
        raise ValueError(f"框需 4 个数值，收到 {b}")
    vals = [float(v) for v in b]
    for v in vals:
        if not (0.0 <= v <= 1.0):
            raise ValueError(f"相对坐标须在 0-1 之间，收到 {v}")
    x1, y1, x2, y2 = vals
    if x1 >= x2 or y1 >= y2:
        raise ValueError(f"框需满足 x1<x2 且 y1<y2，收到 {b}")
    return (x1, y1, x2, y2)


def line_width(w, h):
    wd = int(min(w, h) * WIDTH_RATIO)
    return max(MIN_W, min(MAX_W, wd))


def annotate(src, boxes, out=None, ellipse=True, label=None):
    """在 src 上画红圈，返回输出路径。boxes 为相对坐标列表。

    ellipse=True 画椭圆（焦点感强、不遮挡矩形区域的边角），False 画圆角矩形
    （适合圈表格行、聊天记录这类需要完整边界的内容）。"""
    src_p = Path(src)
    if not src_p.exists():
        raise FileNotFoundError(f"找不到图片：{src_p}")
    if not boxes:
        raise ValueError("boxes 为空，不做无意义复制；请给出至少 1 个框")

    im = Image.open(src_p)
    if im.mode not in ("RGB", "L"):
        im = im.convert("RGB")
    W, H = im.size
    lw = line_width(W, H)
    draw = ImageDraw.Draw(im)

    for (x1, y1, x2, y2) in boxes:
        px1, py1 = int(x1 * W), int(y1 * H)
        px2, py2 = int(x2 * W), int(y2 * H)
        # 内缩半个线宽，避免线被图片边缘裁掉半条
        px1, py1 = max(px1, lw // 2), max(py1, lw // 2)
        px2, py2 = min(px2, W - lw // 2 - 1), min(py2, H - lw // 2 - 1)
        if ellipse:
            draw.ellipse([px1, py1, px2, py2], outline=RED, width=lw)
        else:
            # 单层圆角矩形：半径取短边 1/12，最像通用标注笔迹。
            # 2026-11-14 沉淀（用户反馈「评论图被画成双长方形红框」）：旧实现画了两条
            # 完整 rectangle 再叠 4 个角弧，两矩形十字交叉 → 视觉上叠成双层。
            # 改用 PIL rounded_rectangle 一次性画单层，彻底消除双框。
            r = max(6, min((px2 - px1), (py2 - py1)) // 12)
            r = min(r, max(1, (px2 - px1) // 2), max(1, (py2 - py1) // 2))  # 半径不超过半宽
            draw.rounded_rectangle([px1, py1, px2, py2], radius=r, outline=RED, width=lw)

    if label:
        try:
            draw.text((lw * 2, lw * 2), str(label), fill=RED)
        except Exception:
            pass

    if out is None:
        out_p = src_p.with_name(src_p.stem + "_标注" + src_p.suffix)
    else:
        out_p = Path(out)
    out_p.parent.mkdir(parents=True, exist_ok=True)
    im.save(out_p, quality=92)
    return out_p


def run_manifest(mpath):
    mp = Path(mpath)
    data = json.loads(mp.read_text(encoding="utf-8"))
    files = data.get("files") or []
    if not files:
        print("ERROR: manifest 里没有 files")
        return 2
    ok, fail = 0, 0
    for f in files:
        try:
            boxes = [validate_box(b) for b in (f.get("boxes") or [])]
            p = annotate(f["path"], boxes, f.get("out"),
                         ellipse=f.get("ellipse", True), label=f.get("label"))
            print(f"[OK]   {f['path']} -> {p}（{len(boxes)} 个框）")
            ok += 1
        except Exception as e:
            print(f"[FAIL] {f.get('path')}：{e}")
            fail += 1
    print(f"\n完成 {ok} 张，失败 {fail} 张")
    return 0 if fail == 0 else 1


def self_test():
    import tempfile
    ok, checks = True, []

    def ck(name, good, bad):
        nonlocal ok
        passed = bool(good) and not bool(bad)
        checks.append((name, passed))
        if not passed:
            ok = False

    # 解析
    ck("单框解析", len(parse_boxes("0.1,0.2,0.8,0.6")) == 1, len(parse_boxes("0.1,0.2,0.8,0.6")) == 2)
    ck("多框解析", len(parse_boxes("0.1,0.2,0.8,0.4;0.1,0.5,0.8,0.7")) == 2,
       len(parse_boxes("0.1,0.2,0.8,0.4;0.1,0.5,0.8,0.7")) == 1)
    ck("空串返回空列表", parse_boxes("") == [], parse_boxes("") != [])
    ck("坐标越界被拒", _raises(lambda: parse_boxes("0.1,0.2,1.8,0.6")),
       not _raises(lambda: parse_boxes("0.1,0.2,1.8,0.6")))
    ck("x1>=x2 被拒", _raises(lambda: parse_boxes("0.8,0.2,0.3,0.6")),
       not _raises(lambda: parse_boxes("0.8,0.2,0.3,0.6")))
    ck("y1>=y2 被拒", _raises(lambda: parse_boxes("0.1,0.6,0.8,0.2")),
       not _raises(lambda: parse_boxes("0.1,0.6,0.8,0.2")))
    ck("数值个数不对被拒", _raises(lambda: parse_boxes("0.1,0.2,0.8")),
       not _raises(lambda: parse_boxes("0.1,0.2,0.8")))
    ck("非数值被拒", _raises(lambda: parse_boxes("a,b,c,d")), not _raises(lambda: parse_boxes("a,b,c,d")))
    # 线宽自适应
    ck("小图线宽不低于下限", line_width(300, 200) == MIN_W, line_width(300, 200) < MIN_W)
    ck("大图线宽不超过上限", line_width(4000, 3000) == MAX_W, line_width(4000, 3000) > MAX_W)
    # 真实画图：红圈必须真的落到像素上
    with tempfile.TemporaryDirectory() as td:
        src = Path(td) / "t.jpg"
        Image.new("RGB", (400, 300), (255, 255, 255)).save(src, quality=95)
        out = annotate(src, [(0.2, 0.2, 0.8, 0.8)], Path(td) / "o.jpg")
        im = Image.open(out).convert("RGB")
        # 扫描原图中心线，必须出现红色像素
        reds = 0
        for y in range(im.height):
            r, g, b = im.getpixel((im.width // 2, y))
            if r > 150 and g < 100 and b < 100:
                reds += 1
        ck("红圈真的画上去了", reds > 0, reds == 0)
        ck("不覆盖原图", out != src and src.exists(), out == src)
        ck("尺寸不变", Image.open(out).size == (400, 300), Image.open(out).size != (400, 300))
        # 故障注入：不给框必须报错，不能静默复制
        ck("空框报错", _raises(lambda: annotate(src, [], Path(td) / "x.jpg")),
           not _raises(lambda: annotate(src, [], Path(td) / "x.jpg")))
        # 矩形模式也能画
        out2 = annotate(src, [(0.2, 0.2, 0.8, 0.8)], Path(td) / "o2.jpg", ellipse=False)
        im2 = Image.open(out2).convert("RGB")
        r2 = 0
        for x in range(im2.width):
            r, g, b = im2.getpixel((x, im2.height // 2))
            if r > 150 and g < 100 and b < 100:
                r2 += 1
        ck("矩形模式画上了", r2 > 0, r2 == 0)

    for n, p in checks:
        print(f"  {'PASS' if p else 'FAIL'}  {n}")
    print("SELF_TEST_ALL_PASS =", ok)
    return 0 if ok else 1


def _raises(fn):
    try:
        fn()
        return False
    except Exception:
        return True


def main():
    ap = argparse.ArgumentParser(description="配图重点红圈标注")
    ap.add_argument("image", nargs="?", help="待标注图片路径")
    ap.add_argument("--boxes", default="", help='相对坐标框 "x1,y1,x2,y2;..."，取值 0-1')
    ap.add_argument("--out", default="", help="输出路径，默认 <原名>_标注.jpg")
    ap.add_argument("--rect", action="store_true", help="画圆角矩形，默认椭圆")
    ap.add_argument("--label", default="", help="可选文字标记")
    ap.add_argument("--manifest", default="", help="批量标注清单 json")
    ap.add_argument("--self-test", action="store_true")
    args = ap.parse_args()

    if args.self_test:
        return self_test()
    if args.manifest:
        return run_manifest(args.manifest)
    if not args.image:
        print("ERROR: 需要图片路径，或 --manifest / --self-test")
        return 2
    try:
        boxes = parse_boxes(args.boxes)
        p = annotate(args.image, boxes, args.out or None, ellipse=not args.rect, label=args.label)
    except Exception as e:
        print(f"ERROR: {e}")
        return 2
    print(f"[OK] {args.image} -> {p}（{len(boxes)} 个框）")
    return 0


if __name__ == "__main__":
    sys.exit(main())
