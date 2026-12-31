"""Asistanın iş sırası: donanım, model ve pencere olmadan."""
import threading
import time

import numpy as np
import pytest

from dexstant import accounts, app


app_frame = np.zeros(1280, dtype=np.int16)


app.Assistant.DEAF = 1e9  # sahte mikrofonlar ses göndermez; bunu yalnızca kendi testi dener


class FakeBrain:
    model = stand = None
    background = False

    def __init__(self, confirm, cancel, log, on_step, paint=None):
        self.confirm, self.cancel = confirm, cancel

    def warm_up(self): ...

    def drop_stand(self, forget=False): ...

    def using(self):
        return accounts.load()

    def handle(self, text):
        if text == "sor":
            return "onaylandı" if self.confirm("Emin misin?") else "yapılmadı"
        if text == "yön":
            while not (notes := self.steer.take(self.cancel)) and not self.cancel.is_set():
                time.sleep(0.005)
            return "durdu" if self.cancel.is_set() else f"yeni: {notes[0][0]}"
        if text == "uzun":
            return "durdu" if self.cancel.wait(3) else "bitti"
        return text.upper()


@pytest.fixture
def a(monkeypatch, tmp_path):
    monkeypatch.setenv("APPDATA", str(tmp_path))
    monkeypatch.setattr(app, "Brain", FakeBrain)
    monkeypatch.setattr(app.actions, "esc_down", lambda: False)
    monkeypatch.setattr(app.Assistant, "_load_voice", lambda self: False)
    seen = []
    x = app.Assistant(log=lambda s: None, emit=lambda k, d=None: seen.append((k, d)))
    x.seen = seen
    threading.Thread(target=x.run, daemon=True).start()
    wait(lambda: x.ready)
    return x


def wait(cond, s=2):
    end = time.monotonic() + s
    while not cond():
        assert time.monotonic() < end, "zaman aşımı"
        time.sleep(0.005)


def running(a):
    wait(lambda: ("heard", "uzun") in a.seen)
    time.sleep(0.05)


def replies(a):
    return [d for k, d in a.seen if k == "reply"]


def test_typed_command_is_answered_and_returns_to_idle(a):
    assert a.submit("selam")
    wait(lambda: replies(a) == ["SELAM"])
    wait(lambda: a.seen[-1] == ("state", "idle"))


def test_second_command_while_busy_is_not_queued(a):
    assert a.submit("uzun")
    assert not a.submit("selam")
    running(a)
    a.stop()
    wait(lambda: replies(a) == ["durdu"])
    time.sleep(0.05)
    assert replies(a) == ["durdu"]


@pytest.mark.parametrize("yes,result", [(True, "onaylandı"), (False, "yapılmadı")])
def test_confirmation_buttons(a, yes, result):
    a.submit("sor")
    wait(lambda: a.confirming and ("state", "confirm") in a.seen)
    a.answer(yes)
    wait(lambda: replies(a) == [result])


def test_stale_yes_click_does_not_approve_next_question(a):
    a.answer(True)
    a.submit("sor")
    wait(lambda: ("state", "confirm") in a.seen)
    time.sleep(0.05)
    assert replies(a) == []
    a.stop()
    wait(lambda: replies(a) == ["yapılmadı"])


def test_works_again_after_stop(a):
    a.submit("uzun")
    running(a)
    a.stop()
    wait(lambda: replies(a) == ["durdu"] and not a.listener.busy)
    assert a.submit("selam")
    wait(lambda: replies(a)[-1] == "SELAM")


def test_stop_before_start_does_nothing(a):
    with a.lock:  # işçi sırayı almadan durdur
        a.submit("uzun")
        a.cancel.set()
    wait(lambda: not a.listener.busy)
    assert replies(a) == []


def test_mic_button_listens_without_wake_word_and_toggles(a, monkeypatch):
    monkeypatch.setattr(app.chime, "play", lambda: None)
    a.ears = type("E", (), {"frames": app.queue.Queue(), "reset": lambda s: None, "stream": lambda s: type("S", (), {"start": lambda s: None, "close": lambda s: None})()})()
    a.talk()
    assert a.listener.recording and ("state", "listening") in a.seen
    a.talk()
    assert not a.listener.recording and a.seen[-1] == ("state", "idle")


@pytest.fixture
def ears(a, monkeypatch):
    monkeypatch.setattr(app.chime, "play", lambda: a.seen.append(("ton", None)))
    monkeypatch.setattr(app.windows, "hide_own", lambda: a.seen.append(("indi", None)) or [7])
    monkeypatch.setattr(app.windows, "bring_back", lambda h: a.seen.append(("döndü", h)))
    a.stt = lambda audio: audio  # sahte ses doğrudan metindir
    a.ears = type("E", (), {"frames": app.queue.Queue(), "reset": lambda s: None, "stream": lambda s: type("S", (), {"start": lambda s: None, "close": lambda s: None})()})()
    return a


def say(a, text):
    wait(lambda: a.listener.recording)
    with a.lock:
        a.listener.recording = False
        a.on_event(app.Utterance(text))
    wait(lambda: not a.listener.busy)


def test_listening_goes_on_until_user_stops_it(ears):
    a = ears
    a.hotkey()
    for text in ("bir", "iki", "Hey Dexstant, üç", None, "dört"):
        say(a, text)
        assert a.session and a.listener.recording and a.seen[-1] == ("state", "listening")
    assert replies(a) == ["BIR", "IKI", "ÜÇ", "DÖRT"]
    assert [k for k, _ in a.seen].count("ton") == [k for k, _ in a.seen].count("indi") == 1  # pencere bir kez iner, ton bir kez çalar
    a.hotkey()
    assert not a.session and not a.listener.recording and ("döndü", [7]) in a.seen and ("state", "idle") in a.seen[-2:]


def test_silence_does_not_close_listening(ears):
    ears.talk()
    with ears.lock:
        assert not any(ears.listener.feed(app_frame, 0.0) for _ in range(500))
    assert ears.session and ears.listener.recording


def test_listening_can_be_stopped_by_voice(ears):
    ears.talk()
    say(ears, "Dinlemeyi bırakır mısın?")
    assert not ears.session and not ears.listener.recording and replies(ears) == []


def test_shortcut_stops_job_and_listening(ears):
    ears.hotkey()
    wait(lambda: ears.listener.recording)
    with ears.lock:
        ears.on_event(app.Utterance("uzun"))
    running(ears)
    ears.hotkey()
    wait(lambda: replies(ears) == ["durdu"] and not ears.listener.busy)
    assert not ears.listener.recording and not ears.session


def test_escape_stops_only_the_job(ears):
    ears.hotkey()
    with ears.lock:
        ears.on_event(app.Utterance("uzun"))
    running(ears)
    ears.stop()
    wait(lambda: replies(ears) == ["durdu"] and not ears.listener.busy)
    assert ears.session and ears.listener.recording


def test_mic_button_does_nothing_without_voice_or_while_busy(a):
    a.talk()
    assert not a.listener.recording


@pytest.fixture
def job(ears):
    """Süren iş ve uyandırmayı dinleyen döngü; sahte ses doğrudan metindir."""
    ears.stt = type("Stt", (), {"wake": lambda s, a: app.after_wake(a), "__call__": lambda s, a: a})()
    threading.Thread(target=ears._wake_loop, daemon=True).start()
    ears.submit("yön")
    wait(lambda: ("heard", "yön") in ears.seen)
    return ears


def overhear(a, text):
    with a.lock:
        a.on_event(app.Overheard(text))


def test_talk_without_wake_word_does_not_touch_running_job(job):
    overhear(job, "bunu kapat")
    time.sleep(0.1)
    assert job.listener.busy and replies(job) == []


def test_wake_word_with_words_redirects_running_job(job):
    overhear(job, "Hey Dexstant, onu değil bunu aç")
    wait(lambda: replies(job) == ["yeni: onu değil bunu aç"] and not job.listener.busy)
    assert not job.session and job.seen[-1] == ("state", "idle")


def test_spoken_job_is_steered_without_wake_word_and_listening_goes_on(job):
    job.session = True  # sesle başlatılmış
    overhear(job, "onu değil bunu aç")
    wait(lambda: replies(job) == ["yeni: onu değil bunu aç"] and not job.listener.busy)
    assert job.session and job.listener.recording


def test_typed_job_does_not_open_listening(job):
    overhear(job, "Hey Dexstant, bunu aç")
    wait(lambda: replies(job) == ["yeni: bunu aç"] and not job.listener.busy)
    assert not job.session and not job.listener.recording and job.seen[-1] == ("state", "idle")


def test_spoken_job_is_stopped_with_one_word(job):
    job.session = True
    overhear(job, "Dur.")
    wait(lambda: replies(job) == ["durdu"] and not job.listener.busy)


def test_wake_word_alone_pauses_job_and_listens(job):
    overhear(job, "Hey Dexstant")
    wait(lambda: job.steer.paused and job.listener.recording)
    assert job.seen[-2:] == [("state", "listening"), ("ton", None)]
    with job.lock:
        job.listener.recording = False
        job.on_event(app.Utterance("bunu aç"))
    wait(lambda: replies(job) == ["yeni: bunu aç"])


def test_silence_after_pause_continues_job(job):
    overhear(job, "Hey Dexstant")
    wait(lambda: job.listener.recording)
    with job.lock:
        job.listener.recording = False
        job.on_event(app.Timeout())
    assert not job.listener.patient  # sessizlikte bekletilen iş sürsün
    assert not job.steer.paused and job.listener.busy and job.seen[-1] == ("state", "thinking")


@pytest.mark.parametrize("text", ["Hey Dexstant, dur", "Hey Dexstant, iptal et"])
def test_stop_words_stop_running_job(job, text):
    overhear(job, text)
    wait(lambda: replies(job) == ["durdu"] and not job.listener.busy)


def test_words_that_arrive_as_job_ends_become_next_job(ears):
    with ears.lock:
        ears.submit("selam")
        ears.steer.say("merhaba")
    wait(lambda: replies(ears) == ["SELAM", "MERHABA"])


def test_job_that_ends_while_user_is_talking_keeps_listening(ears):
    ears.submit("uzun")
    running(ears)
    with ears.lock:
        ears._interrupt()
    wait(lambda: replies(ears) == ["bitti"] and not ears.listener.busy, 5)
    assert ears.listener.recording and ears.session and not ears.steer.paused and ears.seen[-1] == ("state", "listening")
    say(ears, "selam")
    assert replies(ears)[-1] == "SELAM"


def test_welcome_ignores_calls_until_practice_page_then_really_works(ears, monkeypatch):
    hides = []
    monkeypatch.setattr(app.windows, "hide_own", lambda: hides.append(1) or [])
    ears.stt = type("Stt", (), {"wake": lambda s, a: app.after_wake(a), "__call__": lambda s, a: a})()
    threading.Thread(target=ears._wake_loop, daemon=True).start()
    lessons = lambda: [d for k, d in ears.seen if k == "lesson"]
    ears.teaching = True
    ears.hotkey()
    overhear(ears, "Hey Dexstant")
    time.sleep(0.1)
    assert not ears.session and lessons() == []

    ears.practise(True)
    assert ("quiet", False) in ears.seen
    ears.hotkey()
    assert ears.session and lessons() == ["hotkey"]
    ears.hotkey()
    assert not ears.session and lessons() == ["hotkey"]
    overhear(ears, "Hey Dexstant")
    wait(lambda: ears.session)
    ears.on_event(app.Utterance("Dur"))
    wait(lambda: not ears.session)
    assert lessons() == ["hotkey", "wake", "stop"] and not hides  # deneme sırasında karşılama ekranı inmez

    ears.hotkey()
    ears.practise(False)
    assert not ears.session and ears.teaching
    ears.practise(True)
    ears.hotkey()
    ears.graduate()
    assert not ears.session and not ears.teaching and not ears.practising
    ears.hotkey()
    assert ears.session and hides


class FakeEars:
    device = None

    def __init__(self):
        self.frames, self.log = app.queue.Queue(), []

    def stream(self):
        self.log.append(("aç", self.device))
        return type("S", (), {"start": lambda s: None, "close": lambda s: self.log.append(("kapat", None))})()

    def reset(self): ...

    def score(self, frame):
        return 0.6


def test_changing_microphone_reopens_it_and_settings_apply(a, monkeypatch):
    monkeypatch.setattr(app.chime, "play", lambda: a.seen.append(("ton", None)))
    a.ears = e = FakeEars()
    wait(lambda: e.log == [("aç", None)])
    a.set_sound("mic", "Mikrofon (X)")
    wait(lambda: e.log[1:] == [("kapat", None), ("aç", "Mikrofon (X)")])
    a.set_sound("pause", "long")
    a.set_sound("sense", "high")
    assert (a.listener.cfg.end_silence, a.listener.cfg.speech_threshold) == (a.PAUSE["long"], a.SENSE["high"]) and ("ton", None) not in a.seen
    a.set_sound("chime", "off")
    assert app.chime.loud == "off" and ("ton", None) in a.seen
    a.set_sound("chime", "soft")
    assert len(e.log) == 3  # mikrofonla ilgisi olmayan ayar onu yeniden açmaz


def test_microphone_test_works_while_wake_word_is_off(a):
    import numpy as np
    a.set_mic(False)
    a.ears = e = FakeEars()
    a.test_mic(True)
    wait(lambda: e.log == [("aç", None)])
    e.frames.put(np.full(1280, 3000, np.int16))
    wait(lambda: any(k == "mic_level" and d["speech"] and d["level"] > 0.5 for k, d in a.seen))
    a.test_mic(False)
    wait(lambda: a.seen[-1] == ("mic_level", None) and e.log[-1] == ("kapat", None))


def test_drawings_are_cleared_at_once_without_a_model(a):
    a.brain.desk = type("D", (), {"marks": True})()
    before = len(a.seen)
    a.clear_marks()
    assert a.seen[before:] == [("paint", {"kind": "erase"})] and not a.brain.desk.marks


def test_early_transcript_is_used_only_for_the_whole_sentence(ears):
    a, asked = ears, []

    class Stt:
        device = "cuda"

        def __call__(self, audio):
            asked.append(audio)
            return audio
    a.stt = Stt()
    a.hotkey()
    wait(lambda: a.listener.recording)
    with a.lock:
        a.on_event(app.Draft("önden"))
        a.listener.recording = False
        a.on_event(app.Utterance("tamamı", drafted=True))
    wait(lambda: not a.listener.busy)
    assert replies(a) == ["ÖNDEN"] and asked == ["önden"]
    wait(lambda: a.listener.recording)
    with a.lock:
        a.on_event(app.Draft("yarım"))
        a.listener.recording = False
        a.on_event(app.Utterance("bütün söz", drafted=False))
    wait(lambda: not a.listener.busy)
    assert replies(a)[-1] == "BÜTÜN SÖZ"


def test_failed_early_transcript_is_done_again(ears):
    a, tries = ears, []

    class Stt:
        device = "cuda"

        def __call__(self, audio):
            tries.append(audio)
            if len(tries) == 1:
                raise RuntimeError("bellek")
            return audio
    a.stt = Stt()
    a.hotkey()
    wait(lambda: a.listener.recording)
    with a.lock:
        a.on_event(app.Draft("a"))
        a.listener.recording = False
        a.on_event(app.Utterance("yeniden", drafted=True))
    wait(lambda: not a.listener.busy)
    assert replies(a) == ["YENIDEN"]


def test_mute_closes_the_mic_without_stopping_the_work(ears):
    a = ears
    a.mute()
    assert not a.muted  # iş ya da dinleme yokken susturulacak bir şey yok
    a.hotkey()
    wait(lambda: a.listener.recording)
    a.mute()
    assert a.muted and a.session and not a.listener.recording and a.seen[-1] == ("muted", True)
    a.mute()
    assert not a.muted and a.listener.recording
    with a.lock:
        a.listener.recording = False
        a.on_event(app.Utterance("uzun"))
    running(a)
    a.mute()
    assert a.muted and a.listener.busy and not a.cancel.is_set()  # iş sürüyor
    a.stop()
    wait(lambda: not a.listener.busy)
    assert a.muted  # dinleme sürdükçe susturma da sürer
    a.hotkey()
    assert not a.muted and not a.session  # sonraki dinleme açık mikrofonla başlar


def test_mute_during_typed_work_ends_with_the_work(a):
    a.submit("uzun")
    running(a)
    a.mute()
    assert a.muted
    a.stop()
    wait(lambda: not a.listener.busy and not a.muted)


class Heavy:
    """Bırakılıp geri yüklenen parçalar: ses modeli ve yapay zekâ bağlantısı."""

    def __init__(self):
        self.did, self.resting, self.device = [], False, "cpu"

    def rest(self):
        self.did.append("bırak")
        self.resting = True

    def awake(self):
        self.did.append("yükle")
        self.resting = False

    close, warm_up = rest, awake


def test_unused_parts_are_released_and_come_back_before_the_command(a, monkeypatch):
    monkeypatch.setattr(app.windows, "trim", lambda: None)
    a.stt, a.brain.model = Heavy(), Heavy()
    a._rest_if_unused()
    assert not a.resting and not a.stt.did  # yeni kullanıldı
    a.used = a.heard_at = time.monotonic() - a.REST - 1
    a._rest_if_unused()
    wait(lambda: a.brain.model.did == ["bırak"])
    a._rest_if_unused()
    assert a.stt.did == ["bırak"] and a.resting  # bir kez bırakılır
    a.awake()
    wait(lambda: a.brain.model.did == ["bırak", "yükle"])
    assert a.stt.did == ["bırak"]  # yazarak kullanımda ses modeli gerekmez
    a.awake(voice=True)
    wait(lambda: a.stt.did == ["bırak", "yükle"])
    a.used = a.heard_at = time.monotonic() - a.REST - 1
    a.submit("selam")
    wait(lambda: replies(a) == ["SELAM"])
    a._rest_if_unused()
    assert not a.resting


def test_speech_nearby_keeps_the_voice_model_but_not_the_connection(a, monkeypatch):
    monkeypatch.setattr(app.windows, "trim", lambda: None)
    a.stt, a.brain.model = Heavy(), Heavy()
    a.used = time.monotonic() - a.REST - 1
    a._ready_voice()
    a._rest_if_unused()
    wait(lambda: a.brain.model.did == ["bırak"])
    assert not a.stt.did


def test_released_voice_model_loads_itself_and_survives_a_full_card():
    from dexstant.stt import Transcriber
    t = Transcriber.__new__(Transcriber)
    t.lock, calls = threading.Lock(), []

    class Inner:
        full = False

        def unload_model(self):
            calls.append("bırak")

        def load_model(self):
            calls.append("yükle")
            if self.full:
                raise RuntimeError("CUDA out of memory")
    t.model = type("W", (), {"model": Inner()})()
    t._open = lambda: calls.append("baştan")
    t.rest()
    t.rest()
    t.awake()
    t.awake()
    assert calls == ["bırak", "yükle"] and not t.resting
    t.model.model.full = True
    t.rest()
    t.awake()
    assert calls[2:] == ["bırak", "yükle", "baştan"] and not t.resting


def test_question_waits_for_a_click_even_if_nobody_speaks(ears):
    ears.submit("sor")
    wait(lambda: ears.confirming and ears.listener.recording)
    with ears.lock:
        ears.listener._reset()
        ears.on_event(app.Timeout())
    assert ears.confirming and ears.listener.recording and replies(ears) == []
    ears.answer(True)
    wait(lambda: replies(ears) == ["onaylandı"])


def test_silent_microphone_is_reopened(a, monkeypatch):
    """Çıkarılan mikrofon ses göndermeyi keser: "Dinliyorum" yazarken duymuyor olmasın."""
    monkeypatch.setattr(app.Assistant, "DEAF", 0.3)
    monkeypatch.setattr("dexstant.audio.refresh", lambda: None)
    a.ears = e = FakeEars()
    wait(lambda: e.log.count(("aç", None)) >= 2, 4)
