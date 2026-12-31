"""Sesi yazıya çevirir (faster-whisper)."""
import os
import threading
from pathlib import Path

import numpy as np

from . import dil, fast_voice, gpu
from . import textfilter
from .textfilter import accept, after_wake, likelier


def _add_cuda_dlls():
    for d in gpu.libs():
        if str(d) not in os.environ["PATH"].split(os.pathsep):
            os.add_dll_directory(str(d))
            os.environ["PATH"] = f"{d}{os.pathsep}{os.environ['PATH']}"


WAKE_HINT = {"tr": "{0}, saat kaç?", "en": "{0}, what time is it?", "es": "{0}, ¿qué hora es?", "fr": "{0}, quelle heure est-il ?", "de": "{0}, wie spät ist es?", "pt": "{0}, que horas são?"}  # yalnızca söz yazılırsa Whisper onu söylenmiş sayıp atlıyor


HINT = {"tr": "Sesi kıs, sesi aç, şarkı çal, durdur, kapat, sil, Spotify, YouTube, WhatsApp, Chrome, Discord."}  # ölçülen dil: 22 komutta 12 yerine 15 doğru
SHORT = 5 * 16000  # yalnızca komut uzunluğundaki sözlerde bakılır


LARGE = "large-v3-turbo"  # ekran kartında; işlemcide "small"


def has_large() -> bool:
    return _local(LARGE) != LARGE


def _local(name: str) -> str:
    """İnmiş modelin klasörü; açılışta internete sorulup beklenmez. İnmemişse adı döner, o zaman indirilir."""
    from faster_whisper.utils import download_model
    if name == LARGE and (ours := gpu.model()):
        return ours
    try:
        path = download_model(name, local_files_only=True)
        return path if (Path(path) / "model.bin").is_file() else name
    except Exception:
        return name


class Transcriber:
    resting = False  # model bellekten bırakıldı; gerekince kendiliğinden geri yüklenir

    def __init__(self):
        _add_cuda_dlls()
        self.lock = threading.Lock()
        self._open()

    def _open(self):
        from faster_whisper import WhisperModel
        try:
            source = _local(LARGE)
            if not gpu.usable(source != LARGE):  # önce bakılır: kitaplık, kart olmasa da büyük modeli indirmeye başlıyor
                raise RuntimeError("ekran kartı kullanılamıyor")
            self.model = self._quick(source, WhisperModel) or WhisperModel(source, device="cuda", compute_type="int8_float16")
            self.device = "cuda"
            self._raw(np.zeros(16000, np.float32))  # eksik CUDA dosyası ancak ilk çalışmada anlaşılır
            threading.Thread(target=lambda: fast_voice.make(_local(LARGE)), daemon=True).start()  # sonraki açılışlar için
        except (RuntimeError, ValueError, OSError):
            self.model = WhisperModel(_local("small"), device="cpu", compute_type="int8")
            self.device = "cpu"
            self._raw(np.zeros(16000, np.float32))

    @staticmethod
    def _quick(source, load):
        """Önceden hazırlanmış kopya; yoksa ya da bozuksa None."""
        folder = fast_voice.ready(source)
        if not folder:
            return None
        try:
            return load(folder, device="cuda", compute_type="int8_float16")
        except Exception:
            fast_voice.drop(source)
            return None

    def rest(self):
        """Uzun süre kullanılmayan modeli bırakır: yaklaşık 0,9 GB ekran kartı belleği ve bir o kadar RAM payı boşalır."""
        with self.lock:
            if not self.resting:
                self.model.model.unload_model()
                self.resting = True

    def awake(self):
        """Bırakılmış modeli geri yükler (1-3 sn)."""
        with self.lock:
            self._load()

    def _load(self):
        if not self.resting:
            return
        try:
            self.model.model.load_model()
            self.resting = False
        except (RuntimeError, ValueError, OSError):  # o arada başka program ekran kartını doldurmuş olabilir
            self.resting = False
            self._open()

    def _raw(self, audio, hint=None):
        self._load()
        segments, _ = self.model.transcribe(audio, hotwords=hint, max_new_tokens=120, language=dil.current, beam_size=1, temperature=0.0,
                                            condition_on_previous_text=False, without_timestamps=True)
        return list(segments)

    def wake(self, pcm: np.ndarray) -> str | None:
        """"Hey Dexstant" ile başlayan sözün gerisi; başlamıyorsa None. Önce yalnızca başına bakar, uzun konuşmalar boşuna çevrilmez."""
        self.heard = ""
        if not textfilter.wake_phrase:
            return None
        audio = pcm.astype(np.float32) / 32768
        for part in (audio[:32000], audio):
            with self.lock:
                self.heard = " ".join(s.text.strip() for s in self._raw(part, WAKE_HINT[dil.current].format(textfilter.wake_phrase)))
            rest = after_wake(self.heard)
            if rest is None or len(audio) <= 32000:
                return rest
        return rest

    def __call__(self, pcm: np.ndarray) -> str | None:
        audio = pcm.astype(np.float32) / 32768
        text = self._read(audio)
        hint = HINT.get(dil.current)
        if text and hint and len(audio) <= SHORT and self.device == "cuda":  # işlemcide ikinci çeviri bekletir
            text = likelier(text, self._read(audio, hint) or "")
        return text

    def _read(self, audio, hint=None) -> str | None:
        with self.lock:
            segs = self._raw(audio, hint)
        if not segs:
            return None
        return accept(" ".join(s.text.strip() for s in segs), max(s.no_speech_prob for s in segs), min(s.avg_logprob for s in segs))
