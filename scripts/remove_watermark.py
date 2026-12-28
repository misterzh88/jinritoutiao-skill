#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""remove_watermark.py -- 今日头条配图第三方水印去除（封装 buddy-image-processing erase）

用法:
  python remove_watermark.py <图1> [图2 ...] --token <clientTempToken> [--prompt "去除XX水印"]
        [--inplace] [--outdir DIR] [--buddy-script PATH]

流程:
  1. 逐张调用官方 erase 模型（buddy-image-processing.py image-edit --operation erase）
  2. 解析 result_files，把结果图转回原格式，落盘 <stem>_去水印.<ext>（--inplace 则覆盖原图，
     原图自动备份到同目录 原图备份/）
  3. 输出 JSON 摘要（每张: 输入/输出/任务号/耗时），供 manifest【水印处理】审计引用

前置: 先经 connect_cloud_service 取 clientTempToken，经 --token 传入（脚本不缓存凭据）。
自检: --self-test 跑参数解析与结果解析断言（不联网）。
"""
import argparse
import json
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

DEFAULT_BUDDY = (r"D:\Program Files\WorkBuddy\resources\app.asar.unpacked"
                 r"\resources\plugins\workbuddy-builtin\skills"
                 r"\buddy-image-processing\scripts\buddy-image-processing.py")

DEFAULT_PROMPT = ("去除画面中的第三方媒体水印（台标、角标logo、半透明文字、来源署名），"
                  "其余画面内容保持原样不变")

# 认证类错误签名（token 过期/无效）：命中即整批早停，避免剩余图逐张空等 600s 全失败。
AUTH_ERR_MARKERS = ("AUTHENTICATION_EXPIRED", "SHORT_KEY_NOT_CONFIGURED", "INVALID_SHORT_KEY")


def is_auth_error(msg):
    m = str(msg)
    return any(k in m for k in AUTH_ERR_MARKERS)


def extract_last_json(text):
    """从混有 [INFO] 日志的 stdout 里取最后一个完整 JSON 对象。"""
    start = None
    depth = 0
    in_str = False
    esc = False
    last = None
    for i, ch in enumerate(text):
        if in_str:
            if esc:
                esc = False
            elif ch == "\\":
                esc = True
            elif ch == '"':
                in_str = False
            continue
        if ch == '"':
            in_str = True
        elif ch == "{":
            if depth == 0:
                start = i
            depth += 1
        elif ch == "}":
            if depth > 0:
                depth -= 1
                if depth == 0 and start is not None:
                    last = text[start:i + 1]
    if last is None:
        raise ValueError("stdout 中未找到 JSON 对象")
    return json.loads(last)


def process_one(img_path, token, prompt, buddy, timeout=600):
    """单张去水印，返回 (结果文件路径, 任务id)。"""
    cmd = [sys.executable, buddy, "image-edit", "--operation", "erase",
           "--image-file", str(img_path), "--prompt", prompt, "--token", token]
    r = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout,
                       encoding="utf-8", errors="replace")
    out = (r.stdout or "") + (r.stderr or "")
    data = extract_last_json(out)
    if data.get("status") != "completed":
        raise RuntimeError(f"任务未完成: status={data.get('status')} err={data.get('error')}")
    files = data.get("result_files") or []
    if not files or not files[0].get("path"):
        raise RuntimeError("result_files 为空")
    return files[0]["path"], data.get("task_id", ""), data.get("completed_at", 0) - data.get("created_at", 0)


def save_result(result_path, src_path, inplace, outdir=None):
    """结果图转回原格式落盘。返回输出路径。"""
    src = Path(src_path)
    result = Path(result_path)
    ext = src.suffix.lower() or ".jpg"
    if inplace:
        dst = src
        backup_dir = src.parent / "原图备份"
        backup_dir.mkdir(exist_ok=True)
        shutil.copy2(src, backup_dir / src.name)
    elif outdir:
        Path(outdir).mkdir(parents=True, exist_ok=True)
        dst = Path(outdir) / f"{src.stem}_去水印{ext}"
    else:
        dst = src.with_name(f"{src.stem}_去水印{ext}")
    im_open = Image = None
    try:
        from PIL import Image  # noqa
        im = Image.open(result)
        if ext in (".jpg", ".jpeg"):
            im.convert("RGB").save(dst, "JPEG", quality=95)
        elif ext == ".png":
            im.save(dst, "PNG")
        else:
            shutil.copy2(result, dst)
    except ImportError:
        shutil.copy2(result, dst)
    return str(dst)


def self_test():
    n = 0

    def ck(name, cond):
        nonlocal n
        n += 1
        assert cond, f"FAIL {name}"
        print(f"PASS {name}")

    mixed = ('[INFO] a\n[INFO] b\n{"task_id":"t1","status":"completed",'
             '"result_files":[{"path":"d:/x/y.png"}]}\n')
    d = extract_last_json(mixed)
    ck("日志混杂可解析", d["status"] == "completed" and d["result_files"][0]["path"] == "d:/x/y.png")

    nested = '[INFO] x\n{"a":{"b":[1,2,{"c":"}{"}]},"status":"ok"}\n'
    d2 = extract_last_json(nested)
    ck("嵌套花括号与字符串内括号", d2["status"] == "ok" and d2["a"]["b"][2]["c"] == "}{")

    try:
        extract_last_json("no json here")
        ck("无JSON必须报错", False)
    except ValueError:
        ck("无JSON必须报错", True)

    ck("默认提示词含水印语义", "水印" in DEFAULT_PROMPT)
    ck("buddy脚本默认路径存在", os.path.exists(DEFAULT_BUDDY))

    print(f"self_test: {n} 条断言全绿")
    return 0


def main():
    if "--self-test" in sys.argv:
        sys.exit(self_test())
    ap = argparse.ArgumentParser()
    ap.add_argument("images", nargs="+")
    ap.add_argument("--token", required=True)
    ap.add_argument("--prompt", default=DEFAULT_PROMPT)
    ap.add_argument("--inplace", action="store_true")
    ap.add_argument("--outdir", default=None)
    ap.add_argument("--buddy-script", default=DEFAULT_BUDDY)
    args = ap.parse_args()

    results = []
    stopped_auth = False
    for img in args.images:
        if not os.path.exists(img):
            results.append({"input": img, "error": "文件不存在"})
            continue
        t0 = time.time()
        try:
            rp, tid, _ = process_one(img, args.token, args.prompt, args.buddy_script)
            dst = save_result(rp, img, args.inplace, args.outdir)
            results.append({"input": img, "output": dst, "task_id": tid,
                            "elapsed_s": round(time.time() - t0, 1)})
        except Exception as e:  # noqa
            results.append({"input": img, "error": str(e)})
            # token 过期/无效是确定性整批失败（剩余图必然同错），早停省 (N-1) 次 600s 空等
            if is_auth_error(e):
                print(f"[早停] 认证失效（{str(e)[:60]}），停止处理剩余 {len(args.images) - len(results)} 张。"
                      f"重新取 clientTempToken 后对未处理图重跑。")
                stopped_auth = True
                break
    print(json.dumps({"results": results, "auth_stopped": stopped_auth},
                     ensure_ascii=False, indent=1))
    # 认证早停也判 1：本批未全部成功，须重取 token 重跑
    sys.exit(0 if all("error" not in r for r in results) else 1)


if __name__ == "__main__":
    main()
