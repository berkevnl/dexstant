"""Bilgisayardaki ses modeli: indirme, seçim ve okunuş. İnternete çıkılmaz, gerçek model yüklenmez."""
import hashlib
import io
import threading

import pytest

from dexstant import accounts, app, local_voice as lv, speech
from dexstant.steps import ModelError
from test_assistant import a, ears, replies, say, wait  # noqa: F401
from test_speech import voice  # noqa: F401

A, B = b"a" * 600_000, b"b" * 10


@pytest.fixture
def site(monkeypatch):
    """İki dosyalık sahte sunucu; istenen aralıklar asked listesinde."""
    monkeypatch.setattr(lv, "FILES", {"onnx/a": (len(A), hashlib.sha256(A).hexdigest()), "voice_styles/b": (len(B), None)})
    monkeypatch.setattr(lv, "TOTAL", len(A) + len(B))
    site = type("Site", (), {"asked": [], "data": {"a": A, "b": B}, "ranges": True})()

    def urlopen(req, timeout):
        rng = req.get_header("Range")
        site.asked.append(rng)
        data = site.data[req.full_url[-1]]
        r = io.BytesIO(data[int(rng[6:-1]):] if rng and site.ranges else data)
        r.status = 206 if rng and site.ranges else 200
        return r
    monkeypatch.setattr(lv.urllib.request, "urlopen", urlopen)
    return site


def test_download_then_remove(site):
    seen = []
    assert not lv.installed() and lv.pull(seen.append, threading.Event()) and lv.installed()
    assert seen == sorted(seen) and seen[-1] == 99 and not list(lv.folder().rglob("*.part"))
    site.asked.clear()
    assert lv.pull(seen.append, threading.Event()) and site.asked == []
    lv.remove()
    assert not lv.installed() and not lv.folder().exists()


@pytest.mark.parametrize("ranges", [True, False])
def test_cancelled_download_continues(site, ranges):
    stop = threading.Event()
    assert lv.pull(lambda p: stop.set(), stop) is False and not lv.installed()
    site.ranges = ranges
    assert lv.pull(lambda p: None, threading.Event()) and (lv.folder() / "onnx/a").read_bytes() == A
    assert site.asked[1] == "bytes=262144-"


def test_broken_or_cut_file_is_not_accepted(site):
    site.data["a"] = b"x" * len(A)
    with pytest.raises(ModelError, match="bozuk"):
        lv.pull(lambda p: None, threading.Event())
    assert not lv.installed() and not (lv.folder() / "onnx/a.part").exists()
    site.data["a"] = A[:1000]
    with pytest.raises(ModelError, match="kesildi"):
        lv.pull(lambda p: None, threading.Event())
    site.data["a"] = A
    assert lv.pull(lambda p: None, threading.Event()) and lv.installed()


def test_full_disk_is_told(site, monkeypatch):
    monkeypatch.setattr(lv.shutil, "disk_usage", lambda p: type("D", (), {"free": 10})())
    with pytest.raises(ModelError, match="Diskte yer yetmiyor"):
        lv.pull(lambda p: None, threading.Event())


def test_missing_model_is_told_in_words():
    with pytest.raises(ModelError, match="Yerel ses modeli"):
        list(lv.stream("F1", "Merhaba.", "tr"))


@pytest.mark.parametrize("text, words", [
    ("Saat 14:30.", "Saat on dört otuz."), ("09:05 ve 9:00", "dokuz sıfır beş ve dokuz"), ("%20 indirim, 1.250 TL", "yüzde yirmi indirim, bin iki yüz elli TL"),
    ("27.12.2026", "yirmi yedi aralık iki bin yirmi altı"), ("2,5 GB, v3.5", "iki virgül beş GB, v üç nokta beş"), ("0555", "sıfır beş beş beş"), ("1.000.000 ve 0", "bir milyon ve sıfır"), ("Rakam yok.", "Rakam yok.")])
def test_numbers_are_read_in_turkish(text, words):
    assert lv.in_words(text) == words


def test_first_sentence_is_alone_so_sound_starts_early():
    assert lv.pieces("Bir. İki! Üç?") == ["Bir.", "İki! Üç?"] and lv.pieces("Tek") == ["Tek"]


def test_local_voice_reads_without_a_key_and_text_never_goes_to_the_cloud(voice, monkeypatch):  # noqa: F811
    used = []
    monkeypatch.setattr(app.speech, "say", lambda text, key, v, lang, stop: used.append((key, v)) or False)
    monkeypatch.setattr(app.local_voice, "warm", lambda: None)
    have = [True]
    monkeypatch.setattr(lv, "installed", lambda: have[0])
    assert accounts.voice()["engine"] == "elevenlabs"  # anahtar varsa indirmeden önceki düzen sürer
    accounts.set_voice("engine", "local")
    accounts.set_voice("local_id", "M2")
    voice.hotkey()
    say(voice, "bir")
    assert used == [(None, "M2")]
    have[0] = False  # model silindi: anahtar dursa da metin buluta gitmez
    say(voice, "iki")
    assert replies(voice) == ["BIR", "IKI"] and len(used) == 1
    accounts.delete_key("elevenlabs")
    have[0] = True
    say(voice, "üç")
    assert used[1:] == [(None, "M2")]


def test_bad_choices_are_ignored():
    accounts.set_voice("engine", "başka")
    accounts.set_voice("local_id", "Z9")
    assert accounts.voice()["engine"] is None and accounts.voice()["local_id"] == lv.VOICES[0]


def test_say_uses_the_local_engine_without_a_key(monkeypatch):
    got = []
    monkeypatch.setattr(lv, "stream", lambda v, t, l: got.append((v, t, l)) or iter([b"\0\0"]))
    monkeypatch.setattr(speech, "play", lambda chunks, stop, speaker, rate, *a: got.append(rate) or True)
    assert speech.say("Merhaba.", None, "F2", "tr") and got == [("F2", "Merhaba.", "tr"), 44100]


def test_finished_download_is_chosen(a, monkeypatch):  # noqa: F811
    monkeypatch.setattr(lv, "pull", lambda step, stop: step(50) or True)
    monkeypatch.setattr(lv, "installed", lambda: True)
    monkeypatch.setattr(lv, "slow", lambda: False)
    a.download_voice()
    wait(lambda: a.voice_percent is None and accounts.voice()["engine"] == "local")
    assert ("voice_pull", 50) in a.seen


@pytest.mark.parametrize("pulled, slow, told", [(True, True, 1), (True, False, 0), (False, True, 0)])
def test_slow_computer_is_told_after_the_download(a, monkeypatch, pulled, slow, told):  # noqa: F811
    tried = threading.Event()
    monkeypatch.setattr(lv, "pull", lambda step, stop: pulled)
    monkeypatch.setattr(lv, "slow", lambda: tried.set() or slow)
    a.download_voice()
    wait(lambda: ("voice_pull", None) in a.seen)
    assert tried.wait(1 if pulled else 0.2) == pulled
    wait(lambda: len([d for k, d in a.seen if k == "notice" and "yavaş" in d]) == told)
    assert a.voice_percent is None


@pytest.mark.parametrize("times, slow", [((2.0, 2.0), True), ((2.0, 0.2), False), ((0.2, 0.2), False)])
def test_speed_is_the_better_of_two_tries(monkeypatch, times, slow):
    clock, left = [0.0], list(times)

    def speak(*a):
        clock[0] += left.pop(0)
        return [0] * lv.RATE  # 1 sn ses
    monkeypatch.setattr(lv, "awake", lambda: type("M", (), {"speak": staticmethod(speak)})())
    monkeypatch.setattr(lv.time, "perf_counter", lambda: clock[0])
    assert lv.slow() is slow


def test_speed_test_of_a_broken_model_is_told_in_words():
    with pytest.raises(ModelError, match="Yerel ses modeli"):
        lv.slow()
