# -*- coding: utf-8 -*-
"""preflight.py - 开跑前一次性依赖体检（省去反复试装）

用法: python preflight.py
输出: 每项一行 可用/缺失/降级路线；末行给出行动清单。
"""
import importlib.util
import io
import os
import sys

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8", errors="replace")

HERE = os.path.dirname(os.path.abspath(__file__))
ZQ_KEY = os.path.expanduser(r"C:\Users\lenovo\.workbuddy\skills\朱雀检测\.zhuque-api-key")
NODE_PW = r"C:\Users\lenovo\.dsh\profiles\desktop\node_modules\playwright"


def has(mod):
    try:
        return importlib.util.find_spec(mod) is not None
    except Exception:
        return False


def main():
    todo = []
    deps = [
        ("requests", "必装", "pip install requests"),
        ("PIL", "必装", "pip install Pillow（默认源，清华镜像缺版本会失败）"),
        ("lxml", "必装", "pip install lxml"),
        ("docx", "可选", "缺则走自带 docx_writer，无需补"),
        ("cv2", "可选", "装不上就放弃，P2 打码按 manifest.images[].face 标记放行，不重试"),
        ("playwright", "可选", "装不上就放弃，改用 Node playwright + 系统 Chrome，不重试"),
    ]
    for mod, lvl, hint in deps:
        ok = has(mod)
        tag = "OK  " if ok else ("缺失" if lvl == "必装" else "不可用")
        print("%s %-11s %s" % (tag, mod, "" if ok else hint))
        if not ok and lvl == "必装":
            todo.append(hint)
    print("%s 朱雀key  %s" % ("OK  " if os.path.exists(ZQ_KEY) else "缺失", ZQ_KEY))
    if not os.path.exists(ZQ_KEY):
        todo.append("配置朱雀 API key 到 %s" % ZQ_KEY)
    print("%s node-playwright  %s" % ("OK  " if os.path.isdir(NODE_PW) else "缺失", NODE_PW))
    print("提示: 配图入口优先级 官网图直链(curl+UA) > 同题头条文章页 > 评论接口；任一口径失败一次即弃，不重试。")
    print("待办: " + ("；".join(todo) if todo else "无，可直接开跑"))


if __name__ == "__main__":
    main()
