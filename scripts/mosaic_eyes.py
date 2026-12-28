#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""mosaic_eyes.py -- 今日头条技能 · 人物眼睛脱敏（图片中出现人物即打码眼睛）

规则背景（SKILL 层级 1.56）：配图中出现真实人物面部时，必须对双眼区域像素化打码，
防止当事人被精确识别；评论人昵称头像脱敏由 capture_real_comments.py 负责。

实现：OpenCV Haar 级联（人脸 + 眼睛），级联 XML 在 scripts/cascades/。
  1. 先做人脸检测，在每张脸的上半区找眼睛
  2. 全图无脸时退化为全图眼睛检测（侧脸/遮挡兜底）
  3. 每只眼睛矩形外扩后像素化；单图0脸0眼则原样返回并在 JSON 记 detected=false

用法:
  python mosaic_eyes.py <图...> [--inplace] [--outdir DIR] [--boxes "x,y,w,h;..."]
  # 手动兜底：检测失败时用 --boxes 给全图相对坐标(0-1)指定眼区，每图一段分号分隔
自检: --self-test 跑级联加载/像素化/外扩数学断言（不联网）。
依赖: opencv-python-headless + numpy + Pillow（首次使用需 pip install opencv-python-headless）
"""
import argparse
import json
import os
import shutil
import sys
from pathlib import Path

CASCADE_DIR = Path(__file__).parent / "cascades"

try:
    from PIL import Image
except ImportError:
    Image = None
FACE_XML = CASCADE_DIR / "haarcascade_frontalface_default.xml"
EYE_XML = CASCADE_DIR / "haarcascade_eye.xml"


def _load_cascade(xml_path):
    """cv2 的 fopen 走 ANSI 代码页，中文路径打不开；复制到 ASCII 临时目录再加载。"""
    import cv2
    import tempfile
    src = Path(xml_path)
    tmp = Path(tempfile.gettempdir()) / "wb_cascades" / src.name
    tmp.parent.mkdir(exist_ok=True)
    if not tmp.exists() or tmp.stat().st_size != src.stat().st_size:
        shutil.copy2(src, tmp)
    cc = cv2.CascadeClassifier(str(tmp))
    if cc.empty():  # 兜底：当前目录相对路径（ASCII 时可用）
        cc = cv2.CascadeClassifier(src.name)
    return cc


def _imread_unicode(path):
    """中文路径安全的 cv2 读图。"""
    import cv2
    import numpy as np
    data = np.fromfile(str(path), dtype=np.uint8)
    return cv2.imdecode(data, cv2.IMREAD_COLOR)


def mosaic_region(im, box, block=12):
    """像素化：box=(x0,y0,x1,y1) 像素坐标，就地修改 PIL Image。"""
    x0, y0 = max(0, int(box[0])), max(0, int(box[1]))
    x1, y1 = min(im.width, int(box[2])), min(im.height, int(box[3]))
    if x1 - x0 < 2 or y1 - y0 < 2:
        return False
    region = im.crop((x0, y0, x1, y1))
    w, h = region.size
    small = region.resize((max(1, w // block), max(1, h // block)), Image.NEAREST)
    im.paste(small.resize(region.size, Image.NEAREST), (x0, y0))
    return True


def expand(box, fx=0.25, fy=0.35):
    """眼矩形外扩，覆盖眼睑与眉部。box=(x,y,w,h)。"""
    x, y, w, h = box
    return (x - w * fx, y - h * fy, x + w * (1 + fx), y + h * (1 + fy))


def detect_eyes(bgr, face_cascade, eye_cascade):
    """返回眼区矩形列表 [(x,y,w,h)]（像素坐标）。"""
    import cv2
    gray = cv2.cvtColor(bgr, cv2.COLOR_BGR2GRAY)
    gray = cv2.equalizeHist(gray)
    eyes = []
    faces = face_cascade.detectMultiScale(gray, 1.1, 5, minSize=(40, 40))
    if len(faces):
        for (fx, fy, fw, fh) in faces:
            top = gray[fy: fy + int(fh * 0.6), fx: fx + fw]
            for (ex, ey, ew, eh) in eye_cascade.detectMultiScale(top, 1.1, 8, minSize=(12, 12)):
                eyes.append((fx + ex, fy + ey, ew, eh))
    else:
        for (ex, ey, ew, eh) in eye_cascade.detectMultiScale(gray, 1.1, 10, minSize=(16, 16)):
            eyes.append((ex, ey, ew, eh))
    return list(eyes), len(faces)


def parse_manual_boxes(spec, w, h):
    """--boxes "x0,y0,x1,y1;x0,y0,x1,y1" 相对坐标转像素 [(x,y,w,h)]。"""
    out = []
    for seg in (spec or "").split(";"):
        seg = seg.strip()
        if not seg:
            continue
        x0, y0, x1, y1 = [float(v) for v in seg.split(",")]
        out.append((round(x0 * w), round(y0 * h), round((x1 - x0) * w), round((y1 - y0) * h)))
    return out


def self_test():
    import cv2
    n = 0

    def ck(name, cond):
        nonlocal n
        n += 1
        assert cond, f"FAIL {name}"
        print(f"PASS {name}")

    ck("人脸级联存在", FACE_XML.exists() and FACE_XML.stat().st_size > 50000)
    ck("眼睛级联存在", EYE_XML.exists() and EYE_XML.stat().st_size > 50000)
    fc = _load_cascade(FACE_XML)
    ec = _load_cascade(EYE_XML)
    ck("级联可加载", not fc.empty() and not ec.empty())

    import numpy as np
    from PIL import Image
    im = Image.new("RGB", (200, 120), (128, 128, 128))
    ck("像素化生效", mosaic_region(im, (10, 10, 90, 50), block=10) is True)
    ck("过小box拒绝", mosaic_region(im, (0, 0, 1, 1), block=10) is False)

    b = expand((50, 30, 20, 10))
    ck("外扩方向正确", b[0] < 50 and b[2] > 70 and b[1] < 30 and b[3] > 40)
    boxes = parse_manual_boxes("0.1,0.2,0.3,0.4", 1000, 500)
    ck("手动坐标换算", boxes == [(100, 100, 200, 100)])
    print(f"self_test: {n} 条断言全绿")
    return 0


def main():
    if "--self-test" in sys.argv:
        sys.exit(self_test())
    ap = argparse.ArgumentParser()
    ap.add_argument("images", nargs="+")
    ap.add_argument("--inplace", action="store_true")
    ap.add_argument("--outdir", default=None)
    ap.add_argument("--block", type=int, default=12)
    ap.add_argument("--boxes", default="", help="手动兜底：每图一段相对坐标，多图用 | 分隔")
    args = ap.parse_args()

    import cv2  # noqa: 延迟导入，--self-test 已在顶部可用
    from PIL import Image

    face_cascade = _load_cascade(FACE_XML)
    eye_cascade = _load_cascade(EYE_XML)
    results = []
    manual_groups = args.boxes.split("|") if args.boxes else []
    for idx, img in enumerate(args.images):
        manual = manual_groups[idx].strip() if idx < len(manual_groups) else ""
        if not os.path.exists(img):
            results.append({"input": img, "error": "文件不存在"})
            continue
        bgr = _imread_unicode(img)
        if bgr is None:
            results.append({"input": img, "error": "cv2无法读取"})
            continue
        h, w = bgr.shape[:2]
        if manual:
            eyes = parse_manual_boxes(manual, w, h)
            n_faces = 0
        else:
            eyes, n_faces = detect_eyes(bgr, face_cascade, eye_cascade)
        src = Path(img)
        if args.inplace:
            dst = src
            backup = src.parent / "原图备份"
            backup.mkdir(exist_ok=True)
            bak = backup / (src.stem + "_未脱敏眼" + src.suffix)
            if not bak.exists():
                shutil.copy2(src, bak)
        elif args.outdir:
            Path(args.outdir).mkdir(parents=True, exist_ok=True)
            dst = Path(args.outdir) / f"{src.stem}_眼脱敏{src.suffix}"
        else:
            dst = src.with_name(f"{src.stem}_眼脱敏{src.suffix}")
        im = Image.open(img).convert("RGB")
        hit = 0
        for (ex, ey, ew, eh) in eyes:
            if mosaic_region(im, expand((ex, ey, ew, eh)), args.block):
                hit += 1
        im.save(dst, "JPEG", quality=95)
        results.append({
            "input": str(src), "output": str(dst), "faces": n_faces,
            "eyes_detected": len(eyes), "eyes_mosaicked": hit,
            "size": [w, h],
        })
    print(json.dumps({"results": results}, ensure_ascii=False, indent=1))
    sys.exit(0 if all("error" not in r for r in results) else 1)


if __name__ == "__main__":
    main()
