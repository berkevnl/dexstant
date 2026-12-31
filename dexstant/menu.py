"""Uygulamanın kendi açılır menüsü: göstergeyle aynı katmana çizilir, tarayıcı penceresi açmaz.

Fareyle, tekerlekle ve klavyeyle (oklar, Enter, Esc) kullanılır; dışarı tıklanınca kapanır.
"""
import ctypes
import math
import threading
import time
from ctypes import byref, wintypes
from typing import Callable, NamedTuple

from . import symbols
from .canvas import fit, text_width, user32
from .overlay import _PROC, H, _Surface, ease

WIDTH, WIDEST, ROW, LINE, PAD, EDGE = 280, 420, 36, 13, 6, 24  # EDGE: gölgenin payı
REFRESH = 0x8003


class Colors(NamedTuple):
    """stil.css'teki --alan, --ustunde, --yazi, --soluk, --cizgi, --bagli."""
    back: int
    over: int
    text: int
    faint: int
    edge: int
    good: int


LIGHT = Colors(0xFFFAFBFB, 0xFFDCE3E5, 0xFF172024, 0xFF53636A, 0xFFB3BFC3, 0xFF2C6A4B)
DARK = Colors(0xFF2A3338, 0xFF3A464C, 0xFFEFF3F3, 0xFFA0AEB3, 0xFF46545B, 0xFF8FCAA6)


class Row(NamedTuple):
    text: str = ""  # boşsa ayırıcı çizgi
    act: Callable | None = None  # tıklanınca yapılacak iş; ayrı iş parçacığında çalışır. None ise seçilemez
    page: Callable | None = None  # tıklanınca açılacak sayfa: satır listesi döndürür
    icon: str = ""
    logo: str = ""
    note: str = ""  # sağdaki soluk yazı: tuşlar, seçili model
    on: bool | None = None  # anahtar; None ise yok
    chosen: bool = False
    back: bool = False


class Popup(_Surface):
    """Oluşturulduğu iş parçacığının ileti döngüsünde yaşar."""

    def __init__(self, light: Callable):
        super().__init__()
        self.light, self.page, self.rows, self.at, self.top, self.k = light, None, [], -1, 0.0, 1.0
        self._proc = _PROC(self._message)  # Windows çağırdığı sürece bellekte kalmalı
        user32.SetWindowLongPtrW(self.hwnd, -4, ctypes.cast(self._proc, H))
        user32.GetWindowLongW.argtypes, user32.SetWindowLongW.argtypes = [H, ctypes.c_int], [H, ctypes.c_int, ctypes.c_long]
        user32.SetWindowLongW(self.hwnd, -20, user32.GetWindowLongW(self.hwnd, -20) & ~0x08000020)  # tıklanır ve odak alır

    # --- açma, kapama ---

    def open(self, page: Callable, x: int, y: int):
        """page: satırları veren işlev. Menü (x, y) noktasının üstünde, ekrana sığacak yerde açılır."""
        info = (ctypes.c_long * 10)(40)
        monitor = user32.MonitorFromPoint(wintypes.POINT(x, y), 2)
        user32.GetMonitorInfoW(monitor, byref(info))
        dpi = wintypes.UINT(96)
        ctypes.windll.shcore.GetDpiForMonitor(H(monitor), 0, byref(dpi), byref(wintypes.UINT()))
        self.k, self.area, self.corner = dpi.value / 96, tuple(info[5:9]), (x, y)
        self.go(page, draw=False)
        moving = wintypes.BOOL(True)
        user32.SystemParametersInfoW(0x1042, 0, byref(moving), 0)
        self.draw(0 if moving.value else 1)
        user32.SetForegroundWindow(H(self.hwnd))  # yoksa dışarı tıklayınca kapanmaz
        user32.SetFocus(H(self.hwnd))
        for i in range(1, 9) if moving.value else ():
            time.sleep(0.012)
            self.lift(ease(i / 8))

    def close(self):
        self.page = None
        self.hide()

    def go(self, page, draw=True):
        self.page, self.at, self.top = page, -1, 0.0
        self.rows = page()
        if draw:
            self.draw()

    def refresh(self):
        """Başka iş parçacığından: satırlar değişti."""
        user32.PostMessageW(H(self.hwnd), REFRESH, None, None)

    # --- yerleşim ---

    def _heights(self) -> list:
        return [(ROW if r.text else LINE) * self.k for r in self.rows]

    def _width(self) -> float:
        """Tuşların adı kesilmeyecek kadar geniş."""
        need = lambda r: 2 * PAD + 22 + text_width(r.text, 14) + (29 if r.icon or r.logo else 0) + (text_width(r.note, 12) + 18 if r.note else 0) + (
            22 if r.back else 18 if r.page else 0) + (40 if r.on is not None else 0) + (26 if r.chosen else 0)
        return min(WIDEST, max([WIDTH, *(need(r) for r in self.rows if r.text)]))

    def _layout(self):
        k, total = self.k, sum(self._heights())
        left, top, right, bottom = self.area
        self.room = min(total, bottom - top - (2 * PAD + 24) * k, 12.5 * ROW * k)
        self.top = max(0.0, min(self.top, total - self.room))
        self.w, self.h = self._width() * k, self.room + 2 * PAD * k
        x, y = self.corner
        gap = 8 * k
        self.x = max(left + gap, min(x - self.w / 2, right - gap - self.w))
        self.y = max(top + gap, min(y - self.h - gap, bottom - gap - self.h))

    def _spots(self):
        """Görünen satırlar: (sıra, satır, üst kenarı, yüksekliği). Yarısı görünen satır çizilmez."""
        y = (EDGE + PAD) * self.k - self.top
        first, last = (EDGE + PAD) * self.k, (EDGE + PAD) * self.k + self.room
        for i, (row, h) in enumerate(zip(self.rows, self._heights())):
            if y >= first - 1 and y + h <= last + 1:
                yield i, row, y, h
            y += h

    # --- çizim ---

    def lift(self, shown):
        self.put(self.x - EDGE * self.k, self.y - EDGE * self.k + (1 - shown) * 8 * self.k, shown)

    def draw(self, shown=1.0):
        self._layout()
        k, look, e = self.k, LIGHT if self.light() else DARK, EDGE * self.k
        c = self.size(math.ceil(self.w + 2 * e), math.ceil(self.h + 2 * e))
        for i in range(12):  # yumuşak gölge
            d = (12 - i) * 1.5 * k
            c.round_rect(e - d, e - d + 6 * k, self.w + 2 * d, self.h + 2 * d, 12 * k + d, 0x03000000 + (i // 3 << 24))
        c.round_rect(e, e, self.w, self.h, 12 * k, look.back, look.edge, max(1, k))
        x, right, size = e + PAD * k, e + self.w - PAD * k, 14 * k
        for i, r, y, h in self._spots():
            mid = y + h / 2
            if not r.text:
                c.line([(x + 10 * k, mid), (right - 10 * k, mid)], look.edge, max(1, k))
                continue
            live = r.act or r.page
            if i == self.at and live:
                c.round_rect(x, y + k, right - x, h - 2 * k, 8 * k, look.over)
            text = look.text if live else look.faint
            end = right - 11 * k
            if r.on is not None:
                w, t = 30 * k, 16 * k
                c.round_rect(end - w, mid - t / 2, w, t, t / 2, look.text if r.on else look.edge)
                c.round_rect(end - (t if r.on else w) + 3 * k, mid - 5 * k, 10 * k, 10 * k, 5 * k, look.back)
                end -= w + 10 * k
            if r.chosen:
                symbols.icon(c, "check", end - 17 * k, mid - 9 * k, 18 * k, look.good)
                end -= 26 * k
            if r.page and not r.back:
                symbols.icon(c, "ileri", end - 13 * k, mid - 8 * k, 16 * k, look.faint)
                end -= 18 * k
            left = x + 11 * k
            if r.back:
                symbols.icon(c, "back", left - 2 * k, mid - 9 * k, 18 * k, look.faint)
                left += 22 * k
            if r.logo:
                symbols.logo(c, r.logo, left + k, mid - 8 * k, 16 * k, text, look is LIGHT)
            elif r.icon:
                symbols.icon(c, r.icon, left, mid - 9 * k, 18 * k, text if live else look.faint)
            if r.logo or r.icon:
                left += 29 * k
            name = fit(r.text, size, end - left)
            c.text(name, left, mid - size * 0.68, size, text)
            if r.note:
                small = 12 * k
                note = fit(r.note, small, max(1, end - left - text_width(name, size) - 14 * k))
                c.text(note, end - text_width(note, small), mid - small * 0.68, small, look.faint)
        total = sum(self._heights())
        if total > self.room + 1:  # kaydırılabilir liste
            tall = self.room * self.room / total
            y = e + PAD * k + (self.room - tall) * self.top / (total - self.room)
            c.line([(e + self.w - 4 * k, y + 2 * k), (e + self.w - 4 * k, y + tall - 2 * k)], look.edge, 3 * k)
        self.lift(shown)

    # --- fare ve klavye ---

    def _row_at(self, l) -> int:
        x, y = ctypes.c_short(l & 0xFFFF).value, ctypes.c_short(l >> 16 & 0xFFFF).value
        if not EDGE * self.k <= x < EDGE * self.k + self.w:
            return -1
        return next((i for i, r, top, h in self._spots() if r.text and top <= y < top + h), -1)

    def _point(self, i):
        if i != self.at:
            self.at = i
            self.draw()

    def _scroll(self, by):
        old = self.top
        self.top += by
        self._layout()
        if self.top != old:
            self.draw()

    def step(self, way):
        """Ok tuşları: seçilebilen sıradaki satır, gerekirse kaydırarak."""
        live = [i for i, r in enumerate(self.rows) if r.act or r.page]
        if not live:
            return
        if self.at in live:
            self.at = live[(live.index(self.at) + way) % len(live)]
        else:
            self.at = live[0 if way > 0 else -1]
        heights = self._heights()
        y, h = sum(heights[:self.at]), heights[self.at]
        self.top = min(y, max(self.top, y + h - self.room))
        self.draw()

    def pick(self, i, keyboard=False):
        r = self.rows[i] if 0 <= i < len(self.rows) else Row()
        if r.page:
            self.go(r.page)
            if keyboard:
                self.step(1)
        elif r.act:
            self.close()
            threading.Thread(target=r.act, daemon=True).start()

    def _key(self, key):
        if key == 0x1B:
            self.close()
        elif key in (0x28, 0x26):
            self.step(1 if key == 0x28 else -1)
        elif key in (0x0D, 0x20):
            self.pick(self.at, True)
        elif key == 0x27 and 0 <= self.at < len(self.rows) and self.rows[self.at].page and not self.rows[self.at].back:
            self.pick(self.at, True)
        elif key == 0x25:
            self.pick(next((i for i, r in enumerate(self.rows) if r.back), -1), True)

    def _message(self, hwnd, msg, w, l):
        if self.page:
            if msg == 0x0200:
                self._point(self._row_at(l))
                user32.TrackMouseEvent(byref((ctypes.c_uint64 * 3)(24 | 2 << 32, hwnd, 0)))
            elif msg == 0x02A3:
                self._point(-1)
            elif msg == 0x0202:
                self.pick(self._row_at(l))
            elif msg == 0x020A:
                self._scroll(-ctypes.c_short(w >> 16 & 0xFFFF).value / 120 * 2 * ROW * self.k)
            elif msg in (0x0100, 0x0104):
                self._key(w)
            elif msg == 0x0006 and not w & 0xFFFF:  # başka yere tıklandı
                self.close()
            elif msg == REFRESH:
                self.rows = self.page()
                self.at = min(self.at, len(self.rows) - 1)
                self.draw()
        return user32.DefWindowProcW(hwnd, msg, w, l)
