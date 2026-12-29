"""Synthetic local files only. Run with python -B -m unittest discover -s tests."""

from contextlib import redirect_stderr, redirect_stdout
from io import StringIO
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest
from zipfile import ZipFile

from docx import Document
from docx.enum.text import WD_ALIGN_PARAGRAPH as Align
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'skills'/'jarvis-io' / "scripts"))
import word


class WordTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.spec = self.root / "계획.json"
        self.doc = self.root / "결과.docx"
        self.copy = self.root / "사본.docx"

    def plan(self, obj):
        self.spec.write_text(json.dumps(obj, ensure_ascii=False), encoding="utf-8-sig")
        return self.spec

    def create(self, *blocks):
        return word.create(self.plan({"title": "자료 준비", "blocks": blocks}), self.doc)

    def patch(self, *changes):
        edits = [{"paragraph": i, "old": old, "new": new} for i, old, new in changes]
        return word.patch(self.doc, self.plan({"replacements": edits}), self.copy)

    def test_native_structure(self):
        self.create({"heading": "순서"}, {"subheading": "담당자"}, {"text": "확인합니다."},
                    {"bullets": ["자료", "도구"]}, {"numbers": ["시작", "마침"]},
                    {"numbers": ["발표"]}, {"note": "참고 사항"})
        doc = Document(self.doc)
        self.assertAlmostEqual(doc.sections[0].page_width.mm, 210, places=1)
        self.assertAlmostEqual(doc.sections[0].page_height.mm, 297, places=1)
        self.assertEqual([p.style.name for p in doc.paragraphs[:3]],
                         ["Title", "Heading 1", "Heading 2"])
        self.assertEqual(doc.styles["Normal"].element.rPr.rFonts.get(qn("w:eastAsia")), "맑은 고딕")
        self.assertEqual(doc.paragraphs[4].style.name, "List Bullet")
        ids = [p._p.pPr.numPr.numId.val for p in doc.paragraphs[6:9]]
        self.assertEqual(ids[0], ids[1])
        self.assertNotEqual(ids[1], ids[2])

    def test_table_and_privacy(self):
        self.create({"text": "비공개"}, {"table": {"headers": ["항목", "금액 (원)", "코드"],
                    "rows": [["교재", 12500, "001"], ["기타", -3.25, None]], "widths": [3, 2, 1]}})
        self.assertEqual(word.read(self.doc), {"paragraphs": 2, "tables": 1})
        self.assertNotIn("rows", word.read(self.doc, table=1))
        data = word.read(self.doc, "1", 1, "2:3")
        self.assertEqual(data["text"], [{"paragraph": 1, "text": "자료 준비"}])
        self.assertEqual(data["rows"][0]["cells"], ["교재", "12,500", "001"])
        self.assertEqual(data["rows"][1]["cells"], ["기타", "-3.25", ""])
        table = Document(self.doc).tables[0]
        self.assertFalse(table.autofit)
        self.assertTrue(table.rows[0]._tr.xpath("./w:trPr/w:tblHeader"))
        self.assertTrue(table.rows[1]._tr.xpath("./w:trPr/w:cantSplit"))
        self.assertTrue(table.cell(0, 0).paragraphs[0].paragraph_format.keep_with_next)
        for i in (0, 1):
            self.assertEqual(table.cell(i, 1).paragraphs[0].alignment, Align.RIGHT)
            self.assertEqual(table.cell(i, 2).paragraphs[0].alignment, Align.LEFT)
        self.assertAlmostEqual(sum(col.width.mm for col in table.columns), 170, places=1)
        for invalid in ({"rows": "1"}, {"table": 0}, {"paragraphs": "1:3"},
                        {"table": 1, "rows": "2:1"}, {"paragraphs": "0"}):
            with self.assertRaises(ValueError):
                word.read(self.doc, **invalid)

    def test_local_images(self):
        for filename in ("도표.png", "사진.jpg"):
            Image.new("RGB", (20, 40), "white").save(self.root / filename)
        self.create({"image": {"path": "도표.png", "width_mm": 50, "alt": "도표", "caption": "설명"}},
                    {"image": {"path": "사진.jpg", "width_mm": 160}})
        doc = Document(self.doc)
        self.assertEqual(len(doc.inline_shapes), 2)
        self.assertEqual(doc.inline_shapes[0]._inline.docPr.get("descr"), "도표")
        self.assertAlmostEqual(doc.inline_shapes[0].height.mm, 100, places=1)
        self.assertAlmostEqual(doc.inline_shapes[1].height.mm, 210, places=1)
        self.assertTrue(doc.paragraphs[1].paragraph_format.keep_with_next)
        self.assertEqual(doc.paragraphs[2].text, "설명")

    def test_row_reuse_keeps_widths_and_long_content(self):
        rows = [["첫째", 1], ["설명\n후속 내용", 2], ["셋째", 3], ["긴 문장 " * 20, 4]]
        self.create({"table": {"headers": ["항목", "순서"], "rows": rows, "widths": [3, 1]}})
        table = Document(self.doc).tables[0]
        for i, (label, num) in enumerate(rows, 1):
            row = table.rows[i]
            self.assertEqual([c.text for c in row.cells], [label, str(num)])
            self.assertAlmostEqual(row.cells[0].width.mm, 127.5, places=1)
            self.assertEqual(bool(row._tr.xpath("./w:trPr/w:cantSplit")), i in (1, 3))
            self.assertFalse(row._tr.xpath("./w:trPr/w:tblHeader"))

    def test_no_outside_images_or_remote_paths(self):
        for name in ("../outside.jpg", "https://invalid.example/a.jpg", "//server/share/a.png",
                     "C:/temp/photo.png", "unknown.svg"):
            with self.subTest(name=name), self.assertRaises(ValueError):
                self.create({"image": {"path": name}})
        with self.assertRaises(ValueError):
            word.read("//server/share/file.docx")
        self.assertFalse(self.doc.exists())

    def test_preserve_runs_and_other_parts(self):
        doc = Document()
        p = doc.add_paragraph()
        p.add_run("안내 ").italic = True
        p.add_run("첫 초").bold = True
        p.add_run("안 문서").bold = True
        doc.add_paragraph("둘째 문단")
        doc.sections[0].header.paragraphs[0].add_run("머리말")
        doc.save(self.doc)
        before = self.doc.read_bytes()
        result = self.patch((1, "초안", "수정안"), (2, "둘째", "두 번째"))
        self.assertEqual(result["replaced"], 2)
        self.assertEqual(before, self.doc.read_bytes())
        copied = Document(self.copy)
        self.assertEqual(copied.paragraphs[0].text, "안내 첫 수정안 문서")
        self.assertEqual(copied.paragraphs[1].text, "두 번째 문단")
        runs = copied.paragraphs[0].runs
        self.assertTrue(runs[0].italic and runs[1].bold and runs[2].bold)
        with ZipFile(self.doc) as a, ZipFile(self.copy) as b:
            self.assertEqual(a.namelist(), b.namelist())
            for name in a.namelist():
                if name != word.MAIN:
                    self.assertEqual(a.read(name), b.read(name), name)

    def test_reject_uncertain_edits_as_a_batch(self):
        doc = Document()
        doc.add_paragraph("초안")
        doc.add_paragraph("aaa")
        p = doc.add_paragraph()
        p.add_run("초").bold = True
        p.add_run("안")
        doc.add_paragraph("링크")._p.append(OxmlElement("w:hyperlink"))
        doc.save(self.doc)
        for bad in ((2, "aa"), (3, "초안"), (1, "초안"), (4, "링크"), (5, "없음"), (2, "다름")):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                self.patch((1, "초안", "완료"), (*bad, "수정"))
            self.assertFalse(self.copy.exists())

    def test_exclusive_output_and_bad_schema(self):
        for block in ({"table": {"headers": ["a"], "rows": [[1, 2]]}},
                      {"text": "a", "heading": "b"}, {"run": "command"}):
            with self.assertRaises(ValueError):
                self.create(block)
        self.assertFalse(self.doc.exists())
        self.doc.write_bytes(b"existing")
        with self.assertRaises(FileExistsError):
            self.create({"text": "문장"})
        self.assertEqual(self.doc.read_bytes(), b"existing")

    def test_refuse_tracked_or_protected_document(self):
        for tag in ("trackRevisions", "documentProtection", "writeProtection"):
            doc = Document()
            doc.add_paragraph("초안")
            doc.settings.element.append(OxmlElement("w:" + tag))
            doc.save(self.doc)
            with self.subTest(tag=tag), self.assertRaises(ValueError):
                self.patch((1, "초안", "사본"))
            self.assertFalse(self.copy.exists())

    def test_cli(self):
        spec = self.plan({"title": "공개", "blocks": [{"text": "숨김"}]})
        out, err = StringIO(), StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            self.assertEqual(word.main(["create", str(spec), str(self.doc)]), 0)
            self.assertEqual(word.main(["read", str(self.doc), "--paragraphs", "1"]), 0)
            self.assertEqual(word.main(["create", str(spec), str(self.doc)]), 1)
        self.assertIn("공개", out.getvalue())
        self.assertNotIn("숨김", out.getvalue())
        self.assertEqual(json.loads(err.getvalue())["error"], "FileExistsError")


if __name__ == "__main__":
    unittest.main()
