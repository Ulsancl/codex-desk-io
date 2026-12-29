"""Read only cached cell values from trusted local XLSX files. No recalculation.

python -B read_cached.py FILE.xlsx SHEET RANGE [SHEET RANGE ...]
"""
from io import BytesIO
import json
import math
import os
from pathlib import Path
import re
import stat
import sys
from xml.etree import ElementTree as ET
from zipfile import ZipFile, ZIP_DEFLATED, ZIP_STORED


MIB = 1024 * 1024
X = "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}"
R = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
P = "{http://schemas.openxmlformats.org/package/2006/relationships}"
ADDRESS = re.compile(r"([A-Za-z]{1,3})([1-9][0-9]{0,6})")


class ReadError(ValueError):
    pass


def check(ok, message):
    if not ok:
        raise ReadError(message)


def coordinates(address):
    m = ADDRESS.fullmatch(address)
    check(m, "Expected an A1 cell or rectangle")
    col = 0
    for letter in m[1].upper():
        col = col * 26 + ord(letter) - 64
    row = int(m[2])
    check(col <= 16384 and row <= 1048576, "Range outside worksheet")
    return col, row


def column(n):
    result = ""
    while n:
        n, digit = divmod(n - 1, 26)
        result = chr(65 + digit) + result
    return result


def plan(args):
    check(2 <= len(args) <= 128 and len(args) % 2 == 0, "Expected 1 to 64 sheet/range pairs")
    areas, needed, count = [], {}, 0
    for sheet, address in zip(args[::2], args[1::2]):
        check(sheet.strip() and len(sheet.encode("utf-16-le")) <= 62 and
              not re.search(r"[:\\/?*\[\]\x00-\x1f\ufffe\uffff]|^'|'$", sheet), "Invalid sheet name")
        first, sep, last = address.partition(":")
        x, y = coordinates(first)
        right, bottom = coordinates(last if sep else first)
        check(x <= right and y <= bottom, "Reversed range")
        count += (right - x + 1) * (bottom - y + 1)
        check(count <= 5000, "Select up to 5000 cells in total")
        cols = [column(c) for c in range(x, right + 1)]
        grid = [[c + str(r) for c in cols] for r in range(y, bottom + 1)]
        needed.setdefault(sheet, set()).update(ref for row in grid for ref in row)
        areas.append({"sheet": sheet, "range": address.upper(), "values": grid})
    return areas, needed


def snapshot(filename):
    raw = os.fspath(filename)
    check(not re.search(r"^[\\/]{2}|[\r\n\x00]", raw) and
          ":" not in re.sub(r"^[a-zA-Z]:[\\/]", "", raw) and
          ".." not in re.split(r"[\\/]", raw), "Expected a local path without traversal")
    path = Path(raw).absolute()
    check(path.suffix.lower() == ".xlsx", "Expected .xlsx")
    if os.name == "nt":
        from ctypes import windll
        check(re.fullmatch(r"[a-zA-Z]:", path.drive) and
              windll.kernel32.GetDriveTypeW(path.anchor) in (2, 3, 6), "Expected a local drive")
    for part in (*reversed(path.parents), path):
        check(not part.is_reserved() and not part.name.endswith((" ", ".")), "Unsupported path")
        info = part.lstat()
        check(not stat.S_ISLNK(info.st_mode) and
              not getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT,
              "Links and junctions are unsupported")
    check(stat.S_ISREG(info.st_mode) and info.st_nlink == 1 and info.st_size <= 32 * MIB,
          "Expected a regular file without links up to 32 MiB")
    with path.open("rb") as handle:
        opened = os.fstat(handle.fileno())
        check(os.path.samestat(info, opened) and opened.st_size == info.st_size
              and opened.st_mtime_ns == info.st_mtime_ns, "File changed while opening")
        data = handle.read(info.st_size + 1)
        final = os.fstat(handle.fileno())
    after = path.lstat()
    check(os.path.samestat(info, after) and after.st_nlink == 1
          and len(data) == info.st_size == final.st_size == after.st_size
          and info.st_mtime_ns == final.st_mtime_ns == after.st_mtime_ns, "File changed while reading")
    return BytesIO(data)


def validate_package(book):
    seen = set()
    check(len(book.filelist) <= 2048 and sum(i.file_size for i in book.filelist) <= 64 * MIB,
          "Workbook exceeds expansion limits")
    for item in book.filelist:
        name = item.filename.casefold()
        check(name not in seen and item.orig_filename == item.filename and
              not re.search(r"[\\:%]|^/|(?:^|/)\.{1,2}(?:/|$)", name) and
              not stat.S_ISLNK(item.external_attr >> 16), "Unsafe archive entry")
        seen.add(name)
        check(not item.flag_bits & 1 and item.compress_type in (ZIP_DEFLATED, ZIP_STORED)
              and item.file_size <= 16 * MIB, "Unsupported or oversized archive entry")
        check(not name.endswith(".bin") and "vba" not in name and "macrosheet" not in name,
              "Macro or binary workbook")
    types = xml(book, "[Content_Types].xml")
    for part in types:
        kind = part.get("ContentType", "").lower()
        check("macro" not in kind and "vba" not in kind, "Macro workbook")


def xml(book, name):
    # Only workbook metadata and requested worksheet/string parts are parsed.
    data = book.read(name)
    check(b"\0" not in data and b"<!DOCTYPE" not in data and b"<!ENTITY" not in data,
          "DTD, entities and non-UTF-8 XML are unsupported")
    check(data.count(b"<") <= 600000, "XML exceeds element limit")
    return ET.fromstring(data, parser=ET.XMLParser(encoding="utf-8"))


def sheet_paths(book, needed):
    targets = {}
    for rel in xml(book, "xl/_rels/workbook.xml.rels").findall(P + "Relationship"):
        if rel.get("Type") != R + "/worksheet":
            continue
        target = rel.get("Target", "").removeprefix("/xl/")
        check(rel.get("TargetMode", "Internal") == "Internal" and
              re.fullmatch(r"worksheets/[\w.-]+\.xml", target) and rel.get("Id") not in targets,
              "Invalid worksheet relationship")
        targets[rel.attrib["Id"]] = "xl/" + target
    paths = {}
    for entry in xml(book, "xl/workbook.xml").iterfind(X + "sheets/" + X + "sheet"):
        sheet = entry.get("name")
        if sheet in needed:
            check(sheet not in paths and entry.get("{" + R + "}id") in targets,
                  "Missing or ambiguous worksheet")
            paths[sheet] = targets[entry.get("{" + R + "}id")]
    check(paths.keys() == needed.keys(), "Worksheet not found")
    return paths


def rich_text(node):
    check(node is not None, "Missing text")
    # Exclude phonetic annotations.
    text = "".join((child.text if child.tag == X + "t" else child.findtext(X + "t")) or ""
                   for child in node if child.tag in (X + "t", X + "r"))
    check(len(text) <= 32767, "Text too long")
    return text


def cached_value(cell, shared):
    kind = cell.get("t", "n")
    value = cell.findtext(X + "v")
    if cell.find(X + "f") is not None:
        check(value and kind != "inlineStr", "Missing formula cache")
    if kind == "inlineStr":
        return rich_text(cell.find(X + "is"))
    if value is None:
        return None
    if kind in ("str", "e", "d"):
        check(len(value) <= 32767, "Text too long")
        return value
    if kind == "s":
        check(re.fullmatch(r"[0-9]{1,9}", value) and int(value) < len(shared), "Invalid string index")
        index = int(value)
        if not isinstance(shared[index], str):
            shared[index] = rich_text(shared[index])
        return shared[index]
    if kind == "b":
        check(value in ("0", "1", "true", "false"), "Invalid boolean")
        return value in ("1", "true")
    check(kind == "n", "Unsupported cell type")
    if not value:
        return None
    check(len(value) <= 128 and "_" not in value, "Invalid number")
    try:
        number = float(value)
    except ValueError:
        raise ReadError("Invalid number") from None
    check(math.isfinite(number), "Nonfinite number")
    return int(number) if number.is_integer() and abs(number) < 2**53 else number


def read_book(filename, *args):
    areas, needed = plan(args)
    values, shared = {}, None
    with ZipFile(snapshot(filename)) as book:
        validate_package(book)
        for sheet, path in sheet_paths(book, needed).items():
            root = xml(book, path)
            check(root.tag == X + "worksheet", "Unsupported worksheet")
            selected = values[sheet] = {}
            for cell in root.iterfind(X + "sheetData/" + X + "row/" + X + "c"):
                ref = cell.get("r")
                check(ref, "Missing cell address")
                if ref not in needed[sheet]:
                    continue
                check(ref not in selected, "Duplicate cell")
                if cell.get("t") == "s" and shared is None:
                    shared = xml(book, "xl/sharedStrings.xml").findall(X + "si")
                selected[ref] = cached_value(cell, shared)
            del root
    # Count each occurrence, including repeated references to large shared strings.
    size = 2
    for area in areas:
        selected = values[area["sheet"]]
        for row in area["values"]:
            row[:] = [selected.get(ref) for ref in row]
            size += sum(len(v.encode("utf-8")) for v in row if isinstance(v, str))
            check(size <= MIB, "Result exceeds 1 MiB")
    check(len(encode(areas)) <= MIB, "Result exceeds 1 MiB")
    return {"areas": areas}


def encode(obj):
    return json.dumps(obj, ensure_ascii=False, separators=(",", ":"), allow_nan=False).encode("utf-8")


if __name__ == "__main__":
    args = sys.argv[1:]
    if args[:1] == ["read-book"]:
        args = args[1:]
    try:
        check(args, "Expected FILE.xlsx SHEET RANGE [SHEET RANGE ...]")
        sys.stdout.buffer.write(encode(read_book(*args)) + b"\n")
    except Exception as exc:
        # Avoid echoing cell content or private paths from parser exceptions.
        detail = str(exc) if isinstance(exc, ReadError) else "Cannot read workbook"
        sys.stderr.buffer.write(encode({"ok": False, "error": detail}) + b"\n")
        sys.exit(1)
