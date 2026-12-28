#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
sync_comment_captions.py — 评论图注自动对齐（2026-11-25 用户定则「评论图片与评论内容对应」）

治本：评论图 caption 不再由写文模型自造（凭正文瞎编会张冠李戴，B4/A10/P4 血证）。
以 capture_real_comments.py 落盘的 `评论原文.json` 为唯一真源，把每张评论截图
（img_评论观点_N.jpg）的 caption 强制对齐为该截图抓下来的真实评论正文，杜绝模型漂移。

判据与豁免（确定性，换模型一致）：
  1. 仅改 manifest.blocks 里 type==img 且 src 以 img_评论观点_ 开头的块的 caption。
     内容图（img_同题_*）、微头条、正文一律不动。
  2. 评论正文取自 评论原文.json 的 comments[].text，格式「昵称\\n点赞\\n\\n正文」，
     取最后一段非空行（即评论正文本身）。
  3. 截断 45 字（保完整语义不过长），末尾加「（图源：主事件评论区，已打码）」。
  4. 对齐后打印每张前后对照，供人工一眼核对。
  5. 评论原文.json 缺失或某张截图找不到对应 text => 该张报 MISSING 并 exit 1，
     不得静默放过（宁缺毋滥，防止拿旧 caption 冒充已对齐）。

用法（manifest 与 评论原文.json 同目录或传路径）：
  python sync_comment_captions.py <manifest.json> [--comments 评论原文.json]

  缺省 --comments 取 manifest 同目录的 评论原文.json。
退出码：0 全对齐；1 有 MISSING/无截图映射。
"""
import json
import os
import sys

COMMENT_PREFIX = "img_评论观点_"
CAPTION_TAIL = "（图源：主事件评论区，已打码）"
MAX_LEN = 45


def comment_body(raw_text):
    """从 评论原文 文本里取评论正文本身。

    capture_real_comments 落盘格式：「昵称\\n点赞数\\n\\n评论正文」。
    去掉前两段（昵称+点赞）与尾部「GIF」等媒体标记，剩正文。
    """
    lines = [ln.strip() for ln in str(raw_text).splitlines()]
    lines = [ln for ln in lines if ln]
    # 去掉末尾的媒体标记
    while lines and lines[-1] in ("GIF", "视频", "图片"):
        lines.pop()
    # 去掉第一段昵称、第二段点赞数（纯数字或「赞」）
    if len(lines) >= 3:
        return lines[2]
    if len(lines) == 2:
        return lines[1]
    return lines[0] if lines else ""


def align_captions(manifest, comment_src_map, changes=None):
    """就地改 manifest，返回 (changed, missing)。

    comment_src_map: {截图文件名: 评论正文}
    """
    changed, missing = [], []
    for blk in manifest.get("blocks", []):
        if blk.get("type") != "img":
            continue
        src = str(blk.get("src", ""))
        if not src.startswith(COMMENT_PREFIX):
            continue
        fname = os.path.basename(src)
        body = comment_src_map.get(fname)
        if body is None or not body.strip():
            missing.append(fname)
            continue
        body = body.strip()
        if len(body) > MAX_LEN:
            body = body[:MAX_LEN] + "…"
        new_cap = "评论区观点：「%s」%s" % (body, CAPTION_TAIL)
        old_cap = str(blk.get("caption", "")).strip()
        blk["caption"] = new_cap
        if changes is not None:
            changes.append((fname, old_cap, new_cap))
        if old_cap != new_cap:
            changed.append(fname)
    return changed, missing


def find_comment_json(manifest_path, explicit):
    if explicit:
        return explicit
    base = os.path.dirname(os.path.abspath(manifest_path))
    # 评论原文.json 由 capture_real_comments.py 落在 output/ 目录（与 manifest 同级的 output）
    cand = [os.path.join(base, "评论原文.json"),
            os.path.join(base, "output", "评论原文.json")]
    for c in cand:
        if os.path.isfile(c):
            return c
    return cand[0]


def main(argv):
    args = [a for a in argv if not a.startswith("--")]
    opts = {}
    i = 0
    while i < len(argv):
        if argv[i] == "--comments" and i + 1 < len(argv):
            opts["comments"] = argv[i + 1]; i += 2
        elif not argv[i].startswith("--"):
            i += 1
        else:
            i += 1
    if not args:
        print(__doc__)
        sys.exit(0)
    manifest_path = args[0]
    m = json.load(open(manifest_path, encoding="utf-8"))

    cj = find_comment_json(manifest_path, opts.get("comments"))
    if not os.path.isfile(cj):
        print("❌ 评论原文.json 缺失：%s" % cj)
        print("   先跑 capture_real_comments.py 取齐评论截图与原文再对齐")
        sys.exit(1)
    data = json.load(open(cj, encoding="utf-8"))
    src_map = {os.path.basename(c.get("screenshot", "")): comment_body(c.get("text", ""))
               for c in data.get("comments", [])}

    changes = []
    changed, missing = align_captions(m, src_map, changes)

    if changes:
        print("已对齐 %d 张评论图 caption：" % len(changes))
        for fname, old, new in changes:
            print("  %s" % fname)
            if old:
                print("    旧: %s" % old)
            print("    新: %s" % new)
        json.dump(m, open(manifest_path, "w", encoding="utf-8"), ensure_ascii=False, indent=2)
        print("✅ 已写回 %s" % os.path.basename(manifest_path))
    else:
        print("评论图 caption 均已对齐，无需改动")

    if missing:
        print("❌ 以下评论截图在 评论原文.json 无对应正文，未对齐：%s" % "、".join(missing))
        print("   补抓该条评论或删掉该图后重跑，禁止带旧 caption 出稿")
        sys.exit(1)
    sys.exit(0)


if __name__ == "__main__":
    main(sys.argv[1:])
