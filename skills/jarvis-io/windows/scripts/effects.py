"""Transient status for a verified foreground HWND. No capture or input APIs.

Each edge is its own thin layered popup. Only the small badge and pointer
ring animate. All coordinates are physical pixels, including on left monitors.
"""
from __future__ import annotations

import ctypes as c
from ctypes import wintypes as t
from functools import lru_cache
import math
import os
import struct
import sys
import threading
import time
from typing import NamedTuple

from window_frame import api


_LABELS = {'observe': '화면 확인', 'ready': '준비됨', 'act': '실행 중', 'drag': '드래그 중',
           'wait': '대기 중', 'done': '완료', 'stop': '중지됨'}
_TTL = {'observe': 10, 'ready': 45, 'act': 10, 'drag': 10, 'wait': 10, 'done': .8, 'stop': .8}
_CYAN, _BLUE, _VIOLET = (75, 229, 255), (88, 153, 255), (177, 122, 255)


class _State(NamedTuple):
    hwnd: int
    bounds: tuple
    phase: str
    point: tuple | None
    start: float


def _gradient(size, colors):
    from PIL import Image
    ramp = Image.new('RGB', (len(colors), 1))
    ramp.putdata(colors)
    return ramp.resize(size, Image.Resampling.BILINEAR)


@lru_cache(maxsize=1)
def _edges(w, h, scale):
    """Four non-overlapping inward strips. Only corners need supersampling."""
    from PIL import Image, ImageDraw
    d = min(round(13 * scale), w // 3, h // 3)
    scale = min(scale, d/13)  # tiny, high-DPI windows still need a straight edge
    n = d * 4
    corner = Image.new('L', (n, n))
    draw = ImageDraw.Draw(corner)
    for i in range(n):
        inset = i / (scale * 4)
        alpha = (252 if inset < 2 else 105 * math.exp(-(inset - 2) / 3))
        draw.rounded_rectangle((i, i, 3*n, 3*n), max(0, round(9 * scale * 4)-i),
                               fill=round(alpha))
    corner = corner.resize((d, d), Image.Resampling.LANCZOS)
    line = corner.crop((d-1, 0, d, d))
    mask = line.resize((w, d))
    mask.paste(corner)
    mask.paste(corner.transpose(Image.Transpose.FLIP_LEFT_RIGHT), (w-d, 0))
    top = _gradient((w, d), [_CYAN, _BLUE, _VIOLET])
    top.putalpha(mask)
    left = _gradient((h-2*d, d), [_CYAN, _BLUE, _VIOLET])
    left.putalpha(line.resize(left.size))
    left = left.transpose(Image.Transpose.TRANSPOSE)
    return ((0, 0, top), (0, h-d, top.transpose(Image.Transpose.ROTATE_180)),
            (0, d, left), (w-d, d, left.transpose(Image.Transpose.ROTATE_180)))


@lru_cache(maxsize=16)
def _badge(phase, scale):
    """Draw at double resolution, preserving a clear text baseline at 100% DPI."""
    from PIL import Image, ImageDraw, ImageFont
    s = scale * 2
    px = lambda x: round(x * s)
    fonts = os.path.join(os.environ.get('WINDIR', r'C:\Windows'), 'Fonts')
    cancel = phase not in ('done', 'stop')
    label = _LABELS[phase]
    stop = '중지'
    try:
        brand = ImageFont.truetype(os.path.join(fonts, 'seguisb.ttf'), px(13))
        key = ImageFont.truetype(os.path.join(fonts, 'seguisb.ttf'), px(10))
        text = ImageFont.truetype(os.path.join(fonts, 'malgunbd.ttf'), px(12))
    except OSError:
        brand = text = key = ImageFont.load_default()
        label, stop = phase.title(), 'Stop'
    width = 34 + (brand.getlength('Jarvis IO') + text.getlength(label))/s + 30
    if cancel:
        width += 54 + text.getlength(stop)/s
    w, h = round(width * scale), round(34 * scale)
    size = (2*w, 2*h)
    accent = {'done': (123, 255, 205), 'stop': (255, 180, 138)}.get(phase, _CYAN)
    badge = _gradient(size, [accent, _BLUE, _VIOLET])
    mask = Image.new('L', size)
    box = (0, 0, size[0]-1, size[1]-1)
    ImageDraw.Draw(mask).rounded_rectangle(box, h, fill=252)
    badge.putalpha(mask)
    draw = ImageDraw.Draw(badge)
    edge = px(1)
    draw.rounded_rectangle((edge, edge, 2*w-edge-1, 2*h-edge-1), h-edge,
                           fill=(15, 23, 43, 248))

    def write(x, value, font, color):
        y0, y1 = font.getbbox(value)[1::2]
        draw.text((x, h-(y0+y1)//2), value, font=font, fill=color)
        return x + round(font.getlength(value))

    x = write(px(31), 'Jarvis IO', brand, 'white')
    draw.ellipse((x+px(6), h-px(1), x+px(8), h+px(1)), fill='#acb9d6')
    x = write(x+px(15), label, text, accent)
    if cancel:
        x += px(10)
        draw.line((x, px(10), x, px(24)), fill='#45506d', width=px(1))
        x += px(9)
        draw.rounded_rectangle((x, px(8), x+px(28), px(26)), px(4),
                               fill='#25324e', outline='#637393', width=px(.7))
        write(x+px(5), 'ESC', key, '#edf4ff')
        write(x+px(33), stop, text, '#d9e3f7')
    # A small, luminous four-point star.
    cx = px(18)
    draw.polygon([(cx+px(x), h+px(y)) for x, y in
                  [(0,-8),(2,-2),(7,0),(2,2),(0,8),(-2,2),(-7,0),(-2,-2)]],
                 fill=accent)
    draw.ellipse((px(22), px(9), px(25), px(12)), fill='#d3beff')
    return badge.resize((w, h), Image.Resampling.LANCZOS)


def _details(w, h, scale, phase, point, elapsed, motion):
    from PIL import Image, ImageDraw
    badge = _badge(phase, scale)
    gap = round(8*scale)
    x, y = (w-badge.width)//2, gap
    if point and x-gap <= point[0] <= x+badge.width+gap and point[1] <= badge.height+gap*2:
        y = h-badge.height-gap
    if x >= gap and h >= badge.height+2*gap:
        if motion and phase not in ('done', 'stop'):
            badge = badge.copy()
            # Short moving highlight on the rim. The text stays still.
            u = (elapsed / 2.4) % 1
            cx = round(badge.width * (.2 + .6*u))
            length = round(15*scale*math.sin(math.pi*u))
            ImageDraw.Draw(badge).line((cx-length, 0, cx+length, 0),
                                       (214, 244, 255, 255), width=round(scale))
        yield 'badge', x, y, badge
    if point and 0 <= point[0] < w and 0 <= point[1] < h and elapsed < .55:
        r = round(scale * 24)
        ring = Image.new('RGBA', (4*r+2, 4*r+2))
        draw = ImageDraw.Draw(ring)
        radius = scale * (22 - 11 * (1-elapsed/.55)**3 if motion else 14)
        a = round(240 * min(1, (.55-elapsed)/.2))
        for delta, color, width in ((2, (15, 23, 43, a//2), 5), (0, (*_CYAN, a), 2)):
            edge = 2*r-round((radius+delta)*2)
            draw.ellipse((edge, edge, 4*r-edge, 4*r-edge), outline=color, width=round(width*scale*2))
        ring = ring.resize((2*r+1, 2*r+1), Image.Resampling.LANCZOS)
        x, y = point[0]-r, point[1]-r
        yield 'ring', max(x, 0), max(y, 0), ring.crop(
            (max(-x, 0), max(-y, 0), min(w-x, ring.width), min(h-y, ring.height)))


# WS_EX_NOACTIVATE | WS_EX_LAYERED | WS_EX_TOOLWINDOW | WS_EX_TRANSPARENT | WS_EX_TOPMOST
_STYLE = 0x08000000 | 0x80000 | 0x80 | 0x20 | 0x8


class _Windows:
    """Private, unowned popups on one message thread. Never attach to the app."""
    def __init__(self):
        u = c.WinDLL('user32', use_last_error=True)
        g = c.WinDLL('gdi32', use_last_error=True)
        api(u, 'SetThreadDpiAwarenessContext', t.HANDLE, t.HANDLE)(t.HANDLE(-4))
        self.active = api(u, 'GetForegroundWindow', t.HWND)
        self.visible = api(u, 'IsWindowVisible', t.BOOL, t.HWND)
        self.iconic = api(u, 'IsIconic', t.BOOL, t.HWND)
        self.rect = api(u, 'GetWindowRect', t.BOOL, t.HWND, c.POINTER(t.RECT))
        self.dpi = api(u, 'GetDpiForWindow', t.UINT, t.HWND)
        self.attribute = api(c.WinDLL('dwmapi'), 'DwmGetWindowAttribute', c.c_long,
                             t.HWND, t.DWORD, t.LPVOID, t.DWORD)
        self.create = api(u, 'CreateWindowExW', t.HWND, t.DWORD, t.LPCWSTR, t.LPCWSTR,
                          t.DWORD, c.c_int, c.c_int, c.c_int, c.c_int, t.HWND, t.HMENU,
                          t.HINSTANCE, t.LPVOID)
        self.destroy = api(u, 'DestroyWindow', t.BOOL, t.HWND)
        self.show = api(u, 'ShowWindow', t.BOOL, t.HWND, c.c_int)
        self.update = api(u, 'UpdateLayeredWindow', t.BOOL, t.HWND, t.HDC, c.POINTER(t.POINT),
                          c.POINTER(t.SIZE), t.HDC, c.POINTER(t.POINT), t.DWORD, t.LPVOID, t.DWORD)
        self.peek = api(u, 'PeekMessageW', t.BOOL, c.POINTER(t.MSG), t.HWND, t.UINT, t.UINT, t.UINT)
        self.dispatch = api(u, 'DispatchMessageW', c.c_ssize_t, c.POINTER(t.MSG))
        self.dc = api(g, 'CreateCompatibleDC', t.HDC, t.HDC)
        self.bitmap = api(g, 'CreateDIBSection', t.HBITMAP, t.HDC, t.LPVOID, t.UINT,
                          c.POINTER(t.LPVOID), t.HANDLE, t.DWORD)
        self.select = api(g, 'SelectObject', t.HANDLE, t.HDC, t.HANDLE)
        self.delete = api(g, 'DeleteObject', t.BOOL, t.HANDLE)
        self.release = api(g, 'DeleteDC', t.BOOL, t.HDC)
        animate = t.BOOL()
        spi = api(u, 'SystemParametersInfoW', t.BOOL, t.UINT, t.UINT, t.LPVOID, t.UINT)
        self.motion = bool(spi(0x1042, 0, c.byref(animate), 0) and animate.value)
        self.layers = {}

    def current(self, state):
        hwnd = state.hwnd
        rect = t.RECT()
        return (self.active() == hwnd and self.visible(hwnd) and not self.iconic(hwnd)
                and self.rect(hwnd, c.byref(rect))
                and (rect.left, rect.top, rect.right, rect.bottom) == state.bounds)

    def frame(self, state):
        # DWM's visible frame excludes invisible resize margins, also when maximized.
        l, top, r, b = state.bounds
        rect = t.RECT()
        if self.attribute(state.hwnd, 9, c.byref(rect), c.sizeof(rect)) == 0:
            l, top = max(l, rect.left), max(top, rect.top)
            r, b = min(r, rect.right), min(b, rect.bottom)
        return l, top, r-l, b-top, max(1, min(3, self.dpi(state.hwnd)/96))

    def paint(self, key, x, y, image):
        w, h = image.size
        new = key not in self.layers
        if new:
            # WS_POPUP | WS_DISABLED; no owner, title, menu, cursor, or event handler.
            hwnd = self.create(_STYLE, 'STATIC', None, 0x88000000, x, y, w, h,
                               None, None, None, None)
            if not hwnd:
                raise c.WinError(c.get_last_error())
            self.layers[key] = hwnd
        hwnd = self.layers[key]
        dc = self.dc(None)
        if not dc:
            raise c.WinError(c.get_last_error())
        bitmap = old = None
        try:
            bits = t.LPVOID()
            header = struct.pack('<IiiHHIIiiII', 40, w, -h, 1, 32, 0, 0, 0, 0, 0, 0)
            bitmap = self.bitmap(dc, header, 0, c.byref(bits), None, 0)
            if not bitmap or not bits:
                raise c.WinError(c.get_last_error())
            old = self.select(dc, bitmap)
            if not old or old == t.HANDLE(-1).value:
                raise c.WinError(c.get_last_error())
            c.memmove(bits, image.tobytes('raw', 'BGRa'), w*h*4)  # premultiplied alpha
            blend = (c.c_ubyte*4)(0, 0, 255, 1)
            if not self.update(hwnd, None, t.POINT(x, y), t.SIZE(w, h), dc,
                               t.POINT(0, 0), 0, blend, 2):
                raise c.WinError(c.get_last_error())
            if new:
                self.show(hwnd, 8)  # SW_SHOWNA
        finally:
            if old and old != t.HANDLE(-1).value:
                self.select(dc, old)
            if bitmap:
                self.delete(bitmap)
            self.release(dc)

    def pump(self):
        msg = t.MSG()
        while self.peek(c.byref(msg), None, 0, 0, 1):
            self.dispatch(c.byref(msg))

    def clear(self, keep=()):
        for key in self.layers.keys() - set(keep):
            self.destroy(self.layers.pop(key))


class Effects:
    """Best effort. show/hide coalesce without blocking the input or cancellation path."""
    def __init__(self):
        self.available = sys.platform == 'win32'
        self._lock = threading.Lock()
        self._wake = threading.Event()
        self._state = self._thread = None

    def show(self, hwnd, bounds, phase, point=None):
        with self._lock:
            if not self.available:
                return
            if not hwnd or phase not in _LABELS:
                self._state = None
            else:
                self._state = _State(hwnd, tuple(bounds), phase,
                                     tuple(point) if point is not None else None, time.monotonic())
            if not self._thread and self._state:
                self._thread = threading.Thread(target=self._run, name='Jarvis IO indicator', daemon=True)
                try:
                    self._thread.start()
                except RuntimeError:
                    self._thread = self._state = None
                    self.available = False
            self._wake.set()

    def hide(self):
        with self._lock:
            self._state = None
            self._wake.set()

    def close(self):
        with self._lock:
            self.available = False
            self._state = None
            self._wake.set()
            thread = self._thread
        if thread:
            thread.join(.5)

    def _run(self):
        try:
            windows = _Windows()
            try:
                self._render(windows)
            finally:
                windows.clear()
        except Exception:
            # UI failure must never trigger another action or write to MCP stdout.
            with self._lock:
                self.available = False
                self._state = None

    def _discard(self, state):
        with self._lock:
            if self._state is state:
                self._state = None

    def _render(self, windows):
        previous = geometry = None
        ring = False
        while True:
            with self._lock:
                if not self.available:
                    return
                state = self._state
                self._wake.clear()
            if state is None:
                windows.clear()
                previous = geometry = None
                self._wake.wait()
                continue
            elapsed = time.monotonic() - state.start
            if elapsed >= _TTL[state.phase] or not windows.current(state):
                self._discard(state)
                continue

            if previous is not state:
                frame = windows.frame(state)
                l, top, w, h, scale = frame
                if not (48 <= w <= 16384 and 48 <= h <= 16384 and w*h <= 16_777_216):
                    self._discard(state)
                    continue
                if geometry != (state.hwnd, frame):
                    windows.clear()
                    geometry = None
                    edges = _edges(w, h, scale)
                    for key, (x, y, image) in enumerate(edges):
                        if self._wake.is_set() or not windows.current(state):
                            break
                        windows.paint(key, l+x, top+y, image)
                    else:
                        geometry = (state.hwnd, frame)
                    if not geometry:
                        windows.clear()
                        self._discard(state)
                        continue
                point = None
                if state.point is not None:
                    point = (state.point[0]+state.bounds[0]-l, state.point[1]+state.bounds[1]-top)
            if previous is not state or ring or (windows.motion and state.phase not in ('done', 'stop')):
                keys = set(range(4))
                for key, x, y, image in _details(w, h, scale, state.phase, point, elapsed, windows.motion):
                    if self._wake.is_set() or not windows.current(state):
                        self._discard(state)
                        break
                    windows.paint(key, l+x, top+y, image)
                    keys.add(key)
                if self._state is not state:
                    continue
                ring = 'ring' in keys
                windows.clear(keys)
            previous = state
            windows.pump()
            self._wake.wait(.04)
