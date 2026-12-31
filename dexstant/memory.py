"""Talimatlar: kullanıcının her işte dikkate alınmasını istediği tercihler. Modele her işin başında okutulur; yalnızca bu bilgisayarda durur."""
import os
import re
import threading
from pathlib import Path

from . import store

LONGEST = 4000
_lock = threading.RLock()
_ADD = re.compile(r"(?:lütfen )?(?:(?:şunu|bunu) (?:hatırla|unutma|aklında tut)|talimatlar(?:ım)?a (?:şunu )?ekle|remember(?: this| that)?|add (?:this )?to (?:my |the )?instructions)\s*[:,]\s*(.{3,})", re.I | re.S)


def _path() -> Path:
    return Path(os.environ["APPDATA"]) / "Dexstant" / "talimatlar.txt"


def read() -> str:
    with _lock:
        try:
            return _path().read_text(encoding="utf-8")[:LONGEST].strip()
        except (OSError, ValueError):
            return ""


def write(text: str):
    text = str(text or "").replace("\r\n", "\n").strip()[:LONGEST]
    with _lock:
        store.write(_path(), text)


def add(line: str) -> str:
    """Sona bir satır ekler; aynısı varsa bir daha yazmaz. Olmuyorsa nedenini döndürür: empty, full."""
    line = " ".join(str(line or "").split())
    if not line:
        return "empty"
    with _lock:
        now = read()
        if line.lower() in (x.strip("- ").lower() for x in now.splitlines()):
            return ""
        if len(now) + len(line) + 1 > LONGEST:
            return "full"
        write(f"{now}\n{line}")
    return ""


def wants(text: str) -> str:
    """"Şunu hatırla: …" denmişse hatırlanacak söz. Başka biçimde söylenirse model anlar."""
    m = _ADD.fullmatch(text.strip())
    return m[1].strip() if m else ""


def told() -> str:
    """Modele her işin başında verilen bölüm."""
    now = read()
    return "" if not now else ("Kullanıcının kalıcı talimatları; önce bunları oku ve işi bunlara uyarak yap. Şimdiki hedef bir talimatla çelişirse hedef geçerlidir. "
                               f"Hedefle ilgisi olmayan talimatı uygulama. Silme, gönderme ve satın alma kuralları bunlarla değişmez:\n{now}\n\n")
