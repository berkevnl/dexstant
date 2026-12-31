"""Sesli yanıt: ne okunur, ne zaman okunur, sorun çıkınca ne olur. İnternete çıkılmaz, ses çalınmaz."""
import io
import json
import threading
import time
import urllib.error

import pytest

from dexstant import accounts, app, speech
from dexstant.steps import ModelError
from test_assistant import a, ears, replies, say, wait  # noqa: F401


@pytest.fixture
def voice(ears, monkeypatch):  # noqa: F811
    accounts.save_key("elevenlabs", "k")
    accounts.set_voice("id", "v1")
    ears.said = []
    monkeypatch.setattr(app.speech, "say", lambda text, key, v, lang, stop: ears.said.append(text) or False)
    return ears


def test_only_spoken_commands_are_answered_aloud(voice):
    voice.submit("yazılı")
    wait(lambda: replies(voice) == ["YAZILI"] and not voice.listener.busy)
    assert voice.said == []
    voice.hotkey()
    say(voice, "sesli")
    assert voice.said == ["SESLI"] and voice.session and voice.listener.recording


@pytest.mark.parametrize("change", [lambda: accounts.delete_key("elevenlabs"), lambda: accounts.set_voice("on", False)])
def test_silent_without_a_key_or_when_turned_off(voice, change):
    change()
    voice.hotkey()
    say(voice, "sesli")
    assert replies(voice) == ["SESLI"] and voice.said == [] and not [d for k, d in voice.seen if k == "aside"]


def test_trouble_is_told_once_and_work_goes_on(voice, monkeypatch):
    def full(*a):
        raise ModelError("ElevenLabs kullanım hakkın doldu. Cevaplar yalnızca yazılı gelecek.")
    monkeypatch.setattr(app.speech, "say", full)
    voice.hotkey()
    say(voice, "bir")
    say(voice, "iki")
    assert replies(voice) == ["BIR", "IKI"] and len([d for k, d in voice.seen if k == "aside"]) == 1
    assert not voice.speaking and voice.listener.recording


def test_own_voice_is_not_heard_and_stop_silences_it(voice, monkeypatch):
    def long(text, key, v, lang, stop):
        end = time.monotonic() + 5
        while not stop() and time.monotonic() < end:
            time.sleep(0.005)
        return True
    monkeypatch.setattr(app.speech, "say", long)
    scored = []
    voice.ears.score = lambda f: scored.append(f) or 1.0
    voice.ears.reset = lambda: None
    voice.hotkey()
    wait(lambda: voice.listener.recording)
    with voice.lock:
        voice.on_event(app.Utterance("sesli"))
    wait(lambda: voice.speaking)
    time.sleep(0.25)
    scored.clear()
    for _ in range(20):
        voice.ears.frames.put([0])
    wait(lambda: voice.ears.frames.empty())
    assert scored == [] and voice.listener.busy
    voice.stop()  # Esc
    wait(lambda: not voice.speaking and not voice.listener.busy, 1)
    assert voice.session and replies(voice) == ["SESLI"]


def test_question_is_read_and_a_click_cuts_it(voice, monkeypatch):
    def long(text, key, v, lang, stop):
        voice.said.append(text)
        end = time.monotonic() + 5
        while not stop() and time.monotonic() < end:
            time.sleep(0.005)
        return False
    voice.hotkey()
    wait(lambda: voice.listener.recording)
    monkeypatch.setattr(app.speech, "say", long)
    with voice.lock:
        voice.on_event(app.Utterance("sor"))
    wait(lambda: voice.said)
    assert voice.said == ["Emin misin? Evet ya da hayır de."]
    voice.answer(True)
    wait(lambda: replies(voice) == ["onaylandı"], 1)
    voice.stop()


def test_what_is_read():
    assert speech.spoken("## Özet\n- **Spor:** maç bitti\n- Hava güzel.\nBkz. https://a.b/c") == "Özet. Spor: maç bitti. Hava güzel. Bkz."
    assert speech.spoken("```py\nx=1\n```") == "" == speech.spoken("✅")
    long = "Bu bir cümle. " * 60
    assert len(speech.spoken(long)) <= speech.LONGEST and speech.spoken(long).endswith("cümle.")
    assert speech.spoken("kelime " * 100).endswith("kelime…")


class Speaker:
    def __init__(self):
        self.data, self.did = b"", []

    def write(self, d):
        self.data += bytes(d)

    def __getattr__(self, name):
        return lambda: self.did.append(name)


def test_playback_keeps_samples_whole_and_stops_at_once():
    out = Speaker()
    assert speech.play(iter([b"abc", b"d", b"ef"]), speaker=lambda: out) and out.data == b"abcdef" and "stop" in out.did
    hang, out = threading.Event(), Speaker()

    def slow():
        yield b"ab"
        hang.wait(5)
    start = time.monotonic()
    assert speech.play(slow(), lambda: bool(out.data), lambda: out) and time.monotonic() - start < 1
    hang.set()

    def no_output():
        raise RuntimeError
    assert speech.play(iter([b"ab"]), speaker=no_output) is False


def test_no_answer_from_the_network_is_not_waited_for(monkeypatch):
    monkeypatch.setattr(speech, "PATIENCE", 0.1)

    def never():
        time.sleep(1)
        yield b""
    with pytest.raises(ModelError):
        speech.play(never(), speaker=Speaker)


@pytest.mark.parametrize("code,status,part", [(401, "invalid_api_key", "geçersiz"), (401, "quota_exceeded", "doldu"), (401, "missing_permissions", "izinleri"), (402, "paid_plan_required", "Başka bir ses"), (500, "", "cevap vermiyor")])
def test_errors_are_explained(monkeypatch, code, status, part):
    def fail(req, timeout):
        raise urllib.error.HTTPError(req.full_url, code, "", {}, io.BytesIO(json.dumps({"detail": {"status": status}}).encode()))
    monkeypatch.setattr(speech.urllib.request, "urlopen", fail)
    with pytest.raises(ModelError, match=part):
        speech.voices("k")


def test_key_is_saved_only_if_it_works(monkeypatch):
    from dexstant.ui import Api
    api = Api.__new__(Api)
    api._assistant = type("A", (), {"voice_trouble": "x", "hush": threading.Event()})()

    def bad(key):
        raise ModelError("API anahtarı geçersiz. Anahtarı denetleyip yeniden gir.")
    monkeypatch.setattr(speech, "voices", bad)
    assert "geçersiz" in api.voice_connect("yanlış") and not accounts.voice()["key"]
    monkeypatch.setattr(speech, "voices", lambda key: [{"id": "v1", "title": "A"}, {"id": "v2", "title": "B"}])
    assert api.voice_connect(" doğru ") == "" and accounts.load_key("elevenlabs") == "doğru" and {k: accounts.voice()[k] for k in ("on", "engine", "id", "key")} == {"on": True, "engine": "elevenlabs", "id": "v1", "key": True}
    accounts.set_voice("id", "v2")
    assert api.voice_connect("doğru") == "" and accounts.voice()["id"] == "v2"  # seçim anahtar değişince korunur
    api.voice_forget()
    assert not accounts.voice()["key"] and api.voice_options() is None
