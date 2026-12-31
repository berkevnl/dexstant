"""Kullanıcının ekranının üstüne doğrudan çizer: üst ortada durum göstergesi, istenince kalem, ok, yazı.

Ortada bir uygulama penceresi yoktur: ekrana yalnızca çizilen pikseller konur, tıklamalar alttakine geçer, odak değişmez.
"""
import ctypes
import math
import queue
import threading
import time
from ctypes import byref, wintypes
from typing import NamedTuple

from . import dil, windows
from .textfilter import plain
from .canvas import Canvas, fit, text_width, user32, wrap

INK, SHADE = 0xFFF3C24F, 0x8C172024  # kalem ve kenarı


class Look(NamedTuple):
    """Göstergenin renkleri. stil.css'teki örnek göstergeyle (#kap) aynı olmalı."""
    back: int
    edge: int
    text: int
    faint: int
    key: int
    hover: int
    live: int  # ses çubukları ve durdurma


DARK = Look(0xFF20272B, 0xFF46545B, 0xFFEFF3F3, 0xFFA0AEB3, 0xFF2E383D, 0xFF435157, 0xFFF3C24F)
LIGHT = Look(0xFFFAFBFB, 0xFFB3BFC3, 0xFF172024, 0xFF53636A, 0xFFE0E7E9, 0xFFCBD5D8, 0xFFB87700)
H = ctypes.c_void_p


class _Blend(ctypes.Structure):
    _fields_ = [("op", ctypes.c_ubyte), ("flags", ctypes.c_ubyte), ("alpha", ctypes.c_ubyte), ("format", ctypes.c_ubyte)]


user32.CreateWindowExW.restype = H
user32.CreateWindowExW.argtypes = [wintypes.DWORD, wintypes.LPCWSTR, wintypes.LPCWSTR, wintypes.DWORD] + [ctypes.c_int] * 4 + [H] * 4
user32.UpdateLayeredWindow.argtypes = [H, H, H, H, H, H, wintypes.DWORD, H, wintypes.DWORD]
user32.ShowWindow.argtypes = [H, ctypes.c_int]
user32.SetWindowPos.argtypes = [H, H] + [ctypes.c_int] * 4 + [wintypes.UINT]
user32.DefWindowProcW.restype = ctypes.c_ssize_t
user32.DefWindowProcW.argtypes = [H, wintypes.UINT, ctypes.c_size_t, ctypes.c_ssize_t]
user32.SetWindowLongPtrW.argtypes, user32.SetWindowLongPtrW.restype = [H, ctypes.c_int, H], H
user32.LoadCursorW.argtypes, user32.LoadCursorW.restype = [H, H], H
user32.SetCursor.argtypes = user32.TrackMouseEvent.argtypes = [H]
_PROC = ctypes.WINFUNCTYPE(ctypes.c_ssize_t, H, wintypes.UINT, ctypes.c_size_t, ctypes.c_ssize_t)
user32.SetThreadDpiAwarenessContext.argtypes = [H]
user32.MonitorFromPoint.restype, user32.MonitorFromPoint.argtypes = H, [wintypes.POINT, wintypes.DWORD]
user32.GetMonitorInfoW.argtypes = [H, H]


def ease(t):
    return 1 - (1 - min(1.0, max(0.0, t))) ** 3


class Pill:
    """Göstergede ne yazacağına karar verir. until: ne zaman gideceği (None ise kalır)."""

    def __init__(self):
        self.said, self.mode, self.on, self.until = "", "work", False, None
        self.voice = self.acting = self.replied = self.muted = self.paused = False  # paused: iş kullanıcıyı bekliyor, "Devam et" görünür
        self.back = None  # cevap okunduktan sonra "Dinliyorum"a dönülecek an
        self.state = "loading"
        self.hold = 0.0  # menüden seçilen modelin adı en az bu ana kadar okunur

    @property
    def text(self):
        """Her okunuşta çevrilir: yazı ekrandayken dil değişirse o da değişir."""
        return dil.say(self.said)

    def _say(self, text, mode="work"):
        self.said, self.mode, self.on, self.until = text, mode, True, None
        self.replied, self.back, self.paused = False, None, False

    def _read(self):
        """Cevabın okunması için gereken süre."""
        return min(10, max(2.5, 1.2 + len(self.text) / 14)) if self.replied else 2.5

    def shown(self, session) -> tuple[str, str, str]:
        """Göstergede görünen yazı, çizim ve sağdaki düğme: "talk" dinlemeyi başlatır, "stop" süreni durdurur."""
        working = self.state in ("thinking", "confirm")
        text, mode = (self.text, self.mode) if self.on else (dil.say("Sürüyor" if working else "Bekliyorum"), "wait")
        if self.muted and mode == "listen" and not self.back:  # okunan cevap silinmesin
            text, mode = dil.say("Mikrofon kapalı"), "wait"
        return text, mode, "stop" if session or working else "talk"

    def _settle(self, now):
        """İşten bağımsız gelen haber okunacak kadar kalır, sonra gösterge asıl durumuna döner."""
        self.replied = True
        if self.state == "listening":
            self.mode, self.back = "listen", now + self._read()
        elif self.state not in ("thinking", "confirm"):
            self.until = now + self._read()

    def tick(self, now):
        if self.back and now >= self.back:
            self._say("Dinliyorum", "listen")
        if self.on and self.until is not None and now >= self.until:
            self.on = False

    def event(self, kind, data, now):
        if kind == "job":
            self.voice, self.acting = data["voice"], False
            if self.voice:
                self._say("Anlıyorum")
        elif kind == "state":
            before, self.state = self.state, data
            if data != "listening":
                self.back = None  # dinleme kapandı: "Dinliyorum" geri gelmesin
            if data == "listening":
                if self.on and self.replied:  # dinleme sürüyor ama cevap okunacak kadar kalsın
                    self.mode, self.until, self.back, self.replied = "listen", None, now + self._read(), False
                else:
                    self._say("Dinliyorum", "listen")
            elif data == "thinking" and before in ("listening", "confirm") and self.on:
                self._say("Sürüyor")
            elif data == "idle" and self.on:
                self.paused = False
                self.until = max(self.hold, now + (self._read() if self.replied and (self.voice or before == "listening") else 0 if before == "listening" else 2.5 if self.voice else 0.9))
        elif kind == "heard" and self.voice:
            self._say(data)
        elif kind == "step" and data["kind"] == "hand" and data["state"] == "done":  # fare bırakıldı
            self._say("Sürüyor")
        elif kind == "step" and data["state"] == "start" and data["kind"] != "think":  # yazılı sorularda gösterge çıkmaz
            self.acting = True
            self._say(data["text"])
            self.paused = data["kind"] == "hand"
        elif kind == "timed_job" and data["state"] == "start":
            self.acting = True
            self._say(f"Zamanlanmış iş “{data['name']}” yapılıyor")
        elif kind == "saved_job" and data["state"] == "start":
            self.acting = True
            self._say(f"Kayıtlı iş “{data['name']}” yapılıyor")
        elif kind == "picked":  # arayüz kapalıyken seçilen model ya da bağlanamama nedeni
            self._say(data, "ask")
            self._settle(now)
            self.hold = now + self._read()
            if self.state != "listening":
                self.until = self.hold
        elif kind == "stranger" and self.state == "listening":  # kayıtlı olmayan bir ses konuştu; dinleme sürüyor
            self._say("Bu ses tanınmadı", "ask")
            self._settle(now)
        elif kind == "question":
            self._say(data + (" Evet ya da hayır de." if self.voice and not self.muted else ""), "ask")
        elif kind == "reply" and (self.voice or self.acting) or kind == "notice" and self.on:
            self._say(plain(data), "ask")
            self.replied = True
            if kind == "notice":
                self._settle(now)


def outline(shape, points) -> list:
    """Şekli çizilecek çizgilere çevirir."""
    (x1, y1), (x2, y2) = points[0], points[-1]
    if shape == "daire":
        cx, cy, rx, ry = (x1 + x2) / 2, (y1 + y2) / 2, abs(x2 - x1) / 2, abs(y2 - y1) / 2
        return [[(cx - rx * math.cos(a * math.pi / 32), cy - ry * math.sin(a * math.pi / 32)) for a in range(65)]]
    if shape == "kutu":
        return [[(x1, y1), (x2, y1), (x2, y2), (x1, y2), (x1, y1)]]
    if shape == "ok":
        a, size = math.atan2(y2 - y1, x2 - x1), 26
        tip = lambda t: (x2 - size * math.cos(a + t), y2 - size * math.sin(a + t))
        return [[(x1, y1), (x2, y2)], [tip(0.5), (x2, y2), tip(-0.5)]]
    if len(points) < 3:
        return [points]
    out = [points[0]]  # serbest çizgi: noktalardan yumuşak eğri (Catmull-Rom)
    for i in range(len(points) - 1):
        p0, p1, p2, p3 = points[max(0, i - 1)], points[i], points[i + 1], points[min(len(points) - 1, i + 2)]
        for s in range(1, 9):
            t = s / 8
            out.append(tuple(0.5 * (2 * p1[k] + (p2[k] - p0[k]) * t + (2 * p0[k] - 5 * p1[k] + 4 * p2[k] - p3[k]) * t * t
                                    + (3 * p1[k] - p0[k] - 3 * p2[k] + p3[k]) * t ** 3) for k in (0, 1)))
    return [out]


def ink(color) -> tuple[int, int, int]:
    """Kalem, çizgi kenarı ve yazı kenarı. Koyu renklerin kenarı açık olur ki her zeminde okunsun."""
    pen = 0xFF000000 | int(color[1:], 16) if color else INK
    r, g, b = pen >> 16 & 255, pen >> 8 & 255, pen & 255
    return (pen, 0xB4FFFFFF, 0xFFFFFFFF) if 0.299 * r + 0.587 * g + 0.114 * b < 110 else (pen, SHADE, 0xFF172024)


def part(points, share) -> list:
    """Çizginin baştan share kadarı (0-1)."""
    if share >= 1:
        return points
    left = share * sum(math.dist(a, b) for a, b in zip(points, points[1:]))
    out = [points[0]]
    for a, b in zip(points, points[1:]):
        d = math.dist(a, b)
        if d >= left:
            k = left / d if d else 0
            return [*out, (a[0] + (b[0] - a[0]) * k, a[1] + (b[1] - a[1]) * k)]
        left -= d
        out.append(b)
    return out


class _Surface:
    """Ekrana konan piksel öbeği."""

    def __init__(self):
        # katmanlı, tıklamayı geçiren, hep üstte, görev çubuğunda çıkmayan, odak almayan
        self.hwnd = user32.CreateWindowExW(0x80000 | 0x20 | 0x8 | 0x80 | 0x08000000, "Static", "", 0x80000000, 0, 0, 1, 1, None, None, None, None)
        self.canvas, self.shown = None, False

    def size(self, w, h) -> Canvas:
        if not self.canvas or (self.canvas.w, self.canvas.h) != (int(w), int(h)):
            if self.canvas:
                self.canvas.close()
            self.canvas = Canvas(w, h)
        self.canvas.clear()
        return self.canvas

    def put(self, x, y, alpha=1.0):
        c = self.canvas
        user32.UpdateLayeredWindow(self.hwnd, None, byref(wintypes.POINT(int(x), int(y))), byref(wintypes.SIZE(c.w, c.h)), c.dc,
                                   byref(wintypes.POINT(0, 0)), 0, byref(_Blend(0, 0, int(255 * alpha), 1)), 2)
        if not self.shown:
            user32.ShowWindow(self.hwnd, 4)
            user32.SetWindowPos(self.hwnd, H(-1), 0, 0, 0, 0, 0x0013)
            self.shown = True

    def hide(self):
        if self.shown:
            user32.ShowWindow(self.hwnd, 0)
            self.shown = False


class _Button(_Surface):
    """Göstergenin sağ ucundaki bir düğmenin tıklanan yeri. Kendisi görünmez, simgeyi gösterge çizer; odağı almaz."""

    def __init__(self, press):
        super().__init__()
        self.hover, self.at = False, None
        self.press = press
        self._proc = _PROC(self._message)  # Windows çağırdığı sürece bellekte kalmalı
        user32.SetWindowLongPtrW(self.hwnd, -4, ctypes.cast(self._proc, H))
        windows.user32.SetWindowLongW(self.hwnd, -20, windows.user32.GetWindowLongW(self.hwnd, -20) & ~0x20)
        windows.BUTTONS.append(self.hwnd)

    def _message(self, hwnd, msg, w, l):
        if msg == 0x0084:  # WM_NCHITTEST: bütün yüzey tıklanır (saydam yerler zaten geçirir)
            return 1
        if msg == 0x0021:  # WM_MOUSEACTIVATE: odak değişmesin
            return 3
        if msg == 0x0020:  # WM_SETCURSOR: el imleci
            user32.SetCursor(user32.LoadCursorW(None, 32649))
            return 1
        if msg == 0x0200 and not self.hover:
            self.hover = True
            user32.TrackMouseEvent(byref((ctypes.c_uint64 * 3)(24 | 2 << 32, hwnd, 0)))  # çıkınca haber ver
        elif msg == 0x02A3:
            self.hover = False
        elif msg == 0x0202:
            self.press()
        return user32.DefWindowProcW(hwnd, msg, w, l)

    def cover(self, x, y, w, h):
        at = int(x), int(y), int(w), int(h)
        if self.shown and at == self.at:
            return
        self.at = at
        self.size(w, h).round_rect(0, 0, w, h, h / 2, 0x01000000)  # görünmeyecek kadar saydam ama tıklanır
        self.put(x, y)


class Overlay:
    def __init__(self, press=lambda: None, mute=lambda: None, go=lambda: None):
        self.press, self.mute, self.go = press, mute, go  # durdurma/dinleme, susturma ve "Devam et" düğmeleri
        self.events: queue.Queue = queue.Queue()
        self.thread = 0
        threading.Thread(target=self._run, daemon=True).start()

    def send(self, kind, data=None):
        self.events.put((kind, data))
        if self.thread:
            user32.PostThreadMessageW(self.thread, 0, 0, 0)  # beklemedeki döngü hemen uyansın

    def _run(self):
        user32.SetThreadDpiAwarenessContext(H(-4))
        moving = wintypes.BOOL(True)
        user32.SystemParametersInfoW(0x1042, 0, byref(moving), 0)  # Windows'ta animasyonlar kapalıysa hareket yok
        self.calm = not moving.value
        self.scale = user32.GetDpiForSystem() / 96
        self.look = DARK
        self.pill, self.top, self.ink = Pill(), _Surface(), _Surface()
        self.button = _Button(lambda: threading.Thread(target=self.press, daemon=True).start())
        self.silencer = _Button(lambda: threading.Thread(target=self.mute, daemon=True).start())
        self.goer = _Button(lambda: threading.Thread(target=self.go, daemon=True).start())
        self.muted = False  # mikrofon susturuldu
        self.quiet = False  # karşılamanın ilk sayfalarında gösterge çıkmaz
        self.voice = self.session = False  # ses hazır mı, dinleme açık mı
        self.full, self.checked = False, 0.0
        self._choose_monitor()
        self.level = self.want = self.place = 0.0
        self.width, self.moving, self.still = 0.0, False, None
        self.marks, self.fade, self.inked = [], None, True
        msg, last = wintypes.MSG(), time.monotonic()
        user32.PeekMessageW(byref(msg), None, 0, 0, 0)  # ileti kuyruğu oluşsun
        self.thread = ctypes.windll.kernel32.GetCurrentThreadId()
        while True:
            while user32.PeekMessageW(byref(msg), None, 0, 0, 1):
                user32.DispatchMessageW(byref(msg))
            busy = self.pill.on or self.moving or self.fade or not self.inked
            if not busy and self.events.empty():  # boştayken yalnızca haber, fare ya da yarım saniyelik tam ekran denetimi uyandırır
                user32.MsgWaitForMultipleObjectsEx(0, None, 500, 0x04FF, 4)
                last = time.monotonic()
                while user32.PeekMessageW(byref(msg), None, 0, 0, 1):
                    user32.DispatchMessageW(byref(msg))
            try:
                event = self.events.get(timeout=0.012) if busy else self.events.get_nowait()
                while event:
                    self._event(*event)
                    event = None if self.events.empty() else self.events.get_nowait()
            except queue.Empty:
                pass
            now = time.monotonic()
            self._draw_pill(now, now - last)
            self._draw_ink(now)
            last = now

    def _event(self, kind, data):
        now = time.monotonic()
        if kind == "level":
            self.want = data
        elif kind == "paint":
            self._paint(data, now)
        elif kind == "light":
            self.look = LIGHT if data else DARK
        elif kind in ("voice", "session", "quiet", "muted"):
            setattr(self, kind, bool(data))
            if kind == "muted":
                self.pill.muted = bool(data)
            elif data:
                self._choose_monitor()  # dinleme hangi ekranda başlatıldıysa orada görünsün
        else:
            self.pill.event(kind, data, now)

    def _choose_monitor(self):
        """Gösterge, imlecin bulunduğu ekranda çıkar."""
        p, info = wintypes.POINT(), (ctypes.c_long * 10)(40)
        user32.GetCursorPos(byref(p))
        user32.GetMonitorInfoW(user32.MonitorFromPoint(p, 2), byref(info))
        self.monitor = info[1], info[2], info[3]  # sol, üst, sağ

    def _draw_pill(self, now, dt):
        """Üst ortadaki tek kap: solda durum, sağda düğme. İş yokken "Bekliyorum" ve dinlemeyi başlatan ses dalgası görünür."""
        p, k, look = self.pill, self.scale, self.look
        p.tick(now)
        if now - self.checked > 0.5:
            self.checked, self.full = now, windows.covers_screen(windows.foreground())
        goal = 1.0 if not self.quiet and (p.on or self.voice and not self.full) else 0.0  # beklerken tam ekran videonun, oyunun üstünde durmasın
        if self.place == goal == 0:
            self.top.hide()
            self.button.hide()
            self.silencer.hide()
            self.goer.hide()
            self.moving = False
            return
        text, mode, does = p.shown(self.session)
        pair = does == "stop" and self.voice  # iş ya da dinleme sürerken durdurmanın yanında susturma da var
        rest = None if p.on else (self.button.hover, self.silencer.hover, self.muted, pair, does, text, self.monitor, goal, self.look)
        if rest and rest == self.still:  # beklerken değişen bir şey yoksa yeniden çizilmez
            return
        if not self.top.shown and self.place == 0:
            self.width = 0
        step = 1 if self.calm else dt / 0.28
        self.place = min(1.0, self.place + step) if goal else max(0.0, self.place - step)
        left, top, right = self.monitor
        size, icon, row, key = 14 * k, 24 * k, 20 * k, 30 * k
        lines = wrap(text, size, min(640 * k, (right - left) * 0.7))
        h = 40 * k + (len(lines) - 1) * row
        go = dil.say("Devam et") if p.on and p.paused else ""
        wide = text_width(go, 13 * k) + 22 * k if go else 0
        more = (key + 5 * k if pair else 0) + (wide + 5 * k if go else 0)
        want = more + max(164 * k, 14 * k + icon + 10 * k + max(text_width(t, size) for t in lines) + 12 * k + key + 5 * k)  # kısa sözlerde düğme yerinden oynamasın
        self.width = want if self.calm or not self.width else self.width + (want - self.width) * min(1, dt * 16)
        if abs(self.width - want) < 0.5:
            self.width = want
        self.moving = self.width != want or self.place != goal
        self.still = None if self.moving else rest
        w = max(self.width, h)
        c = self.top.size(math.ceil(w) + 4, math.ceil(h) + 4)
        c.round_rect(2, 2, w - 1, h - 1, 20 * k - 0.5, look.back, look.edge, max(1, k))
        x, mid = 14 * k + 2, 2 + h / 2
        if mode == "listen":
            self.level += (self.want - self.level) * min(1, dt * 18)
            for i, share in enumerate((0.55, 0.85, 1, 0.8, 0.5)):
                wave = 0 if self.calm else 0.12 * math.sin(now * 7 + i * 1.3)
                tall = (3 + 17 * max(0, min(1, self.level * share + wave * (0.4 + self.level)))) * k / 2
                c.line([(x + (2 + i * 5) * k, mid - tall), (x + (2 + i * 5) * k, mid + tall)], look.live, 3 * k)
        elif mode == "wait":  # dinleme çubukları, dinlenirken
            for i in range(5):
                c.line([(x + (2 + i * 5) * k, mid)], look.faint, 3 * k)
        else:
            for i in range(3):
                glow = 1 if self.calm or mode == "ask" or p.until else 0.35 + 0.65 * max(0, math.sin(now * 5 - i * 0.9))
                c.line([(x + (4 + i * 7) * k, mid)], int(255 * glow) << 24 | look.text & 0xFFFFFF, 3.6 * k)
        room = w - (x + icon + 8 * k) - key - 12 * k - more
        for i, t in enumerate(lines):
            y = mid + (i - (len(lines) - 1) / 2) * row - size * 0.68
            c.text(fit(t, size, max(1, room)) if room < text_width(t, size) else t, x + icon + 8 * k, y, size, look.faint if mode == "wait" else look.text)
        self._draw_key(c, 2 + w - 5.5 * k - key / 2, mid, key, k, does, self.button.hover)
        if pair:
            self._draw_key(c, 2 + w - 5.5 * k - key * 1.5 - 5 * k, mid, key, k, "muted" if self.muted else "mic", self.silencer.hover)
        side = 2 + w - 5.5 * k - key - 5 * k - (key + 5 * k if pair else 0) - wide  # "Devam et"in sol kenarı
        if go and not self.moving:
            c.round_rect(side, mid - 14 * k, wide, 28 * k, 14 * k, look.text)
            c.text(go, side + 10 * k, mid - 9 * k, 13 * k, look.back | 0xFF000000)
        e = ease(self.place)
        px, py = (left + right) / 2 - c.w / 2, top + (14 if self.calm else -46 + 60 * e) * k
        self.top.put(px, py, e if p.on or self.button.hover else 0.96 * e)
        self.button.cover(px + 2 + w - key - 9 * k, py + mid - 20 * k, key + 9 * k, 40 * k)
        if pair:
            self.silencer.cover(px + 2 + w - 2 * key - 13 * k, py + mid - 20 * k, key + 4 * k, 40 * k)
        else:
            self.silencer.hide()
        if go and not self.moving:
            self.goer.cover(px + side, py + mid - 18 * k, wide, 36 * k)
        else:
            self.goer.hide()

    def _draw_key(self, c, x, y, d, k, what, hover):
        """Durdurma, dinlemeyi başlatma (ses dalgası), mikrofon ya da üstü çizili (susturulmuş) mikrofon."""
        look = self.look
        c.round_rect(x - d / 2, y - d / 2, d, d, d / 2, look.hover if hover else look.key)
        if what == "stop":
            c.round_rect(x - 5 * k, y - 5 * k, 10 * k, 10 * k, 2 * k, look.live)
        elif what == "talk":  # index.html'deki i-konus ile aynı biçim
            for i, tall in enumerate((2.6, 6.6, 4.2, 1.8)):
                at = x + (i - 1.5) * 4.2 * k
                c.line([(at, y - tall * k), (at, y + tall * k)], look.text, 1.9 * k)
        else:
            c.line([(x, y - 5 * k), (x, y - 0.5 * k)], look.text, 5 * k)
            c.line([(x - 5.2 * k * math.cos(a * math.pi / 12), y - 0.5 * k + 5.2 * k * math.sin(a * math.pi / 12)) for a in range(13)], look.text, 1.5 * k)
            c.line([(x, y + 4.7 * k), (x, y + 7 * k)], look.text, 1.5 * k)
            if what == "muted":
                c.line([(x - 7 * k, y - 7 * k), (x + 7 * k, y + 7 * k)], look.hover if hover else look.key, 5 * k)
                c.line([(x - 7 * k, y - 7 * k), (x + 7 * k, y + 7 * k)], look.live, 2 * k)

    # --- kalem, ok, yazı ---

    def _paint(self, d, now):
        if d["kind"] == "erase":
            if self.marks and not self.fade:
                self.fade = now
            return
        if self.fade:  # silinirken yeni çizim geldi
            self.marks, self.fade = [], None
        k, size = self.scale, 24 * self.scale
        lines = [line for s in d["strokes"] for line in outline(d["shape"], s)] if d["kind"] == "draw" else []
        dots = [p for s in d["strokes"] for p in s]
        each = 0 if self.calm else min(0.5, 1.5 / max(1, len(lines)))
        colors = ink(d.get("color"))
        start = max([now] + [m["end"] for m in self.marks])
        for line in lines:
            self.marks.append({"line": line, "ink": colors, "start": start, "end": start + each, "box": self._box(line, 8 * k)})
            start += each
        if d["text"]:
            if d["kind"] == "write":
                x, y = dots[0]
            elif d["shape"] == "ok":  # etiket okun kuyruğunda
                x, y = dots[0][0], dots[0][1] - size * 1.7
            else:
                x, y = min(p[0] for p in dots), min(p[1] for p in dots) - size * 1.7
            info = (ctypes.c_long * 10)(40)
            user32.GetMonitorInfoW(user32.MonitorFromPoint(wintypes.POINT(int(dots[0][0]), int(dots[0][1])), 2), byref(info))
            text = fit(d["text"], size, info[3] - info[1] - 40 * k, "kalem")
            w = text_width(text, size, "kalem")
            x, y = max(info[1] + 12 * k, min(x, info[3] - w - 16 * k)), max(info[2] + 8 * k, min(y, info[4] - size * 2))  # ekrandan taşmasın
            self.marks.append({"text": text, "ink": colors, "at": (x, y), "start": start, "end": start + (0 if self.calm else 0.5), "box": self._box([(x, y), (x + w, y + size * 1.5)], 8 * k)})
        self.inked = False

    @staticmethod
    def _box(points, pad):
        xs, ys = [p[0] for p in points], [p[1] for p in points]
        return min(xs) - pad, min(ys) - pad, max(xs) + pad, max(ys) + pad

    def _draw_ink(self, now):
        if self.fade:
            left = 1 - (1 if self.calm else (now - self.fade) / 0.22)
            if left <= 0:
                self.marks, self.fade, self.inked = [], None, True
                self.ink.hide()
            else:
                self.ink.put(*self.corner, left)
            return
        if self.inked or not self.marks:
            return
        k, boxes = self.scale, [m["box"] for m in self.marks]
        x, y = math.floor(min(b[0] for b in boxes)), math.floor(min(b[1] for b in boxes))
        c = self.ink.size(math.ceil(max(b[2] for b in boxes)) - x, math.ceil(max(b[3] for b in boxes)) - y)
        for m in self.marks:
            t = 1 if now >= m["end"] else (now - m["start"]) / (m["end"] - m["start"])
            if t <= 0:
                continue
            pen, edge, rim = m["ink"]
            if "line" in m:
                line = [(a - x, b - y) for a, b in part(m["line"], ease(t))]
                c.line(line, edge, 8 * k)  # koyu kenar: her zeminde okunsun
                c.line(line, pen, 4.5 * k)
            else:
                c.text(m["text"], m["at"][0] - x, m["at"][1] - y, 24 * k, pen, "kalem", rim, 6 * k, t)
        self.corner = x, y
        self.ink.put(x, y)
        self.inked = all(now >= m["end"] for m in self.marks)
