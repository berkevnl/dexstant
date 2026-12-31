"""Dinlemeye geçildiğini belli eden tek, kısa ve kısık ton."""
import numpy as np

RATE = 24000
LEVELS = {"off": 0, "soft": 0.035, "loud": 0.12}
loud = "soft"  # Ayarlar > Ses


def _soft(level, freq=440, seconds=0.14):
    t = np.arange(int(RATE * seconds)) / RATE
    rise = np.minimum(1, t / 0.02)
    return (np.sin(2 * np.pi * freq * t) * np.sin(np.pi / 2 * rise) ** 2 * np.cos(np.pi / 2 * t / seconds) ** 2 * level).astype(np.float32)


def alarm():
    """Hatırlatma: iki yumuşak nota, bir kez yinelenir. Dinleme sesi kapalıyken de çalar."""
    import sounddevice as sd
    level, gap = max(0.07, LEVELS[loud]), lambda s: np.zeros(int(RATE * s), np.float32)
    once = np.concatenate([_soft(level, 587, 0.45), gap(0.02), _soft(level, 784, 0.9)])
    try:
        sd.play(np.concatenate([once, gap(0.6), once]), RATE)
    except sd.PortAudioError:
        pass


def play():
    if not LEVELS[loud]:
        return
    import sounddevice as sd
    try:
        sd.play(_soft(LEVELS[loud]), RATE)
    except sd.PortAudioError:
        pass  # ses çıkışı yoksa gösterge yeter
