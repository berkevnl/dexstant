"""Sesi sözlere ayırır ve sözün komut mu, yoksa yalnızca kulak misafirliği mi olduğunu söyler."""
import math
from collections import deque
from dataclasses import dataclass

import numpy as np

RATE = 16000
FRAME = 1280  # 80 ms


@dataclass
class ListenerConfig:
    speech_threshold: float = 0.5
    min_speech_frames: int = 3  # daha kısa sesler (klavye, öksürük) söz sayılmaz
    end_silence: float = 0.7
    draft_silence: float = 0.3  # söz büyük olasılıkla bitti: yazıya çevirmeye başlanır, konuşma sürerse o çeviri atılır
    start_timeout: float = 5.0
    max_seconds: float = 15.0


class Woke: ...
class Timeout: ...


@dataclass
class Utterance:
    """Dinlerken söylenen söz: komut ya da onay cevabı."""
    audio: np.ndarray
    drafted: bool = False  # son Draft bu sözün tamamını içeriyor
    voice: np.ndarray | None = None  # yalnızca konuşulan kısımlar; kimin konuştuğuna bunlardan bakılır


@dataclass
class Draft:
    """Söz sürüyor olabilir ama kısa bir sessizlik oldu; şu ana kadarki ses."""
    audio: np.ndarray


@dataclass
class Overheard:
    """Dinlemezken duyulan söz: yalnızca "Hey Dexstant" ile başlıyorsa işe yarar."""
    audio: np.ndarray
    voice: np.ndarray | None = None


class Listener:
    def __init__(self, cfg: ListenerConfig):
        self.cfg = cfg
        self.busy = False
        self.patient = False  # sürekli dinleme: sessizlik uzasa da bırakmaz
        self._reset()

    def _reset(self):
        self.recording = False
        self._speech = 0
        self._silence = 0
        self._waited = 0
        self._started = False
        self._frames = deque(maxlen=6)  # sözün başı kesilmesin
        self._voiced = deque(maxlen=6)  # her karede konuşma var mı

    def _draft_at(self) -> int:
        return math.ceil(self.cfg.draft_silence * RATE / FRAME)

    def set_busy(self, busy: bool):
        self.busy = busy
        self._reset()

    def listen_now(self, patient=False):
        """Baştan başlayıp sıradaki sözü dinler."""
        self._reset()
        self.patient = patient
        self.recording = True

    def woke(self, patient=True):
        """"Hey Dexstant" duyuldu. O sırada başlamış söz varsa başı kaybolmaz."""
        self.recording, self.patient = True, patient
        self._waited = 0

    def feed(self, frame, speech: float, overhear: bool = True):
        if not self.recording and not overhear:
            return None
        talking = speech >= self.cfg.speech_threshold
        self._frames.append(frame)
        self._voiced.append(talking)
        if not self._started:
            self._waited += 1
            self._speech = self._speech + 1 if talking else 0
            if self._speech >= self.cfg.min_speech_frames:
                self._started = True
                self._frames, self._voiced = deque(self._frames), deque(self._voiced)
            elif self.recording and not self.patient and self._waited * FRAME / RATE >= self.cfg.start_timeout:
                self._reset()
                return Timeout()
            return None

        self._silence = 0 if talking else self._silence + 1
        if (self._silence * FRAME / RATE >= self.cfg.end_silence
                or len(self._frames) * FRAME / RATE >= self.cfg.max_seconds):
            audio, own, drafted = np.concatenate(self._frames), self.recording, self._silence >= self._draft_at()
            on = [False, *self._voiced, False]
            voice = np.concatenate([f for i, f in enumerate(self._frames) if any(on[i:i + 3])])  # komşu karelerle: sözün başı ve sonu da sestir
            self._reset()
            return Utterance(audio, drafted, voice) if own else Overheard(audio, voice)
        if self.recording and self._silence == self._draft_at():
            return Draft(np.concatenate(self._frames))
        return None
