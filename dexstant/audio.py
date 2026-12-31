"""Mikrofon ve konuşma algılama."""
import queue

import numpy as np

from .listener import FRAME, RATE



def _inputs() -> dict[str, int]:
    """Mikrofonların adı ve numarası. Aynı aygıt her ses sisteminde ayrı görünür; adları kesmeyen ve hızı kendisi çeviren DirectSound'unkiler alınır."""
    import sounddevice as sd
    api = next((h for h in sd.query_hostapis() if h["name"] == "Windows DirectSound"), None)
    return {sd.query_devices(i)["name"]: i for i in api["devices"][1:] if sd.query_devices(i)["max_input_channels"]} if api else {}  # ilki "Birincil" aygıttır


def microphones() -> list[str]:
    return list(_inputs())


def refresh():
    """Sonradan takılan aygıtlar da görünsün. Açık kayıt yokken çağrılır."""
    import sounddevice as sd
    sd.stop()
    sd._last_callback = None
    sd._terminate()
    sd._initialize()


class Ears:
    """Her 80 ms'lik kare için konuşma puanı üretir (Silero VAD, faster-whisper ile gelir)."""

    def __init__(self, device=None):
        from faster_whisper.vad import get_vad_model
        self.vad = get_vad_model().session
        self.device = device
        self.frames: queue.Queue = queue.Queue(maxsize=100)
        self.reset()

    def reset(self):
        self._h = self._c = np.zeros((1, 1, 128), np.float32)
        self._rest = np.zeros(64, np.float32)  # model her 512 örneği önceki 64 örnekle birlikte ister

    def score(self, frame: np.ndarray) -> float:
        data = np.concatenate([self._rest, frame.astype(np.float32) / 32768])
        best = 0.0
        while len(data) >= 576:
            p, self._h, self._c = self.vad.run(None, {"input": data[None, :576], "h": self._h, "c": self._c})
            best = max(best, float(np.max(p)))
            data = data[512:]
        self._rest = data
        return best

    def _callback(self, data, *_):
        try:
            self.frames.put_nowait(data[:, 0].copy())
        except queue.Full:
            pass

    def stream(self):
        import sounddevice as sd
        return sd.InputStream(samplerate=RATE, channels=1, dtype="int16", blocksize=FRAME, device=_inputs().get(self.device) if isinstance(self.device, str) else self.device, callback=self._callback)
