"""Bilgisayarda çalışan ses modeli: Supertonic 3. Cevap metni bilgisayardan çıkmaz, ekran kartı gerekmez.

Hesaplama sırası Supertone'un örnek kodundandır (MIT, github.com/supertone-inc/supertonic). Model OpenRAIL-M lisanslıdır; uygulamayla
dağıtılmaz, kullanıcı isterse Hugging Face'ten iner.
"""
import contextlib
import ctypes
import hashlib
import json
import os
import re
import shutil
import threading
import time
import urllib.error
import urllib.request
from ctypes import wintypes
from pathlib import Path
from unicodedata import normalize

import numpy as np

from .steps import ModelError

TITLE = "Supertonic 3"
SOURCE = "https://huggingface.co/Supertone/supertonic-3/resolve/3cadd1ee6394adea1bd021217a0e650ede09a323/"  # sürüm sabittir: dosyalar habersiz değişmesin
FILES = {  # ad: (boyut, SHA-256)
    "onnx/duration_predictor.onnx": (3700147, "c3eb91414d5ff8a7a239b7fe9e34e7e2bf8a8140d8375ffb14718b1c639325db"),
    "onnx/text_encoder.onnx": (36416150, "c7befd5ea8c3119769e8a6c1486c4edc6a3bc8365c67621c881bbb774b9902ff"),
    "onnx/vector_estimator.onnx": (256534781, "883ac868ea0275ef0e991524dc64f16b3c0376efd7c320af6b53f5b780d7c61c"),
    "onnx/vocoder.onnx": (101424195, "085de76dd8e8d5836d6ca66826601f615939218f90e519f70ee8a36ed2a4c4ba"),
    "onnx/tts.json": (8253, None), "onnx/unicode_indexer.json": (277676, None),
    "voice_styles/F1.json": (292046, None), "voice_styles/F2.json": (292423, None), "voice_styles/F3.json": (290794, None), "voice_styles/F4.json": (291808, None), "voice_styles/F5.json": (291479, None),
    "voice_styles/M1.json": (291748, None), "voice_styles/M2.json": (292055, None), "voice_styles/M3.json": (290198, None), "voice_styles/M4.json": (291522, None), "voice_styles/M5.json": (291469, None),
}
TOTAL = sum(size for size, _ in FILES.values())
VOICES = [name[13:15] for name in FILES if name.startswith("voice")]  # F: kadın, M: erkek
STEPS, SPEED = 8, 1.05  # üreticinin önerdiği değerler
RATE = 44100
SLOW = 0.7  # üretim süresi / ses süresi; 1'e yaklaşınca ses geç başlar, cümle araları açılır
BROKEN = "Yerel ses modeli çalışmadı. Ayarlar'dan silip yeniden indir."
TERMS = "https://huggingface.co/Supertone/supertonic-3/blob/main/LICENSE"


def folder() -> Path:
    return Path(os.environ.get("LOCALAPPDATA", "")) / "Dexstant" / "supertonic-3"


def _whole(name) -> bool:
    try:
        return (folder() / name).stat().st_size == FILES[name][0]
    except OSError:
        return False


def installed() -> bool:
    return all(map(_whole, FILES))


def get(url: str, path: Path, size: int, digest: str | None, cancel: threading.Event, tell) -> bool:
    """Tek dosya indirir, doğrulayıp yerine koyar; tell(inen bayt). Yarıda kalan indirme kaldığı yerden sürer. İptal edilirse False."""
    part = path.with_name(path.name + ".part")
    path.parent.mkdir(parents=True, exist_ok=True)
    have = part.stat().st_size if part.exists() else 0
    if have > size:
        have = 0
    try:
        if have < size:
            req = urllib.request.Request(url, headers={"Range": f"bytes={have}-"} if have else {})
            with urllib.request.urlopen(req, timeout=30) as r:
                if have and r.status != 206:  # sunucu kaldığı yerden vermedi
                    have = 0
                with open(part, "ab" if have else "wb") as f:
                    while data := r.read(1 << 18):
                        if cancel.is_set():
                            return False
                        f.write(data)
                        have += len(data)
                        tell(have)
        if part.stat().st_size < size:
            raise ModelError("İndirme kesildi. Yeniden başlatırsan kaldığı yerden sürer.")
        with open(part, "rb") as f:
            good = part.stat().st_size == size and (not digest or hashlib.file_digest(f, "sha256").hexdigest() == digest)
        if not good:
            part.unlink()
            raise ModelError("İnen dosya bozuk çıktı. Yeniden indir.")
        os.replace(part, path)
    except (OSError, ValueError) as e:
        raise ModelError("İndirme kesildi. Yeniden başlatırsan kaldığı yerden sürer.") from e
    return True


def pull(progress, cancel: threading.Event) -> bool:
    """Modeli indirir; progress(0-100). İptal edilirse False."""
    base = folder()
    base.mkdir(parents=True, exist_ok=True)
    if shutil.disk_usage(base).free < TOTAL + 1e9:
        raise ModelError(f"Diskte yer yetmiyor. En az {TOTAL / 1e9 + 1:.1f} GB boş alan gerekiyor.")
    done, last = 0, -1

    def tell(have):
        nonlocal last
        pct = min(99, int((done + have) / TOTAL * 100))
        if pct > last:
            last = pct
            progress(pct)
    for name, (size, digest) in FILES.items():
        if not _whole(name) and not get(SOURCE + name, base / name, size, digest, cancel, tell):
            return False
        done += size
    return not cancel.is_set()


def remove():
    rest()
    shutil.rmtree(folder(), ignore_errors=True)


@contextlib.contextmanager
def full_speed():
    """Penceresi önde olmayan programı Windows verimlilik kipine alıyor: ölçüldü, ses 7 kat yavaş üretiliyor. Yalnızca üretirken kaldırılır."""
    def limit(mask):
        try:
            k = ctypes.windll.kernel32
            k.GetCurrentProcess.restype = ctypes.c_void_p
            k.SetProcessInformation(ctypes.c_void_p(k.GetCurrentProcess()), 4, ctypes.byref((wintypes.ULONG * 3)(1, mask, 0)), 12)  # ProcessPowerThrottling
        except (OSError, AttributeError):
            pass
    limit(1)
    try:
        yield
    finally:
        limit(0)  # karar yine Windows'un


_lock = threading.Lock()
_model = None


def awake():
    """Modeli belleğe alır (yaklaşık 1 sn); zaten oradaysa bir şey yapmaz."""
    global _model
    with _lock:
        if _model is None:
            _model = _Model(folder())
        return _model


def warm():
    """Dinleme açılınca önden yüklenir; olmazsa nedeni okurken söylenir."""
    try:
        with full_speed():
            awake()
    except Exception:
        pass


def slow() -> bool:
    """Bu bilgisayar sesi yetiştirebiliyor mu diye sessizce dener. Bir anlık yoğunluk yanıltmasın diye iki denemenin iyisine bakılır."""
    text, best = "Dosyanız masaüstüne kaydedildi, isterseniz şimdi açabilirim.", None
    try:
        with full_speed():
            model = awake()
            for _ in range(2):
                start = time.perf_counter()
                wave = model.speak(text, "tr", VOICES[0])
                took = (time.perf_counter() - start) / (len(wave) / RATE)
                best = took if best is None else min(best, took)
    except Exception as e:
        raise ModelError(BROKEN) from e
    return best > SLOW


def rest() -> bool:
    """Uzun süre kullanılmayınca belleği boşaltır."""
    global _model
    with _lock:
        had, _model = _model is not None, None
    return had


def stream(voice: str, text: str, language: str):
    """Sesi cümle cümle üretir: 44,1 kHz, 16 bit, tek kanal. İlk cümle hazır olunca okuma başlar."""
    try:
        with full_speed():
            model = awake()
        for i, part in enumerate(pieces(in_words(text) if language == "tr" else text)):
            with full_speed():
                wave = model.speak(part, language, voice if voice in VOICES else VOICES[0])
            if i:
                yield bytes(int(RATE * 0.2) * 2)
            yield (np.clip(wave, -1, 1) * 32767).astype(np.int16).tobytes()
    except ModelError:
        raise
    except Exception as e:  # eksik ya da bozuk dosya, yetmeyen bellek
        raise ModelError(BROKEN) from e


_ONES = ["", "bir", "iki", "üç", "dört", "beş", "altı", "yedi", "sekiz", "dokuz"]
_TENS = ["", "on", "yirmi", "otuz", "kırk", "elli", "altmış", "yetmiş", "seksen", "doksan"]


def number(n: int) -> str:
    """Türkçe okunuş: 1250 → bin iki yüz elli."""
    if not n:
        return "sıfır"
    out = []
    for size, name in ((10 ** 9, "milyar"), (10 ** 6, "milyon"), (1000, "bin")):
        if n >= size:
            out += ([] if size == 1000 and n // size == 1 else [number(n // size)]) + [name]
            n %= size
    if n >= 100:
        out += ([_ONES[n // 100]] if n >= 200 else []) + ["yüz"]
    return " ".join(filter(None, [*out, _TENS[n % 100 // 10], _ONES[n % 10]]))


_MONTHS = ["ocak", "şubat", "mart", "nisan", "mayıs", "haziran", "temmuz", "ağustos", "eylül", "ekim", "kasım", "aralık"]


def _digits(s: str) -> str:
    if len(s) > 1 and s[0] == "0" or len(s) > 9:  # telefon, kod: tek tek
        return " ".join(number(int(c)) for c in s)
    return number(int(s))


def in_words(text: str) -> str:
    """Model Türkçe rakamları bazen yanlış okuyor: tarih, saat, yüzde ve sayılar yazıya çevrilir."""
    text = re.sub(r"\b(\d{1,2})\.(0?[1-9]|1[0-2])\.(\d{4})\b", lambda m: f"{int(m[1])} {_MONTHS[int(m[2]) - 1]} {m[3]}", text)
    text = re.sub(r"\b([01]?\d|2[0-3]):([0-5]\d)\b", lambda m: str(int(m[1])) + (f" {m[2]}" if int(m[2]) else ""), text)
    text = re.sub(r"%\s?(?=\d)", "yüzde ", text)
    text = re.sub(r"(?<![\d.])\d{1,3}(?:\.\d{3})+(?!\.?\d)", lambda m: m[0].replace(".", ""), text)
    text = re.sub(r"(?<=\d),(?=\d)", " virgül ", text)
    text = re.sub(r"(?<=\d)\.(?=\d)", " nokta ", text)
    text = re.sub(r"(?<=[^\W\d_])(?=\d)|(?<=\d)(?=[^\W\d_])", " ", text)
    return re.sub(r"\d+", lambda m: _digits(m[0]), text)


def pieces(text: str, longest=220) -> list[str]:
    """Cümleler; ilki tek başına (ses çabuk başlasın), sonrakiler birleştirilerek."""
    out = []
    for s in re.split(r"(?<=[.!?…])\s+", text.strip()):
        if len(out) > 1 and len(out[-1]) + len(s) < longest:
            out[-1] += " " + s
        elif s:
            out.append(s)
    return out


class _Model:
    def __init__(self, base: Path):
        import onnxruntime as ort
        opts = ort.SessionOptions()
        opts.intra_op_num_threads = max(1, min(4, (os.cpu_count() or 4) // 2))  # ölçüldü: fazlası hızlandırmıyor
        opts.add_session_config_entry("session.intra_op.allow_spinning", "0")  # iş yokken işlemciyi meşgul etmesin
        self.duration, self.encoder, self.estimator, self.vocoder = (
            ort.InferenceSession(str(base / "onnx" / f"{n}.onnx"), opts, providers=["CPUExecutionProvider"]) for n in ("duration_predictor", "text_encoder", "vector_estimator", "vocoder"))
        cfg = json.loads((base / "onnx/tts.json").read_text(encoding="utf-8"))
        self.index = json.loads((base / "onnx/unicode_indexer.json").read_text(encoding="utf-8"))
        self.chunk = cfg["ae"]["base_chunk_size"] * cfg["ttl"]["chunk_compress_factor"]
        self.depth = cfg["ttl"]["latent_dim"] * cfg["ttl"]["chunk_compress_factor"]
        self.base, self.styles = base, {}

    def _style(self, voice):
        if voice not in self.styles:
            d = json.loads((self.base / f"voice_styles/{voice}.json").read_text(encoding="utf-8"))
            self.styles[voice] = [np.array(d[k]["data"], np.float32).reshape(d[k]["dims"]) for k in ("style_ttl", "style_dp")]
        return self.styles[voice]

    def _ids(self, text, language):
        text = normalize("NFKD", text).translate(str.maketrans({"–": "-", "‑": "-", "—": "-", "_": " ", "“": '"', "”": '"', "‘": "'", "’": "'", "´": "'", "`": "'", "[": " ", "]": " ", "|": " ", "/": " ", "#": " ", "…": "."}))
        text = " ".join(text.split())
        if not re.search(r"[.!?;:,'\")}]$", text):
            text += "."
        ids = [self.index[ord(c)] for c in f"<{language}>{text}</{language}>" if ord(c) < len(self.index)]
        return np.array([[i for i in ids if i >= 0]], np.int64)

    def speak(self, text, language, voice):
        ids, (ttl, dp) = self._ids(text, language), self._style(voice)
        mask = np.ones((1, 1, ids.shape[1]), np.float32)
        seconds = self.duration.run(None, {"text_ids": ids, "style_dp": dp, "text_mask": mask})[0] / SPEED
        meaning = self.encoder.run(None, {"text_ids": ids, "style_ttl": ttl, "text_mask": mask})[0]
        samples = int(seconds.max() * RATE)
        size = (samples + self.chunk - 1) // self.chunk
        x, shape = np.random.randn(1, self.depth, size).astype(np.float32), np.ones((1, 1, size), np.float32)
        for step in range(STEPS):
            x = self.estimator.run(None, {"noisy_latent": x, "text_emb": meaning, "style_ttl": ttl, "text_mask": mask, "latent_mask": shape,
                                          "current_step": np.array([step], np.float32), "total_step": np.array([STEPS], np.float32)})[0]
        return self.vocoder.run(None, {"latent": x})[0].reshape(-1)[:samples]
