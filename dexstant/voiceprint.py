"""Ses tanıma: duyulan sözü kayıtlı kişi mi söyledi? Her şey bu bilgisayarda hesaplanır.

Model 3D-Speaker CAM++ (Apache 2.0, github.com/modelscope/3D-Speaker); kullanıcı sesini tanıtırken bir kez iner. Ses kaydı saklanmaz, yalnızca
sesin sayısal izi durur. Bu bir kolaylıktır, kilit değildir: ses kaydı ya da iyi bir taklit yanıltabilir.
"""
import functools
import json
import os
import threading
from pathlib import Path

import numpy as np

from . import local_voice, store
from .listener import RATE

NAME = "campplus_zh_en_advanced.onnx"
SOURCE = "https://huggingface.co/csukuangfj/speaker-embedding-models/resolve/7829dca2f727a909e19d85983779c16db91a8f98/3dspeaker_speech_campplus_sv_zh_en_16k-common_advanced.onnx"  # sürüm sabit
SIZE, DIGEST = 28281165, "53cab20ba8f2eb2f6e2d89ecc18e88ef3222169b61b4419cbc13666744a4574b"
STEPS = 5  # tanıtırken okunan cümle
LONGEST = 6 * RATE  # daha uzununa bakmak sonucu değiştirmiyor
SECONDS, LIMITS = (0.4, 0.6, 0.8, 1.2, 1.6, 2.4), (0.24, 0.30, 0.33, 0.37, 0.40, 0.44)  # söz kısaldıkça benzerlik düşer; değerler gerçek Türkçe konuşmacılarla ölçüldü
SAME = 0.42  # tanıtılan cümleler birbirine en az bu kadar benzemeli


def model_file() -> Path:
    return Path(os.environ.get("LOCALAPPDATA", "")) / "Dexstant" / "ses-tanima" / NAME


def installed() -> bool:
    try:
        return model_file().stat().st_size == SIZE
    except OSError:
        return False


def pull(progress, cancel: threading.Event) -> bool:
    """Modeli indirir (28 MB); iptal edilirse False."""
    last = -1

    def tell(have):
        nonlocal last
        percent = min(99, have * 100 // SIZE)
        if percent > last:
            last = percent
            progress(percent)
    return installed() or local_voice.get(SOURCE, model_file(), SIZE, DIGEST, cancel, tell)


# --- sesin sayısal izi ---

@functools.cache
def _bank():
    """Kaldi'nin 80 kanallı mel süzgeci ve penceresi: model bununla eğitildi."""
    mel = lambda f: 1127 * np.log(1 + f / 700)
    edges = np.linspace(mel(20.0), mel(RATE / 2), 82)
    at = mel(np.arange(256) * RATE / 512)[:, None]
    low, mid, high = edges[:-2], edges[1:-1], edges[2:]
    bank = np.maximum(0, np.minimum((at - low) / (mid - low), (high - at) / (high - mid)))
    return bank, (0.5 - 0.5 * np.cos(2 * np.pi * np.arange(400) / 399)) ** 0.85


def features(pcm: np.ndarray) -> np.ndarray:
    bank, window = _bank()
    x = pcm.astype(np.float64) / 32768
    x = x[np.arange(400) + 160 * np.arange(1 + (len(x) - 400) // 160)[:, None]]
    x = x - x.mean(1, keepdims=True)
    x = np.concatenate([x[:, :1] * 0.03, x[:, 1:] - 0.97 * x[:, :-1]], 1) * window
    power = np.abs(np.fft.rfft(x, 512)[:, :256]) ** 2
    out = np.log(np.maximum(power @ bank, np.finfo(np.float32).eps))
    return (out - out.mean(0)).astype(np.float32)


_lock = threading.Lock()
_session = None


def awake():
    """Modeli belleğe alır; zaten oradaysa bir şey yapmaz."""
    global _session
    with _lock:
        if _session is None:
            import onnxruntime as ort
            opts = ort.SessionOptions()
            opts.intra_op_num_threads = 2
            opts.add_session_config_entry("session.intra_op.allow_spinning", "0")
            _session = ort.InferenceSession(str(model_file()), opts, providers=["CPUExecutionProvider"])
        return _session


def rest() -> bool:
    global _session
    with _lock:
        had, _session = _session is not None, None
    return had


def _unit(v):
    return v / (np.linalg.norm(v) or 1)


def trace(voice: np.ndarray) -> np.ndarray:
    """Sesin izi: aynı kişinin sözleri birbirine yakın düşer."""
    voice = voice[:LONGEST]
    if len(voice) < RATE // 2:
        voice = np.resize(voice, RATE // 2)
    with local_voice.full_speed():
        return _unit(awake().run(None, {"x": features(voice)[None]})[0][0])


# --- kayıtlı kişi ---

def _file() -> Path:
    return Path(os.environ["APPDATA"]) / "Dexstant" / "ses_izi.json"


def load() -> dict | None:
    """Kayıtlı ses: mark (iz), ease (bu kişi için eşik payı), mic. Yoksa ya da bozuksa None."""
    try:
        d = json.loads(_file().read_text(encoding="utf-8"))
        mark = np.array(d["mark"], np.float32)
        if d["model"] == NAME and mark.shape == (192,) and np.isfinite(mark).all() and mark.any():
            return {"mark": _unit(mark), "ease": min(0.08, max(-0.08, float(d["ease"]))), "mic": d.get("mic")}
    except (OSError, ValueError, KeyError, TypeError):
        pass
    return None


def forget():
    _file().unlink(missing_ok=True)


def limit(samples: int, ease=0.0) -> float:
    """ease artıysa eşik iner; eksiyse yükselir, ama kısa sözde yükseltilmez."""
    seconds = samples / RATE
    return float(np.interp(seconds, SECONDS, LIMITS)) - (ease if ease > 0 else ease * float(np.interp(seconds, (0.8, 1.2), (0, 1))))


def same(voice: np.ndarray, person: dict) -> bool:
    return float(trace(voice) @ person["mark"]) >= limit(len(voice), person["ease"])


class Enrolment:
    """Kişinin sesini tanıtması. Uygun olmayan kayıt alınmaz, nedeni döner: "short", "quiet", "different", "restart"."""

    def __init__(self):
        self.voices, self.traces, self.odd = [], [], 0

    @property
    def done(self) -> bool:
        return len(self.traces) >= STEPS

    def add(self, voice: np.ndarray) -> str:
        if len(voice) < 1.5 * RATE:
            return "short"
        if np.sqrt(np.mean((voice / 32768.0) ** 2)) < 0.004:
            return "quiet"
        new = trace(voice)
        if self.traces and float(new @ _unit(np.mean(self.traces, 0))) < SAME:
            self.odd += 1
            if self.odd < 2:
                return "different"
            self.__init__()  # belki de ilk cümleyi başkası okudu: baştan alınır
            return "restart"
        self.odd = 0
        self.voices.append(voice)
        self.traces.append(new)
        return ""

    def save(self, mic=None):
        """Eşiği bu kişinin kendi sesine göre ayarlar: kısa parçaları kendi izine az benziyorsa iner, çok benziyorsa yükselir."""
        gaps = []
        for i, voice in enumerate(self.voices):
            others = _unit(np.mean(self.traces[:i] + self.traces[i + 1:], 0))
            for size in (RATE * 4 // 5, RATE * 8 // 5):
                for start in range(0, min(len(voice), LONGEST) - size, size):
                    gaps.append(float(trace(voice[start:start + size]) @ others) - limit(size))
        spare = float(np.quantile(gaps, 0.05)) if gaps else 0.1
        ease = min(0.08, max(0.0, 0.03 - spare)) - min(0.08, max(0.0, (spare - 0.1) / 2))
        store.write(_file(), json.dumps({"model": NAME, "mark": [round(float(v), 6) for v in _unit(np.mean(self.traces, 0))], "ease": round(ease, 3), "mic": mic}))
