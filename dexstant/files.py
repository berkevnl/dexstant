"""Dosya işleri: imleç, ekran görüntüsü ve model olmadan, doğrudan Windows üzerinden.

Yalnızca kullanıcının bilinen klasörlerindeki dosyalara dokunur. Silinen Geri Dönüşüm Kutusu'na gider, hiçbir şeyin üstüne yazılmaz.
"""
import ctypes
import datetime
import os
import re
import shutil
import uuid
from ctypes import wintypes
from pathlib import Path

from . import dil
from .textfilter import lower_tr

PLACES = {
    "desktop": "B4BFCC3A-DB2C-424C-B029-7FE99A87C641", "downloads": "374DE290-123F-4565-9164-39C4925E467B",
    "documents": "FDD39AD0-238F-46AF-ADB4-6C85480369C7", "pictures": "33E28130-4E1E-4676-835A-98395C3BC3BB",
    "music": "4BD8D571-6D19-48D3-BE97-422220080E43", "videos": "18989B1D-99B5-455B-841C-AB7C74E4DDFC",
}
TITLES = {"desktop": "Masaüstü", "downloads": "İndirilenler", "documents": "Belgeler", "pictures": "Resimler", "music": "Müzik", "videos": "Videolar"}
_PUBLIC_DESKTOP = "C4AA340D-F20F-4863-AFEF-F87EF2E6BA25"
_PROGRAMS = {".exe", ".bat", ".cmd", ".com", ".ps1", ".vbs", ".js", ".scr", ".msi", ".lnk", ".url", ".reg", ".hta"}


class FileProblem(ValueError):
    """Kullanıcıya olduğu gibi söylenebilecek sorun."""


class NotFound(FileProblem):
    def __init__(self, name):
        super().__init__(f"{name} adında bir dosya bulamadım.")


def _known_folder(guid: str) -> Path:
    out = ctypes.c_wchar_p()
    if ctypes.windll.shell32.SHGetKnownFolderPath(ctypes.c_char_p(uuid.UUID(guid).bytes_le), 0, None, ctypes.byref(out)):
        raise OSError("klasör bulunamadı")
    try:
        return Path(out.value)
    finally:
        ctypes.windll.ole32.CoTaskMemFree(out)


def place_path(place: str) -> Path:
    """OneDrive'a taşınmış olsa da doğru klasör."""
    return _known_folder(PLACES[place])


def public_desktop() -> Path:
    """Masaüstünde bütün kullanıcılara görünen kısayollar; yalnızca açmak için bakılır."""
    return _known_folder(_PUBLIC_DESKTOP)


def clean_name(name: str) -> str:
    name = re.sub(r'[<>:"/\\|?*\x00-\x1f“”]', "", name).strip(" .'")[:120]
    if not name:
        raise ValueError("dosya adı yok")
    if re.fullmatch(r"(con|prn|aux|nul|com\d|lpt\d)", name.split(".")[0], re.I):
        raise ValueError("bu ad Windows'ta kullanılamaz")
    return name


def _plain(name: str) -> str:
    """Söylenişte fark etmeyen ayrıntılar atılmış ad: "Ders_Notları.pdf" = "ders notları pdf"."""
    return re.sub(r"[\s_\-.,'\"“”()]+", "", lower_tr(name)).replace("ı", "i")


def _forms(name: str) -> list[str]:
    """'selam.txt'yi', 'kitabı' → ek atılmış biçimler; en olası ilk sırada."""
    name = name.strip(" \"“”'")
    bare = re.sub(r"(?:'\w{1,5}| [yn]?[ıiuü])$", "", name)
    out = [name, bare]
    if bare == name and "." not in name:
        for suffix in (r"[yn][ıiuü]$", r"[ıiuü]$"):
            cut = re.sub(suffix, "", name)
            if cut != name and len(cut) >= 3:
                out.append(cut)
                if cut[-1] in "bcdğ":
                    out.append(cut[:-1] + dict(b="p", c="ç", d="t", ğ="k")[cut[-1]])
    return list(dict.fromkeys(f for f in out if _plain(f)))


def _entries(folder: Path) -> list[Path]:
    try:
        return [Path(e.path) for e in os.scandir(folder) if not e.stat(follow_symlinks=False).st_file_attributes & 6]  # gizli ve sistem dosyaları hariç
    except OSError:
        return []


class _FileOp(ctypes.Structure):
    _fields_ = [("hwnd", wintypes.HWND), ("func", wintypes.UINT), ("source", ctypes.c_wchar_p), ("target", ctypes.c_wchar_p), ("flags", ctypes.c_ushort),
                ("aborted", wintypes.BOOL), ("map", ctypes.c_void_p), ("title", ctypes.c_wchar_p)]


def recycle(path: Path):
    """Geri Dönüşüm Kutusu'na taşır. Kutuya sığmayacaksa Windows kendisi sorar, sessizce kalıcı silinmez."""
    op = _FileOp(func=3, source=str(path) + "\0", flags=0x40 | 0x10 | 0x4 | 0x400 | 0x4000)
    code = ctypes.windll.shell32.SHFileOperationW(ctypes.byref(op))
    if code or op.aborted or path.exists():
        raise FileProblem(f"{path.name} silinemedi. Başka bir programda açık olabilir.")


def restore(path: Path):
    """Geri Dönüşüm Kutusu'ndan eski yerine getirir."""
    import comtypes
    import comtypes.client
    try:
        comtypes.CoInitialize()
    except OSError:
        pass
    trash = comtypes.client.CreateObject("Shell.Application", dynamic=True).NameSpace(10)
    items = trash.Items()
    found = [i for i in (items.Item(n) for n in range(items.Count)) if i.Name in (path.name, path.stem) and trash.GetDetailsOf(i, 1).replace("\u200e", "").lower() == str(path.parent).lower()]
    if path.exists() or not found:
        raise FileProblem(f"{path.name} geri getirilemedi. Geri Dönüşüm Kutusu'na bak.")
    max(found, key=lambda i: str(i.ExtendedProperty("System.Recycle.DateDeleted"))).InvokeVerb("undelete")
    if not path.exists():
        raise FileProblem(f"{path.name} geri getirilemedi. Geri Dönüşüm Kutusu'na bak.")


class Files:
    def __init__(self):
        self.last: Path | None = None  # en son dokunulan dosya: "onu sil"
        self._undo = None
        self.touched = self.fresh = False  # bu komutta, bir önceki komutta dosyaya dokunuldu mu

    # --- bulma ---

    def find(self, name: str, place: str = "", what: str = "", opening=False) -> Path:
        """Adı tam tutan tek dosya ya da klasör. Hiç yoksa NotFound, birden çoksa FileProblem."""
        folders = [place_path(p) for p in ([place] if place else PLACES)]
        if opening and place in ("", "desktop"):
            folders.append(public_desktop())
        pool = [p for f in folders for p in _entries(f) if what != "folder" or p.is_dir()]
        if what == "file":
            pool = [p for p in pool if not p.is_dir()]
        for form in _forms(name):
            want = _plain(form)
            hits = [p for p in pool if _plain(p.name) == want] or [p for p in pool if _plain(p.stem) == want]
            if len(hits) == 1:
                return hits[0]
            if hits:
                same = len({p.name for p in hits}) < len(hits)
                shown = ", ".join(f"{p.name} ({self._place_of(p)})" if same else p.name for p in hits[:5])
                raise FileProblem(f"Birden çok eşleşme var: {shown}. Hangisi olduğunu tam adıyla söyle.")
        raise NotFound(name)

    @staticmethod
    def _place_of(path: Path) -> str:
        return next((dil.say(TITLES[p]) for p in PLACES if place_path(p) == path.parent), path.parent.name)

    def listing(self, text: str, limit=60) -> str:
        """Modelin adı ekrana bakmadan bulabilmesi için sözü geçen klasörün içindekiler, en yeni önce."""
        low = lower_tr(text)
        named = [p for p, words in {"desktop": "masa ?üst|desktop|escritorio|bureau|área de trabalho", "downloads": "indir|download|descarga|télécharg", "documents": "belge|doküman|document|dokument", "pictures": "resim|foto|görsel|picture|photo|imagen|images|bilder",
                                    "music": "müzik|music|música|musique|musik", "videos": "video|vídeo|vidéo"}.items() if re.search(rf"\b(?:{words})", low)] or ["desktop"]
        out = []
        for place in named[:2]:
            when = lambda p: p.stat().st_mtime
            items = sorted(_entries(place_path(place)), key=when, reverse=True)
            out.append(f"{TITLES[place]} ({place}) içindekiler, en yeni önce: " + ("; ".join(
                f"{p.name}{' (klasör)' if p.is_dir() else ''} {datetime.datetime.fromtimestamp(when(p)):%d.%m.%Y %H:%M}" for p in items[:limit]) or "(boş)"))
        return "\n".join(out)

    # --- işler: her biri kullanıcıya söylenecek sözü döndürür ---

    def _done(self, path, undo, text) -> str:
        self.last, self._undo, self.touched = path, undo, True
        return text

    def delete(self, path: Path) -> str:
        recycle(path)
        return self._done(None, lambda: self._back(path), f"{path.name} Geri Dönüşüm Kutusu'na taşındı.")

    def _back(self, path):
        restore(path)
        self.last = path

    def open(self, path: Path) -> str:
        os.startfile(path)
        return self._done(path, None, f"{path.name} açılıyor.")

    def made(self, path: Path) -> str:
        """Az önce oluşturulan dosyayı hatırlar."""
        return self._done(path, lambda: recycle(path), f"{path.name} oluşturuldu.")

    def create_folder(self, name: str, place: str = "") -> str:
        path = place_path(place or "desktop") / clean_name(name)
        try:
            path.mkdir()
        except FileExistsError:
            raise FileProblem(f"{path.name} zaten var.") from None
        return self.made(path)

    @staticmethod
    def free_name(base: str, place: str, ext="") -> str:
        """Windows'taki gibi: "Yeni klasör", doluysa "Yeni klasör (2)"."""
        there = {lower_tr(p.name) for p in place_path(place or "desktop").iterdir()}
        return next(n for i in range(1, 10000) if lower_tr(n := (base if i == 1 else f"{base} ({i})") + ext) not in there)

    @staticmethod
    def latest(place: str) -> Path:
        """Klasördeki en yeni dosya; yarım inmiş olanlar sayılmaz."""
        pool = [p for p in _entries(place_path(place)) if p.is_file() and p.suffix.lower() not in (".crdownload", ".part", ".tmp", ".partial")]
        if not pool:
            raise FileProblem("İndirilenler klasöründe dosya yok.")
        return max(pool, key=lambda p: max(p.stat().st_mtime, p.stat().st_ctime))

    @staticmethod
    def is_program(path: Path) -> bool:
        return path.suffix.lower() in _PROGRAMS

    def rename(self, path: Path, new: str) -> str:
        new = clean_name(new)
        if not path.is_dir() and (not re.search(r"\.\w{1,5}$", new) or Path(new).suffix.lower() in _PROGRAMS):
            new += path.suffix  # uzantı söylenmediyse aynı kalır
        target = path.with_name(new)
        if target.exists() and lower_tr(target.name) != lower_tr(path.name):
            raise FileProblem(f"{new} zaten var, üstüne yazılmadı.")
        path.rename(target)

        def undo():
            target.rename(path)
            self.last = path
        return self._done(target, undo, f"{path.name} artık {new}.")

    def send(self, path: Path, folder: Path, copy=False) -> str:
        target = folder / path.name
        if target.exists():
            raise FileProblem(f"{path.name} orada zaten var, üstüne yazılmadı.")
        if path.is_dir() and folder.is_relative_to(path):
            raise FileProblem("Klasör kendi içine taşınamaz.")
        if copy:
            (shutil.copytree if path.is_dir() else shutil.copy2)(path, target)
            return self._done(target, lambda: recycle(target), f"{path.name} kopyalandı.")
        shutil.move(path, target)

        def undo():
            shutil.move(target, path)
            self.last = path
        return self._done(target, undo, f"{path.name} taşındı.")

    def undo(self) -> str:
        undo, self._undo = self._undo, None
        undo()
        self.touched = True
        return "Geri alındı."

    can_undo = property(lambda self: self._undo is not None)

    # --- modelin adımları ---

    def step(self, action: str, name: str, folder: str, text: str) -> str:
        folder = folder if folder in PLACES else ""
        if action == "create_folder":
            return self.create_folder(name, folder)
        path = self.find(name, folder, opening=action == "open_file")
        if action == "delete_file":
            return self.delete(path)
        if action == "open_file":
            return self.open(path)
        if action == "rename_file":
            return self.rename(path, text)
        return self.send(path, place_path(text) if text in PLACES else self.find(text, what="folder"), copy=action == "copy_file")
