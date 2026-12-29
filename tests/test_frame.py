"""Synthetic window-frame checks. Never create a native window provider."""
import base64
import ctypes as c
import hashlib
import importlib.util
import io
import json
import random
from pathlib import Path
import unittest
from unittest.mock import patch

from PIL import Image


SCRIPT = Path(__file__).resolve().parents[1] / "skills/jarvis-io/windows/scripts/window_frame.py"
spec = importlib.util.spec_from_file_location("window_frame", SCRIPT)
frame = importlib.util.module_from_spec(spec)
spec.loader.exec_module(frame)


def digest(title):
    return hashlib.sha256(title.encode("utf-8")).hexdigest()


TARGET = frame.Target(17, 23, "calculator", digest("계산기"),
                      "ApplicationFrameWindow", (-30, 31, -24, 35))


class PixelConversion(unittest.TestCase):
    def test_random_region_decode_with_pitch_and_ownership(self):
        seed=random.Random(381)
        w,h=127,61
        data=seed.randbytes(w*h*4)
        dib=c.create_string_buffer(data)
        ptr=c.cast(dib,c.c_void_p)
        expected=Image.frombytes('RGB',(w,h),data,'raw','BGRX')
        boxes=[(0,0,w,h),(0,h-1,1,h),(w-1,h-1,w,h),(w-1,0,w,h),(1,0,w,h)]
        for _ in range(500):
            l,t=seed.randrange(w),seed.randrange(h)
            boxes.append((l,t,seed.randint(l+1,w),seed.randint(t+1,h)))
        results=[frame.rgb_from_dib(ptr,w,h,box) for box in boxes]
        c.memset(ptr,0,len(data))
        for box,actual in zip(boxes,results):
            self.assertEqual(actual.tobytes(),expected.crop(box).tobytes())
        for bad in [(0,0,0,1),(-1,0,1,1),(1,0,w+1,h),(0,0,w,h+1),(0,0,True,2),[2],1]:
            with self.assertRaisesRegex(ValueError,'BAD_REGION'):
                frame.rgb_from_dib(ptr,w,h,bad)

    def test_small_uniform_roi_retains_the_full_blank_frame_check(self):
        w,h=100,70
        image=Image.new('RGB',(w,h),'white')
        image.putpixel((97,66),(0,3,42))
        buf=c.create_string_buffer(image.tobytes('raw','BGRX'))
        ptr=c.cast(buf,c.c_void_p)
        sample=frame.decode_frame(ptr,w,h,(60,42,100,70))
        self.assertIsInstance(sample,frame.WindowSlice)
        self.assertTrue(frame.informative(sample))
        self.assertEqual(sample.crop((80,62,100,70)).tobytes(),image.crop((80,62,100,70)).tobytes())
        for outside in [(0,0,100,70),(60,41,100,50),(59,45,72,58)]:
            with self.assertRaisesRegex(ValueError,'OUTSIDE_DECODED_FRAME'):sample.crop(outside)
        with self.assertRaisesRegex(ValueError,'BAD_EDITOR'):
            sample.viewport((62,43,100,70))
        uniform=frame.decode_frame(ptr,w,h,(0,0,10,20))
        self.assertIsInstance(uniform,Image.Image)
        self.assertTrue(frame.informative(uniform))
        c.memset(ptr,0,w*h*4)
        self.assertFalse(frame.informative(frame.decode_frame(ptr,w,h,(3,4,13,15))))

    def test_decoded_image_does_not_retain_the_dib(self):
        data=bytes((k*19)%256 for k in range(83*47*4))
        buffer=c.create_string_buffer(data)
        pointer=c.cast(buffer,c.c_void_p)
        expected=Image.frombytes('RGB',(83,47),data,'raw','BGRX')
        result=frame.rgb_from_dib(pointer,83,47)
        c.memset(pointer,0,len(data))
        self.assertEqual(result.tobytes(),expected.tobytes())
        for bad,w,h in ((c.c_void_p(),1,1),(pointer,0,1),(pointer,8193,4096)):
            with self.assertRaises(ValueError):frame.rgb_from_dib(bad,w,h)

    def test_contrast_matches_full_scan_including_single_edge_pixels(self):
        for size in ((32,16),(512,512),(1025,769),(720,1440)):
            image=Image.new('RGB',size,'black')
            for color in ((0,0,0),(12,0,12),(13,0,1),(255,255,255)):
                image.putpixel((0,0),color)
                self.assertEqual(frame.informative(image),any(b-a>12 for a,b in image.getextrema()))
            image.paste((60,40,20),(0,0,size[0]//2,size[1]))
            self.assertTrue(frame.informative(image))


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
        for app, owner,kind in (("word", "winword.exe","OpusApp"), ("excel", "excel.exe","XLMAIN"),
                                ("notepad", "notepad.exe","Notepad")):
            with self.subTest(app=app):
                self.assertEqual(frame.validate_identity(
                    app, owner, title, kind, True, expected.upper()), expected)
                with self.assertRaisesRegex(ValueError,'CHECK_WINDOW_CLASS'):
                    frame.validate_identity(app,owner,title,"Other",True,expected)
                for process, active, supplied in (
                    (owner, False, expected), (owner, True, None),
                    (owner, True, digest("changed")), ("other.exe", True, expected)
                ):
                    with self.assertRaises(ValueError):
                        frame.validate_identity(app, process, title, kind, active, supplied)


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
