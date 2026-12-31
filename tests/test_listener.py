import numpy as np
import pytest
from dexstant.listener import Draft, Listener, ListenerConfig, Overheard, Timeout, Utterance
from dexstant import accounts, textfilter, ui
from dexstant.textfilter import after_wake

F = np.zeros(1280, dtype=np.int16)


def feed(l, n, speech=0.0, overhear=True):
    return [e for e in (l.feed(F, speech, overhear) for _ in range(n)) if e and not isinstance(e, Draft)]


def test_draft_comes_before_the_end_and_only_covers_an_unbroken_silence():
    l, step = listening(), lambda n, speech=0.0: [e for e in (l.feed(F, speech) for _ in range(n)) if e]
    first = step(8, 0.9) + step(5)
    assert [type(e) for e in first] == [Draft]
    rest = step(6, 0.9) + step(20)  # konuşma sürdü: ilk taslak geçersiz, yenisi gelir
    assert [type(e) for e in rest] == [Draft, Utterance] and rest[1].drafted and len(rest[0].audio) > len(first[0].audio)
    short = Listener(ListenerConfig(max_seconds=1))
    short.listen_now()
    cut = [e for e in (short.feed(F, 0.9) for _ in range(13)) if e]
    assert [type(e) for e in cut] == [Utterance] and not cut[0].drafted  # süre dolduysa taslak yok
    idle = Listener(ListenerConfig())
    assert not any(isinstance(idle.feed(F, s), Draft) for s in [0.9] * 8 + [0.0] * 20)  # dinleme kapalıyken önden çeviri yapılmaz


def listening():
    l = Listener(ListenerConfig())
    l.listen_now()
    return l


def test_noise_does_nothing():
    assert feed(Listener(ListenerConfig()), 2000, speech=0.3) == []


def test_talk_without_listening_is_only_overheard():
    l = Listener(ListenerConfig())
    feed(l, 12, speech=0.9)
    assert [type(e) for e in feed(l, 50)] == [Overheard]


def test_mic_off_hears_nothing():
    l = Listener(ListenerConfig())
    assert feed(l, 100, speech=0.9, overhear=False) + feed(l, 50, overhear=False) == []
    assert len(l._frames) == 0


def test_silence_returns_to_idle_once():
    assert [type(e) for e in feed(listening(), 200)] == [Timeout]


def test_open_listening_never_gives_up():
    l = Listener(ListenerConfig())
    l.listen_now(patient=True)
    assert feed(l, 5000) == [] and l.recording


def test_click_noise_is_not_speech():
    l = listening()
    feed(l, 6)
    assert feed(l, 1, speech=0.9) == []
    assert [type(e) for e in feed(l, 200)] == [Timeout]


def test_one_utterance_gives_one_event():
    l = listening()
    feed(l, 6)
    feed(l, 12, speech=0.9)
    ev = feed(l, 300)
    assert [type(e) for e in ev] == [Utterance]
    assert len(ev[0].audio) >= 12 * 1280


def test_short_pause_does_not_split_sentence():
    l = listening()
    assert feed(l, 8, speech=0.9) + feed(l, 4) + feed(l, 8, speech=0.9) == []
    assert len(feed(l, 100)) == 1


def test_endless_speech_is_capped():
    l = listening()
    ev = feed(l, 188, speech=0.9)
    assert [type(e) for e in ev] == [Utterance]
    assert len(ev[0].audio) <= 16 * 16000


def test_command_started_while_wake_is_checked_is_not_lost():
    l = Listener(ListenerConfig())
    feed(l, 5, speech=0.9)  # "Hey Dexstant" çevrilirken komut başladı
    l.woke()
    feed(l, 5, speech=0.9)
    ev = feed(l, 20)
    assert [type(e) for e in ev] == [Utterance] and len(ev[0].audio) >= 10 * 1280


@pytest.mark.parametrize("text, rest", [
    ("Hey Dexstant", ""), ("Hey, Dexstant.", ""), ("Hey Dextant, sesi kıs", "sesi kıs"), ("hey deks tant Spotify'ı aç", "Spotify'ı aç"), ("Ey Dexstan!", ""),
    ("Hey Emre nasılsın", None), ("Hey, destek ne zaman?", None), ("Şunu Dexstant yapalım", None), ("Hadi gidelim", None), ("Heyecanlı", None),
    ("Hey editör geldi", None), ("Altyazı M.K.", None), ("", None)])
def test_wake_words(text, rest):
    assert after_wake(text) == rest


@pytest.mark.parametrize("phrase, text, rest", [
    ("Hey Dex", "Hey Dex, sesi kıs", "sesi kıs"), ("Hey Dex", "Hey deks!", ""), ("Hey Dex", "Heydex, müziği durdur", "müziği durdur"),
    ("Hey Dex", "Hey, derste miydin", None), ("Hey Dex", "Dex nerede", None), ("Hey Dexstant", "Hey Dextant, saat kaç?", "saat kaç?"),
    ("Hey Dexstant", "Hey destek lazım", None), ("Hey Stan", "Hey, Stan. Işığı aç", "Işığı aç"), ("Hey Stan", "Hey, standart olan", None), ("Hey Stan", "Hey, stand up", None), ("Hey Stan", "Hey, destan yazdık", None),
    ("Bilgisayar", "Bilgisayar, haberleri özetle", "haberleri özetle"), ("Bilgisayar", "Hey bilgisayar", ""), ("Bilgisayar", "Bu bilgisayar yavaş", None),
    ("Selam küçük dostum", "Selam, küçük dostum! Saat kaç", "Saat kaç"), ("Selam küçük dostum", "Selam herkese", None)])
def test_user_can_choose_the_wake_phrase(phrase, text, rest):
    textfilter.set_wake(phrase)
    assert after_wake(text) == rest


def test_no_wake_phrase_means_no_waking():
    textfilter.set_wake(None)
    assert after_wake("Hey Dexstant") is None and after_wake("") is None


@pytest.mark.parametrize("phrase, problem", [("Hey", "short"), ("Hey al", "short"), ("Aç", "short"), ("Hey 42", "bad"), ("a b c d e", "bad"), ("x" * 31, "bad"), ("Hey Dex", ""), ("Bilgisayar", "")])
def test_unsuitable_wake_phrases_are_refused(phrase, problem):
    assert textfilter.wake_problem(phrase) == problem


def test_setting_the_phrase_checks_saves_and_opens_the_mic(monkeypatch, tmp_path):
    monkeypatch.setenv("APPDATA", str(tmp_path))
    seen = []
    api = ui.Api(type("A", (), {"set_mic": lambda s, on: seen.append(on), "emit": lambda s, *a: seen.append(a[0])})(), None)
    assert api.set_wake_phrase("Hey müziği durdur") == "command" and seen == []
    assert api.set_wake_phrase("  Hey   Stan ") == "" and api.wake_phrase() == accounts.sound()["phrase"] == "Hey Stan" and seen == [True]
    assert api.set_wake_phrase("") == "" and accounts.sound()["phrase"] is None and seen == [True, False]
    api.set_mic(True)
    assert seen[-1] == "notice" and accounts.sound()["wake"]
