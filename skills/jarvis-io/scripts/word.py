"""Local, copy-only DOCX authoring and scoped text inspection."""

import argparse
from copy import deepcopy
from decimal import Decimal
from io import BytesIO
import json
from pathlib import Path
import sys
import unicodedata
from zipfile import ZipFile

from docx import Document
from docx.enum.style import WD_STYLE_TYPE
from docx.enum.text import WD_ALIGN_PARAGRAPH as Align
from docx.oxml import OxmlElement, parse_xml
from docx.oxml.ns import qn
from docx.shared import Mm, Pt, RGBColor
from lxml import etree


MAIN = "word/document.xml"
MAX_BYTES = 128 * 1024 * 1024


def require(condition, message):
    if not condition:
        raise ValueError(message)


def local(path, *suffixes):
    name = str(path).replace("\\", "/")
    require(not name.startswith("//") and ":" not in name[2:], "로컬 경로만 가능합니다.")
    p = Path(path)
    require(p.suffix.lower() in suffixes, f"허용 확장자 {suffixes}")
    return p


def unique_keys(pairs):
    require(len(dict(pairs)) == len(pairs), "JSON 키가 중복되었습니다.")
    return dict(pairs)


def load_plan(path):
    p = local(path, ".json")
    require(p.stat().st_size <= 8 * 1024 * 1024, "계획 파일은 최대 8 MiB입니다.")
    return json.loads(p.read_text(encoding="utf-8-sig"), object_pairs_hook=unique_keys,
                      parse_float=Decimal)


def schema(obj, required, optional=()):
    require(isinstance(obj, dict) and set(required) <= obj.keys()
            and obj.keys() <= set(required).union(optional),
            f"JSON 필수 키 {required}, 선택 키 {optional}")


def text(value):
    require(isinstance(value, str) and value.strip(), "빈 문자열은 사용할 수 없습니다.")
    return value


def save_copy(data, destination):
    out = local(destination, ".docx")
    require(len(data) <= MAX_BYTES, "출력은 최대 128 MiB입니다.")
    with ZipFile(BytesIO(data)) as package:
        require(package.testzip() is None, "DOCX 압축 검증 실패")
        body = main_part(package).body
        counts = {"paragraphs": len(body.p_lst), "tables": len(body.tbl_lst)}
    with out.open("xb") as handle:
        handle.write(data)
    return {"output": str(out), **counts}


def styled_document():
    doc = Document()
    page = doc.sections[0]
    page.page_width, page.page_height = Mm(210), Mm(297)
    page.left_margin = page.right_margin = Mm(20)
    page.top_margin = page.bottom_margin = Mm(22)
    for name, size in (("Normal", 12), ("Title", 19), ("Heading 1", 15),
                       ("Heading 2", 13), ("List Bullet", 12), ("List Number", 12),
                       ("Jarvis Note", 10.5), ("Jarvis Cell", 10.5)):
        if name.startswith("Jarvis"):
            style = doc.styles.add_style(name, WD_STYLE_TYPE.PARAGRAPH)
            style.base_style = doc.styles["Normal"]
        else:
            style = doc.styles[name]
        style.font.name = "Times New Roman"
        fonts = style.element.rPr.rFonts
        fonts.attrib.clear()
        for attr, family in (("ascii", "Times New Roman"), ("hAnsi", "Times New Roman"),
                             ("eastAsia", "맑은 고딕")):
            fonts.set(qn("w:" + attr), family)
        style.font.size = Pt(size)
        style.font.color.rgb = RGBColor.from_string("465464" if name == "Jarvis Note" else "000000")
        fmt = style.paragraph_format
        fmt.line_spacing = 1.1
        fmt.space_before = Pt(13 if name.startswith("Heading") else 0)
        fmt.space_after = Pt(0 if name == "Jarvis Cell" else 6)
        fmt.widow_control = True
        if name == "Title" or name.startswith("Heading"):
            style.font.bold = True
            fmt.keep_with_next = fmt.keep_together = True
    for border in doc.styles["Title"].element.xpath("./w:pPr/w:pBdr/w:bottom"):
        border.set(qn("w:val"), "nil")
    return doc


def child(parent, tag, **attrs):
    elem = OxmlElement("w:" + tag)
    for key, val in attrs.items():
        elem.set(qn("w:" + key), str(val))
    parent.append(elem)
    return elem


def number(value):
    return type(value) in (int, Decimal)


def display(value):
    if value is None or isinstance(value, str):
        return value or ""
    require(number(value), "표 값에는 문자열, 숫자, null만 가능합니다.")
    if isinstance(value, Decimal):
        require(abs(value.as_tuple().exponent) < 1000, "숫자 범위를 확인하세요.")
    return format(value, ",f") if isinstance(value, Decimal) else format(value, ",")


def visual_width(value):
    return sum(2 if unicodedata.east_asian_width(c) in "WF" else 1 for c in value)


def add_table(doc, spec):
    schema(spec, ["headers", "rows"], ["widths", "align"])
    headers, rows = spec["headers"], spec["rows"]
    require(isinstance(headers, list) and 1 <= len(headers) <= 12, "표는 1~12열입니다.")
    n = len(headers)
    require(isinstance(rows, list) and 1 <= len(rows) <= 50000 // n
            and all(isinstance(row, list) and len(row) == n for row in rows),
            "표의 행 길이와 크기를 확인하세요. 데이터는 1행 이상, 최대 50,000셀입니다.")
    data = [[text(h) for h in headers]] + [[display(v) for v in row] for row in rows]
    numeric = [any(number(val) for val in col)
               and all(number(val) or val in (None, "") for val in col) for col in zip(*rows)]
    widths = spec.get("widths")
    if widths is None:
        widths = [min(40, max(9, max(map(visual_width, col)) + 2)) for col in zip(*data)]
    require(isinstance(widths, list) and len(widths) == n
            and all(number(w) and 0 < w <= 10000 for w in widths), "열 너비 비율을 확인하세요.")
    sizes = [Mm(170 * float(w / sum(widths))) for w in widths]
    require(min(sizes) >= Mm(9), "각 열은 최소 9mm가 필요합니다. widths를 조정하세요.")
    align = spec.get("align", ["right" if v else "left" for v in numeric])
    require(isinstance(align, list) and len(align) == n
            and all(a in ("left", "center", "right") for a in align), "열 정렬을 확인하세요.")
    table = doc.add_table(rows=0, cols=n)
    table.autofit = False
    props = table._tbl.tblPr
    borders = child(props, "tblBorders")
    props.insert_element_before(borders, "w:tblLayout", "w:tblLook")
    for side in ("top", "left", "bottom", "right", "insideH", "insideV"):
        child(borders, side, val="single", sz=4, color="D9D9D9")
    margins = child(props, "tblCellMar")
    props.insert_element_before(margins, "w:tblLook")
    for side in ("top", "left", "bottom", "right"):
        child(margins, side, w=80 if side in ("top", "bottom") else 100, type="dxa")
    for col, size in zip(table.columns, sizes):
        col.width = size
    # Clone empty native rows, avoiding a full table grid rebuild for each table.cell().
    templates = {}
    for index, values in enumerate(data):
        short = all(visual_width(v) <= 42 and "\n" not in v and "\r" not in v for v in values)
        if index and short in templates:
            tr = deepcopy(templates[short])
            table._tbl.append(tr)
        else:
            tr = table.add_row()._tr
            if short:
                child(tr.get_or_add_trPr(), "cantSplit")
            if index == 0:
                child(tr.get_or_add_trPr(), "tblHeader")
            for tc, alignment in zip(tr.tc_lst, align):
                if index == 0:
                    child(tc.tcPr, "shd", fill="E3EBF2", val="clear")
                child(tc.tcPr, "vAlign", val="center" if short else "top")
                p = tc.p_lst[0]
                p.style = "JarvisCell"
                if index == 0:
                    child(p.pPr, "keepNext")
                child(p.pPr, "jc", val=alignment)
                run = p.add_r()
                if index == 0:
                    child(run.get_or_add_rPr(), "b")
            if index:
                templates[short] = deepcopy(tr)
        for tc, value in zip(tr.tc_lst, values):
            tc.p_lst[0].r_lst[0].text = value


def add_image(doc, spec, root):
    from PIL import Image

    schema(spec, ["path"], ["width_mm", "alt", "caption"])
    name = text(spec["path"])
    require(not Path(name).anchor and ":" not in name and "\\" not in name
            and ".." not in Path(name).parts, "계획 폴더 아래의 상대 경로를 /로 구분하세요.")
    path = local(root / name, ".png", ".jpg", ".jpeg").resolve(strict=True)
    require(path.is_relative_to(root) and path.stat().st_size <= 16 * 1024 * 1024,
            "계획 폴더 안의 16 MiB 이하 이미지만 사용할 수 있습니다.")
    blob = path.read_bytes()
    with Image.open(BytesIO(blob), formats=("PNG", "JPEG")) as image:
        w, h = image.size
        require(w * h <= 40_000_000, "이미지는 최대 4천만 화소입니다.")
        image.verify()
    width = spec.get("width_mm", min(150, Decimal(w) * Decimal("25.4") / 96))
    require(number(width), "너비는 숫자입니다.")
    require(0 < width <= 170, "이미지 너비는 0 초과 170mm 이하입니다.")
    width = min(float(width), 210 * w / h)
    p = doc.add_paragraph()
    p.alignment = Align.CENTER
    pic = p.add_run().add_picture(BytesIO(blob), width=Mm(width), height=Mm(width * h / w))
    if "alt" in spec:
        pic._inline.docPr.set("descr", text(spec["alt"]))
    if "caption" in spec:
        p.paragraph_format.keep_with_next = True
        doc.add_paragraph(text(spec["caption"]), "Jarvis Note").alignment = Align.CENTER


def add_list(doc, values, numbered):
    require(isinstance(values, list) and values, "목록에는 한 항목 이상 필요합니다.")
    style = doc.styles["List Number" if numbered else "List Bullet"]
    if numbered:
        # Get the native list definition from the template, restart each block at 1.
        numbering = doc.part.numbering_part.element
        base = style.element.pPr.numPr.numId.val
        abstract = numbering.num_having_numId(base).abstractNumId.val
        num = numbering.add_num(abstract)
        num.add_lvlOverride(ilvl=0).add_startOverride(1)
    for value in values:
        p = doc.add_paragraph(text(value), style)
        if numbered:
            props = p._p.get_or_add_pPr().get_or_add_numPr()
            props.get_or_add_ilvl().val = 0
            props.get_or_add_numId().val = num.numId


def create(plan_path, output_path):
    plan = load_plan(plan_path)
    schema(plan, ["title", "blocks"])
    blocks = plan["blocks"]
    require(isinstance(blocks, list) and blocks, "blocks에는 한 항목 이상 필요합니다.")
    doc = styled_document()
    doc.add_heading(text(plan["title"]), level=0)
    doc.core_properties.title = plan["title"][:255]
    for block in blocks:
        require(isinstance(block, dict) and len(block) == 1, "블록마다 키 하나만 지정하세요.")
        kind, value = next(iter(block.items()))
        if kind in ("heading", "subheading"):
            doc.add_heading(text(value), level=1 if kind == "heading" else 2)
        elif kind in ("text", "note"):
            doc.add_paragraph(text(value), "Normal" if kind == "text" else "Jarvis Note")
        elif kind in ("bullets", "numbers"):
            add_list(doc, value, kind == "numbers")
        elif kind == "table":
            add_table(doc, value)
        elif kind == "image":
            add_image(doc, value, Path(plan_path).resolve().parent)
        else:
            raise ValueError("지원하지 않는 블록입니다.")
    buffer = BytesIO()
    doc.save(buffer)
    return save_copy(buffer.getvalue(), output_path)


def main_part(package):
    files = package.infolist()
    require(len(files) <= 5000 and len(files) == len(set(package.namelist()))
            and sum(f.file_size for f in files) <= MAX_BYTES,
            "DOCX의 압축 해제 크기, 항목 수 또는 중복을 확인하세요.")
    require(MAIN in package.namelist() and "[Content_Types].xml" in package.namelist(),
            "Word DOCX 파일이 필요합니다.")
    root = parse_xml(package.read(MAIN))
    require(not root.getroottree().docinfo.doctype and root.tag == qn("w:document")
            and root.body is not None, "지원하지 않는 DOCX 형식입니다.")
    return root


def span(value, size):
    pair = value.split(":")
    require(1 <= len(pair) <= 2 and all(v.isdecimal() for v in pair),
            "범위는 1 또는 1:10처럼 지정하세요.")
    start, stop = int(pair[0]), int(pair[-1])
    require(1 <= start <= stop <= size and stop - start < 500,
            f"범위를 확인하세요. 전체 {size}개 중 한 번에 최대 500개입니다.")
    return range(start - 1, stop)


def read(input_path, paragraphs=None, table=None, rows=None):
    require(rows is None or table is not None, "--rows에는 --table 번호가 필요합니다.")
    with ZipFile(local(input_path, ".docx")) as package:
        body = main_part(package).body
    ps, ts = body.p_lst, body.tbl_lst
    result = {"paragraphs": len(ps), "tables": len(ts)}
    if paragraphs is not None:
        result["text"] = [{"paragraph": i + 1, "text": ps[i].text}
                          for i in span(paragraphs, len(ps))]
    if table is not None:
        require(1 <= table <= len(ts), f"표 번호를 확인하세요. 전체 {len(ts)}개입니다.")
        records = ts[table - 1].tr_lst
        result.update(table=table, row_count=len(records))
        if rows is not None:
            result["rows"] = [
                {"row": i + 1, "cells": ["\n".join(p.text for p in c.p_lst)
                                         for c in records[i].tc_lst]}
                for i in span(rows, len(records))]
    return result


def replace_in_paragraph(p, old, new):
    """Edit only text nodes. Decline ambiguous matches, mixed runs and structured content."""
    require(isinstance(new, str) and not any(c in old + new for c in "\r\n\t"),
            "바꿀 내용은 줄바꿈·탭 없는 문자열이어야 합니다.")
    require(all(el.tag in (qn("w:pPr"), qn("w:r")) for el in p)
            and all(el.tag in (qn("w:rPr"), qn("w:t")) for r in p.r_lst for el in r),
            "필드, 링크, 그림 등 구조가 있는 문단은 수정할 수 없습니다.")
    nodes = p.xpath("./w:r/w:t")
    original = "".join(n.text or "" for n in nodes)
    start = original.find(old)
    require(start >= 0 and original.find(old, start + 1) < 0,
            "지정 문단에서 원문이 정확히 한 번 일치해야 합니다.")
    end, offset = start + len(old), 0
    touched = []
    for node in nodes:
        value = node.text or ""
        if value and offset < end and offset + len(value) > start:
            touched.append((node, offset))
        offset += len(value)
    formats = {etree.tostring(n.getparent().rPr) if n.getparent().rPr is not None else b""
               for n, _ in touched}
    require(len(formats) == 1, "서식이 다른 구간은 나눠 수정하세요.")
    for i, (node, offset) in enumerate(touched):
        prefix = node.text[:start - offset] + new if i == 0 else ""
        node.text = prefix + node.text[end - offset:]
        if node.text and node.text != node.text.strip():
            node.set(qn("xml:space"), "preserve")
    require(p.text == original[:start] + new + original[end:], "치환 결과 검증 실패")


def patch(input_path, plan_path, output_path):
    plan = load_plan(plan_path)
    schema(plan, ["replacements"])
    changes = plan["replacements"]
    require(isinstance(changes, list) and changes, "replacements 목록이 비어 있습니다.")
    out = BytesIO()
    with ZipFile(local(input_path, ".docx")) as source:
        root = main_part(source)
        require(not any(name.lower().startswith("_xmlsignatures/")
                        or name.lower().endswith("vbaproject.bin") for name in source.namelist()),
                "서명 또는 매크로가 있는 문서는 수정할 수 없습니다.")
        if "word/settings.xml" in source.namelist():
            settings = parse_xml(source.read("word/settings.xml"))
            require(not settings.xpath("./w:documentProtection|./w:writeProtection|./w:trackRevisions"),
                    "보호 또는 변경 내용 추적이 설정된 문서는 수정할 수 없습니다.")
        ps = root.body.p_lst
        seen = set()
        field_depth = 0
        inside_fields = set()
        for i, p in enumerate(ps, 1):
            if field_depth:
                inside_fields.add(i)
            for fld in p.xpath(".//w:fldChar"):
                kind = fld.get(qn("w:fldCharType"))
                field_depth += (kind == "begin") - (kind == "end")
        for item in changes:
            schema(item, ["paragraph", "old", "new"])
            index = item["paragraph"]
            require(type(index) is int and 1 <= index <= len(ps) and index not in seen,
                    "문단 번호를 확인하세요. 한 문단당 한 번만 수정합니다.")
            require(index not in inside_fields, "필드 안의 문단은 수정할 수 없습니다.")
            replace_in_paragraph(ps[index - 1], text(item["old"]), item["new"])
            seen.add(index)
        xml = etree.tostring(root, encoding="UTF-8", xml_declaration=True, standalone=True)
        with ZipFile(out, "w") as target:
            for entry in source.infolist():
                target.writestr(entry, xml if entry.filename == MAIN else source.read(entry))
    return {**save_copy(out.getvalue(), output_path), "replaced": len(seen)}


def main(argv=None):
    parser = argparse.ArgumentParser(description="Word DOCX 만들기, 범위 읽기, 새 사본 수정",
                                     epilog="예시  word.py create plan.json report.docx")
    actions = parser.add_subparsers(dest="action", required=True)
    make = actions.add_parser("create", help="UTF-8 JSON 계획으로 A4 문서 만들기")
    make.add_argument("plan_path", help="새 문서 계획 JSON")
    make.add_argument("output_path", help="새 DOCX 경로")
    view = actions.add_parser("read", help="개수 또는 지정 범위의 본문·표 읽기")
    view.add_argument("input_path", help="원본 DOCX 경로")
    view.add_argument("--paragraphs", help="본문 문단 번호 또는 범위 (예 1:3)")
    view.add_argument("--table", type=int, help="표 번호 (1부터)")
    view.add_argument("--rows", help="선택한 표의 행 번호 또는 범위 (예 1:5)")
    edit = actions.add_parser("patch", help="지정 문단에서 정확히 일치하는 문구 바꾸기")
    edit.add_argument("input_path", help="원본 DOCX 경로")
    edit.add_argument("plan_path", help="치환 계획 JSON")
    edit.add_argument("output_path", help="새 DOCX 경로")
    args = vars(parser.parse_args(argv))
    command = {"create": create, "read": read, "patch": patch}[args.pop("action")]
    try:
        result = command(**args)
    except Exception as exc:
        message = "출력 파일이 이미 있습니다." if isinstance(exc, FileExistsError) else str(exc)
        print(json.dumps({"error": type(exc).__name__, "message": message},
                         ensure_ascii=False), file=sys.stderr)
        return 1
    print(json.dumps(result, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    for stream in (sys.stdout, sys.stderr):
        stream.reconfigure(encoding="utf-8")
    sys.exit(main())
