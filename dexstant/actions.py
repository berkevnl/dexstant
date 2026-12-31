"""Windows üzerinde gerçek eylemler: fare, klavye, uygulama, ses."""
import ctypes
import math
import re
import subprocess
import threading
import time
import urllib.parse
import webbrowser
from ctypes import wintypes
from pathlib import Path

from . import files, grid_game, hand, path_game, windows, words
from .agent import NEEDS_FRONT
from .apps import _forms, find_app, find_sound, installed_apps, known_apps, remember_apps
from .hand import MARK, TakenOver
from .steps import FILE_STEPS, POINTER
from .textfilter import lower_tr

user32 = ctypes.WinDLL("user32", use_last_error=True)
ULONG_PTR = ctypes.c_size_t


class _MOUSE(ctypes.Structure):
    _fields_ = [("dx", wintypes.LONG), ("dy", wintypes.LONG), ("data", wintypes.DWORD), ("flags", wintypes.DWORD),
                ("time", wintypes.DWORD), ("extra", ULONG_PTR)]


class _KEY(ctypes.Structure):
    _fields_ = [("vk", wintypes.WORD), ("scan", wintypes.WORD), ("flags", wintypes.DWORD), ("time", wintypes.DWORD), ("extra", ULONG_PTR)]


class _UNION(ctypes.Union):
    _fields_ = [("mi", _MOUSE), ("ki", _KEY)]


class _INPUT(ctypes.Structure):
    _fields_ = [("type", wintypes.DWORD), ("u", _UNION)]


VK = {"enter": 0x0D, "tab": 0x09, "esc": 0x1B, "space": 0x20, "backspace": 0x08, "delete": 0x2E, "up": 0x26, "down": 0x28,
      "left": 0x25, "right": 0x27, "home": 0x24, "end": 0x23, "pageup": 0x21, "pagedown": 0x22,
      "ctrl": 0x11, "shift": 0x10, "alt": 0x12, "win": 0x5B, "printscreen": 0x2C, "next": 0xB0, "prev": 0xB1, "playpause": 0xB3, "plus": 0xBB, "minus": 0xBD, "period": 0xBE}
VK |= {f"f{i}": 0x6F + i for i in range(1, 13)}
_EXTENDED = {0x2E, 0x26, 0x28, 0x25, 0x27, 0x24, 0x23, 0x21, 0x22, 0x5B, 0xB0, 0xB1, 0xB3}


def dpi_aware():
    user32.SetProcessDpiAwarenessContext(ctypes.c_void_p(-4))


def _yield():
    """Kullanıcı fareyi ya da klavyeyi aldıysa onunla çekişmez: adım TakenOver ile yarıda kalır."""
    if hand.current:
        hand.current.check()


def _send(*inputs):
    arr = (_INPUT * len(inputs))(*inputs)
    if user32.SendInput(len(inputs), arr, ctypes.sizeof(_INPUT)) != len(inputs):
        raise OSError("Windows girdiyi engelledi (yönetici penceresi olabilir)")


def _key(vk=0, scan=0, flags=0):
    if vk in _EXTENDED:
        flags |= 1
    return _INPUT(1, _UNION(ki=_KEY(vk, scan, flags, 0, MARK)))


def press(combo: str):
    _yield()
    codes = []
    for part in combo.split("+"):
        if part in VK:
            codes.append(VK[part])
        elif len(part) == 1 and part.isascii() and part.isalnum():
            codes.append(ord(part.upper()))
        else:
            raise ValueError(f"bilinmeyen tuş: {part}")
    scan = lambda c: user32.MapVirtualKeyW(c, 0)  # bazı oyunlar tuşu yerinden tanır
    _send(*[_key(c, scan(c)) for c in codes], *[_key(c, scan(c), 2) for c in reversed(codes)])


def type_text(text: str):
    """Satır sonları boşluğa çevrilir: yazmak hiçbir zaman Enter'a basmaz."""
    _yield()
    data = " ".join(text.split("\n")).replace("\r", "").replace("\t", " ").encode("utf-16-le", "ignore")
    for i in range(0, len(data), 2):
        unit = int.from_bytes(data[i:i + 2], "little")
        _send(_key(scan=unit, flags=4), _key(scan=unit, flags=6))


def _mouse(flags, data=0, x=0, y=0):
    _send(_INPUT(0, _UNION(mi=_MOUSE(x, y, data, flags, 0, MARK))))


def _place(x, y):
    """İmleci gerçek fare hareketiyle götürür. SetCursorPos yetmez: Paint gibi uygulamalar basılı tutarken onu hareket saymıyor, çizgi çıkmıyor."""
    _yield()
    left, top, width, height = (user32.GetSystemMetrics(i) for i in (76, 77, 78, 79))  # bütün ekranların kapladığı alan
    spot = lambda v, start, size: ((v - start) * 65536 + size - 1) // size  # Windows aşağı yuvarlar; yukarı yuvarlanan değer tam o noktaya gelir
    _mouse(0x0001 | 0x4000 | 0x8000, x=spot(x, left, width), y=spot(y, top, height))


def glide(x: int, y: int, cancel=None):
    """İmleci göz takip edebilsin diye yumuşak götürür: uzaklığa göre 0,15-0,45 sn."""
    p = wintypes.POINT()
    user32.GetCursorPos(ctypes.byref(p))
    far = math.hypot(x - p.x, y - p.y)
    n = int(min(45, 15 + far / 40)) if far > 3 else 1
    for i in range(1, n + 1):
        if cancel and cancel.is_set():
            return
        k = 1 - (1 - i / n) ** 3
        _place(round(p.x + (x - p.x) * k), round(p.y + (y - p.y) * k))
        time.sleep(0.01)


def click(x: int, y: int, kind="click", cancel=None):
    glide(x, y, cancel)
    if kind == "hover" or cancel and cancel.is_set():
        return
    down, up = (0x0008, 0x0010) if kind == "right_click" else (0x0002, 0x0004)
    for _ in range(2 if kind == "double_click" else 1):
        _mouse(down)
        time.sleep(0.03)
        _mouse(up)
        time.sleep(0.05)


def drag(points: list, cancel=None):
    """İlk noktada basar, hepsinden sırayla geçer, sonda bırakır. Ne olursa olsun düğme basılı kalmaz."""
    glide(*points[0], cancel)
    if cancel and cancel.is_set():
        return
    _mouse(0x0002)
    try:
        time.sleep(0.08)
        for (x0, y0), (x1, y1) in zip(points, points[1:]):
            n = max(6, min(30, int(math.hypot(x1 - x0, y1 - y0) / 8)))
            for i in range(1, n + 1):
                if cancel and cancel.is_set():
                    return
                _place(round(x0 + (x1 - x0) * i / n), round(y0 + (y1 - y0) * i / n))
                time.sleep(0.008)
        time.sleep(0.08)
    finally:
        _mouse(0x0004)


def tap(x: int, y: int):
    """Süzülmeden, hemen tıklar: art arda doldurulan hücreler için."""
    _place(x, y)
    time.sleep(0.015)
    _mouse(0x0002)
    time.sleep(0.02)
    _mouse(0x0004)
    time.sleep(0.03)


SCROLL_PART = 0.6  # bir kaydırmada görünen alanın bu kadarı geçilir; kalanı üst üste biner, arada yer atlanmaz


def notches(height: int, hwnd=0) -> int:
    """Bu yükseklikteki alanın SCROLL_PART kadarı için tekerlek kaç diş dönmeli. Bir diş tarayıcılarda 100 noktadır (Windows ayarı 3 satırken)."""
    lines = wintypes.UINT(3)
    user32.SystemParametersInfoW(0x0068, 0, ctypes.byref(lines), 0)
    if not 0 < lines.value < 100:  # tekerlek kapalı ya da "bir seferde bir ekran"
        return 1
    dpi = user32.GetDpiForWindow(windows.H(hwnd)) or 96
    return max(1, min(12, int(height * SCROLL_PART / (100 * dpi / 96 * lines.value / 3))))


def scroll(direction: str, count=None):
    if count is None:
        hwnd = windows.foreground()
        top, bottom = windows.rect(hwnd)[1::2]
        count = notches(bottom - top, hwnd)
    delta = 120 if direction == "up" else -120
    for i in range(count):
        if i:
            time.sleep(0.02)
        _yield()
        _mouse(0x0800, delta & 0xFFFFFFFF)


def volume(arg: str) -> str:
    from pycaw.pycaw import AudioUtilities
    vol = AudioUtilities.GetSpeakers().EndpointVolume
    if arg == "?":
        return "Ses kapalı." if vol.GetMute() else f"Ses yüzde {round(vol.GetMasterVolumeLevelScalar() * 100)}."
    if arg == "mute":
        vol.SetMute(1, None)
        return "Ses kapalı."
    level = float(arg)
    if arg[0] in "+-":
        level += vol.GetMasterVolumeLevelScalar() * 100
    level = max(0.0, min(100.0, level))
    vol.SetMute(0, None)
    vol.SetMasterVolumeLevelScalar(level / 100, None)
    return f"Ses yüzde {round(level)}."


def esc_down() -> bool:
    return bool(user32.GetAsyncKeyState(VK["esc"]) & 0x8000)


def leave_own_window():
    """Öndeki pencere Dexstant ise bir önceki pencereye geçer (yalnızca "aşağı kaydır", "şunu yaz" gibi anlık komutlar için)."""
    others = windows.open_windows()
    if others and windows.foreground() != others[0][0]:
        windows.bring_to_front(others[0][0])
        time.sleep(0.1)


def folder_path(folder: str) -> Path:
    return files.place_path(folder)


def create_file(name: str, folder: str, text: str) -> str:
    """Yeni metin dosyası oluşturur. Var olanın üstüne yazmaz, çalıştırılabilir dosya üretmez. Oluşan adı döndürür."""
    name = files.clean_name(name)
    if Path(name).suffix.lower() not in (".txt", ".md", ".csv"):
        name += ".txt"
    try:
        with open(folder_path(folder) / name, "x", encoding="utf-8", errors="replace") as f:
            f.write(text)
    except FileExistsError:
        raise ValueError(f"{name} zaten var, üstüne yazılmadı") from None
    return name


_BROWSERS = {"chrome", "msedge", "firefox", "brave", "opera", "vivaldi", "chromium", "arc", "opera_gx", "yandex", "browser"}


class Desktop:
    """Seçili pencerede tek tek adım yapar. front=True: imleçle, göstererek. front=False: arka planda, imlece ve odağa dokunmadan."""

    def __init__(self, reader, cancel=None):
        self.cancel = cancel or threading.Event()
        self.paint = None  # ekran katmanına çizer; pencere yoksa None
        self.marks = False  # ekranda duran çizim ya da yazı var mı
        self.whole = False  # görüntü pencerenin değil, bütün ekranın olsun
        self.view = None  # son görüntü: (pencere, pencerenin yeri, görüntünün kapladığı yer, küçültme oranı)
        self.reader = reader
        self.apps = known_apps()
        if self.apps:  # yeni kurulan ve kaldırılanlar arka planda güncellenir
            threading.Thread(target=self._list_apps, daemon=True).start()
        else:
            self._list_apps()
        self.files = files.Files()
        self.target = 0
        self.on_desktop = False  # kullanıcı masaüstünden söz etti: iş orada başlasın

    def _list_apps(self):
        try:
            found = installed_apps()
        except (OSError, ValueError, subprocess.SubprocessError):
            return
        if found:
            self.apps = found
            remember_apps(found)

    def begin(self):
        """Yeni iş: kullanıcının en son baktığı pencereyle, açık pencere yoksa masaüstüyle başla."""
        self.target, self.view = self.on_desktop and windows.desktop() or self._current(), None
        self.whole = False

    def _current(self) -> int:
        if windows.is_desktop(windows.foreground()):
            return windows.desktop()
        return next((h for h, _ in windows.open_windows() if not windows.is_small(h)), 0) or windows.desktop()

    def _follow(self, wait=0.0):
        """Adım başka bir pencereyi (ya da masaüstünü) öne getirdiyse iş orada sürer."""
        end = time.monotonic() + wait
        while True:
            front = windows.foreground()
            if windows.is_desktop(front):
                front = windows.desktop()
            if front != self.target and (front == windows.desktop() or front in [h for h, _ in windows.open_windows()]):
                self.target = front
                return
            if time.monotonic() >= end or self.cancel.is_set():
                return
            time.sleep(0.1)

    def snapshot(self):
        others, desk = windows.open_windows(), windows.desktop()
        if self.target not in [desk, *(h for h, _ in others)]:
            self.target = self._current()
        snap = self.reader.snapshot(self.target)
        snap.others = [(h, t) for h, t in others if h != self.target][:15]
        if self.target == desk:
            snap.title = "Masaüstü"
        elif desk:
            snap.others.append((desk, "Masaüstü (simgeler, dosyalar)"))
        return snap

    def look(self, snap, front=False, width=1280) -> tuple[bytes, int, int] | None:
        hwnd = self.target or snap.hwnd
        if not hwnd:
            return None
        if self.whole:
            area = windows.screen_of(hwnd)
            shot = windows.capture(None, 1280, area)
        else:
            windows.open_behind(hwnd)  # görüntü arkadan da alınır; öne getirmek kullanıcının ekranını boşuna değiştirir
            shot, area = windows.capture(hwnd, width), windows.rect(hwnd)
        if shot:
            self.view = hwnd, windows.rect(hwnd), area, (area[2] - area[0]) / shot[1]
        return shot

    def glance(self, snap) -> tuple[bytes, int, int] | None:
        """Çalışılan pencerenin ya da ekranın şu anki görüntüsü; hiçbir pencereye dokunmaz."""
        return self.look(snap, width=896) if self.whole or snap.hwnd and not windows.is_small(snap.hwnd) else None

    def erase(self):
        if self.paint:
            self.paint({"kind": "erase"})
        self.marks = False

    def in_password(self) -> bool:
        return self.reader.in_password()

    def _on_screen(self, points, mark=False) -> list:
        """Görüntüdeki noktaları ekran noktalarına çevirir. mark: yalnızca işaret konacak; bütün ekran görüldüyse her yere konabilir, tıklama ise seçili pencerede kalır."""
        if not self.view:
            raise ValueError("önce look ile görüntüye bakılmalı")
        hwnd, place, area, k = self.view
        free = mark and area != place
        if not free and (hwnd != self.target or windows.rect(hwnd) != place):
            raise ValueError("pencere değişti ya da taşındı, yeniden look seç")
        out = [(area[0] + round(x * k), area[1] + round(y * k)) for x, y in points]
        inside = lambda r: all(r[0] <= x < r[2] and r[1] <= y < r[3] for x, y in out)
        if not inside(area):
            raise ValueError("nokta görüntünün dışında")
        if not free and not inside(place):
            raise ValueError("nokta seçili pencerenin dışında; oradaki pencereyi önce use_window ile seç")
        return out

    def names_at(self, snap, points) -> list[str]:
        """İlk ve son noktanın altındaki en küçük öğelerin adları (güvenlik denetimi için)."""
        try:
            ends = self._on_screen([points[0], points[-1]])
        except ValueError:
            return []
        out = []
        for x, y in ends:
            hit = [e for e in snap.elements if e.kind != "Document" and e.rect[0] <= x < e.rect[2] and e.rect[1] <= y < e.rect[3]]
            if hit:
                out.append(min(hit, key=lambda e: (e.rect[2] - e.rect[0]) * (e.rect[3] - e.rect[1])).name)
        return out

    def _show(self, hwnd):
        if windows.is_desktop(hwnd):  # masaüstü öne gelmez; simgeyi kapatan pencere varsa _by_hand küçültür
            return
        if windows.foreground() != hwnd or windows.user32.IsIconic(hwnd):
            _mouse(0x0001)  # Windows, öne getirmeye son girdiyi gönderene izin verir
            if not windows.bring_to_front(hwnd):
                raise OSError("pencere öne alınamadı")
            time.sleep(0.25)
        windows.put_own_behind(hwnd)

    def _quietly(self, user_window, wait=0.0):
        """Kendini öne alan pencereden sonra kullanıcının penceresini geri getirir."""
        end = time.monotonic() + wait
        while user_window:
            if windows.foreground() != user_window:
                _mouse(0x0001)
                windows.bring_to_front(user_window)
                return
            if time.monotonic() > end:
                return
            time.sleep(0.05)

    def _wait_window(self, app: str, before: set, timeout=10.0) -> int:
        """Açılan uygulamanın penceresi; öne gelmesi gerekmez."""
        words = [w for w in lower_tr(app).split() if len(w) > 2]
        end = time.monotonic() + timeout
        while time.monotonic() < end:
            now = windows.open_windows()
            named = [h for h, t in now if any(w in lower_tr(t) for w in words)]
            fresh = [h for h, _ in now if h not in before]
            hit = next((h for h in named if h in fresh), None) or (named[0] if named and time.monotonic() > end - timeout + 1.5 else None) \
                or (fresh[0] if fresh and time.monotonic() > end - timeout + 3 else None)
            if hit:
                self._filled(hit)
                return hit
            time.sleep(0.1)
        return 0

    def _filled(self, hwnd, limit=0.6):
        """Yeni pencerenin içeriği yüklensin: öğeleri çıkıp değişmez olunca beklemeyi bırakır."""
        end, last = time.monotonic() + limit, None
        while time.monotonic() < end and not self.cancel.wait(0.1):
            now = self.reader.snapshot(hwnd)
            if len(now.elements) > 3 and now.fingerprint() == last:
                return
            last = now.fingerprint()

    def open_app(self, name: str, heard=False) -> str | None:
        """Açılan uygulamanın adını, bulunamazsa None döndürür. heard: ad yanlış yazılmış olabilir, söylenişine de bakılır."""
        hit = find_sound(name, self.apps) if heard else find_app(name, self.apps)
        if not hit:
            return None
        subprocess.Popen(["explorer.exe", f"shell:AppsFolder\\{hit[1]}"])
        return hit[0]

    def search(self, query: str, site="google"):
        base = "https://www.youtube.com/results?search_query=" if site == "youtube" else "https://www.google.com/search?q="
        webbrowser.open(base + urllib.parse.quote_plus(query))

    def windows_of(self, name: str) -> list[int]:
        """Adı söylenen programın pencereleri, en üstteki ilk sırada.

        Başlığın sonundaki program adına ve programın dosya adına bakılır: "YouTube'u kapat" bütün tarayıcıyı kapatmasın."""
        shown = windows.open_windows()
        for form in [f for f in _forms(lower_tr(name)) if len(f) >= 3]:
            hits = [h for h, t in shown if any(re.search(rf"\b{re.escape(form)}\b", low(re.split(r" [-–—] ", t)[-1])) for low in (lower_tr, str.lower))]
            if hits := hits or [h for h, _ in shown if windows.program(h) in (form, form.replace(" ", ""))]:  # Spotify çalarken başlıkta yalnızca şarkı yazar
                return hits
        return []

    def close_app(self, name: str) -> bool:
        """Programın tek penceresini kapatır. Hiç yoksa ya da birden çoksa False."""
        hits = self.windows_of(name)
        if len(hits) == 1:
            self.close(hits)
        return len(hits) == 1

    @staticmethod
    def close(handles):
        for hwnd in handles:
            user32.PostMessageW(windows.H(hwnd), 0x0010, 0, 0)  # WM_CLOSE: uygulama kaydetmeyi sorabilir

    def can_open(self, name: str) -> bool:
        return bool(find_app(name, self.apps)) or bool(words.site(name))

    def window(self, arg: str) -> bool:
        """Pencereyi küçültür, büyütür, yaslar. arg: "min" ya da "min:chrome"."""
        what, _, name = arg.partition(":")
        shown = [h for h, _ in windows.open_windows() if what == "other" or not windows.is_small(h)]
        found = self.windows_of(name) if name else shown[1:2] if what == "other" else shown[:1]
        if not found:
            return False
        if what in ("left", "right", "other"):
            windows.bring_to_front(found[0])
            if what != "other":
                time.sleep(0.1)
                press("win+" + what)
        else:
            user32.ShowWindowAsync(windows.H(found[0]), {"min": 6, "max": 3, "restore": 9}[what])
        return True

    def focus(self, name: str) -> bool:
        found = self.windows_of(name)
        return bool(found) and windows.bring_to_front(found[0])

    def tab(self, combo: str) -> bool:
        """Tarayıcı kısayolu. Öndeki pencere tarayıcı değilse en üstteki tarayıcıya geçer; yalnızca kapatma öndekine uygulanır."""
        shown = [h for h, _ in windows.open_windows() if not windows.is_small(h)]
        found = [(h, p) for h in (shown[:1] if combo == "ctrl+w" else shown) if (p := windows.program(h)) in _BROWSERS]
        if not found:
            return False
        hwnd, program = found[0]
        if windows.foreground() != hwnd:
            if not windows.bring_to_front(hwnd):
                return False
            time.sleep(0.1)
        press(("ctrl+shift+p" if program == "firefox" else "ctrl+shift+n") if combo == "private" else combo)
        return True

    def close_window(self):
        for hwnd, _ in windows.open_windows()[:1]:
            user32.PostMessageW(windows.H(hwnd), 0x0010, 0, 0)  # WM_CLOSE: uygulama kaydetmeyi sorabilir

    def do(self, name: str, args: dict, snap, front=False) -> str:
        """Tek adımı uygular. front=False iken olmuyorsa NEEDS_FRONT döner."""
        try:
            if front:
                _yield()
            done = self._step(name, args, snap, front)
            if done is None:
                with windows.buttons_aside():
                    done = self._by_hand(name, args, snap) if front else self._behind(name, args, snap)
                if front and done == "yapıldı" and name not in ("hover", "scroll", "type_text"):
                    opens = name == "double_click" and (el := snap.get(args.get("id"))) and el.kind == "ListItem"
                    time.sleep(0.15)
                    self._follow(3 if opens else 0)  # dosya açılıyorsa penceresini bekle
            if done == "yapıldı":
                opens = name in ("web_search", "open_url", "double_click", "wait") or name == "press_key" and args["key"].endswith("enter") or (
                    name == "click" and (el := snap.get(args.get("id"))) and el.kind in ("Hyperlink", "ListItem"))
                self._settle(snap, 2.5 if name in ("web_search", "open_url") else 0.8) if opens else time.sleep(0.15)
            return done
        except TakenOver:
            raise
        except (OSError, ValueError) as e:
            return f"hata: {e}"
        except Exception as e:
            return f"yapılmadı: {type(e).__name__}"

    def _settle(self, old, change, limit=3.0):
        """Ekran değişmeye başlasın (en çok change sn), sonra durulsun (en çok limit sn): model yarım yüklenmiş sayfaya bakıp "bekle" demesin."""
        start, last, seen = time.monotonic(), None, False
        while not self.cancel.wait(0.12) and time.monotonic() - start < change + limit:
            now = self.reader.snapshot(self.target)
            mark = now.hwnd, now.title, len(now.elements), tuple(e.name for e in now.elements[:60])
            seen = seen or now.fingerprint() != old.fingerprint()
            if mark == last and (seen or time.monotonic() - start >= change):
                return
            last = mark

    def _step(self, name, args, snap, front) -> str | None:
        """Fareyle ilgisi olmayan adımlar; öyle değilse None."""
        user_window = windows.foreground()
        if name == "open_app":
            before = {h for h, _ in windows.open_windows()}
            opened = self.open_app(args["name"])
            if not opened:
                return "uygulama bulunamadı"
            hwnd = self._wait_window(opened, before)
            if not hwnd:
                return "uygulama başlatıldı ama penceresi çıkmadı"
            self.target = hwnd
            self._show(hwnd) if front else self._quietly(user_window)
        elif name == "use_window":
            if not 1 <= args["id"] <= len(snap.others):
                return "yapılmadı: böyle bir pencere yok"
            self.target = snap.others[args["id"] - 1][0]
            self._show(self.target) if front else windows.open_behind(self.target)
        elif name == "minimize_others":
            if not front:
                return "yapılmadı: arka planda kullanıcının pencerelerine dokunulmaz"
            windows.minimize_others(snap.hwnd)
            self._show(snap.hwnd)
        elif name in ("draw", "write", "erase"):
            if not self.paint:
                return "yapılmadı: çizim katmanı yok"
            if name != "erase" and not front:
                return "yapılmadı: arka plandaki pencereye çizilen görünmez"
            if name == "erase":
                self.erase()
                return "yapıldı"
            if not self.whole:  # bütün ekrana çizilirken pencerelerin sırası değişmez
                self._show(snap.hwnd)
            strokes = [[]]
            for p in args["points"]:
                strokes.append([]) if p[0] < 0 else strokes[-1].append(p)
            strokes = [self._on_screen(s, mark=True) for s in strokes if s]
            if not strokes:
                return "yapılmadı: nokta yok"
            self.paint({"kind": name, "shape": args["name"], "strokes": strokes, "text": args["text"], "color": args.get("color", "")})
            self.marks = True
            self.cancel.wait(0.7)  # çizilirken görülsün
        elif name == "wait":
            self.cancel.wait(0.7)
        elif name == "create_file":
            made = create_file(**args)
            self.files.made(folder_path(args["folder"]) / made)
            return f"yapıldı, dosyanın adı {made}"
        elif name in FILE_STEPS:
            before = {h for h, _ in windows.open_windows()}
            said = self.files.step(name, args["name"], args["folder"], args["text"])
            if name == "open_file" and front:
                end = time.monotonic() + 3
                while time.monotonic() < end and not self.cancel.wait(0.1) and {h for h, _ in windows.open_windows()} <= before:
                    pass
                self._follow()
            return f"yapıldı: {said}"
        elif name in ("web_search", "open_url"):
            before = windows.open_windows()[:1]
            self.search(args["query"]) if name == "web_search" else webbrowser.open(args["url"])
            end = time.monotonic() + 4
            while windows.open_windows()[:1] == before and time.monotonic() < end and not self.cancel.wait(0.1):
                pass  # tarayıcı öne gelsin ya da başlığı değişsin
            self.target = next((h for h, _ in windows.open_windows()), 0)
            if not front:
                self._quietly(user_window)
        else:
            return None
        return "yapıldı"

    def _behind(self, name, args, snap) -> str:
        user_window = windows.foreground()
        el = snap.get(args["id"]) if "id" in args else None
        if el and not self.reader.still_there(el):
            return "yapılmadı: ekran değişti"
        if name in ("sudoku", "play"):
            return NEEDS_FRONT  # tuşlar yalnızca öndeki pencereye gider
        if el and name == "double_click" and el.kind == "ListItem" and self.reader.open(el.id):
            ok = True
        elif args.get("points") or el and name in POINTER[1:]:
            points = self._on_screen(args["points"]) if args.get("points") else [self._middle(el)]
            if name == "solve_path":
                points = self._path(points, args["text"], snap.hwnd)
            old = windows.capture(snap.hwnd)
            windows.post_mouse(snap.hwnd, points, name)
            time.sleep(0.3)
            ok = windows.capture(snap.hwnd) != old  # pencere hiç tepki vermediyse işe yaramamıştır
        elif name == "click":
            ok = self.reader.click(el.id)
        elif name == "type_text" and el:
            ok = self.reader.type(el, args["text"])
        elif name == "scroll":
            done = self._scroll(args, snap.hwnd)
            if done and user_window != snap.hwnd:
                self._quietly(user_window, 0.2)
            return done or NEEDS_FRONT
        else:
            ok = False  # tuşlar yalnızca öndeki pencereye gider
        if not ok:
            return NEEDS_FRONT
        time.sleep(0.1)
        if user_window != snap.hwnd:
            self._quietly(user_window, 2 if name == "double_click" else 0.2)  # bazı uygulamalar basılınca kendini öne alır
        return "yapıldı"

    def _path(self, points, text, hwnd) -> list:
        """Yol oyununun ızgarasından, ekranda sürüklenecek noktalar."""
        left, top = windows.rect(hwnd)[:2]
        shot = windows.pixels(hwnd)
        if shot is None:
            raise OSError("görüntü alınamadı")
        return [(x + left, y + top) for x, y in path_game.route([(x - left, y - top) for x, y in points], text, shot, self.cancel)]

    def _fill(self, moves, hwnd) -> str:
        """Tıklama ve tuşları sırayla, bekletmeden yapar."""
        if moves and moves[0][0] == "click":
            glide(*moves[0][1:], self.cancel)
        for kind, *what in moves:
            if self.cancel.is_set():
                break
            if kind == "click":
                if not windows.belongs(hwnd, *what):
                    raise OSError("üstünü başka bir pencere kapattı")
                tap(*what)
            else:
                if windows.foreground() != hwnd:
                    raise OSError("öndeki pencere değişti")
                press(what[0])
                time.sleep(0.03)
        return "yapıldı"

    def _moved(self, look, old, start=0.9, limit=2.5, calm=3) -> bool:
        """Kaydırma başlayıp dursun: tarayıcı yeni yeri yarım saniye geç bildirebiliyor, erken bakan model boşuna bir daha kaydırıyor."""
        begun, last, same = time.monotonic(), old, 0
        while time.monotonic() - begun < (start if last == old else limit) and not self.cancel.wait(0.06):
            now = look()
            same = same + 1 if now == last else 0
            last = now
            if now != old and same >= calm:
                break
        return last != old

    STILL = "yapıldı ama ekranda bir şey kaymadı"

    def _scroll(self, args, hwnd, wheel=None) -> str | None:
        """Yazı verildiyse onu ekrana getirir, yoksa görünen alanın bir bölümü kadar kaydırır. wheel: fare tekerleğiyle. Kaydırılacak alan bulunamazsa None."""
        way, text, note = args["direction"], args.get("name"), ""
        pane = self.reader.scroller(hwnd)
        look = (lambda: self.reader.place(pane)) if pane else lambda: windows.capture(hwnd)
        if text and pane:
            for e in self.reader.find_text(pane, text, way)[:3]:
                old = look()
                if self.reader.show(e):
                    self._moved(look, old, 0.6)
                    if self.reader.in_view(pane, e):
                        return f'yapıldı: "{text}" artık ekranda{self._where(look())}'
        if text:
            note = f'; "{text}" sayfada bulunamadı, bunun yerine bir adım kaydırıldı'
        old = look()
        if pane and old == (0 if way == "up" else 100):
            return f"yapıldı: sayfa zaten en {'üstte' if way == 'up' else 'altta'}, daha fazla kaydırma" + (f'; "{text}" sayfada bulunamadı' if text else "")
        if wheel:
            wheel(self.reader.height(pane) if pane else 0)
        elif pane:
            self.reader.scroll(pane, way, SCROLL_PART)
        else:
            return None
        if not self._moved(look, old, calm=8 if wheel else 3):  # tekerlekte sayfa önce kıpırdayıp duraklıyor, asıl sonra kayıyor
            return self.STILL + note
        return "yapıldı" + (self._where(look()) if pane else "") + note

    @staticmethod
    def _where(place) -> str:
        return ", sayfanın en üstü" if place <= 0 else ", sayfanın sonu" if place >= 99.9 else f", sayfanın yüzde {round(place)} yeri"

    def _middle(self, el) -> tuple[int, int]:
        left, top, right, bottom = self.reader.rect(el)
        return (left + right) // 2, (top + bottom) // 2

    def _by_hand(self, name, args, snap) -> str:
        el = snap.get(args["id"]) if "id" in args else None
        self._show(snap.hwnd)
        if el and not self.reader.still_there(el):
            return "yapılmadı: ekran değişti"
        points = self._on_screen(args["points"]) if args.get("points") else [self._middle(el)] if el else []
        if name in ("sudoku", "play"):
            hidden = [e.rect for e in snap.elements if e.password]
            if self.in_password() or any(r[0] <= x < r[2] and r[1] <= y < r[3] for r in hidden for x, y in points):
                return "yapılmadı: parola alanına yazmak yasak"
            if name == "play":
                return self._fill(grid_game.play(points, args["text"]), snap.hwnd)
            left, top = windows.rect(snap.hwnd)[:2]
            moves = grid_game.sudoku([(x - left, y - top) for x, y in points], args["text"], windows.pixels(snap.hwnd))
            return self._fill([(m[0], m[1] + left, m[2] + top) if m[0] == "click" else m for m in moves], snap.hwnd)
        if name == "solve_path":
            name, points = "drag", self._path(points, args["text"], snap.hwnd)
        if name == "scroll":
            done = self._scroll(args, snap.hwnd)  # kesin ölçüyle, imleçsiz; olmuyorsa tekerlekle
            if done and not done.startswith(self.STILL):
                return done
            left, top, right, bottom = windows.rect(snap.hwnd)
            if pane := self.reader.scroller(snap.hwnd):  # pencerenin değil, sayfanın ortası
                r = pane[0].CurrentBoundingRectangle
                left, top, right, bottom = max(left, r.left), max(top, r.top), min(right, r.right), min(bottom, r.bottom)
            points = [((left + right) // 2, (top + bottom) // 2)]
        desk = windows.is_desktop(snap.hwnd)
        if desk and (not points or not all(windows.belongs(snap.hwnd, x, y) for x, y in points)):
            windows.hide_own()
            windows.minimize_others(snap.hwnd)
            time.sleep(0.35)  # küçülme canlandırması bitsin
            if not points and not windows.is_desktop(windows.foreground()):
                _mouse(0x0001)
                windows.bring_to_front(snap.hwnd)
        if points and not all(windows.belongs(snap.hwnd, x, y) for x, y in points):
            return "yapılmadı: üstünü başka bir pencere kapatıyor, minimize_others dene"
        if name == "drag":
            drag(points, self.cancel)
        elif points:
            click(*points[0], "hover" if name == "scroll" else name if name in POINTER else "click", self.cancel)
        if self.cancel.is_set() or name in (*POINTER, "drag"):
            return "yapıldı"
        time.sleep(0.15)
        if windows.foreground() != snap.hwnd and not (desk and windows.is_desktop(windows.foreground())):
            raise OSError("öndeki pencere değişti")
        if name == "type_text":
            type_text(args["text"])
        elif name == "press_key":
            keys = args["key"].split()
            for key in keys:
                if self.cancel.is_set():
                    break
                press(key)
                time.sleep(0.06 if len(keys) > 1 else 0)
        elif name == "scroll":
            return self._scroll(args, snap.hwnd, lambda height: scroll(args["direction"], notches(height or bottom - top, snap.hwnd)))
        return "yapıldı"
