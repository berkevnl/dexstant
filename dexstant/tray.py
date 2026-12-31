"""Sistem tepsisi simgesi: tıklayınca arayüz açılır, sağ tıkla uygulamanın kendi menüsü çıkar."""
import ctypes
import threading
import time
from ctypes import wintypes
from pathlib import Path

from .menu import Popup

H = ctypes.c_void_p
CLASS = "DexstantTepsi"
LOGO = Path(__file__).parent / "arayuz" / "logo.ico"
CLICK, SHOW = 0x8001, 0x8002  # simgeden gelen tıklama; ikinci kez başlatılan Dexstant'ın "arayüzü aç" isteği
user32, shell32, kernel32 = ctypes.WinDLL("user32"), ctypes.WinDLL("shell32"), ctypes.WinDLL("kernel32")
_PROC = ctypes.WINFUNCTYPE(ctypes.c_ssize_t, H, wintypes.UINT, ctypes.c_size_t, ctypes.c_ssize_t)


class _Class(ctypes.Structure):
    _fields_ = [("style", wintypes.UINT), ("proc", _PROC), ("a", ctypes.c_int), ("b", ctypes.c_int), ("instance", H), ("icon", H), ("cursor", H),
                ("back", H), ("menu", wintypes.LPCWSTR), ("name", wintypes.LPCWSTR)]


class _Icon(ctypes.Structure):
    _fields_ = [("size", wintypes.DWORD), ("hwnd", H), ("id", wintypes.UINT), ("flags", wintypes.UINT), ("message", wintypes.UINT), ("icon", H),
                ("tip", wintypes.WCHAR * 128), ("state", wintypes.DWORD), ("mask", wintypes.DWORD), ("info", wintypes.WCHAR * 256),
                ("version", wintypes.UINT), ("title", wintypes.WCHAR * 64), ("info_flags", wintypes.DWORD), ("guid", ctypes.c_byte * 16), ("balloon", H)]


for f, res, args in (
    (user32.DefWindowProcW, ctypes.c_ssize_t, [H, wintypes.UINT, ctypes.c_size_t, ctypes.c_ssize_t]),
    (user32.RegisterClassW, wintypes.ATOM, [H]), (user32.LoadImageW, H, [H, wintypes.LPCWSTR, wintypes.UINT, ctypes.c_int, ctypes.c_int, wintypes.UINT]), (kernel32.GetModuleHandleW, H, [H]),
    (user32.CreateWindowExW, H, [wintypes.DWORD, wintypes.LPCWSTR, wintypes.LPCWSTR, wintypes.DWORD] + [ctypes.c_int] * 4 + [H] * 4),
    (user32.FindWindowW, H, [wintypes.LPCWSTR, wintypes.LPCWSTR]), (user32.PostMessageW, wintypes.BOOL, [H, wintypes.UINT, H, H]),
    (shell32.Shell_NotifyIconW, wintypes.BOOL, [wintypes.DWORD, H]),
):
    f.restype, f.argtypes = res, args


def already_running(chat=False) -> bool:
    """Dexstant zaten tepsideyse arayüzünü açtırır (chat: sohbeti): iki kopya aynı anda dinlemesin."""
    hwnd = user32.FindWindowW(CLASS, None)
    if hwnd:
        user32.AllowSetForegroundWindow(-1)
        user32.PostMessageW(hwnd, SHOW, int(chat), None)
    return bool(hwnd)



def wait_closed(seconds=30):
    """Güncellemeden sonra: eski sürüm kapanana dek bekler."""
    end = time.monotonic() + seconds
    while user32.FindWindowW(CLASS, None) and time.monotonic() < end:
        time.sleep(0.1)


class Tray:
    """on_open: simgeye tıklanınca. on_chat: bildirime tıklanınca. menu: sağ tıkta görünen satırları veren işlev. light: açık tema mı?"""

    def __init__(self, on_open, menu, light, on_chat=None):
        self.on_open, self.menu, self.light, self.on_chat = on_open, menu, light, on_chat or on_open
        self.icon = self.popup = None
        threading.Thread(target=self._run, daemon=True).start()

    def _run(self):
        self._keep = _PROC(self._message)  # Windows çağırdığı sürece bellekte kalmalı
        self._reborn = user32.RegisterWindowMessageW("TaskbarCreated")
        me = kernel32.GetModuleHandleW(None)
        user32.RegisterClassW(ctypes.byref(_Class(proc=self._keep, instance=me, name=CLASS)))
        hwnd = user32.CreateWindowExW(0, CLASS, None, 0, 0, 0, 0, 0, None, None, me, None)
        user32.SetThreadDpiAwarenessContext(H(-4))  # simge ekranın gerçek boyutunda, bulanıklaşmadan yüklensin
        logo = user32.LoadImageW(None, str(LOGO), 1, user32.GetSystemMetrics(49), user32.GetSystemMetrics(50), 0x10)
        self.icon = _Icon(size=ctypes.sizeof(_Icon), hwnd=hwnd, id=1, flags=7, message=CLICK, icon=logo, tip="Dexstant")
        shell32.Shell_NotifyIconW(0, ctypes.byref(self.icon))
        msg = wintypes.MSG()
        while user32.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
            user32.DispatchMessageW(ctypes.byref(msg))

    def _message(self, hwnd, msg, w, l):
        if msg == SHOW or msg == CLICK and l == 0x0202:
            threading.Thread(target=self.on_chat if msg == SHOW and w else self.on_open, daemon=True).start()
        elif msg == CLICK and l == 0x0205:
            self._menu()
        elif msg == self._reborn and self.icon:  # Gezgin yeniden başladı
            shell32.Shell_NotifyIconW(0, ctypes.byref(self.icon))
        return user32.DefWindowProcW(hwnd, msg, w, l)

    def _menu(self):
        p = wintypes.POINT()
        user32.GetCursorPos(ctypes.byref(p))
        self.popup = self.popup or Popup(self.light)
        self.popup.open(self.menu, p.x, p.y)

    def remove(self):
        if self.icon:
            shell32.Shell_NotifyIconW(2, ctypes.byref(self.icon))
