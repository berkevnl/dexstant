"""Güncelleme: açılışta GitHub'daki son yayına bakar; kullanıcı isterse yeni exe'yi indirir, yerine koyar ve açar.

Kimlik ya da kullanım bilgisi gönderilmez. İnen dosya, GitHub'ın verdiği boyut ve SHA-256 özetiyle karşılaştırılır, yerine konmadan önce
bir kez denenir. Eski exe silinmez, kenara alınır; onu ancak açılabilen yeni sürüm siler.
"""
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path

from . import __version__, store
from .steps import ModelError

REPO = "berkevnl/dexstant"
LATEST = f"https://api.github.com/repos/{REPO}/releases/latest"  # taslakları ve ön sürümleri vermez
FILES = f"https://github.com/{REPO}/releases/download/"
NAME = "Dexstant.exe"
LARGEST = 1 << 30
FLAG = "--guncellendi"  # yeni exe bununla açılır: eskisinin kapanmasını bekler
CUT = "Güncelleme indirilemedi. İnternet bağlantını denetleyip yeniden dene."
BAD = "İnen güncelleme doğrulanamadı ve kurulmadı. Yeniden dene."
DEAD = "Yeni sürüm bu bilgisayarda açılamadı ve kurulmadı. Kullandığın sürüm yerinde duruyor."
STUCK = "Güncelleme kurulamadı: Dexstant.exe'nin bulunduğu klasöre yazılamıyor."


def folder() -> Path:
    return Path(os.environ.get("LOCALAPPDATA", "")) / "Dexstant" / "guncelleme"


def from_winget() -> bool:
    """Winget ile mi kuruldu? Winget bağlantıdan açar, gerçek exe WinGet/Packages altındadır. Exe'yi biz değiştirirsek winget onu bozulmuş sayar."""
    return "winget" in (part.lower() for part in Path(sys.executable).resolve().parts)


def number(tag) -> tuple[int, ...]:
    """v0.2.0 -> (0, 2, 0). Başka biçimdeki etiket boş döner, güncelleme sayılmaz."""
    m = re.fullmatch(r"v?(\d{1,6})\.(\d{1,6})(?:\.(\d{1,6}))?", str(tag).strip())
    return tuple(int(n or 0) for n in m.groups()) if m else ()


def _open(url, timeout):
    return urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "Dexstant", "Accept": "application/vnd.github+json" if url == LATEST else "*/*"}), timeout=timeout)


def check() -> dict | None:
    """Daha yeni bir yayın varsa bilgileri. Yayın yoksa, internet yoksa ya da yayında doğrulanabilir bir exe yoksa None."""
    try:
        with _open(LATEST, 15) as r:
            found = json.loads(r.read(1 << 20))
        new = number(found["tag_name"])
        if not new or new <= number(__version__):
            return None
        for a in found["assets"]:
            digest = re.fullmatch(r"sha256:([0-9a-f]{64})", a.get("digest") or "")
            if a["name"] == NAME and digest and 0 < a["size"] <= LARGEST and a["browser_download_url"].startswith(FILES):
                return {"version": ".".join(map(str, new)), "url": a["browser_download_url"], "size": a["size"], "digest": digest[1]}
    except (OSError, ValueError, KeyError, TypeError, AttributeError) as e:
        store.log(f"  güncelleme: {type(e).__name__}: {e}")
    return None


def fetch(new: dict, progress) -> Path:
    """Yeni exe'yi indirir ve doğrular; progress(0-100)."""
    path, last = folder() / "yeni.exe", -1
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        have, seen = 0, hashlib.sha256()
        with _open(new["url"], 30) as r, open(path, "wb") as f:
            while data := r.read(1 << 18):
                have += len(data)
                if have > new["size"]:
                    break
                f.write(data)
                seen.update(data)
                if (percent := have * 100 // new["size"]) > last:
                    last = percent
                    progress(percent)
    except (OSError, ValueError) as e:
        path.unlink(missing_ok=True)
        raise ModelError(CUT) from e
    if have < new["size"]:
        path.unlink(missing_ok=True)
        raise ModelError(CUT)
    if have != new["size"] or seen.hexdigest() != new["digest"]:
        path.unlink(missing_ok=True)
        raise ModelError(BAD)
    return path


def _clean_env() -> dict:
    """Tek dosyalık exe'nin kendine ait değişkenleri yeni exe'ye geçmesin; geçerse eskisinin geçici klasörünü kullanır."""
    return {**{k: v for k, v in os.environ.items() if not k.startswith(("_PYI", "_MEI"))}, "PYINSTALLER_RESET_ENVIRONMENT": "1"}


def works(exe: Path) -> bool:
    """Yeni exe bu bilgisayarda açılabiliyor mu? Pencere açmadan parçalarını yükleyip kapanır."""
    try:
        return subprocess.run([str(exe), "--surum"], env=_clean_env(), cwd=exe.parent, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=120).returncode == 0
    except (OSError, subprocess.SubprocessError):
        return False


def _aside(exe: Path) -> Path:
    """Çalışan exe silinemez ama adı değiştirilebilir. Başka diskteyse kendi klasöründe kenara alınır."""
    for old in (folder() / "eski.exe", exe.with_name("Dexstant.eski.exe")):
        try:
            os.replace(exe, old)
            return old
        except OSError as e:
            trouble = e
    raise trouble


def swap(new: Path, exe: Path) -> Path:
    """Yeni exe'yi yerine koyar, eskisinin yeni yerini döner. Olmazsa eskisi geri konur."""
    try:
        old = _aside(exe)
    except OSError as e:
        raise ModelError(STUCK) from e
    try:
        shutil.move(new, exe)
    except OSError as e:
        back(old, exe)
        raise ModelError(STUCK) from e
    return old


def back(old: Path, exe: Path):
    exe.unlink(missing_ok=True)
    os.replace(old, exe)


def clean():
    """Eski exe'yi siler. Kapanması birkaç saniye sürebilir; silinemezse sonraki açılışta yeniden denenir."""
    left = [folder() / "eski.exe", folder() / "yeni.exe", Path(sys.executable).with_name("Dexstant.eski.exe")]
    for _ in range(30):
        for p in left[:]:
            try:
                p.unlink(missing_ok=True)
                left.remove(p)
            except OSError:
                pass
        if not left:
            return
        time.sleep(1)


class Updater:
    """emit("update", {...}): state new, loading, waiting, opening ya da error. busy: süren iş var mı? leave: programı kapatır."""

    def __init__(self, emit, busy, leave):
        self.emit, self.busy, self.leave = emit, busy, leave
        self.new, self.lock = None, threading.Lock()

    def look(self):
        """Açılışta bir kez. Kaynaktan çalışırken bakılmaz: değiştirilecek exe yoktur. Winget kopyasını winget günceller."""
        if not getattr(sys, "frozen", False) or from_winget():
            return
        clean()
        self.new = check()
        if self.new:
            self._tell("new")

    def start(self):
        if self.new:
            threading.Thread(target=self._run, daemon=True).start()

    def _tell(self, state, **more):
        self.emit("update", {"state": state, "version": self.new["version"], **more})

    def _run(self):
        if not self.lock.acquire(blocking=False):
            return
        try:
            self._tell("loading", percent=0)
            self.new = check() or self.new  # program günlerdir açık olabilir: araya daha yeni bir yayın girmiş olabilir
            path = fetch(self.new, lambda percent: self._tell("loading", percent=percent))
            if not works(path):
                path.unlink(missing_ok=True)
                raise ModelError(DEAD)
            while self.busy():  # süren iş yarıda kalmasın
                self._tell("waiting")
                time.sleep(2)
            self._tell("opening")
            exe = Path(sys.executable)
            old = swap(path, exe)
            try:
                subprocess.Popen([str(exe), FLAG], env=_clean_env(), cwd=exe.parent, close_fds=True)
            except OSError as e:
                back(old, exe)
                raise ModelError(DEAD) from e
            end = threading.Timer(10, os._exit, (0,))  # pencere kapanmazsa yeni sürüm sonsuza dek beklemesin
            end.daemon = True
            end.start()
            self.leave()
        except (ModelError, OSError) as e:
            self._tell("error", why=str(e) if isinstance(e, ModelError) else STUCK)
        finally:
            self.lock.release()
