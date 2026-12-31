"""Başlat menüsündeki uygulamaları bulur."""
import json
import os
import re
import subprocess
from difflib import SequenceMatcher
from pathlib import Path

from . import store
from .textfilter import lower_tr, sound

ALIASES = {"vs code": "visual studio code", "word": "microsoft word", "tarayıcı": "google chrome", "browser": "google chrome",
           "calculator": "hesap makinesi", "notepad": "not defteri", "settings": "ayarlar", "file explorer": "dosya gezgini", "camera": "kamera", "clock": "saat", "photos": "fotoğraflar"}


def _store() -> Path:
    return Path(os.environ["APPDATA"]) / "Dexstant" / "uygulamalar.json"


def known_apps() -> dict[str, str]:
    """Önceki açılışta bulunanlar; listeyi yeniden çıkarmak yaklaşık 4 sn sürüyor."""
    try:
        d = json.loads(_store().read_text(encoding="utf-8"))
        return d if isinstance(d, dict) else {}
    except (OSError, ValueError):
        return {}


def remember_apps(apps: dict[str, str]):
    try:
        store.write(_store(), json.dumps(apps, ensure_ascii=False))
    except OSError:
        pass  # yalnızca hız içindir


def installed_apps() -> dict[str, str]:
    cmd = "[Console]::OutputEncoding=[Text.Encoding]::UTF8; ConvertTo-Json -Compress @(Get-StartApps | Select-Object Name,AppID)"
    out = subprocess.run(["powershell", "-NoProfile", "-Command", cmd], capture_output=True, timeout=30,
                         creationflags=subprocess.CREATE_NO_WINDOW).stdout
    return {a["Name"]: a["AppID"] for a in json.loads(out.decode("utf-8-sig") or "[]")}


def _forms(q: str) -> list[str]:
    """'hesap makinesini' → 'hesap makinesi' gibi belirtme ekini atılmış biçimler."""
    forms = [q, ALIASES.get(q, q)]
    for suffix in (r"[ıiuü]$", r"[ny][ıiuü]$"):
        cut = re.sub(suffix, "", q)
        if cut != q and len(cut) >= 3:
            forms += [cut, ALIASES.get(cut, cut)]
    return list(dict.fromkeys(forms))


def find_app(query: str, apps: dict[str, str]) -> tuple[str, str] | None:
    q = lower_tr(query).strip()
    if len(q) < 2:
        return None
    best, score = None, 0.0
    for form in _forms(q):
        for name in apps:
            n = lower_tr(name)
            if n == form:
                s = 1.0
            elif len(form) >= 3 and re.search(rf"\b{re.escape(form)}\b", n):
                s = 0.95 - len(n) / 1000  # kısa ad daha olası
            else:
                s = SequenceMatcher(None, form, n).ratio() * 0.93
            if s > score:
                best, score = name, s
    return (best, apps[best]) if best and score >= 0.76 else None


def find_sound(query: str, apps: dict[str, str]) -> tuple[str, str] | None:
    """Mikrofondan yanlış yazılmış ad. Yalnızca çok benziyorsa ve ikinci bir aday yoksa bulunur."""
    q = [f for f in map(sound, _forms(lower_tr(query).strip())) if len(f) >= 5]
    if not q:
        return None
    best = sorted(((max(SequenceMatcher(None, f, sound(name)).ratio() for f in q), name) for name in apps), reverse=True)[:2]
    if not best or best[0][0] < 0.85 or len(best) > 1 and best[1][0] > best[0][0] - 0.08:
        return None
    return best[0][1], apps[best[0][1]]
