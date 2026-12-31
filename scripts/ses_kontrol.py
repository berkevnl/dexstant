"""Ses hattını mikrofonsuz dener: gürültü, uyandırma, Türkçe komutlar, süreler. Bilgisayarda hiçbir şeye tıklamaz."""
import subprocess
import sys
import tempfile
import time
import wave
from pathlib import Path

import numpy as np

from dexstant.audio import Ears
from dexstant.commands import parse
from dexstant.listener import FRAME, Listener, ListenerConfig
from dexstant.stt import Transcriber
from windows_sesi import Voice

sys.stdout.reconfigure(encoding="utf-8")
rng = np.random.default_rng(0)


def to16k(x, rate):
    n = int(len(x) * 16000 / rate)
    return np.interp(np.arange(n) * rate / 16000, np.arange(len(x)), x).astype(np.float32)


def english(text):
    path = Path(tempfile.mkdtemp()) / "a.wav"
    subprocess.run(["powershell", "-NoProfile", "-Command",
                    f"Add-Type -AssemblyName System.Speech; $s=New-Object System.Speech.Synthesis.SpeechSynthesizer; $s.SelectVoiceByHints('Female',0,0,'en-US'); $s.SetOutputToWaveFile('{path}'); $s.Speak('{text}'); $s.Dispose()"], check=True)
    with wave.open(str(path)) as w:
        return to16k(np.frombuffer(w.readframes(w.getnframes()), np.int16) / 32768, w.getframerate())


def silence(s, level=0.002):
    return (rng.normal(0, level, int(16000 * s))).astype(np.float32)


def play(ears, audio, listen=False):
    """Sesi baştan sona dinleyiciye verir, duyulan sözleri döndürür."""
    l, events = Listener(ListenerConfig()), []
    ears.reset()
    if listen:
        l.listen_now()
    pcm = (np.clip(audio, -1, 1) * 32767).astype(np.int16)
    for i in range(0, len(pcm) - FRAME, FRAME):
        e = l.feed(pcm[i:i + FRAME], ears.score(pcm[i:i + FRAME]))
        if e:
            events.append(e)
    return [e.audio for e in events if hasattr(e, "audio")]


ears, stt, voice = Ears(), Transcriber(), Voice()
print("yazıya çevirme:", stt.device, "| Türkçe ses:", voice.available)
say = lambda t: to16k(*voice.render(t))
bad = 0


def check(ok, line):
    global bad
    bad += not ok
    print("OK  " if ok else "HATA", line)


clicks = silence(20)
for k in rng.integers(0, len(clicks) - 400, 60):
    clicks[k:k + 400] += rng.normal(0, 0.4, 400) * np.exp(-np.arange(400) / 60)
for name, audio in {"yüksek gürültü": silence(20, 0.1), "klavye benzeri tıkırtı": clicks}.items():
    check(not play(ears, audio), f"{name}: hiç söz sanılmadı")
for text in ("Bugün hava çok güzel, dışarı çıkalım mı?", "Spotify'ı aç dedim ama açmadı.", "Servis saat kaçta geliyor?", "Hey Emre, nasılsın?", "Hey, eğitim ne zaman?", "Saat kaç?", "Hesap makinesini aç",
             "Sesi kıs", "Edebiyat dersi kaçta?", "Hey millet, toplanın.", "Ne diyorsun?", "Hey, saat kaç?", "Tamam, görüşürüz."):
    woke = [stt.wake(a) for a in play(ears, np.concatenate([silence(1), say(text), silence(1.5)]))]
    check(woke and not any(w is not None for w in woke), f"uyanmadı: {text}")
for label, audio in {"İngilizce ses": english("Hey Dexstant"), "Türkçe ses": say("Hey Dexstant"), "Hey Dextant": say("Hey Dextant")}.items():
    heard = play(ears, np.concatenate([silence(1), audio, silence(1.5)]))
    t = time.perf_counter()
    woke = [stt.wake(a) for a in heard]
    check(woke == [""], f"uyandı: {label} → {woke} | {(time.perf_counter() - t) * 1000:.0f} ms")
for text in ("Saat kaç?", "Hesap makinesini aç", "Google'da yarın hava durumu ara", "Sesi yüzde elli yap", "Kaydet düğmesine tıkla", "Not defterini aç"):
    for name, audio, listen in (("mikrofon düğmesi", say(text), True), ("tek nefeste", say("Hey Dexstant, " + text), False)):
        heard = play(ears, np.concatenate([silence(1), audio, silence(1.5)]), listen)
        t = time.perf_counter()
        got = (stt if listen else stt.wake)(heard[0]) if len(heard) == 1 else None
        ms = (time.perf_counter() - t) * 1000
        want = parse(text.replace("yüzde elli", "%50"))
        same = got is not None and (parse(got) == want and (want or got.strip(" .").lower() == text.lower()))
        check(bool(same), f"{name}: {text!r} → {got!r} | {ms:.0f} ms")
print("sorun sayısı:", bad)
sys.exit(bool(bad))
