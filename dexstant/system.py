"""Windows'un kendi işleri: güç, parlaklık, pil, ayar sayfaları, Geri Dönüşüm Kutusu. Model ve imleç gerekmez."""
import ctypes
import os
import subprocess
import sys
import threading
import winreg
from ctypes import wintypes

from . import words


_RUN = r"Software\Microsoft\Windows\CurrentVersion\Run"


QUIET = "--sessiz"  # Windows başlatınca pencere açılmaz, yalnızca üstteki gösterge görünür


def autostart() -> bool | None:
    """Windows açılınca bu kopya başlıyor mu? Kaynaktan çalışırken None: seçenek gösterilmez."""
    if not getattr(sys, "frozen", False):
        return None
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, _RUN) as k:
            return winreg.QueryValueEx(k, "Dexstant")[0].lower().removesuffix(f" {QUIET}").strip('"') == sys.executable.lower()
    except OSError:
        return False


def set_autostart(on: bool):
    if autostart() is None:
        return
    with winreg.CreateKey(winreg.HKEY_CURRENT_USER, _RUN) as k:
        if on:
            winreg.SetValueEx(k, "Dexstant", 0, winreg.REG_SZ, f'"{sys.executable}" {QUIET}')
        else:
            try:
                winreg.DeleteValue(k, "Dexstant")
            except FileNotFoundError:
                pass


def refresh_autostart():
    """Eski sürümün yazdığı kayıtta QUIET yok: ayar açıksa yeniden yazılır, kapalıysa dokunulmaz."""
    try:
        if autostart():
            set_autostart(True)
    except OSError:
        pass


class _Battery(ctypes.Structure):
    _fields_ = [("plugged", ctypes.c_byte), ("flag", ctypes.c_ubyte), ("percent", ctypes.c_ubyte), ("saver", ctypes.c_byte), ("left", wintypes.DWORD), ("full", wintypes.DWORD)]


class _Bin(ctypes.Structure):
    _fields_ = [("size", wintypes.DWORD), ("bytes", ctypes.c_longlong), ("count", ctypes.c_longlong)]


def battery() -> str:
    b = _Battery()
    if not ctypes.windll.kernel32.GetSystemPowerStatus(ctypes.byref(b)) or b.percent > 100 or b.flag & 128:
        return "Bu bilgisayarda pil yok."
    return f"Pil yüzde {b.percent}, şarj oluyor." if b.flag & 8 else f"Pil yüzde {b.percent}."


def _wmi():
    import comtypes
    import comtypes.client
    try:
        comtypes.CoInitialize()
    except OSError:
        pass
    return comtypes.client.CoGetObject(r"winmgmts:\\.\root\wmi", dynamic=True)


def brightness(arg: str) -> str:
    """arg: "40", "+20", "-20" ya da "?" (yalnızca söyler). Dizüstünün kendi ekranında çalışır."""
    try:
        wmi = _wmi()
        level = next(int(m.Properties_("CurrentBrightness").Value) for m in wmi.ExecQuery("SELECT * FROM WmiMonitorBrightness"))
        if arg != "?":
            level = max(0, min(100, int(arg) + (level if arg[0] in "+-" else 0)))
            for m in wmi.ExecQuery("SELECT * FROM WmiMonitorBrightnessMethods"):
                given = m.Methods_("WmiSetBrightness").InParameters.SpawnInstance_()  # doğrudan m.WmiSetBrightness(...) comtypes ile çalışmıyor
                given.Properties_("Timeout").Value, given.Properties_("Brightness").Value = 0, level
                m.ExecMethod_("WmiSetBrightness", given)
    except (OSError, StopIteration, NameError, AttributeError):  # masaüstü ekranları bunu desteklemez
        return "Bu ekranın parlaklığı buradan değiştirilemiyor."
    return f"Parlaklık yüzde {level}."


def settings(page: str):
    os.startfile("ms-settings:" + words.SETTINGS[page])


def run(what: str):
    os.startfile(words.RUN[what])


def screen_off():
    ctypes.windll.user32.PostMessageW(ctypes.c_void_p(0xFFFF), 0x0112, ctypes.c_size_t(0xF170), ctypes.c_ssize_t(2))


def _sleep():
    if not ctypes.windll.powrprof.SetSuspendState(0, 0, 0):
        screen_off()  # yeni dizüstüler ekran kapanınca uykuya geçer


def power(what: str):
    """Zorlamaz: kaydedilmemiş iş varsa programlar kendileri sorar."""
    if what == "screen":
        screen_off()
    elif what == "sleep":
        threading.Thread(target=_sleep, daemon=True).start()
    else:
        subprocess.Popen(["shutdown.exe", *{"off": ["/s", "/t", "0"], "restart": ["/r", "/t", "0"], "logout": ["/l"]}[what]], creationflags=subprocess.CREATE_NO_WINDOW)


def bin_count() -> int:
    b = _Bin(ctypes.sizeof(_Bin))
    return b.count if not ctypes.windll.shell32.SHQueryRecycleBinW(None, ctypes.byref(b)) else 0


def empty_bin():
    if ctypes.windll.shell32.SHEmptyRecycleBinW(None, None, 7):  # sormadan, pencere ve ses çıkarmadan: soruyu Dexstant sorar
        raise ctypes.WinError()
