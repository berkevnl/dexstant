"""Ses tanıma: iz, eşik, tanıtma ve asistanın yabancı sesi geçmesi. Gerçek model yerine sesin perdesine bakan bir iz kullanılır."""
import json
import threading

import numpy as np
import pytest

from dexstant import accounts, app, overlay, ui
from dexstant import voiceprint as vp
from dexstant.listener import FRAME, Listener, ListenerConfig, Overheard, Utterance
from test_assistant import a, replies, wait  # noqa: F401

RATE = 16000


def tone(pitch, seconds=2.5, loud=4000):
    return (np.sin(np.arange(int(RATE * seconds)) * 2 * np.pi * pitch / RATE) * loud).astype(np.int16)


ME, OTHER = 200, 3000


@pytest.fixture(autouse=True)
def fake(monkeypatch, tmp_path):
    """Her perde ayrı kişidir."""
    def trace(voice):
        out = np.full(192, 0.01, np.float32)
        out[int(np.argmax(np.abs(np.fft.rfft(voice[:8000], 16000)))) // 100] = 1
        return out / np.linalg.norm(out)
    monkeypatch.setattr(vp, "trace", trace)
    monkeypatch.setattr(vp, "model_file", lambda: tmp_path / "tanima" / vp.NAME)
    monkeypatch.setattr(vp, "awake", lambda: None)
    monkeypatch.setattr(vp, "pull", lambda progress, cancel: True)


def enrolled(pitch=ME, mic=None):
    e = vp.Enrolment()
    for _ in range(vp.STEPS):
        assert e.add(tone(pitch)) == ""
    assert e.done
    e.save(mic)
    return vp.load()


def test_features_have_one_row_every_ten_ms():
    f = vp.features(tone(ME, 1))
    assert f.shape == (98, 80) and f.dtype == np.float32 and np.allclose(f.mean(0), 0, atol=1e-4)
    assert np.isfinite(vp.features(np.zeros(8000, np.int16))).all()


def test_short_words_get_an_easier_limit():
    limits = [vp.limit(int(s * RATE)) for s in (0.1, 0.4, 0.8, 1.6, 2.4, 10)]
    assert limits == sorted(limits) and limits[0] == vp.LIMITS[0] and limits[-1] == vp.LIMITS[-1]


def test_only_the_enrolled_person_matches():
    me = enrolled(mic="Kulaklık")
    assert me["mic"] == "Kulaklık" and vp.same(tone(ME, 0.5), me) and not vp.same(tone(OTHER, 0.5), me)


def test_limit_follows_the_persons_own_voice(monkeypatch):
    clear = enrolled()["ease"]
    assert -0.08 <= clear < 0 and vp.limit(2 * RATE, clear) > vp.limit(2 * RATE) and vp.limit(RATE // 2, clear) == vp.limit(RATE // 2)
    e, full = vp.Enrolment(), vp.trace
    for _ in range(vp.STEPS):
        e.add(tone(ME))
    away = np.zeros(192, np.float32)
    away[191] = 1
    monkeypatch.setattr(vp, "trace", lambda v: vp._unit(0.36 * full(tone(ME)) + 0.93 * away))  # kısa parçaları kendi izine az benziyor
    e.save()
    assert vp.load()["ease"] > 0 and vp.limit(RATE // 2, vp.load()["ease"]) < vp.limit(RATE // 2)


def test_no_recording_is_saved(tmp_path):
    enrolled()
    d = json.loads(vp._file().read_text(encoding="utf-8"))
    assert set(d) == {"model", "mark", "ease", "mic"} and len(d["mark"]) == 192
    vp.forget()
    vp.forget()
    assert vp.load() is None


@pytest.mark.parametrize("text", ["", "{", "[]", '{"model": "eski"}', '{"model": "%s", "mark": [1, 2], "ease": 0}' % vp.NAME, '{"model": "%s", "mark": [%s], "ease": 0}' % (vp.NAME, ",".join(["0"] * 192))])
def test_broken_file_counts_as_not_enrolled(text):
    vp._file().parent.mkdir(parents=True, exist_ok=True)
    vp._file().write_text(text, encoding="utf-8")
    assert vp.load() is None


def test_unusable_samples_are_asked_again():
    e = vp.Enrolment()
    assert e.add(tone(ME, 1)) == "short" and e.add(tone(ME, loud=20)) == "quiet" and not e.traces
    assert e.add(tone(ME)) == "" and e.add(tone(OTHER)) == "different" and len(e.traces) == 1
    assert e.add(tone(ME)) == "" and e.add(tone(OTHER)) == "different"  # araya doğrusu girdi: sayaç baştan
    assert e.add(tone(OTHER)) == "restart" and not e.traces
    assert [e.add(tone(OTHER)) for _ in range(5)] == [""] * 5 and e.done


@pytest.mark.parametrize("on, kind", [(True, Utterance), (False, Overheard)])
def test_listener_separates_the_spoken_part(on, kind):
    listener = Listener(ListenerConfig())
    if on:
        listener.listen_now()
    frame = np.ones(FRAME, np.int16)
    out = [e for s in [0] * 10 + [0.9] * 10 + [0] * 2 + [0.9] * 5 + [0] * 20 if isinstance(e := listener.feed(frame, s), kind)]
    assert len(out) == 1 and len(out[0].voice) == 19 * FRAME and len(out[0].audio) > len(out[0].voice)


# --- asistan ---

def hears(a, text, pitch, kind=app.Utterance, seconds=2.5):  # noqa: F811
    with a.lock:
        a.on_event(kind(text, voice=tone(pitch, seconds)))


@pytest.fixture
def mine(a, monkeypatch):  # noqa: F811
    enrolled()
    a.person_changed()
    monkeypatch.setattr(app.windows, "hide_own", lambda: [])
    a.read = []  # yazıya çevrilen sözler
    a.stt = type("S", (), {"device": "cpu", "__call__": lambda s, x: a.read.append(x) or x, "wake": lambda s, x: a.read.append(x) or x})()
    a.ears = type("E", (), {"device": None})()
    a.stream = None
    threading.Thread(target=a._wake_loop, daemon=True).start()
    monkeypatch.setattr(a, "ears", None)
    return a


def test_session_ignores_a_stranger_and_keeps_listening(mine):
    mine._begin()
    hears(mine, "yabancı", OTHER)
    assert mine.read == [] and ("stranger", None) in mine.seen and mine.listener.recording and mine.listener.patient and mine.session
    hears(mine, "benim", ME)
    wait(lambda: replies(mine) == ["BENİM".replace("İ", "I")] or replies(mine) == ["BENIM"])
    assert mine.read == ["benim"]


def test_stranger_cannot_wake_it(mine):
    mine.mic_on = True
    hears(mine, "saat kaç", OTHER, app.Overheard)
    hears(mine, "saat", ME, app.Overheard)
    wait(lambda: replies(mine) == ["SAAT"])
    assert mine.read == ["saat"]


def test_stranger_cannot_answer_a_question(mine):
    mine._begin()
    hears(mine, "sor", ME)
    wait(lambda: ("question", "Emin misin?") in mine.seen and mine.confirming and mine.answers.empty())
    hears(mine, "evet", OTHER)
    assert mine.confirming and mine.answers.empty() and mine.listener.recording
    hears(mine, "evet", ME)
    wait(lambda: replies(mine) == ["onaylandı"])


def test_stranger_does_not_steer_or_block_a_running_job(mine):
    mine._begin()
    hears(mine, "yön", ME)
    wait(lambda: mine.listener.busy and ("heard", "yön") in mine.seen)
    hears(mine, "yabancı", OTHER, app.Overheard)
    mine._interrupt()
    assert mine.steer.paused
    hears(mine, "yabancı", OTHER)
    assert not mine.steer.paused
    hears(mine, "sola", ME, app.Overheard)
    wait(lambda: replies(mine) == ["yeni: sola"])
    assert mine.read == ["yön", "sola"]


def test_stop_words_too_short_to_judge_still_stop_it(mine):
    mine._begin()
    hears(mine, "saat kaç", OTHER, seconds=0.4)  # kısa ama durdurma değil
    wait(lambda: mine.read == ["saat kaç"] and not mine.listener.busy)
    assert replies(mine) == [] and mine.session and not any(k == "heard" for k, _ in mine.seen)
    hears(mine, "uzun", ME)
    wait(lambda: ("heard", "uzun") in mine.seen)
    hears(mine, "sola", OTHER, app.Overheard, seconds=0.4)
    hears(mine, "dur", OTHER, app.Overheard, seconds=0.4)
    wait(lambda: replies(mine) == ["durdu"] or mine.cancel.is_set())
    wait(lambda: not mine.listener.busy)
    hears(mine, "dur", OTHER)  # uzun sözde yabancı olduğu bellidir
    assert mine.session
    hears(mine, "dur", OTHER, seconds=0.4)
    wait(lambda: not mine.session)


def test_everyone_is_heard_when_turned_off_or_not_enrolled(mine):
    accounts.set_sound("only_me", False)
    assert mine._known(tone(OTHER))
    accounts.set_sound("only_me", True)
    assert not mine._known(tone(OTHER)) and mine._known(None)
    vp.forget()
    mine.person_changed()
    assert mine._known(tone(OTHER))


def test_broken_model_is_told_once_and_does_not_make_it_deaf(mine, monkeypatch):
    monkeypatch.setattr(vp, "trace", lambda v: 1 / 0)
    assert mine._known(tone(ME)) and mine._known(tone(ME))
    assert sum(k == "notice" for k, _ in mine.seen) == 1


class Mic:
    """Verilen sesi kare kare duyuran mikrofon."""
    device = "Kulaklık"

    def __init__(self):
        import queue
        self.frames = queue.Queue()

    def reset(self): ...

    def score(self, frame):
        return 0.9 if np.abs(frame).max() > 10 else 0.0

    def stream(self):
        return type("S", (), {"start": lambda s: None, "close": lambda s: None})()

    def hear(self, pitch, seconds=2.4):
        x = np.concatenate([tone(pitch, seconds), np.zeros(RATE * 3 // 2, np.int16)])
        for i in range(0, len(x) - FRAME, FRAME):
            self.frames.put(x[i:i + FRAME])


@pytest.fixture
def pupil(a):  # noqa: F811
    a.mic_on = False
    a.ears = Mic()
    a.changed.set()
    a.states = lambda: [(d["state"], d.get("step"), d.get("problem")) for k, d in a.seen if k == "enrol"]
    return a


def test_reading_five_sentences_saves_the_voice(pupil):
    pupil.enrol(True)
    wait(lambda: pupil.states() == [("read", 0, "")])
    pupil.toggle()
    pupil.talk()
    assert not pupil.session  # okurken kısayol dinlemeyi açmaz
    pupil.ears.hear(ME)
    pupil.ears.hear(OTHER)
    for _ in range(4):
        pupil.ears.hear(ME)
    wait(lambda: pupil.states()[-1][0] == "done", 5)
    assert [s[1:] for s in pupil.states()[:-1]] == [(0, ""), (1, ""), (1, "different"), (2, ""), (3, ""), (4, "")]
    assert pupil.person["mic"] == "Kulaklık" and accounts.sound()["only_me"] and pupil.enrolling is None
    assert not pupil._known(tone(OTHER)) and pupil._known(tone(ME))
    assert not replies(pupil) and not any(k == "heard" for k, _ in pupil.seen)
    wait(lambda: pupil.stream is None)  # mikrofon bırakıldı


def test_leaving_midway_keeps_the_old_voice(pupil):
    enrolled(ME)
    pupil.person_changed()
    pupil.enrol(True)
    wait(lambda: pupil.states())
    pupil.ears.hear(OTHER)
    wait(lambda: pupil.states()[-1][1] == 1)
    pupil.enrol(False)
    assert pupil.states()[-1][0] == "off" and pupil._known(tone(ME)) and not pupil._known(tone(OTHER))
    wait(lambda: pupil.stream is None)


def test_nobody_reads_so_the_microphone_is_released(pupil):
    pupil.PATIENT = 0.1
    pupil.enrol(True)
    for _ in range(10):
        pupil.ears.frames.put(np.zeros(FRAME, np.int16))
    wait(lambda: pupil.states())
    threading.Event().wait(0.15)
    pupil.ears.frames.put(np.zeros(FRAME, np.int16))
    wait(lambda: pupil.states()[-1][0] == "off" and pupil.stream is None)


def test_download_can_fail_or_be_cancelled(pupil, monkeypatch):
    def broken(progress, cancel):
        progress(40)
        raise app.ModelError("İndirme kesildi. Yeniden başlatırsan kaldığı yerden sürer.")
    monkeypatch.setattr(vp, "pull", broken)
    pupil.enrol(True)
    wait(lambda: pupil.states()[-1:] and pupil.states()[-1][0] == "failed")
    assert pupil.states()[0][0] == "download" and pupil.enrolling is None and pupil.person is None
    monkeypatch.setattr(vp, "pull", lambda progress, cancel: not cancel.wait(2))
    pupil.enrol(True)
    pupil.enrol(False)
    assert pupil.states()[-1][0] == "off" and pupil.enrolling is None


def test_page_can_read_and_delete_the_saved_voice(pupil, monkeypatch):
    monkeypatch.setattr(pupil, "microphones", lambda: [])
    api = ui.Api(pupil, None)
    assert api.sound()["person"] is False
    enrolled(mic="Kulaklık")
    pupil.person_changed()
    assert api.sound()["person"] is True and api.sound()["person_mic"] == "Kulaklık" and "mark" not in json.dumps(api.sound())
    api.forget_person()
    assert api.sound()["person"] is False and not vp._file().exists()


def test_indicator_says_it_and_returns_to_listening():
    p = overlay.Pill()
    p.event("state", "listening", 0)
    p.event("stranger", None, 1)
    assert p.shown(True)[0] == "Bu ses tanınmadı"
    p.tick(9)
    assert p.shown(True)[0] == "Dinliyorum"
    p.event("question", "Silinsin mi?", 10)
    p.event("state", "confirm", 10)
    p.event("stranger", None, 11)
    assert p.shown(True)[0] == "Silinsin mi?"  # soru ekranda kalır


def test_model_download_is_verified(monkeypatch, tmp_path):
    import importlib
    seen = {}
    monkeypatch.setattr(vp.local_voice, "get", lambda url, path, size, digest, cancel, tell: seen.update(url=url, size=size, digest=digest) or tell(size // 2) or True)
    fresh = importlib.util.module_from_spec(spec := importlib.util.find_spec("dexstant.voiceprint"))
    spec.loader.exec_module(fresh)
    fresh.model_file = lambda: tmp_path / "yok"
    out = []
    assert fresh.pull(out.append, threading.Event()) and out == [50 if vp.SIZE % 2 == 0 else 49]
    assert seen["digest"] == vp.DIGEST and seen["size"] == vp.SIZE and "/resolve/main/" not in seen["url"]
