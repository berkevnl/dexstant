"""Ollama ile bilgisayarda çalışan modeller: donanıma göre öneri, indirme ve kullanma."""
import ctypes
import functools
import json
import os
import shutil
import socket
import subprocess
import threading
import urllib.error
import urllib.request
from pathlib import Path

from .api_models import ApiModel
from .steps import SCHEMA, ModelError

# Ollama şemayı yalnızca cevabın biçimi için kullanır, modele göstermez; küçük modele örnek de gerekir
_step = lambda action, id=None, text=None, name=None, then=(): json.dumps({"action": action, "id": id, "points": None, "name": name, "folder": None, "text": text, "color": None, "then": list(then)}, ensure_ascii=False)
GUIDE = ("\n\nCevabın yalnızca şu şemaya uyan tek bir JSON nesnesi olsun, başka hiçbir şey yazma:\n" + json.dumps(SCHEMA, ensure_ascii=False)
         + "\n\nÖrnekler:\nHedef: Spotify'ı aç (Başlat'a tıklama) → " + _step("open_app", text="Spotify", then=[{"action": "done", "id": None, "text": "Spotify açıldı."}])
         + "\nHedef: Not Defteri'ni aç ve merhaba yaz, Yapılanlar: (henüz yok) → " + _step("open_app", text="Not Defteri")
         + "\nAynı hedef, Yapılanlar: open_app, tamam; ekranda [2] Edit \"Metin düzenleyici\" → " + _step("type_text", 2, "merhaba", then=[{"action": "done", "id": None, "text": "Yazıldı."}])
         + "\nHedef: Belgelerime liste.txt oluştur, içine elma yaz → " + json.dumps({"action": "create_file", "id": None, "points": None, "name": "liste.txt", "folder": "documents", "text": "elma", "color": None, "then": []}, ensure_ascii=False)
         + "\nHedef: Kaydet'e bas, ekranda [7] Button \"Kaydet\" → " + _step("click", 7)
         + "\nHedef: İstenen şey öğe listesinde yok → " + _step("look")
         + "\nHedef: Türkiye'nin başkenti neresi? → " + _step("done", text="Ankara.")
         + "\nYapılanlar'da tamam yazan adımı yineleme. Hedefteki her şey yapıldıysa done seç.")

URL = "http://127.0.0.1:11434"
DOWNLOAD_PAGE = "https://ollama.com/download/windows"
CATALOG = [  # ad, başlık, indirme boyutu (GB, ollama.com)
    ("qwen3.5:2b", "Qwen 3.5 2B", 2.7),
    ("qwen3.5:4b", "Qwen 3.5 4B", 3.3),
    ("qwen3.5:9b", "Qwen 3.5 9B", 6.6),
    ("qwen3.5:27b", "Qwen 3.5 27B", 17.0),
]
OVERHEAD = 1.0  # bağlam belleği, GB
SPEECH = 1.5  # aynı ekran kartındaki konuşma modeline ayrılan pay, GB


@functools.lru_cache(maxsize=1)
def hardware() -> dict:
    """{'gpu': ad | None, 'vram': GB, 'ram': GB}. Yalnızca NVIDIA ekran kartını tanır."""
    class Mem(ctypes.Structure):
        _fields_ = [("length", ctypes.c_ulong), ("load", ctypes.c_ulong), ("total", ctypes.c_ulonglong)] + [(f"x{i}", ctypes.c_ulonglong) for i in range(6)]
    m = Mem(length=ctypes.sizeof(Mem))
    ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(m))
    gpu, vram = None, 0.0
    try:
        out = subprocess.run(["nvidia-smi", "--query-gpu=name,memory.total", "--format=csv,noheader,nounits"], capture_output=True, text=True, encoding="utf-8", errors="replace",
                             timeout=5, creationflags=subprocess.CREATE_NO_WINDOW).stdout
        for line in out.splitlines():
            name, mib = line.rsplit(",", 1)
            if float(mib) / 1024 > vram:
                gpu, vram = name.strip(), float(mib) / 1024
    except (OSError, ValueError, subprocess.TimeoutExpired):
        pass
    return {"gpu": gpu, "vram": round(vram, 1), "ram": round(m.total / 2**30, 1)}


def rate(hw: dict) -> dict[str, str]:
    """Her model için 'önerilen', 'uygun', 'yavaş' ya da 'büyük'. En çok bir öneri çıkar."""
    out = {}
    for id, _, size in CATALOG:
        need = size + OVERHEAD
        if need <= hw["vram"] - SPEECH:
            out[id] = "uygun"
        elif need <= hw["ram"] * 0.5:
            out[id] = "yavaş"
        else:
            out[id] = "büyük"
    fast = [i for i in out if out[i] == "uygun"]
    slow = [i for i in out if out[i] == "yavaş"]
    if fast:
        out[fast[-1]] = "önerilen"  # karta sığan en yeteneklisi
    elif slow:
        out[slow[0]] = "önerilen"  # ekran kartı yetmiyorsa en hafifi
    return out


def _get(path, timeout=1.5):
    with urllib.request.urlopen(URL + path, timeout=timeout) as r:
        return json.load(r)


def installed() -> list[str] | None:
    """İndirilmiş modeller; Ollama çalışmıyorsa None."""
    try:  # kapalı porta Windows ~2 sn uğraşır; önce kısa bir yoklama
        socket.create_connection(("127.0.0.1", 11434), timeout=0.2).close()
        return [m["name"] for m in _get("/api/tags")["models"]]
    except (OSError, ValueError, KeyError):
        return None


def exe() -> str | None:
    default = Path(os.environ.get("LOCALAPPDATA", "")) / "Programs/Ollama/ollama.exe"
    return shutil.which("ollama") or (str(default) if default.exists() else None)


def ensure_running(wait=15) -> bool:
    if installed() is not None:
        return True
    path = exe()
    if not path:
        return False
    subprocess.Popen([path, "serve"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, creationflags=subprocess.CREATE_NO_WINDOW)
    pause = threading.Event()
    for _ in range(wait * 2):
        pause.wait(0.5)
        if installed() is not None:
            return True
    return False


def options() -> dict:
    """Seçim ekranının ihtiyaç duyduğu her şey."""
    hw = hardware()
    ratings, have = rate(hw), installed()
    return {"hardware": hw, "ollama": have is not None or exe() is not None,
            "models": [{"id": id, "title": title, "size": size, "rating": ratings[id], "installed": id in (have or [])} for id, title, size in CATALOG]}


def title_of(model: str | None) -> str:
    return next((t for id, t, _ in CATALOG if id == model), model or "Yerel model")


def pull(model: str, progress, cancel: threading.Event):
    """Modeli indirir; progress(0-100). Yarıda kalan indirme sonra kaldığı yerden sürer."""
    size = next((s for id, _, s in CATALOG if id == model), None)
    if size is None:
        raise ModelError("Bu model listede yok.")
    store = Path(os.environ.get("OLLAMA_MODELS") or Path.home() / ".ollama")
    while not store.exists():
        store = store.parent
    if shutil.disk_usage(store).free / 1e9 < size + 2:
        raise ModelError(f"Diskte yer yetmiyor. En az {size + 2:.0f} GB boş alan gerekiyor.")
    if not ensure_running():
        raise ModelError("Ollama çalışmıyor. Ollama'yı açıp yeniden dene.")
    req = urllib.request.Request(URL + "/api/pull", json.dumps({"model": model}).encode(), {"Content-Type": "application/json"})
    layers, last, done = {}, -1, False
    try:
        with urllib.request.urlopen(req, timeout=60) as r:
            for line in r:
                if cancel.is_set():
                    return False
                d = json.loads(line)
                if "error" in d:
                    raise ModelError(f"İndirilemedi: {d['error'][:200]}")
                done = done or d.get("status") == "success"
                if d.get("total"):
                    layers[d["digest"]] = d.get("completed", 0)
                    pct = min(99, int(sum(layers.values()) / (size * 1e9) * 100))
                    if pct > last:
                        last = pct
                        progress(pct)
    except (OSError, ValueError) as e:
        raise ModelError("İndirme kesildi. Yeniden başlatırsan kaldığı yerden sürer.") from e
    if not done:
        raise ModelError("İndirme tamamlanmadı. Yeniden başlatırsan kaldığı yerden sürer.")
    return True


class OllamaModel(ApiModel):
    default_model = "qwen3.5:4b"
    scale = 1000
    watches = False  # görüntü işlemek ev bilgisayarında yavaş; gerekince look ile bakar
    timeout = 180  # ilk istekte model belleğe yüklenir

    def __init__(self, model=None, cancel=None, **kw):
        super().__init__("", model, cancel, **kw)

    def warm_up(self):
        if not ensure_running():
            raise ModelError("Ollama çalışmıyor. Ollama'yı aç ya da başka bir model seç.")

    def request(self, system, user):
        return URL + "/api/chat", {}, {
            "model": self.model, "messages": [{"role": "system", "content": system + GUIDE}, {"role": "user", "content": user}], "format": SCHEMA,
            "stream": False, "think": False, "keep_alive": "30m", "options": {"num_ctx": 12288, "temperature": 0, "num_predict": 400}}

    def _wait(self, url, headers, body, timeout):
        try:
            return super()._wait(url, headers, body, timeout)
        except ModelError as e:
            if e.code == 404:
                raise ModelError("Bu yerel model bilgisayarında yok. Ayarlar > Modeller bölümünden indir.", 404) from e
            if e.code or installed() is not None:
                raise
        self.warm_up()  # Ollama kapanmış: yeniden açılır, istek bir kez daha gönderilir
        return super()._wait(url, headers, body, timeout)

    def add_image(self, body, b64, careful=True):
        body["messages"][1]["images"] = [b64]
        body["options"]["num_predict"] = 2000  # uzun sürükleme yolları sığsın

    def read(self, data):
        return data["message"]["content"]
