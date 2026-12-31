"""Her yerden çalışan kısayollar: dinleme, arayüz ve mikrofon. Kullanıcı ayarlardan değiştirebilir."""
import ctypes
import queue
import re
import threading
from ctypes import wintypes

MODS = {"Ctrl": 2, "Alt": 1, "Shift": 4}
DEFAULTS = {  # ilk boş olanı alınır
    "talk": ("Ctrl + Shift + Space", "Ctrl + Shift + E", "Ctrl + Alt + E"),
    "window": ("Ctrl + Alt + O", "Ctrl + Alt + Space", "Ctrl + Shift + F9"),
    "mute": ("Ctrl + Alt + M", "Ctrl + Shift + M", "Ctrl + Shift + F10"),
}


def parse(name) -> tuple[int, int] | None:
    """"Ctrl + Alt + M" → (değiştirici, tuş). Ctrl+C gibi herkesin kullandığı tek değiştiricili birleşimler alınmaz."""
    parts = str(name).split(" + ")
    *mods, key = parts
    if not mods or len(set(mods)) != len(mods) or any(m not in MODS for m in mods):
        return None
    function = re.fullmatch(r"F([1-9]|1[0-2])", key)
    code = 0x20 if key == "Space" else 0x6F + int(function[1]) if function else ord(key) if re.fullmatch(r"[A-Z0-9]", key) else None
    if code is None or name == "Alt + F4" or not function and (len(mods) < 2 or set(mods) == {"Shift"}):
        return None
    return sum(MODS[m] for m in mods), code


class Hotkeys:
    """Kısayolları alan tek iş parçacığı: Windows kısayolu alan ve bırakan aynı parçacık olsun istiyor."""

    def __init__(self, actions: dict, custom: dict, changed):
        """actions: ad → çağrılacak iş. custom: kullanıcının seçtikleri. changed(adlar): alınanlar değişince çağrılır; alınamayan None."""
        self.actions, self.custom, self.changed = actions, {k: v for k, v in custom.items() if k in DEFAULTS and parse(v)}, changed
        self.names = dict.fromkeys(DEFAULTS)
        self._jobs: queue.Queue = queue.Queue()
        self._ready, self._ids = threading.Event(), list(DEFAULTS)
        threading.Thread(target=self._loop, daemon=True).start()

    def _loop(self):
        self._user32 = ctypes.WinDLL("user32")
        msg = wintypes.MSG()
        self._user32.PeekMessageW(ctypes.byref(msg), None, 0, 0, 0)  # ileti kuyruğu oluşsun
        self._thread = ctypes.windll.kernel32.GetCurrentThreadId()
        self._take_all()
        self._ready.set()
        while self._user32.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
            if msg.message == 0x0312 and 1 <= msg.wParam <= len(self._ids):
                self.actions[self._ids[msg.wParam - 1]]()
            while not self._jobs.empty():
                work, done, out = self._jobs.get()
                out.append(work())
                done.set()

    def _do(self, work):
        """İşi kısayol parçacığında yaptırıp sonucunu bekler."""
        if not self._ready.wait(3):
            return None
        done, out = threading.Event(), []
        self._jobs.put((work, done, out))
        self._user32.PostThreadMessageW(self._thread, 0x0400, 0, 0)
        return out[0] if done.wait(3) else None

    def _take(self, which, name) -> bool:
        mods, key = parse(name)
        return bool(self._user32.RegisterHotKey(None, self._ids.index(which) + 1, mods | 0x4000, key))  # 0x4000: basılı tutunca yinelenmez

    def _drop(self, which):
        self._user32.UnregisterHotKey(None, self._ids.index(which) + 1)

    def _take_all(self):
        self.names = dict.fromkeys(DEFAULTS)
        for which in sorted(DEFAULTS, key=lambda w: w not in self.custom):  # kullanıcının seçtikleri önce
            tries = ([self.custom[which]] if which in self.custom else []) + list(DEFAULTS[which])
            self.names[which] = next((n for n in tries if self._take(which, n)), None)
        self.changed(dict(self.names))

    def _drop_all(self):
        for which in DEFAULTS:
            self._drop(which)

    def pause(self, on: bool):
        """Yeni tuşlar okunurken eskileri çalışmasın."""
        self._do(self._drop_all if on else lambda: (self._drop_all(), self._take_all()))

    def set(self, which: str, name: str | None) -> str:
        """name None ise varsayılana döner. Sonuç: "" tamam, "bad" uygun değil, "taken" başka yerde kullanılıyor."""
        if which not in DEFAULTS or name is not None and not parse(name):
            return "bad"
        same = lambda other: self.names[other] and name and parse(self.names[other]) == parse(name)
        if any(same(other) for other in DEFAULTS if other != which):
            return "taken"

        def work():
            old = self.custom.pop(which, None)
            self._drop_all()
            if name:
                self.custom[which] = name
                free = self._take(which, name)
                self._drop(which)
                if not free:
                    self.custom.pop(which)
                    if old:
                        self.custom[which] = old
            self._take_all()
            return "" if not name or self.names[which] == name else "taken"
        return "taken" if (out := self._do(work)) is None else out
