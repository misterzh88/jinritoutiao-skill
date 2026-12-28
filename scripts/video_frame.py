# -*- coding: utf-8 -*-
"""今日头条技能 · 视频截帧工具（同题新增图「视频截帧」兜底通道）

用途：同题头条文章页取不到图时，从同题头条视频 / 抖音兜底视频里截取关键帧，
补齐「同题新增图」配额。截得的帧与文章图一样走后续加工链：
    remove_watermark.py（去水印）→ mosaic_eyes.py（人物眼脱敏）→ annotate_redcircle.py（举证红圈）

设计要点
- 抽帧用 cv2（本机 4.14 自带 videoio，不依赖未装的 ffmpeg）。
- 中文路径坑：cv2.VideoCapture 走 ANSI 代码页打不开中文路径的视频，
  统一先把视频复制到 ASCII 临时名再读（与 mosaic_eyes.py 同款做法）。
- 输出帧用 PIL 写 jpg，中文输出路径稳定；宽度不足 600px 的帧标记 low_width。

用法
  python video_frame.py <视频1.mp4> [视频2.mp4 ...] --outdir <标题>/output --need 5
  python video_frame.py <视频.mp4> --outdir <out> --times 1,3,5        # 指定秒抽帧
  python video_frame.py --self-test

抽帧策略：--times 给定点按秒就近取；否则在整片上均匀取 need 个时间点，
每个点在其前后小窗口内取「拉普拉斯方差最大」（最清晰）的一帧，避开模糊/转场。
"""
import argparse
import json
import os
import shutil
import sys
import tempfile
from pathlib import Path

import cv2
import numpy as np
from PIL import Image


def _ascii_tmp(video_path):
    """复制视频到 ASCII 临时名，规避 cv2 中文路径打不开的坑。"""
    tmp = Path(tempfile.gettempdir()) / ("vjrtt_%s.mp4" % os.getpid())
    shutil.copy(str(video_path), str(tmp))
    return tmp


def _sharpen_score(frame):
    """拉普拉斯方差，越大越清晰。"""
    gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
    return cv2.Laplacian(gray, cv2.CV_64F).var()


def _pick_sharp(cap, target_idx, window=6):
    """在 target_idx 前后 window 帧窗口内挑最清晰一帧，返回 (idx, frame)。"""
    best_i, best_f, best_s = -1, None, -1.0
    for i in range(max(0, target_idx - window), target_idx + window + 1):
        cap.set(cv2.CAP_PROP_POS_FRAMES, i)
        ok, fr = cap.read()
        if not ok or fr is None:
            continue
        s = _sharpen_score(fr)
        if s > best_s:
            best_i, best_f, best_s = i, fr, s
    return best_i, best_f, best_s


def grab_one(video_path, outdir, tag, need, times=None):
    """对单个视频抽 need 张关键帧，返回帧记录列表。"""
    outdir = Path(outdir)
    outdir.mkdir(parents=True, exist_ok=True)
    if not Path(video_path).is_file():
        print(f"[ERR] 视频不存在 {video_path}")
        return []
    tmp = _ascii_tmp(video_path)
    cap = cv2.VideoCapture(str(tmp))
    if not cap.isOpened():
        print(f"[ERR] 打不开视频 {video_path}")
        cap.release()
        return []
    total = int(cap.get(cv2.CAP_PROP_FRAME_COUNT)) or 1
    fps = cap.get(cv2.CAP_PROP_FPS) or 30.0
    recs = []
    if times:
        # 按给定秒点抽帧，每个秒点取窗口内最清晰
        pts = times[:need]
    else:
        # 均匀取 need 个帧序号（避开首尾），每个点在其窗口内挑最清晰帧
        pts = [int(total * (i + 1) / (need + 1)) for i in range(need)]
    for k, p in enumerate(pts):
        if times:
            target = int(p * fps)
        else:
            target = p
        target = min(target, total - 1)
        idx, fr, score = _pick_sharp(cap, target)
        if fr is None:
            continue
        rel = f"img_同题_视频_{tag}_{k + 1}.jpg"
        abs_path = outdir / rel
        # BGR->RGB 后 PIL 存 jpg
        rgb = cv2.cvtColor(fr, cv2.COLOR_BGR2RGB)
        Image.fromarray(rgb).save(abs_path, quality=92)
        w, h = fr.shape[1], fr.shape[0]
        recs.append({
            "video": str(video_path),
            "out": rel,
            "frame_idx": int(idx),
            "second": round(idx / fps, 2),
            "size": [int(w), int(h)],
            "sharpness": round(float(score), 1),
            "low_width": bool(w < 600),
        })
    cap.release()
    try:
        tmp.unlink()
    except OSError:
        pass
    return recs


def self_test():
    """构造一段合成视频，验证抽帧 + 清晰度筛选 + PIL 落盘 + 报告字段。"""
    import tempfile as _t
    d = Path(_t.mkdtemp())
    src = d / "src.mp4"
    # 合成 30 帧视频：前段模糊（灰）、中段清晰（高对比图案）、后段模糊
    vw = cv2.VideoWriter(str(src), cv2.VideoWriter_fourcc(*"mp4v"), 30, (640, 360))
    for i in range(30):
        f = np.full((360, 640, 3), 128, np.uint8)  # 灰底=低清晰度
        if 10 <= i <= 20:  # 中段画高对比棋盘格=高清晰度
            for y in range(0, 360, 40):
                for x in range(0, 640, 40):
                    f[y:y + 40, x:x + 40] = (0, 0, 0) if ((x // 40 + y // 40) % 2) else (255, 255, 255)
        vw.write(f)
    vw.release()
    recs = grab_one(src, d, "T", need=3)
    cases = [
        ("抽到3帧", len(recs) == 3),
        ("帧文件真实存在", all((d / r["out"]).is_file() for r in recs)),
        ("帧PIL可打开", all(Image.open(d / r["out"]).size[0] >= 600 for r in recs)),
        ("清晰度报告字段齐", all("sharpness" in r and "second" in r for r in recs)),
        ("时间戳非递减", recs[0]["second"] <= recs[1]["second"] <= recs[2]["second"]),
        ("打不存在的视频返回空", grab_one(d / "nope.mp4", d, "E", 1) == []),
    ]
    good = all(v for _, v in cases)
    for n, v in cases:
        print(("PASS  " if v else "FAIL  ") + n)
    print(f"SELF_TEST_ALL_PASS = {good}")
    for f in d.glob("*.jpg"):
        f.unlink()
    src.unlink(missing_ok=True)
    return 0 if good else 1


def main():
    ap = argparse.ArgumentParser(description="同题视频截帧工具（cv2 抽清晰帧，不依赖 ffmpeg）")
    ap.add_argument("videos", nargs="*", help="本地视频文件路径（mp4 等）")
    ap.add_argument("--outdir", default="", help="输出目录，通常是 <标题>/output")
    ap.add_argument("--need", type=int, default=5, help="每个视频抽几帧")
    ap.add_argument("--times", default="", help="逗号分隔的秒点，如 1,3,5；默认全片均匀抽")
    ap.add_argument("--out-json", default="", help="报告 JSON 输出路径")
    ap.add_argument("--self-test", action="store_true")
    args = ap.parse_args()

    if args.self_test:
        sys.exit(self_test())

    times = [int(x) for x in args.times.split(",") if x] if args.times else None
    all_recs = []
    for i, v in enumerate(args.videos, 1):
        all_recs += grab_one(v, args.outdir, str(i), args.need, times)
    print(f"[截帧] 共 {len(all_recs)} 帧 -> {args.outdir}")
    for r in all_recs:
        flag = "（宽<600，慎用）" if r["low_width"] else ""
        print(f"  {r['out']}  {r['size'][0]}x{r['size'][1]}  t={r['second']}s  清晰={r['sharpness']}{flag}")
    if args.out_json:
        Path(args.out_json).write_text(json.dumps(all_recs, ensure_ascii=False, indent=2), encoding="utf-8")
        print(f"[报告] {args.out_json}")


if __name__ == "__main__":
    main()
