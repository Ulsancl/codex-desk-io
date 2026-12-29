"""In-memory graphics, synthetic HWNDs and a fake display. No real desktop access."""
import ctypes as c
from pathlib import Path
import sys
import threading
import unittest
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]/'skills'/'jarvis-io'/'windows'/'scripts'))
import effects as e


class Artwork(unittest.TestCase):
    def test_changed_or_minimized_target_and_resize_margins(self):
        windows = object.__new__(e._Windows)
        state = e._State(12, (-700, 10, -300, 310), 'ready', None, 0)
        windows.active = Mock(return_value=12)
        windows.iconic = Mock(return_value=False)
        windows.visible = Mock(return_value=True)
        windows.dpi = Mock(return_value=144)
        def rect(hwnd, out):
            r = out._obj
            r.left, r.top, r.right, r.bottom = state.bounds
            return True
        def attribute(hwnd, code, out, size):
            r = out._obj
            r.left, r.top, r.right, r.bottom = -692, 9, -308, 302
            return 0
        windows.rect, windows.attribute = rect, attribute
        self.assertTrue(windows.current(state))
        self.assertEqual(windows.frame(state), (-692, 10, 384, 292, 1.5))
        self.assertFalse(windows.current(state._replace(bounds=(-699, 10, -299, 310))))
        windows.iconic.return_value = True
        self.assertFalse(windows.current(state))
        windows.iconic.return_value = False
        windows.visible.return_value = False
        self.assertFalse(windows.current(state))

    def test_four_thin_strips_no_central_surface(self):
        for w, h, scale in [(48, 48, 3), (811, 527, 1.25), (3840, 2160, 2)]:
            top, bottom, left, right = edges = e._edges(w, h, scale)
            for x, y, image in edges:
                self.assertTrue(0 <= x < x + image.width <= w)
                self.assertTrue(0 <= y < y + image.height <= h)
                self.assertLessEqual(min(image.size), 39)
                self.assertEqual(image.mode, 'RGBA')
            self.assertEqual(top[2].height, left[1])
            self.assertEqual(bottom[1], right[1] + right[2].height)
            self.assertEqual(top[2].getpixel((0, 0))[3], 0)
            self.assertGreater(top[2].getpixel((w//2, 0))[3], 200)
            self.assertLess(top[2].getpixel((w//2, top[2].height-1))[3], 20)

    def test_badge_and_ring_never_escape_target(self):
        for phase in e._LABELS:
            for point in ((0, 0), (499, 199), (250, 12), (-1, 222), None):
                parts = dict((k, (x, y, img)) for k, x, y, img in
                             e._details(500, 200, 1.5, phase, point, .12, True))
                self.assertIn('badge', parts)
                self.assertEqual('ring' in parts, point is not None and point[0] >= 0)
                if point == (250, 12):
                    self.assertGreater(parts['badge'][1], 100)
                for x, y, img in parts.values():
                    self.assertTrue(0 <= x < x+img.width <= 500)
                    self.assertTrue(0 <= y < y+img.height <= 200)
        self.assertFalse(list(e._details(96, 60, 1, 'act', None, 0, False)))

    def test_animation_is_optional_and_ring_has_finite_lifetime(self):
        def render(elapsed, motion):
            return {k: img.tobytes() for k, x, y, img in
                    e._details(720, 425, 1, 'ready', (200, 200), elapsed, motion)}
        self.assertEqual(render(.05, False), render(.2, False))
        self.assertNotEqual(render(.05, True)['badge'], render(.2, True)['badge'])
        self.assertNotIn('ring', render(.6, True))

    def test_no_focus_or_mouse_events_and_clean_up_dib_on_failure(self):
        # Construct an adapter without loading Windows libraries.
        windows = object.__new__(e._Windows)
        windows.layers = {}
        for name in ('create', 'dc', 'select', 'update', 'show', 'delete', 'release', 'destroy'):
            setattr(windows, name, Mock(return_value=1))
        memory = c.create_string_buffer(4)
        def bitmap(dc, header, mode, bits, section, offset):
            bits._obj.value = c.addressof(memory)
            return 2
        windows.bitmap = bitmap
        from PIL import Image
        tile = Image.new('RGBA', (1, 1), (255, 55, 20, 128))
        windows.paint('badge', -1000, 300, tile)
        self.assertEqual(memory.raw, b'\x0a\x1c\x80\x80')
        ex, kind, title, style, *rest = windows.create.call_args.args
        self.assertEqual(ex & 0x080800a8, 0x080800a8)
        self.assertTrue(style & 0x08000000)
        self.assertIsNone(title)
        windows.show.assert_called_once_with(1, 8)
        windows.update.side_effect = OSError()
        with self.assertRaises(OSError):
            windows.paint('badge', -1000, 300, tile)
        self.assertEqual(windows.delete.call_count, 2)
        self.assertEqual(windows.release.call_count, 2)
        windows.clear()
        windows.destroy.assert_called_once_with(1)


class Display:
    motion = False
    foreground = True

    def __init__(self):
        self.layers = {}
        self.painted = threading.Event()
        self.empty = threading.Event()

    def current(self, state):
        return self.foreground

    def frame(self, state):
        return (-480, 110, 460, 310, 1)

    def paint(self, key, x, y, image):
        self.layers[key] = (x, y, image.size)

    def clear(self, keep=()):
        self.layers = {k: v for k, v in self.layers.items() if k in keep}
        if not self.layers and self.painted.is_set():
            self.empty.set()

    def pump(self):
        self.painted.set()


class Lifecycle(unittest.TestCase):
    def setUp(self):
        self.display = Display()
        self.factory = self.enterContext(patch.object(e, '_Windows', return_value=self.display))
        self.effect = e.Effects()
        self.effect.available = True
        self.addCleanup(self.effect.close)

    def start(self):
        self.effect.show(41, (-490, 100, -10, 430), 'act', [100, 110])
        self.assertTrue(self.display.painted.wait(2))

    def test_lazy_start_and_dwm_offset(self):
        self.factory.assert_not_called()
        self.start()
        x, y, (w, h) = self.display.layers['ring']
        self.assertEqual((x+w//2, y+h//2), (-390, 210))
        self.effect.hide()
        self.assertTrue(self.display.empty.wait(2))
        self.start()
        self.effect.close()
        self.assertFalse(self.effect._thread.is_alive())
        self.assertFalse(self.display.layers)

    def test_foreground_loss_discards_request(self):
        self.start()
        self.display.foreground = False
        self.assertTrue(self.display.empty.wait(2))
        self.assertIsNone(self.effect._state)
        self.assertFalse(self.display.layers)

    def test_auto_expiry(self):
        with patch.dict(e._TTL, act=.12):
            self.start()
            self.assertTrue(self.display.empty.wait(2))
            self.assertIsNone(self.effect._state)

    def test_partial_failure_cleans_up_and_disables_effects(self):
        self.display.pump = Mock(side_effect=OSError())
        self.effect.show(41, (-490, 100, -10, 430), 'ready')
        self.effect._thread.join(2)
        self.assertFalse(self.display.layers)
        self.assertFalse(self.effect.available)
