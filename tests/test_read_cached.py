"""Offline synthetic XLSX tests for the opt-in cached reader."""
import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
from zipfile import ZipFile, ZIP_DEFLATED

SCRIPTS = Path(__file__).resolve().parents[1] / "skills" / "desk-io" / "scripts"
sys.path.insert(0, str(SCRIPTS))
import read_cached as reader

NS = reader.X[1:-1]
RELS = reader.R
FIRST = "xl/worksheets/summary.xml"
SECOND = "xl/worksheets/second.xml"
TYPES = "[Content_Types].xml"
LINKS = "xl/_rels/workbook.xml.rels"


def sheet(cells):
    return f'<worksheet xmlns="{NS}"><sheetData><row r="1">{cells}</row></sheetData></worksheet>'


class CachedReaderTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.path = Path(temp.name) / "검증 파일.xlsx"
        self.parts = {
            TYPES: '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
                   '<Override PartName="/xl/workbook.xml" ContentType="application/vnd.openxmlformats-'
                   'officedocument.spreadsheetml.sheet.main+xml"/></Types>',
            "xl/workbook.xml": f'<workbook xmlns="{NS}" xmlns:r="{RELS}"><sheets>'
                               '<sheet name="요약" r:id="rId7"/><sheet name="연평균" r:id="rId2"/>'
                               '</sheets></workbook>',
            LINKS: f'<Relationships xmlns="{reader.P[1:-1]}">'
                   f'<Relationship Id="rId2" Type="{RELS}/worksheet" Target="worksheets/second.xml"/>'
                   f'<Relationship Id="rId7" Type="{RELS}/worksheet" Target="/xl/worksheets/summary.xml"/>'
                   '</Relationships>',
            FIRST: sheet('<c r="A1" t="inlineStr"><is><t xml:space="preserve"> 제목 </t></is></c>'
                         '<c r="B1" t="s"><v>0</v></c><c r="C1" t="b"><v>0</v></c>'
                         '<c r="D1"><v>-1.25E2</v></c><c r="F1"><f>1+1</f><v>99.5</v></c>'
                         '<c r="G1" t="str"><f>BAD()</f><v>=문자</v></c>'
                         '<c r="H1" t="b"><f>BAD()</f><v>1</v></c>'
                         '<c r="I1"><f>PRIVATE()</f><v/></c>'),
            SECOND: sheet('<c r="AA1"><v>0</v></c>'),
            "xl/sharedStrings.xml": f'<sst xmlns="{NS}"><si><r><t>기</t></r><r><t>온</t></r>'
                                    '<rPh><t>SKIP</t></rPh></si></sst>'
        }

    def write(self, **changes):
        with ZipFile(self.path, "w", ZIP_DEFLATED) as z:
            for name, data in (self.parts | changes).items():
                z.writestr(name, data)

    def run_cli(self, *args):
        return subprocess.run([sys.executable, "-B", str(SCRIPTS / "read_cached.py"), *args],
                              capture_output=True, timeout=8)

    def test_cli_scope_order_types_and_stale_cache(self):
        self.write()
        before = self.path.read_bytes()
        run = self.run_cli(self.path, "연평균", "z1:Aa2", "요약", "a1:h1", "연평균", "aa1")
        self.assertEqual(run.returncode, 0, run.stderr)
        self.assertEqual(run.stderr, b"")
        expected = {"areas": [
            {"sheet": "연평균", "range": "Z1:AA2", "values": [[None, 0], [None, None]]},
            {"sheet": "요약", "range": "A1:H1",
             "values": [[" 제목 ", "기온", False, -125, None, 99.5, "=문자", True]]},
            {"sheet": "연평균", "range": "AA1", "values": [[0]]}
        ]}
        self.assertEqual(json.dumps(json.loads(run.stdout)), json.dumps(expected))
        self.assertEqual(before, self.path.read_bytes())

    def test_missing_cache_atomic_error(self):
        for cache in ("", "<v/>"):
            self.write(**{FIRST: sheet(f'<c r="A1"><f>PRIVATE()</f>{cache}</c>')})
            run = self.run_cli("read-book", self.path, "연평균", "AA1", "요약", "A1")
            self.assertNotEqual(run.returncode, 0)
            self.assertEqual(run.stdout, b"")
            self.assertEqual(json.loads(run.stderr), {"ok": False, "error": "Missing formula cache"})

    def test_read_only_requested_parts(self):
        self.write(**{FIRST: "unread", "xl/sharedStrings.xml": "unread"})
        out = reader.read_book(self.path, "연평균", "AA1")
        self.assertEqual(out["areas"][0]["values"], [[0]])
        with self.assertRaisesRegex(ValueError, "Worksheet not found"):
            reader.read_book(self.path, "연평균", "AA1", "missing", "B2")

    def test_bounds_before_open(self):
        for args in ([], ["요약"], ["요약", "A1"] * 65, ["요약", "A1:A5000", "연평균", "A1"],
                     ["a/b", "A1"], ["요약", "A0"], ["요약", "A1:"], ["요약", "B1:A1"],
                     ["요약", "XFE1"], ["요약", "A1048577"], ["요약", "A1:B999999"]):
            with self.subTest(args=args), self.assertRaises(ValueError):
                reader.read_book(self.path, *args)
        self.write()
        areas = reader.read_book(self.path, "요약", "A2:A5000", "요약", "XFD1048576")["areas"]
        self.assertEqual(len(areas[0]["values"]), 4999)
        self.assertEqual(areas[1]["values"], [[None]])

    def test_local_path_extensions_size_and_hardlink(self):
        for bad in ("//server/share/test.xlsx", r"\\server\share\test.xlsx", "test.xlsm",
                    "../test.xlsx", "file.xlsx:data.xlsx", "https://example.invalid/file.xlsx"):
            with self.subTest(path=bad), self.assertRaises(ValueError):
                reader.read_book(bad, "요약", "A1")
        with self.path.open("wb") as f:
            f.truncate(32 * reader.MIB + 1)
        with self.assertRaisesRegex(ValueError, "32 MiB"):
            reader.read_book(self.path, "요약", "A1")
        self.write()
        link = self.path.parent / "linked.xlsx"
        link.hardlink_to(self.path)
        with self.assertRaisesRegex(ValueError, "links"):
            reader.read_book(link, "요약", "A1")

    def test_unsafe_packages(self):
        dtd = '<!DOCTYPE worksheet [<!ENTITY x "bad">]>' + self.parts[FIRST]
        for changes in ({"../other.xml": ""}, {"/xl/test.xml": ""}, {r"xl\..\bad.xml": ""},
                        {"xl/vbaProject.bin": b"test"}, {"xl/macrosheets/m.xml": ""},
                        {TYPES: self.parts[TYPES].replace("sheet.main", "macroEnabled.main")},
                        {LINKS: self.parts[LINKS].replace("/xl/worksheets", "../worksheets")},
                        {LINKS: self.parts[LINKS].replace('Id="rId7"', 'Id="rId7" TargetMode="External"')},
                        {FIRST: dtd}, {FIRST: dtd.encode("utf-16")}, {"bad": b"x" * (16 * reader.MIB + 1)}):
            with self.subTest(parts=list(changes)), self.assertRaises(ValueError):
                self.write(**changes)
                reader.read_book(self.path, "요약", "A1")

    def test_bad_values(self):
        for kind, value in (("s", "-1"), ("s", "1"), ("b", "42"), ("n", "nan"),
                            ("n", "1e999"), ("n", "1_1"), ("unknown", "0")):
            with self.subTest(kind=kind, value=value), self.assertRaises(ValueError):
                self.write(**{FIRST: sheet(f'<c r="A1" t="{kind}"><v>{value}</v></c>')})
                reader.read_book(self.path, "요약", "A1")

    def test_output_cap_counts_duplicate_ranges(self):
        self.write(**{"xl/sharedStrings.xml": f'<sst xmlns="{NS}"><si><t>{"x"*32767}</t></si></sst>'})
        with self.assertRaisesRegex(ValueError, "1 MiB"):
            reader.read_book(self.path, *(["요약", "B1"] * 33))


if __name__ == "__main__":
    unittest.main()
