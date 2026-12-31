"""Açık pencereler: listeleme, görüntüsünü alma, öne getirme."""
import contextlib
import ctypes
import winreg
import time
import os
from ctypes import wintypes

from .canvas import jpeg

user32 = ctypes.WinDLL("user32")
gdi32 = ctypes.WinDLL("gdi32")
dwmapi = ctypes.WinDLL("dwmapi")
kernel32 = ctypes.WinDLL("kernel32")
H = ctypes.c_void_p
for f, res, args in (
    (user32.GetForegroundWindow, H, []), (user32.GetWindowThreadProcessId, wintypes.DWORD, [H, H]), (user32.IsWindowVisible, wintypes.BOOL, [H]),
    (user32.GetWindowTextW, ctypes.c_int, [H, wintypes.LPWSTR, ctypes.c_int]), (user32.GetWindowLongW, wintypes.LONG, [H, ctypes.c_int]),
    (user32.IsIconic, wintypes.BOOL, [H]), (user32.ShowWindow, wintypes.BOOL, [H, ctypes.c_int]), (user32.SetForegroundWindow, wintypes.BOOL, [H]),
    (user32.SetWindowPos, wintypes.BOOL, [H, H] + [ctypes.c_int] * 4 + [wintypes.UINT]),
    (user32.GetAncestor, H, [H, wintypes.UINT]), (user32.WindowFromPoint, H, [wintypes.POINT]), (user32.ScreenToClient, wintypes.BOOL, [H, H]),
    (user32.ChildWindowFromPointEx, H, [H, wintypes.POINT, wintypes.UINT]), (user32.PostMessageW, wintypes.BOOL, [H, wintypes.UINT, H, H]),
    (user32.SetWindowLongW, wintypes.LONG, [H, ctypes.c_int, wintypes.LONG]), (user32.GetClassNameW, ctypes.c_int, [H, wintypes.LPWSTR, ctypes.c_int]),
    (user32.GetCursorPos, wintypes.BOOL, [H]), (user32.MonitorFromPoint, H, [wintypes.POINT, wintypes.DWORD]),
    (user32.MonitorFromWindow, H, [H, wintypes.DWORD]), (user32.GetMonitorInfoW, wintypes.BOOL, [H, H]),
    (user32.FindWindowExW, H, [H, H, wintypes.LPCWSTR, wintypes.LPCWSTR]),
    (user32.IsWindow, wintypes.BOOL, [H]), (user32.GetWindowRect, wintypes.BOOL, [H, H]), (user32.PrintWindow, wintypes.BOOL, [H, H, wintypes.UINT]),
    (user32.GetDC, H, [H]), (user32.ReleaseDC, ctypes.c_int, [H, H]), (user32.AttachThreadInput, wintypes.BOOL, [wintypes.DWORD, wintypes.DWORD, wintypes.BOOL]),
    (gdi32.CreateCompatibleDC, H, [H]), (gdi32.CreateCompatibleBitmap, H, [H, ctypes.c_int, ctypes.c_int]), (gdi32.SelectObject, H, [H, H]),
    (gdi32.DeleteObject, wintypes.BOOL, [H]), (gdi32.DeleteDC, wintypes.BOOL, [H]), (gdi32.SetStretchBltMode, ctypes.c_int, [H, ctypes.c_int]),
    (gdi32.GetDIBits, ctypes.c_int, [H, H, wintypes.UINT, wintypes.UINT, H, H, wintypes.UINT]),
    (gdi32.StretchBlt, wintypes.BOOL, [H] + [ctypes.c_int] * 4 + [H] + [ctypes.c_int] * 4 + [wintypes.DWORD]),
    (gdi32.BitBlt, wintypes.BOOL, [H] + [ctypes.c_int] * 4 + [H, ctypes.c_int, ctypes.c_int, wintypes.DWORD]),
    (dwmapi.DwmGetWindowAttribute, ctypes.c_long, [H, wintypes.DWORD, H, wintypes.DWORD]),
):
    f.restype, f.argtypes = res, args
_ENUM = ctypes.WINFUNCTYPE(wintypes.BOOL, H, H)
user32.EnumWindows.argtypes = [_ENUM, H]


def title(hwnd) -> str:
    buf = ctypes.create_unicode_buffer(256)
    user32.GetWindowTextW(hwnd, buf, 256)
    return buf.value


def _pid(hwnd) -> int:
    p = wintypes.DWORD()
    user32.GetWindowThreadProcessId(hwnd, ctypes.byref(p))
    return p.value


def program(hwnd) -> str:
    """Pencereyi açan programın dosya adı, uzantısız ve küçük harfle: "spotify". Öğrenilemezse boş."""
    handle = kernel32.OpenProcess(0x1000, False, _pid(hwnd))
    if not handle:
        return ""
    try:
        name, size = ctypes.create_unicode_buffer(520), wintypes.DWORD(520)
        ok = kernel32.QueryFullProcessImageNameW(H(handle), 0, name, ctypes.byref(size))
        return name.value.rsplit("\\", 1)[-1].rsplit(".", 1)[0].lower() if ok else ""
    finally:
        kernel32.CloseHandle(H(handle))


def locked() -> bool:
    """Ekran kilitli mi (ya da yönetici onayı mı bekleniyor)? O sırada pencerelerle iş yapılamaz."""
    desk = user32.OpenInputDesktop(0, False, 0x0100)
    if desk:
        user32.CloseDesktop(H(desk))
    return not desk


def open_windows() -> list[tuple[int, str]]:
    """Kullanıcının gördüğü pencereler, en üstteki ilk sırada. Dexstant'ın kendisi hariç."""
    found = []

    def each(hwnd, _):
        cloaked = wintypes.DWORD()
        dwmapi.DwmGetWindowAttribute(hwnd, 14, ctypes.byref(cloaked), 4)
        if (user32.IsWindowVisible(hwnd) and not cloaked.value and not user32.GetWindowLongW(hwnd, -20) & 0x80
                and (t := title(hwnd)) and t != "Program Manager" and _pid(hwnd) != os.getpid()):
            found.append((hwnd, t))
        return True
    user32.EnumWindows(_ENUM(each), None)
    return found


def foreground() -> int:
    return user32.GetForegroundWindow() or 0


def bring_to_front(hwnd) -> bool:
    if user32.IsIconic(hwnd):
        user32.ShowWindow(hwnd, 9)
    me, other = kernel32.GetCurrentThreadId(), user32.GetWindowThreadProcessId(foreground(), None)
    attached = other and other != me and user32.AttachThreadInput(me, other, True)
    try:
        user32.SetForegroundWindow(hwnd)
    finally:
        if attached:
            user32.AttachThreadInput(me, other, False)
    return foreground() == hwnd


def open_behind(hwnd):
    """Simge durumundaki pencereyi odağı almadan, diğer pencerelerin arkasında açar."""
    if user32.IsIconic(hwnd):
        user32.ShowWindow(hwnd, 4)  # SW_SHOWNOACTIVATE
        user32.SetWindowPos(hwnd, 1, 0, 0, 0, 0, 0x0013)  # HWND_BOTTOM; boyut, konum ve odak aynı
        time.sleep(0.4)  # pencere kendini çizsin


def _own() -> list[int]:
    """Dexstant'ın sohbet penceresi."""
    found = []

    def each(hwnd, _):
        if user32.IsWindowVisible(hwnd) and title(hwnd) and _pid(hwnd) == os.getpid():
            found.append(hwnd)
        return True
    user32.EnumWindows(_ENUM(each), None)
    return found


def put_own_behind(hwnd):
    """Dexstant, çalışılan pencerenin üstünü kapatmasın."""
    for own in _own():
        user32.SetWindowPos(own, hwnd, 0, 0, 0, 0, 0x0013)


def own_in_front() -> bool:
    return any(own == foreground() and not user32.IsIconic(own) for own in _own())


def show_own(restore=True):
    """Dexstant'ı odağı almadan görünür kılar: soru ya da cevap var."""
    for own in _own():
        if user32.IsIconic(own):
            if not restore:
                continue
            user32.ShowWindow(own, 4)
        for order in (-1, -2):  # en üste koy, sonra "hep üstte" özelliğini geri al
            user32.SetWindowPos(own, order, 0, 0, 0, 0, 0x0013)


def hide_own() -> list[int]:
    """Sohbet penceresini görev çubuğuna indirir; öndeyse kullanıcının önceki penceresi öne geçer. İndirilenleri döndürür."""
    hidden = [own for own in _own() if not user32.IsIconic(own)]
    for own in hidden:
        user32.ShowWindow(own, 6 if own == foreground() else 7)
    return hidden


def bring_back(hidden):
    """hide_own ile indirilenleri odağı almadan yerine getirir."""
    for own in hidden:
        if user32.IsIconic(own):
            user32.ShowWindow(own, 4)


def minimize_others(hwnd):
    for other, _ in open_windows():
        if other != hwnd and not user32.IsIconic(other):
            user32.ShowWindow(other, 7)  # odağı değiştirmeden simge durumu


BUTTONS = []  # ekranın üstündeki kendi düğmelerimiz


@contextlib.contextmanager
def buttons_aside():
    """Dexstant fareyle çalışırken kendi düğmesi araya girmez, tıklama alttaki pencereye geçer."""
    def through(on):
        for b in BUTTONS:
            style = user32.GetWindowLongW(b, -20)
            user32.SetWindowLongW(b, -20, style | 0x20 if on else style & ~0x20)
    through(True)
    try:
        yield
    finally:
        through(False)


def trim():
    """Şu an dokunulmayan bellek sayfalarını Windows'a geri verir; gerekince kendiliğinden döner."""
    k = ctypes.windll.kernel32
    k.SetProcessWorkingSetSize(ctypes.c_void_p(-1), ctypes.c_size_t(-1), ctypes.c_size_t(-1))


def covers_screen(hwnd) -> bool:
    """Tam ekran video, oyun ya da sunum mu? Masaüstünün kendisi sayılmaz."""
    if not hwnd or is_desktop(hwnd):
        return False
    info = (ctypes.c_long * 10)(40)
    user32.GetMonitorInfoW(user32.MonitorFromWindow(hwnd, 2), ctypes.byref(info))
    r = rect(hwnd)
    return r[0] <= info[1] and r[1] <= info[2] and r[2] >= info[3] and r[3] >= info[4] and not user32.GetWindowLongW(hwnd, -16) & 0x00C00000


def rect(hwnd) -> tuple[int, int, int, int]:
    r = wintypes.RECT()
    user32.GetWindowRect(hwnd, ctypes.byref(r))
    return r.left, r.top, r.right, r.bottom


def belongs(hwnd, x, y) -> bool:
    """Bu noktada gerçekten o pencere (ya da onun menüsü) mi var?"""
    top = user32.GetAncestor(user32.WindowFromPoint(wintypes.POINT(x, y)), 2)
    if is_desktop(hwnd):  # Dosya Gezgini de aynı süreçtendir, o sayılmaz
        return is_desktop(top)
    return top == hwnd or bool(top) and _pid(top) == _pid(hwnd)


def post_mouse(hwnd, points, kind="click"):
    """Fare olaylarını imleci oynatmadan doğrudan pencereye gönderir. Her uygulama dinlemez."""
    def child_at(x, y):
        w = hwnd
        while True:
            p = wintypes.POINT(x, y)
            user32.ScreenToClient(w, ctypes.byref(p))
            c = user32.ChildWindowFromPointEx(w, p, 0x0001)  # görünmeyenleri atla
            if not c or c == w:
                return w
            w = c
    target = child_at(*points[0])

    def post(msg, flags, x, y):
        p = wintypes.POINT(x, y)
        user32.ScreenToClient(target, ctypes.byref(p))
        user32.PostMessageW(target, msg, H(flags), H((p.y & 0xFFFF) << 16 | p.x & 0xFFFF))
    x, y = points[0]
    down, up, flag = (0x0204, 0x0205, 2) if kind == "right_click" else (0x0201, 0x0202, 1)
    post(0x0200, 0, x, y)
    if kind == "hover":
        return
    time.sleep(0.03)
    post(down, flag, x, y)
    for (x0, y0), (x1, y1) in zip(points, points[1:]):
        for i in range(1, 9):
            time.sleep(0.008)
            post(0x0200, flag, x0 + (x1 - x0) * i // 8, y0 + (y1 - y0) * i // 8)
    x, y = points[-1]
    time.sleep(0.03)
    post(up, 0, x, y)
    if kind == "double_click":
        post(0x0203, flag, x, y)
        post(up, 0, x, y)


def _class(hwnd) -> str:
    name = ctypes.create_unicode_buffer(64)
    user32.GetClassNameW(hwnd, name, 64)
    return name.value


def is_desktop(hwnd) -> bool:
    return _class(hwnd) in ("Progman", "WorkerW")


def desktop() -> int:
    """Simgelerin durduğu masaüstü penceresi. open_windows'ta yoktur; duvar kâğıdı ayarına göre iki pencereden birinde olur."""
    found = []

    def each(hwnd, _):
        if is_desktop(hwnd) and user32.FindWindowExW(hwnd, None, "SHELLDLL_DefView", None):
            found.append(hwnd)
        return True
    user32.EnumWindows(_ENUM(each), None)
    return found[0] if found else 0


def light_apps() -> bool:
    """Windows'ta uygulamalar için açık renk mi seçili?"""
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\Microsoft\Windows\CurrentVersion\Themes\Personalize") as k:
            return winreg.QueryValueEx(k, "AppsUseLightTheme")[0] != 0
    except OSError:  # hiç seçilmemişse Windows açık renktedir
        return True


def is_small(hwnd) -> bool:
    return bool(user32.IsIconic(hwnd))


def screen_of(hwnd) -> tuple[int, int, int, int]:
    """Pencerenin bulunduğu ekranın tamamı, görev çubuğu dahil. Masaüstü için imlecin olduğu ekran."""
    p, info = wintypes.POINT(), (ctypes.c_long * 10)(40)
    user32.GetCursorPos(ctypes.byref(p))
    user32.GetMonitorInfoW(user32.MonitorFromPoint(p, 2) if not hwnd or is_desktop(hwnd) else user32.MonitorFromWindow(hwnd, 2), ctypes.byref(info))
    return tuple(info[1:5])


def pixels(hwnd):
    """Pencerenin küçültülmemiş görüntüsü: satır x sütun x mavi, yeşil, kırmızı."""
    import numpy as np
    return capture(hwnd, raw=lambda data, w, h: np.frombuffer(data, np.uint8).reshape(h, w, 4)[:, :, :3])


def capture(hwnd, max_width=1280, area=None, raw=None) -> tuple[bytes, int, int] | None:
    """Pencerenin (JPEG görüntüsü, eni, boyu); arkada kalmış olsa da çalışır. Simge durumundaysa None. area: pencere yerine ekranın o bölümü, göründüğü gibi."""
    r = wintypes.RECT(*area or ())
    if not area and (user32.IsIconic(hwnd) or not user32.GetWindowRect(hwnd, ctypes.byref(r))):
        return None
    w, h = r.right - r.left, r.bottom - r.top
    if w < 10 or h < 10:
        return None
    k = min(1.0, max_width / w)
    W, HH = int(w * k), int(h * k)
    screen = user32.GetDC(None)
    a, b = gdi32.CreateCompatibleDC(screen), gdi32.CreateCompatibleDC(screen)
    big, small = gdi32.CreateCompatibleBitmap(screen, w, h), gdi32.CreateCompatibleBitmap(screen, W, HH)
    old_a, old_b = gdi32.SelectObject(a, big), gdi32.SelectObject(b, small)
    try:
        if not (gdi32.BitBlt(a, 0, 0, w, h, screen, r.left, r.top, 0x40CC0020) if area else user32.PrintWindow(hwnd, a, 2)):
            return None
        if raw:
            gdi32.SelectObject(a, old_a)
            head, data = (ctypes.c_uint32 * 10)(40, w, -h & 0xFFFFFFFF, 32 << 16 | 1), ctypes.create_string_buffer(w * h * 4)
            return raw(data, w, h) if gdi32.GetDIBits(screen, big, 0, h, data, head, 0) else None
        gdi32.SetStretchBltMode(b, 4)
        gdi32.StretchBlt(b, 0, 0, W, HH, a, 0, 0, w, h, 0x00CC0020)
        gdi32.SelectObject(b, old_b)
        return jpeg(small), W, HH
    finally:
        gdi32.SelectObject(a, old_a)
        for o in (big, small):
            gdi32.DeleteObject(o)
        gdi32.DeleteDC(a)
        gdi32.DeleteDC(b)
        user32.ReleaseDC(None, screen)
