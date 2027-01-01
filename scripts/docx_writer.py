# -*- coding: utf-8 -*-
"""纯标准库 OOXML docx 写入器（替代 python-docx 与 officecli validate）。

只依赖 Python 标准库。Pillow 为可选依赖，仅用于读取图片尺寸与重编码，
缺失时按默认宽高比嵌入，不阻断生成。

对外接口：
  write_docx(manifest, outdir) -> (docx_path, img_blocks)
  selfcheck_docx(docx_path)    -> (ok, issues)

自检覆盖：zip 完整、必需部件齐全、document.xml 可解析、宋体 rFonts、
图片关系与 media 数量一致、AIGC 声明存在。任一失败即不应交付。
"""
import os
import re
import zipfile
import xml.etree.ElementTree as ET
from xml.sax.saxutils import escape

try:
    from PIL import Image
    _HAS_PIL = True
except ImportError:
    _HAS_PIL = False

W = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
R = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
PKG_REL = "http://schemas.openxmlformats.org/package/2006/relationships"
CT = "http://schemas.openxmlformats.org/package/2006/content-types"
WP = "http://schemas.openxmlformats.org/drawingml/2006/wordprocessingDrawing"
A = "http://schemas.openxmlformats.org/drawingml/2006/main"
PIC = "http://schemas.openxmlformats.org/drawingml/2006/picture"

FONT = "宋体"
WEST = "Times New Roman"  # 用户 Word 规范：西文 Times New Roman
EMU_PER_INCH = 914400
IMG_WIDTH_EMU = int(5.8 * EMU_PER_INCH)


def _esc(s):
    return escape(str(s), {'"': "&quot;"})


def _p(text, size_half_pt=24, bold=False, align=None, after=0, before_lines=30,
       after_lines=30, indent=False):
    """生成一个 w:p。size_half_pt 为半点值，12pt 传 24。

    用户 Word 规范（2026-01-01 固化）：中文宋体、西文 Times New Roman；
    正文小四/1.5 倍行距/段前 0 段后 0/首行缩进 2 字符；
    标题1 小三（30）、标题2 四号（28），段前后按行（beforeLines/afterLines，百分之一行）。
    图片段与图注不缩进。
    """
    jc = f'<w:jc w:val="{align}"/>' if align else ""
    b = "<w:b/>" if bold else ""
    rpr = (
        f'<w:rPr><w:rFonts w:ascii="{WEST}" w:eastAsia="{FONT}" w:hAnsi="{WEST}" w:cs="{WEST}"/>'
        f'{b}<w:sz w:val="{size_half_pt}"/><w:szCs w:val="{size_half_pt}"/></w:rPr>'
    )
    segs = str(text).split("\n")
    runs = []
    for i, seg in enumerate(segs):
        if i > 0:
            runs.append(f"<w:r>{rpr}<w:br/></w:r>")
        runs.append(f'<w:r>{rpr}<w:t xml:space="preserve">{_esc(seg)}</w:t></w:r>')
    sp = f'<w:spacing w:before="0" w:after="{after}" w:line="360" w:lineRule="auto"'
    if before_lines:
        sp += f' w:beforeLines="{before_lines}"'
    if after_lines:
        sp += f' w:afterLines="{after_lines}"'
    sp += "/>"
    ind = '<w:ind w:firstLineChars="200" w:firstLine="480"/>' if indent else ""
    return (
        '<w:p><w:pPr>%s%s%s</w:pPr>%s</w:p>'
    ) % (sp, ind, jc, "".join(runs))


def _img_p(rid, cx, cy, name, idx):
    return (
        '<w:p><w:pPr><w:jc w:val="center"/></w:pPr><w:r><w:drawing>'
        '<wp:inline distT="0" distB="0" distL="0" distR="0" '
        'xmlns:wp="%s" xmlns:a="%s" xmlns:pic="%s">'
        '<wp:extent cx="%d" cy="%d"/><wp:docPr id="%d" name="%s"/>'
        '<a:graphic><a:graphicData uri="%s"><pic:pic>'
        '<pic:nvPicPr><pic:cNvPr id="0" name="%s"/><pic:cNvPicPr/></pic:nvPicPr>'
        '<pic:blipFill><a:blip r:embed="%s"/><a:stretch><a:fillRect/></a:stretch></pic:blipFill>'
        '<pic:spPr><a:xfrm><a:off x="0" y="0"/><a:ext cx="%d" cy="%d"/></a:xfrm>'
        '<a:prstGeom prst="rect"><a:avLst/></a:prstGeom></pic:spPr>'
        '</pic:pic></a:graphicData></a:graphic></wp:inline></w:drawing></w:r></w:p>'
    ) % (
        WP, A, PIC, cx, cy, idx, _esc(name), PIC, _esc(name), rid, cx, cy,
    )


def _prepare_image(src):
    """返回 (bytes, ext, cx, cy)。Pillow 缺失时按 4:3 兜底。"""
    ext = os.path.splitext(src)[1].lower().lstrip(".")
    if ext not in ("jpg", "jpeg", "png", "webp", "gif", "bmp"):
        ext = "jpg"
    with open(src, "rb") as f:
        raw = f.read()
    cx, cy = IMG_WIDTH_EMU, int(IMG_WIDTH_EMU * 3 / 4)
    if _HAS_PIL:
        try:
            import io
            with Image.open(io.BytesIO(raw)) as im:
                w, h = im.size
                if w and h:
                    cy = int(IMG_WIDTH_EMU * h / w)
                out = io.BytesIO()
                im.convert("RGB").save(out, "JPEG", quality=90, exif=b"")
                raw = out.getvalue()
                ext = "jpg"
        except Exception:
            pass
    return raw, ext, cx, cy


def _content_types(img_exts):
    defaults = {
        "rels": "application/vnd.openxmlformats-package.relationships+xml",
        "xml": "application/xml",
    }
    for e in sorted(set(img_exts)):
        mime = "image/jpeg" if e in ("jpg", "jpeg") else f"image/{e}"
        defaults[e] = mime
    parts = "".join(f'<Default Extension="{k}" ContentType="{v}"/>' for k, v in sorted(defaults.items()))
    overrides = (
        '<Override PartName="/word/document.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/>'
        '<Override PartName="/word/styles.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.styles+xml"/>'
        '<Override PartName="/docProps/core.xml" ContentType="application/vnd.openxmlformats-package.core-properties+xml"/>'
        '<Override PartName="/docProps/app.xml" ContentType="application/vnd.openxmlformats-officedocument.extended-properties+xml"/>'
    )
    return f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?><Types xmlns="{CT}">{parts}{overrides}</Types>'


def _styles():
    rfonts = f'<w:rFonts w:ascii="{WEST}" w:eastAsia="{FONT}" w:hAnsi="{WEST}" w:cs="{WEST}"/>'
    return (
        f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        f'<w:styles xmlns:w="{W}"><w:docDefaults><w:rPrDefault><w:rPr>{rfonts}'
        f'<w:sz w:val="24"/><w:szCs w:val="24"/></w:rPr></w:rPrDefault></w:docDefaults>'
        f'<w:style w:type="paragraph" w:default="1" w:styleId="Normal"><w:name w:val="Normal"/>'
        f'<w:rPr>{rfonts}<w:sz w:val="24"/></w:rPr>'
        f'<w:pPr><w:spacing w:before="0" w:after="0" w:line="360" w:lineRule="auto"/></w:pPr></w:style>'
        f'<w:style w:type="paragraph" w:styleId="Heading1"><w:name w:val="heading 1"/>'
        f'<w:pPr><w:spacing w:before="0" w:after="0" w:beforeLines="30" w:afterLines="30" w:line="360" w:lineRule="auto"/></w:pPr>'
        f'<w:rPr>{rfonts}<w:b/><w:sz w:val="30"/></w:rPr></w:style>'
        f'<w:style w:type="paragraph" w:styleId="Heading2"><w:name w:val="heading 2"/>'
        f'<w:pPr><w:spacing w:before="0" w:after="0" w:beforeLines="20" w:afterLines="20" w:line="360" w:lineRule="auto"/></w:pPr>'
        f'<w:rPr>{rfonts}<w:b/><w:sz w:val="28"/></w:rPr></w:style></w:styles>'
    )


def write_docx(manifest, outdir, out_name=None):
    """按 manifest 生成 docx，返回 (路径, 图片 block 列表)。
    out_name 可选，用于覆盖默认 article_<title>.docx 文件名（避开锁占用）。"""
    title = manifest["title"]
    aigc = manifest.get("aigc")  # 2026-11-13 沉淀：不再默认注入 AIGC 声明（用户要求移除）
    blocks = manifest.get("blocks", [])

    body = [_p(title, size_half_pt=30, bold=True, before_lines=30, after_lines=30)]
    media = []       # (filename, bytes, ext)
    rels = []        # (rid, type, target)
    img_idx = 0

    for b in blocks:
        t = b.get("type")
        if t == "p":
            body.append(_p(b.get("text", ""), size_half_pt=24, indent=True))
        elif t == "h2":
            body.append(_p(b.get("text", ""), size_half_pt=28, bold=True, before_lines=20, after_lines=20))
        elif t == "quote":
            body.append(_p(b.get("text", ""), size_half_pt=24, bold=True, indent=True))
        elif t == "img":
            raw_src = b.get("src", "")
            # src 格式约定："output/img_同题_xx.jpg"（相对 manifest 所在目录）
            # 或 "img_同题_xx.jpg"（相对 outdir/output 本身）
            # 候选解析顺序：manifest目录/src、manifest目录/output/src、outdir/src、
            # outdir/output/src、cwd/src。图片实际落在 <篇目录>/output/，故必须
            # 含 output/ 子目录层，否则全部静默漏嵌（media 为空）。
            _manifest_dir = os.path.dirname(outdir.rstrip('/'))
            candidates = [
                os.path.join(_manifest_dir, raw_src),
                os.path.join(_manifest_dir, "output", raw_src),
                os.path.join(outdir, raw_src),
                os.path.join(outdir, "output", raw_src),
                raw_src if os.path.isabs(raw_src) else os.path.join(os.getcwd(), raw_src),
            ]
            src = None
            for c in candidates:
                if os.path.exists(c) and os.path.isfile(c):
                    src = c
                    break
            cap = b.get("caption", "")
            # 2026-12-26 用户定则：交付 word 不带图源图注（溯源仅留 manifest 内部供闸门取证）。
            # 如需恢复图注，设环境变量 DOCX_WRITE_CAPTION=1。
            if os.environ.get("DOCX_WRITE_CAPTION", "0") != "1":
                cap = ""
            if src:
                img_idx += 1
                raw, ext, cx, cy = _prepare_image(src)
                fname = f"image{img_idx}.{ext}"
                rid = f"rIdImg{img_idx}"
                media.append((fname, raw, ext))
                rels.append((rid, f"{R}/image", f"media/{fname}"))
                body.append(_img_p(rid, cx, cy, fname, img_idx))
            else:
                print(f"WARN 图片缺失(未嵌入): {src}")
            if cap:
                body.append(_p(cap, size_half_pt=21, align="center", before_lines=0, after_lines=0))
    disclaimer = manifest.get("disclaimer")
    # 2026-11-18 沉淀：正文 blocks 自带免责段时不再从顶层字段重复渲染（模型无关去重）
    _blocks = manifest.get("blocks", [])
    has_block_disclaimer = any(
        str(b.get("text", "")).lstrip().startswith("免责声明")
        for b in _blocks if b.get("type") in ("p", "h2", "quote")
    )
    if disclaimer and not has_block_disclaimer:
        body.append(_p(disclaimer, size_half_pt=21, before_lines=0, after_lines=0))
    if aigc:
        body.append(_p(aigc, size_half_pt=21, before_lines=0, after_lines=0))

    # 推荐发布时间：manifest 带 publish_time 则在正文末尾（AIGC 声明之后）单独成段标注，
    # 供发布时直接取用，并倒逼发布时间落在三大冷启动流量窗口内（ctr_gate --publish 校验）。
    pt = manifest.get("publish_time")
    if pt:
        body.append(_p("【推荐发布时间】" + str(pt), size_half_pt=21, bold=True, before_lines=0, after_lines=0))

    document = (
        f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        f'<w:document xmlns:w="{W}" xmlns:r="{R}"><w:body>{"".join(body)}'
        f'<w:sectPr><w:pgSz w:w="11906" w:h="16838"/>'
        f'<w:pgMar w:top="1440" w:right="1440" w:bottom="1440" w:left="1440"/></w:sectPr>'
        f'</w:body></w:document>'
    )

    doc_rels = [
        ("rId1", f"{R}/styles", "styles.xml"),
    ] + rels
    rel_xml = (
        f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        f'<Relationships xmlns="{PKG_REL}">'
        + "".join(f'<Relationship Id="{i}" Type="{t}" Target="{g}"/>' for i, t, g in doc_rels)
        + "</Relationships>"
    )
    root_rels = (
        f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        f'<Relationships xmlns="{PKG_REL}">'
        f'<Relationship Id="rId1" Type="{R}/officeDocument" Target="word/document.xml"/>'
        f'<Relationship Id="rId2" Type="{PKG_REL}/metadata/core-properties" Target="docProps/core.xml"/>'
        f'<Relationship Id="rId3" Type="{R}/extended-properties" Target="docProps/app.xml"/>'
        f'</Relationships>'
    )
    core = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<cp:coreProperties xmlns:cp="http://schemas.openxmlformats.org/package/2006/metadata/core-properties" '
        'xmlns:dc="http://purl.org/dc/elements/1.1/"><dc:title></dc:title></cp:coreProperties>'
    )
    app = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<Properties xmlns="http://schemas.openxmlformats.org/officeDocument/2006/extended-properties">'
        '<Application>WorkBuddy docx_writer</Application></Properties>'
    )

    safe = re.sub(r'[\\/:*?"<>|]', "", title)
    # 兜底：out_name 缺 .docx 扩展名会自动补上，否则预览器会把 zip 字节当纯文本倒出乱码
    if out_name and not out_name.lower().endswith(".docx"):
        out_name = out_name + ".docx"
    out = os.path.join(outdir, out_name or f"article_{safe}.docx")
    os.makedirs(outdir, exist_ok=True)
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("[Content_Types].xml", _content_types([e for _, _, e in media]))
        z.writestr("_rels/.rels", root_rels)
        z.writestr("word/document.xml", document)
        z.writestr("word/styles.xml", _styles())
        z.writestr("word/_rels/document.xml.rels", rel_xml)
        z.writestr("docProps/core.xml", core)
        z.writestr("docProps/app.xml", app)
        for fname, raw, _ in media:
            z.writestr(f"word/media/{fname}", raw)
    # 2026-11-28 治本加固：manifest 声明了 img 块却 0 张嵌入（word/media 为空）
    # 直接判不通过。此前 src 漏配 output/ 子目录层时，8 张图全部静默「图片缺失(未嵌入)」，
    # 闸过了、图却没进 docx，成品打开空白。挂到必经路径，任何模型走 build_article 都会拦下。
    declared_imgs = [b for b in blocks if b.get("type") == "img"]
    if declared_imgs and not media:
        raise RuntimeError(
            f"manifest 声明了 {len(declared_imgs)} 个 img 块但 0 张嵌入（word/media 为空），"
            "成品将无图，禁止交付。检查 img 块 src 是否落在 <篇目录>/output/ 下、"
            "文件名是否与实际一致后重跑。")
    return out, [b for b in blocks if b.get("type") == "img"]


def selfcheck_docx(path, require_aigc=True):
    """生成后 OOXML 自检，替代 officecli validate。返回 (ok, issues)。"""
    issues = []
    if not os.path.isfile(path):
        return False, ["docx 文件不存在"]
    try:
        z = zipfile.ZipFile(path)
    except Exception as e:
        return False, [f"无法打开 zip: {e}"]
    with z:
        bad = z.testzip()
        if bad:
            issues.append(f"zip 成员损坏: {bad}")
        names = set(z.namelist())
        for required in ("[Content_Types].xml", "_rels/.rels", "word/document.xml",
                         "word/styles.xml", "word/_rels/document.xml.rels"):
            if required not in names:
                issues.append(f"缺少部件: {required}")
        try:
            doc = z.read("word/document.xml").decode("utf-8")
            ET.fromstring(doc)
        except Exception as e:
            issues.append(f"document.xml 不可解析: {e}")
            doc = ""
        try:
            ET.fromstring(z.read("word/styles.xml").decode("utf-8"))
        except Exception as e:
            issues.append(f"styles.xml 不可解析: {e}")
        if doc:
            if f'w:eastAsia="{FONT}"' not in doc:
                issues.append("正文缺少宋体 eastAsia rFonts")
            # 2026-11-13 沉淀：AIGC 声明不再强制（用户要求移除）；
            # 免责声明仍强制（上一轮用户要求，且为合规底线）
            if "免责声明" not in doc:
                issues.append("缺少免责声明")
        try:
            rel_root = ET.fromstring(z.read("word/_rels/document.xml.rels").decode("utf-8"))
            img_rels = [e for e in rel_root if e.get("Type", "").endswith("/image")]
            media_files = [n for n in names if n.startswith("word/media/")]
            if len(img_rels) != len(media_files):
                issues.append(f"图片关系数 {len(img_rels)} 与 media 数 {len(media_files)} 不一致")
            for e in img_rels:
                if "word/" + e.get("Target", "") not in names:
                    issues.append(f"图片关系指向不存在的部件: {e.get('Target')}")
        except Exception as e:
            issues.append(f"rels 不可解析: {e}")
    return (len(issues) == 0), issues
