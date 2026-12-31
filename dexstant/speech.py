"""Cevabı sesli okur. Ses ElevenLabs'te, kullanıcının kendi API anahtarıyla ya da bilgisayarda (local_voice.py) üretilir."""
import json
import queue
import re
import threading
import time
import urllib.error
import urllib.parse
import urllib.request

from . import local_voice, store
from .steps import ModelError
from .textfilter import plain

SITE = "https://api.elevenlabs.io"
KEY_PAGE = "https://elevenlabs.io/app/api/api-keys"
MODEL = "eleven_flash_v2_5"  # en hızlı ve hesaplı olan; uygulamanın bütün dillerini konuşur
RATE = 24000
LONGEST = 400  # harf: uzun cevabın yalnızca başı okunur, tamamı ekrandadır
PATIENCE = 8  # bu kadar saniyede ses gelmezse beklenmez


def _open(path, key, body=None, timeout=PATIENCE):
    req = urllib.request.Request(SITE + path, body and store.body(body), {"Content-Type": "application/json", "xi-api-key": key})
    try:
        return urllib.request.urlopen(req, timeout=timeout)
    except urllib.error.HTTPError as e:
        try:
            detail = json.load(e)["detail"]
            why = f"{detail.get('status')} {detail.get('code')}"
        except (ValueError, KeyError, TypeError, AttributeError, OSError):
            why = ""
        if "quota_exceeded" in why:
            raise ModelError("ElevenLabs kullanım hakkın doldu. Cevaplar yalnızca yazılı gelecek.", e.code) from e
        if "missing_permissions" in why:
            raise ModelError("ElevenLabs anahtarında Text to Speech ve Voices izinleri açık olmalı.", e.code) from e
        if e.code == 401:
            raise ModelError("API anahtarı geçersiz. Anahtarı denetleyip yeniden gir.", e.code) from e
        if e.code in (402, 403, 404) or "voice" in why:
            raise ModelError("Seçtiğin ses ElevenLabs hesabında kullanılamıyor. Başka bir ses seç.", e.code) from e
        raise ModelError("ElevenLabs şu an cevap vermiyor. Cevap yalnızca yazılı geldi.", e.code) from e
    except OSError as e:
        raise ModelError("ElevenLabs'e ulaşılamadı. Bağlantını denetle.") from e


def _json(path, key):
    try:
        with _open(path, key) as r:
            return json.load(r)
    except (OSError, ValueError) as e:
        raise ModelError("ElevenLabs'e ulaşılamadı. Bağlantını denetle.") from e


def voices(key: str) -> list[dict]:
    """Hesaptaki sesler: [{id, title}]."""
    try:
        return [{"id": v["voice_id"], "title": v["name"]} for v in _json("/v2/voices?page_size=100", key)["voices"]]
    except (KeyError, TypeError) as e:
        raise ModelError("ElevenLabs'e ulaşılamadı. Bağlantını denetle.") from e


def left(key: str) -> int | None:
    """Bu dönem kalan karakter; öğrenilemezse (anahtarın izni olmayabilir) None."""
    try:
        d = _json("/v1/user/subscription", key)
        return max(0, d["character_limit"] - d["character_count"])
    except (ModelError, KeyError, TypeError):
        return None


def stream(key: str, voice: str, text: str, language: str):
    """Sesi üretildikçe verir: 24 kHz, 16 bit, tek kanal."""
    with _open(f"/v1/text-to-speech/{urllib.parse.quote(voice, safe='')}/stream?output_format=pcm_{RATE}", key, {"text": text, "model_id": MODEL, "language_code": language}) as r:
        while data := r.read1(8192):
            yield data


def spoken(text: str) -> str:
    """Cevabın okunacak hali: biçim işaretleri, kod ve adresler olmadan, uzunsa cümle sonunda kesilmiş."""
    text = plain(re.sub(r"```.*?(?:```|$)", "", text, flags=re.S))
    text = re.sub(r"https?://\S+", "", text).replace("• ", "")
    lines = [" ".join(line.split()) for line in text.splitlines()]
    text = " ".join(line if line[-1] in ".!?…:;," else line + "." for line in lines if line)
    if not re.search(r"\w", text):
        return ""
    if len(text) <= LONGEST:
        return text
    cut = text[:LONGEST]
    ends = [m.end() for m in re.finditer(r"[.!?…](?=\s)", cut)]
    return cut[:ends[-1]] if ends and ends[-1] > LONGEST / 4 else cut.rsplit(" ", 1)[0] + "…"


def _speaker(rate=RATE):
    import sounddevice as sd
    out = sd.RawOutputStream(samplerate=rate, channels=1, dtype="int16")
    out.start()
    return out


def play(chunks, stop=lambda: False, speaker=_speaker, rate=RATE, patience=None, late="ElevenLabs'e ulaşılamadı. Bağlantını denetle.") -> bool:
    """Parçaları geldikçe çalar, stop() doğru olunca hemen susar. Ses çıkışı yoksa sessizce vazgeçer. Çaldıysa True."""
    got, gone, end = queue.Queue(), threading.Event(), object()

    def fetch():  # ağ beklerken de durdurulabilsin
        try:
            for data in chunks:
                if gone.is_set():
                    return
                got.put(data)
            got.put(end)
        except ModelError as e:
            got.put(e)
        except (OSError, ValueError):
            got.put(ModelError(late))
    threading.Thread(target=fetch, daemon=True).start()
    out, rest, quiet, heard = None, b"", time.monotonic(), False
    try:
        while not stop():
            try:
                data = got.get(timeout=0.05)
            except queue.Empty:
                if time.monotonic() - quiet > (patience or PATIENCE):
                    raise ModelError(late) from None
                continue
            if isinstance(data, ModelError):
                raise data
            if data is end:
                if out:
                    out.stop()  # kalan ses bitene kadar bekler
                return heard
            if not out:
                try:
                    out = speaker()
                except Exception:  # ses çıkışı yok: cevap ekranda
                    return False
            data, size = rest + data, rate // 20 * 2  # 50 ms'lik parçalar: durdurma beklemesin
            whole = len(data) & ~1
            data, rest = data[:whole], data[whole:]
            for i in range(0, len(data), size):
                if stop():
                    return heard
                try:
                    out.write(data[i:i + size])
                except Exception:  # hoparlör çıkarıldı
                    return heard
                heard = True
            quiet = time.monotonic()
        return heard
    finally:
        gone.set()
        if out:
            try:
                out.abort()
                out.close()
            except Exception:
                pass


def say(text: str, key: str | None, voice: str, language: str, stop=lambda: False) -> bool:
    """key yoksa bilgisayardaki ses modeliyle okur."""
    text = spoken(text)
    if not text:
        return False
    if key:
        return play(stream(key, voice, text, language), stop)
    return play(local_voice.stream(voice, text, language), stop, lambda: _speaker(local_voice.RATE), local_voice.RATE, 30, local_voice.BROKEN)  # yavaş bilgisayarda yüklenmesi sürebilir
