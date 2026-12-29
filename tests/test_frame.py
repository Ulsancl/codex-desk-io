"""Synthetic window-frame checks. Never create a native window provider."""
import base64
import hashlib
import importlib.util
import io
import json
from pathlib import Path
import unittest
from unittest.mock import patch

from PIL import Image


SCRIPT = Path(__file__).resolve().parents[1] / "skills/win-io/scripts/window_frame.py"
spec = importlib.util.spec_from_file_location("window_frame", SCRIPT)
frame = importlib.util.module_from_spec(spec)
spec.loader.exec_module(frame)


def digest(title):
    return hashlib.sha256(title.encode("utf-8")).hexdigest()


TARGET = frame.Target(17, 23, "calculator", digest("계산기"),
                      "ApplicationFrameWindow", (-30, 31, -24, 35))


class FakeWindow:
    def __init__(self):
        self.targets = iter((TARGET, TARGET))
        self.calls = []
        self.pixels = Image.new("RGB", (6, 4), "black")
        self.pixels.putpixel((5, 3), (5, 100, 200))

    def inspect(self, hwnd, app, expected):
        self.calls.append(("inspect", hwnd, app, expected))
        return next(self.targets)

    def frame(self, target, width, height):
        self.calls.append(("frame", target, width, height))
        return self.pixels.copy()


class IdentityTests(unittest.TestCase):
    def test_calculator_titles_and_optional_digest(self):
        for title in ("계산기", "Calculator"):
            with self.subTest(title=title):
                args = ("calculator", "CalculatorApp.EXE", title,
                        "Windows.UI.Core.CoreWindow", True)
                self.assertEqual(frame.validate_identity(*args, None), digest(title))
                with self.assertRaises(ValueError):
                    frame.validate_identity(*args, digest("different"))

    def test_calculator_rejects_substitutions(self):
        for process, title, kind in (
            ("other.exe", "Calculator", "CalcFrame"),
            ("calculator.exe", "Calculator copy", "CalcFrame"),
            ("calculator.exe", "Calculator", "OtherFrame"),
        ):
            with self.subTest(process=process, title=title, kind=kind):
                with self.assertRaises(ValueError):
                    frame.validate_identity("calculator", process, title, kind, True, None)

    def test_document_requires_foreground_owner_and_exact_title_digest(self):
        title = "합성 테스트"
        expected = digest(title)
        for app, owner in (("word", "winword.exe"), ("excel", "excel.exe"),
                           ("notepad", "notepad.exe")):
            with self.subTest(app=app):
                self.assertEqual(frame.validate_identity(
                    app, owner, title, "Test", True, expected.upper()), expected)
                for process, active, supplied in (
                    (owner, False, expected), (owner, True, None),
                    (owner, True, digest("changed")), ("other.exe", True, expected)
                ):
                    with self.assertRaises(ValueError):
                        frame.validate_identity(app, process, title, "Test", active, supplied)


class CaptureTests(unittest.TestCase):
    def test_relative_crop_at_edge_checks_identity_before_and_after(self):
        win = FakeWindow()
        result = frame.capture(win, 17, 23, "calculator", TARGET.title_digest, (4, 2, 2, 2))
        check = ("inspect", 17, "calculator", TARGET.title_digest)
        self.assertEqual(win.calls, [check, ("frame", TARGET, 6, 4), check])
        self.assertEqual(result.size, (2, 2))
        self.assertEqual(result.getpixel((1, 1)), (5, 100, 200))
        self.assertEqual(result.getpixel((0, 0)), (0, 0, 0))

    def test_invalid_requests_rejected_before_render(self):
        for pid, bounds, crop in (
            (0, TARGET.bounds, None), (24, TARGET.bounds, None),
            (23, (1, 1, 1, 4), None), (23, (0, 1, 4, 0), None),
            (23, (0, 0, 4097, 4096), None),
            (23, TARGET.bounds, (-1, 0, 2, 2)), (23, TARGET.bounds, (0, -1, 2, 2)),
            (23, TARGET.bounds, (5, 0, 2, 1)), (23, TARGET.bounds, (0, 3, 1, 2)),
            (23, TARGET.bounds, (1, 1, 0, 1)), (23, TARGET.bounds, (1, 1, 1, -1)),
        ):
            with self.subTest(pid=pid, bounds=bounds, crop=crop):
                win = FakeWindow()
                win.targets = iter((TARGET._replace(bounds=bounds),))
                with self.assertRaises(ValueError):
                    frame.capture(win, 17, pid, "calculator", None, crop)
                self.assertEqual(win.calls, [("inspect", 17, "calculator", None)])

    def test_identity_or_position_change_discards_frame(self):
        for change in (dict(hwnd=18), dict(pid=24), dict(app="other"),
                       dict(title_digest=digest("different")), dict(kind="OtherFrame"),
                       dict(bounds=(0, 0, 6, 4))):
            with self.subTest(change=change):
                win = FakeWindow()
                win.targets = iter((TARGET, TARGET._replace(**change)))
                with self.assertRaisesRegex(ValueError, "Window changed"):
                    frame.capture(win, 17, 23, "calculator", None)

    def test_frame_dimensions_checked_before_crop(self):
        win = FakeWindow()
        win.pixels = win.pixels.crop((0, 0, 7, 5))
        with self.assertRaisesRegex(ValueError, "Frame size"):
            frame.capture(win, 17, 23, "calculator", None, (4, 2, 2, 2))

    def test_blank_crop_rejected_even_with_detail_elsewhere(self):
        with self.assertRaisesRegex(ValueError, "Blank"):
            frame.capture(FakeWindow(), 17, 23, "calculator", None, (0, 0, 4, 3))

    def test_uninformative_frame_rejected(self):
        win = FakeWindow()
        win.pixels.putpixel((5, 3), (12, 12, 12))
        with self.assertRaisesRegex(ValueError, "Blank"):
            frame.capture(win, 17, 23, "calculator", None)


class CommandTests(unittest.TestCase):
    def invoke(self, win, action, *extra):
        args = ["window_frame.py", action, "--app", "calculator", "--hwnd", "17", *extra]
        with patch.object(frame, "Win", return_value=win), \
                patch.object(frame.sys, "argv", args), \
                patch.object(frame.sys, "stdout", new_callable=io.StringIO) as output:
            frame.main()
            return json.loads(output.getvalue())

    def test_identify_returns_only_pid_and_app_without_render(self):
        win = FakeWindow()
        self.assertEqual(self.invoke(win, "identify"), {"app": "calculator", "pid": 23})
        self.assertEqual(win.calls, [("inspect", 17, "calculator", None)])

    def test_read_requires_pid_before_inspection(self):
        win = FakeWindow()
        with self.assertRaisesRegex(ValueError, "PID required"):
            self.invoke(win, "read")
        self.assertEqual(win.calls, [])

    def test_read_emits_only_requested_pixels(self):
        win = FakeWindow()
        result = self.invoke(win, "read", "--pid", "23", "--crop", "4", "2", "2", "2")
        self.assertEqual(result["size"], [2, 2])
        with Image.open(io.BytesIO(base64.b64decode(result["png"], validate=True))) as image:
            self.assertEqual(image.format, "PNG")
            self.assertEqual(image.size, (2, 2))
            self.assertEqual(image.tobytes(), win.pixels.crop((4, 2, 6, 4)).tobytes())


if __name__ == "__main__":
    unittest.main()
