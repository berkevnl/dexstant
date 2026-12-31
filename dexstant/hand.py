"""Fareyi ve klavyeyi kim kullanıyor? İş sürerken Windows'un ham girdisini okur; Dexstant'ın kendi hareketleri işaretlidir, gerisi kullanıcınındır.

Hangi tuşlara basıldığı saklanmaz, yalnızca basıldığı an bilinir."""
import ctypes
import os
import threading
import time
from ctypes import wintypes

user32 = ctypes.WinDLL("user32")
H = ctypes.c_void_p
user32.CreateWindowExW.restype = user32.WindowFromPoint.restype = H
user32.CreateWindowExW.argtypes = [wintypes.DWORD, wintypes.LPCWSTR, wintypes.LPCWSTR, wintypes.DWORD, *[ctypes.c_int] * 4, H, H, H, H]
user32.WindowFromPoint.argtypes, user32.GetWindowThreadProcessId.argtypes = [wintypes.POINT], [H, H]
user32.GetForegroundWindow.restype = H
user32.DestroyWindow.argtypes, user32.PostMessageW.argtypes = [H], [H, wintypes.UINT, H, H]
user32.GetRawInputData.argtypes = [H, wintypes.UINT, H, H, wintypes.UINT]

current = None  # iş imleçle yapılırken fareyi izleyen Hand
MARK = 0x0DE57A47  # Dexstant'ın gönderdiği her fare ve klavye olayında bulunur
# Yazı yazmak sayılmayanlar: ctrl, shift, alt, win, esc (işi durdurur), kilitler, printscreen, ses ve oynatma
QUIET = {0x10, 0x11, 0x12, 0x14, 0x1B, 0x2C, 0x5B, 0x5C, 0x90, 0x91, 0xFF, *range(0xA0, 0xB8)}


class TakenOver(Exception):
    """Kullanıcı fareyi ya da klavyeyi aldı: süren adım yarıda bırakılır."""


class _Device(ctypes.Structure):
    _fields_ = [("page", wintypes.USHORT), ("usage", wintypes.USHORT), ("flags", wintypes.DWORD), ("hwnd", H)]


class _Raw(ctypes.Structure):
    _fields_ = [("type", wintypes.DWORD), ("size", wintypes.DWORD), ("device", H), ("wparam", H),
                ("flags", wintypes.USHORT), ("buttons", wintypes.ULONG), ("raw", wintypes.ULONG), ("x", wintypes.LONG), ("y", wintypes.LONG), ("extra", wintypes.ULONG)]


class _RawKey(ctypes.Structure):
    _fields_ = [("type", wintypes.DWORD), ("size", wintypes.DWORD), ("device", H), ("wparam", H),
                ("scan", wintypes.USHORT), ("flags", wintypes.USHORT), ("reserved", wintypes.USHORT), ("vk", wintypes.USHORT), ("message", wintypes.UINT), ("extra", wintypes.ULONG)]


class Hand:
    CALM = 2.0  # fare bu kadar saniye durursa iş sürer
    KEY_CALM = 10.0  # yazarken düşünülür: klavyeden sonra daha uzun beklenir, "Devam et" hemen sürdürür
    JOLT = 40  # masa sarsıntısı gibi küçük oynamalar sayılmaz
    GRACE = 1.0  # komutu verirken fareyi bırakan el işi durdurmasın

    def __init__(self):
        self.clicked = False  # kullanıcı tıkladı ya da tekerleği çevirdi: ekran değişmiş olabilir
        self._at, self._since, self._sum, self._last, self._spot = 0.0, 0.0, 0, 0.0, None
        self.keys = False  # bekleten klavye mi
        self._free = 0.0  # "Devam et"e basan elin fareden çekilmesi yeniden bekletmesin
        self._hwnd, self._ready = None, threading.Event()

    def start(self):
        self._since = time.monotonic()
        self._ready.clear()
        threading.Thread(target=self._watch, daemon=True).start()

    def stop(self):
        self._ready.wait(1)
        if self._hwnd:
            user32.PostMessageW(self._hwnd, 0x0400, None, None)
        self._hwnd = None

    @property
    def busy(self) -> bool:
        """Fare ya da klavye şu an kullanıcıda mı: yakın zamanda kullandı ya da farenin düğmesini basılı tutuyor."""
        if not self._at:
            return False
        if any(user32.GetAsyncKeyState(k) & 0x8000 for k in (1, 2, 4)):
            self._at = time.monotonic()
        if time.monotonic() - self._at >= (self.KEY_CALM if self.keys else self.CALM):
            self._at, self.keys = 0.0, False
        return bool(self._at)

    def check(self):
        if self._at and self.busy:
            raise TakenOver

    def resume(self):
        """Kullanıcı "Devam et" dedi."""
        self._free = time.monotonic() + self.GRACE
        self._at, self._sum, self.keys = 0.0, 0, False

    def key(self, vk, extra=0, own=lambda: False):
        """Bir tuşa basıldı. İki değiştiriciyle basılanlar kısayoldur (Dexstant'ın kendi kısayolları da böyledir)."""
        now = time.monotonic()
        if extra == MARK or vk in QUIET or now < self._free or now - self._since < self.GRACE or sum(bool(user32.GetAsyncKeyState(k) & 0x8000) for k in (0x10, 0x11, 0x12)) > 1:
            return
        if not own():
            self.clicked = True
        self._at, self.keys = now, True

    def seen(self, x, y, buttons=0, extra=0, absolute=False, own=lambda: False):
        """Bir fare olayı."""
        now = time.monotonic()
        if extra == MARK or now < self._free and (not buttons or own()):
            return
        if buttons:
            if not own():  # göstergedeki düğmeler ekranı değiştirmez
                self.clicked = True
            self._at = now
            return
        if absolute:  # uzak masaüstü ve kalem: hareket değil yer bildirir (0-65535)
            before, self._spot = self._spot or (x, y), (x, y)
            x, y = (x - before[0]) / 20, (y - before[1]) / 20
        self._sum = abs(x) + abs(y) + (self._sum if now - self._last < 0.4 else 0)
        self._last = now
        if self._at or self._sum >= self.JOLT and now - self._since >= self.GRACE:
            self._at = now

    @staticmethod
    def _over_own() -> bool:
        p, pid = wintypes.POINT(), wintypes.DWORD()
        user32.GetCursorPos(ctypes.byref(p))
        user32.GetWindowThreadProcessId(user32.WindowFromPoint(p), ctypes.byref(pid))
        return pid.value == os.getpid()

    @staticmethod
    def _in_own() -> bool:
        pid = wintypes.DWORD()
        user32.GetWindowThreadProcessId(user32.GetForegroundWindow(), ctypes.byref(pid))
        return pid.value == os.getpid()

    def _watch(self):
        hwnd = user32.CreateWindowExW(0, "Static", None, 0, 0, 0, 0, 0, H(-3), None, None, None)  # yalnızca ileti alan görünmez pencere
        ok = hwnd and user32.RegisterRawInputDevices((_Device * 2)(_Device(1, 2, 0x100, hwnd), _Device(1, 6, 0x100, hwnd)), 2, ctypes.sizeof(_Device))
        self._hwnd = hwnd
        self._ready.set()
        msg, raw, size = wintypes.MSG(), _Raw(), wintypes.UINT()
        while ok and user32.GetMessageW(ctypes.byref(msg), H(hwnd), 0, 0) > 0 and msg.message != 0x0400:
            if msg.message == 0x00FF:
                size.value = ctypes.sizeof(raw)
                if user32.GetRawInputData(H(msg.lParam), 0x10000003, ctypes.byref(raw), ctypes.byref(size), 24) not in (0, 0xFFFFFFFF):
                    if raw.type == 0:
                        self.seen(raw.x, raw.y, raw.buttons & 0xFFFF, raw.extra, bool(raw.flags & 1), self._over_own)
                    elif raw.type == 1 and not (k := ctypes.cast(ctypes.byref(raw), ctypes.POINTER(_RawKey))[0]).flags & 1:  # basma; bırakma değil
                        self.key(k.vk, k.extra, self._in_own)
            user32.DispatchMessageW(ctypes.byref(msg))
        if ok:
            user32.RegisterRawInputDevices((_Device * 2)(_Device(1, 2, 0x1, None), _Device(1, 6, 0x1, None)), 2, ctypes.sizeof(_Device))  # iş bitti, izlenmez
        if hwnd:
            user32.DestroyWindow(hwnd)
